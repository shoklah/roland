"""Tests for the custom agent files and the CLAUDE.md section. They read the real files in the repo.

Run with: /usr/bin/python3 -I tests/test_workflow_files.py
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
AGENTS_DIR = os.path.join(ROOT, 'agents')
REPORTER = os.path.join(ROOT, 'scripts', 'workflow-report.py')
# Copied from tests/test_report.py, since tests can't import each other: keep them the same.
PYTHON = sys.executable
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'XDG_STATE_HOME'}


# Copied from tests/test_report.py, since tests can't import each other: keep them the same.
def load(path):
    """The script at path loaded as a module, for a test that calls its functions."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


READ_FIRST = 'with the Read tool, in parts by offset when'
GUIDELINES = 'andrej-karpathy-skills:karpathy-guidelines'
TDD = 'test-driven-development'
BROWSER = 'mcp__Claude_Browser__*'
IMPLEMENTER_TOOLS = 'Read, Edit, Write, Bash, Monitor, TaskStop, WebFetch, ' + BROWSER
REVIEWER_TOOLS = 'Read, Bash, WebFetch, ' + BROWSER          # task-, final-, plan-reviewer
CHECKER_TOOLS = 'Read, Bash, ' + BROWSER                     # fix-checker, kit-reviewer
SIMPLIFIER_TOOLS = 'Read, Bash'
WRITER_TOOLS = 'Read, Edit, Write, Bash, WebFetch'           # plan-writer
SWEEPER_TOOLS = ('Read, Bash, WebFetch, WebSearch, mcp__ccd_session_mgmt__list_sessions, '
                 'mcp__ccd_session_mgmt__get_session, mcp__ccd_session_mgmt__search_session_transcripts, '
                 'mcp__ccd_session_mgmt__list_events, mcp__ccd_session_mgmt__get_usage')
SUMMARISER_TOOLS = ('Read, Edit, Write, Bash, mcp__claude-artifacts__guide, mcp__claude-artifacts__publish_files, '
                    'mcp__claude-artifacts__get_artifact, mcp__claude-artifacts__list_files')

# Each agent's model, effort, tools and preloaded skills, as the README's model table sets them.
ROLES = {
    'implementer': ('opus', 'medium', IMPLEMENTER_TOOLS, [GUIDELINES, TDD]),
    'implementer-copy': ('sonnet', 'medium', IMPLEMENTER_TOOLS, [GUIDELINES, TDD]),
    'implementer-escalated': ('opus', 'xhigh', IMPLEMENTER_TOOLS, [GUIDELINES, TDD]),
    'plan-reviewer': ('fable', 'high', REVIEWER_TOOLS, [GUIDELINES]),
    'plan-simplifier': ('opus', 'high', SIMPLIFIER_TOOLS, [GUIDELINES]),
    'simplifier': ('opus', 'high', SIMPLIFIER_TOOLS, None),
    'task-reviewer': ('opus', 'high', REVIEWER_TOOLS, [GUIDELINES]),
    'fix-checker': ('sonnet', 'medium', CHECKER_TOOLS, None),
    'final-reviewer': ('fable', 'high', REVIEWER_TOOLS, [GUIDELINES]),
    'sweeper': ('haiku', 'medium', SWEEPER_TOOLS, None),
    'kit-reviewer': ('opus', 'high', CHECKER_TOOLS, None),
    'plan-writer': ('fable', None, WRITER_TOOLS, [GUIDELINES, 'writing-plans']),
    'summariser': ('sonnet', 'medium', SUMMARISER_TOOLS, None),
}


def read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return f.read()


def frontmatter(text):
    """Reads the simple YAML used here: `key: value` lines and `- item` lists under a key with no value."""
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        raise ValueError('no frontmatter')
    end = lines.index('---', 1)
    fields, key = {}, None
    for line in lines[1:end]:
        stripped = line.strip()
        if stripped.startswith('- ') and key is not None:
            fields[key].append(stripped[2:].strip())
        elif ':' in line and not line.startswith(' '):
            key, value = line.split(':', 1)
            key, value = key.strip(), value.strip()
            fields[key] = value if value else []
        elif stripped:
            raise ValueError('unexpected frontmatter line: ' + line)
    return fields, '\n'.join(lines[end + 1:])


class AgentFiles(unittest.TestCase):

    def test_every_agent_matches_the_role_table(self):
        files = sorted(f for f in os.listdir(AGENTS_DIR) if not f.startswith('.'))
        self.assertEqual(files, sorted(name + '.md' for name in ROLES))
        for name, (model, effort, tools, skills) in ROLES.items():
            with self.subTest(agent=name):
                fields, body = frontmatter(read(os.path.join('agents', name + '.md')))
                expected = {'name': name, 'model': model, 'effort': effort, 'tools': tools,
                            'omitClaudeMd': 'true'}
                if effort is None:
                    del expected['effort']
                if skills is not None:
                    expected['skills'] = skills
                description = fields.pop('description', '')
                self.assertIsInstance(description, str)
                self.assertTrue(description)
                self.assertEqual(fields, expected)
                self.assertTrue(body.strip())

    def test_the_summariser_holds_the_page_contract(self):
        fields, body = frontmatter(read('agents/summariser.md'))
        self.assertEqual(fields['omitClaudeMd'], 'true')
        for must in ('kind:', 'key:', 'record: yes', 'record: no', '<!-- resume -->', '<!-- /resume -->',
                     'summary.py last', 'summary.py record', 'summary.py records', 'same_account', 'gh pr list --head',
                     'git -C', 'model:',
                     'ledger', '-kit/', 'at most four', 'never opens a browser', 'As of', 'Sources',
                     'nothing to cite', 'target="_blank"', 'rel="noopener"', 'no `<script>`', 'marked as a mockup',
                     'at least one diagram', "don't turn a plan into a result", 'plain words', 'Resume here',
                     'Link:', 'Hash:', 'Failed:', "log --first-parent --since='<started>' --until='<date>'", '<main>..<branch>',
                     'prints nothing or fails', '`--json commits`', "between the run's `<started>` and `<date>`",
                     '--runs <runs>', "When `read` is `owner`", "can't be read",
                     'find ~/.claude/workflow-archive/"<ledger name>-kit"', '| head -n 60', 'worktree list',
                     '/usr/bin/find "<that folder>/.superpowers/sdd" -name progress.md', "'????-??-??-<branch with / as ->*.md'", "that run's own record's `project`",
                     'an empty `records` list', 'A failed `records` command is not an empty list',
                     'With no such line it is `sonnet`',
                     # A page recorded without an artifact.
                     '`publish: no`, only sometimes, and only with `record: yes`', 'leave out `--link <url>`',
                     'Unless the dispatch says `publish: no`, call `mcp__claude-artifacts__guide`',
                     'With `record: yes` and no `publish: no`, look for', 'Unless the dispatch says `publish: no`, publish',
                     'With `publish: no`, only fix and record again', 'only its `Hash:` line',
                     # One simple command per call, in the scratchpad: what the narrow allow rules can match.
                     'is one simple command', 'no loop, no `&&` or `;`, no shell variable, no `$( )` and no `cd`',
                     'The only pipes are the ones this file shows', 'send several Bash calls in one message',
                     '`<scratchpad>/summary-<name>-<HHMMSS>`', 'Make no folder by command: Write creates it',
                     'Only when your instructions name no scratchpad folder, run `mktemp -d`',
                     # The look comes from the project's own design file, under this file's page rules.
                     'git -C <project> show <main>:DESIGN.md', 'read `<project>/DESIGN.md` from disk',
                     'keep a plain, neutral look', 'never mention it on the page or in **Sources**',
                     'only the colours, the type style, the corner shapes, and light or dark',
                     'These rules win over `DESIGN.md`', 'No web font', 'strong contrast'):
            with self.subTest(must=must):
                self.assertIn(must, body)
        self.assertLess(body.index('Write the page to `<temp>/index.html`'), body.index('`cp "<screenshot>"'))

    def test_rule_readers_match_the_reporter(self):
        reporter = load(REPORTER)
        readers = {name for name in ROLES if READ_FIRST in frontmatter(read(os.path.join('agents', name + '.md')))[1]}
        self.assertEqual(reporter.RULES_READERS, readers)

    def test_never_consult_matches_the_reporter(self):
        reporter = load(REPORTER)
        barred = {name for name in ROLES
                  if 'never consult the advisor' in frontmatter(read(os.path.join('agents', name + '.md')))[1]}
        self.assertEqual(set(reporter.NEVER_CONSULT), barred)

    def test_checked_agents_end_with_their_count_line(self):
        lines = {'fix-checker': '`Verdicts: fixed=N not_proportionate=N open=N`',
                 'plan-simplifier': '`Findings: cuts=N flags=N strengths=N`',
                 'plan-reviewer': '`Findings: findings=N strengths=N`',
                 'task-reviewer': '`Findings: critical=N important=N minor=N strengths=N`',
                 'final-reviewer': '`Findings: critical=N important=N minor=N unneeded=N strengths=N`',
                 'kit-reviewer': '`Findings: critical=N important=N minor=N`'}
        for name, line in lines.items():
            with self.subTest(agent=name):
                _, body = frontmatter(read(os.path.join('agents', name + '.md')))
                self.assertIn(line, body)
                self.assertIn('End your report with this line', body)
        _, body = frontmatter(read(os.path.join('agents', 'kit-reviewer.md')))
        self.assertIn('`Verdicts: fixed=N not_proportionate=N open=N`', body)

    def schema_categories(self):
        out = subprocess.run([PYTHON, '-I', REPORTER, '--schema'], capture_output=True, text=True,
                             encoding='utf-8', check=True, env=CLEAN_ENV, timeout=60)
        return json.loads(out.stdout)['category_list']

    def test_reviewers_carry_their_areas_category_list(self):
        cats = self.schema_categories()
        lists = {a['area']: a['list'] for a in cats['areas']}
        for name, area in (('plan-reviewer', 'plan'), ('plan-simplifier', 'plan'),
                           ('task-reviewer', 'implementation'), ('final-reviewer', 'implementation'),
                           ('kit-reviewer', 'kit')):
            with self.subTest(agent=name):
                _, body = frontmatter(read(os.path.join('agents', name + '.md')))
                lines = body.splitlines()
                start = next(i for i, l in enumerate(lines) if l.startswith('**Categories:**'))
                self.assertIn(f"version {cats['version']}; keep them the same", lines[start])
                self.assertIn(cats['rule'], lines[start])
                copied = []
                for line in lines[start + 1:]:
                    m = re.match(r'- `(\w+)`: (.*)$', line)
                    if not m:
                        break
                    copied.append((m.group(1), m.group(2)))
                self.assertEqual(copied, [(c['id'], c['means']) for c in lists[area]])

    def test_reviewers_report_categories_and_guarded_strengths(self):
        for name in ('plan-reviewer', 'plan-simplifier', 'task-reviewer', 'final-reviewer'):
            with self.subTest(agent=name):
                _, body = frontmatter(read(os.path.join('agents', name + '.md')))
                for must in ('one category id from the list below', 'at most three strengths',
                             'never lowers, replaces or offsets a finding', '`Strengths: none`'):
                    self.assertIn(must, body)
                self.assertLess(body.index('**Strengths:**'), body.index('End your report with this line'))

    def test_section_lets_a_late_change_be_reviewed_again(self):
        text = read('claude-md/agentic-workflow.md')
        self.assertIn('A code change made after that re-check, beyond the Direct path, gets `simplify` and a final '
                      "review again, with its own fix wave and re-check: each is a step of the same record, whose "
                      "`final_findings` is the last final review's count line.", text)

    def test_section_stays_short_and_holds_the_exact_contract(self):
        text = read('claude-md/agentic-workflow.md')
        self.assertLessEqual(len(text.splitlines()), 30)  # About 25 lines.
        for must in ('failing-test-check.py', 'workflow-log.jsonl', 'workflow-report.py --brief',
                     'workflow-report.py --schema', '**Advisor:** off in every stage', '**Failing-test check:** exempt:',
                     'workflow-archive', 'Started:', '"plan"', 'F1',
                     '**Wave:**', '/usr/bin/python3 -I ~/.claude/scripts/wave.py', '**Offers:**', 'grill-me',
                     'offers', 'agent_id', 'validity', 'S1', 'category_list', 'severity `unneeded`',
                     'fix: address review findings', '`F7 verdict: fixed`',
                     'State at handoff <n>:', 'Read only this:', 'Beyond list: '):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_the_rules_escalate_to_opus_in_every_stage(self):
        rules, readme = read('claude-md/agentic-workflow.md'), read('README.md')
        self.assertIn('(`implementer-copy` to `implementer`, `implementer` to `implementer-escalated`)', rules)
        for text in (rules, readme):
            self.assertIn('| Opus at `xhigh`; Fable at `xhigh` in risk areas |', text)
            for gone in ('Fable at `medium`', '`final-reviewer` and `implementer-escalated`',
                         'stays on a fresh `implementer`', '`final-reviewer` in stage 3 and Out',
                         '`final-reviewer`, `implementer-escalated`'):
                with self.subTest(gone=gone):
                    self.assertNotIn(gone, text)

    def test_the_rules_dispatch_the_summariser_after_the_run_record(self):
        rules = read('claude-md/agentic-workflow.md')
        for must in ('dispatch `summariser` in the background with `kind: run`, the record\'s key and `record: yes`',
                     'after the finish has opened its PR when it opens one', 'relay its link',
                     'since the last summary or offer', "it doesn't restart `session-summary`'s clock"):
            with self.subTest(must=must):
                self.assertIn(must, rules)
        for gone in ('`run-summary` when a Small or Full run finishes', '`change-summary` when a PR of a change merges',
                     'offer only the widest'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, rules)
        self.assertLessEqual(len(rules.splitlines()), 30)

    def test_the_readmes_describe_the_summary_commands(self):
        sections = []
        for name in ('README.md',):
            text = read(name)
            rows = {line.split('`')[1]: line for line in text.splitlines() if line.startswith('| `')}
            with self.subTest(readme=name):
                self.assertIn('| Run and change summaries | `summariser` | Sonnet | `medium` |', text)
                for skill in ('run-summary', 'change-summary'):
                    self.assertIn('| Never offered: ', rows[skill])
                self.assertIn('daily scheduled task', rows['summaries-catch-up'])
                self.assertNotIn('only the widest is offered', text)
                for must in ('`--summaries`', '`--summary-dir`', '--summary-pages', '`change_summaries`',
                             '`summary_missing`'):
                    self.assertIn(must, text)
                self.assertIn('### The daily summaries task\n', text)
                section = text.split('### The daily summaries task\n')[1].split('\n## ')[0]
                for must in ('/summaries-catch-up', 'summary.py', 'gh pr list', 'you add them yourself',
                             'dated from this version on', 'On Windows', ':DESIGN.md'):
                    self.assertIn(must, section)
                rules = json.loads(section.split('```json\n')[1].split('```')[0])['permissions']['allow']
                tools = [tool for tool in SUMMARISER_TOOLS.split(', ') if tool.startswith('mcp__')]
                self.assertEqual([tool for tool in tools if tool not in rules], [])
                # Each can write anywhere behind a wildcard: git through --output=, cp and mktemp by their arguments.
                wide = re.compile(r'Bash\((git\b.*\*|cp\b|mktemp\b|\*)|(Bash|Edit|Write)$')
                self.assertEqual([rule for rule in rules if wide.match(rule)], [])
                sections.append(section)
        self.assertEqual(sections[0], sections[-1])

    def test_the_readme_names_the_design_and_plan_effort(self):
        text = read('README.md')
        for must in ('| Design and plan | main session | Opus | `medium` |', '| Opus at `medium` |',
                     '| Round 3 from `implementer` | `implementer-escalated` | Opus | `xhigh` |'):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_every_skill_has_a_row_in_the_offers_table(self):
        text = read('README.md')
        lines = text[text.index('### Offered skills and commands\n'):].splitlines()[1:]
        table = []
        for line in lines:
            if line.startswith('#'):
                break
            if line.startswith('|'):
                table.append(line.split('|')[1].strip())
        for name in sorted(os.listdir(os.path.join(ROOT, 'skills'))):
            if os.path.isdir(os.path.join(ROOT, 'skills', name)):
                with self.subTest(skill=name):
                    self.assertIn('`%s`' % name, table)

    def test_section_tells_the_controller_how_to_run_the_failing_test_check(self):
        text = read('claude-md/agentic-workflow.md')
        for must in ('--link', 'node_modules', '--test-file', '--repo', '--timeout'):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_section_defines_other_main_sessions(self):
        # The stage table's column needs a definition outside the table itself.
        text = read('claude-md/agentic-workflow.md')
        definitions = [line for line in text.splitlines() if 'Other main sessions' in line and not line.startswith('|')]
        self.assertEqual(len(definitions), 1)
        self.assertIn('Small path', definitions[0])

    def test_section_runs_scripts_with_the_system_python(self):
        # The scripts are installed without the executable bit, and the global constraint is /usr/bin/python3 -I.
        text = read('claude-md/agentic-workflow.md')
        self.assertIn('/usr/bin/python3 -I ~/.claude/scripts/failing-test-check.py', text)
        self.assertEqual(text.count('~/.claude/scripts/'), text.count('/usr/bin/python3 -I ~/.claude/scripts/'))

    def test_implementers_carry_the_five_rules(self):
        for name in ('implementer', 'implementer-copy', 'implementer-escalated'):
            _, body = frontmatter(read(os.path.join('agents', name + '.md')))
            for must in ('Simplest first', 'Reuse before writing', 'Match the codebase', 'No pattern yet',
                         '## Code conventions', 'parallel', 'fix: address review findings'):
                with self.subTest(agent=name, must=must):
                    self.assertIn(must, body)

    def test_reviewers_carry_the_finding_bar_and_reuse_rule(self):
        for name in ('task-reviewer', 'final-reviewer'):
            _, body = frontmatter(read(os.path.join('agents', name + '.md')))
            for must in ('shown path', 'risk area', 'at least Important', 'existing helper', '## Code conventions'):
                with self.subTest(agent=name, must=must):
                    self.assertIn(must, body)

    def test_fix_checker_judges_proportion_without_new_findings(self):
        _, body = frontmatter(read('agents/fix-checker.md'))
        for must in ('fixed, not proportionate', "Don't review anything else", 'parallel', 'only the tests'):
            self.assertIn(must, body)

    def test_re_checks_name_each_verdict_by_the_findings_id(self):
        # The session keys each verdict line in the ledger to the finding's number.
        for name in ('fix-checker', 'kit-reviewer'):
            with self.subTest(agent=name):
                _, body = frontmatter(read(os.path.join('agents', name + '.md')))
                self.assertIn('by the id the dispatch gives it', body)

    def test_re_checks_give_every_listed_finding_its_own_counted_verdict(self):
        # A fold ("F6 is resolved by F18") counted once leaves the record's verdicts short of its findings.
        for name in ('fix-checker', 'kit-reviewer'):
            with self.subTest(agent=name):
                _, body = frontmatter(read(os.path.join('agents', name + '.md')))
                self.assertIn('every listed finding its own verdict, even when one fix closes several', body)
                self.assertIn('never folded into the other', body)
                self.assertIn('add up to the number of findings listed', body)

    def test_kit_reviewer_reads_each_checklist_the_dispatch_names(self):
        text = read(os.path.join('agents', 'kit-reviewer.md'))
        for must in ('each checklist the dispatch names', "`<kit>: <the checklist line's name>`",
                     'Read every checklist file in full first', 'Start no server', 'for that kit only',
                     'Judge only'):
            with self.subTest(must=must):
                self.assertIn(must, text)
        self.assertNotIn("one kit's checklist", text)

    def test_plan_simplifier_checks_the_four_angles_without_cutting_requirements(self):
        _, body = frontmatter(read('agents/plan-simplifier.md'))
        for must in ('reuse', '## Code conventions', 'traces to', 'altitude', 'test proportion', 'risk area',
                     'spec requires', 'question for the owner', 'one pass', 'never consult the advisor'):
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_simplifier_states_the_five_rules(self):
        _, body = frontmatter(read('agents/simplifier.md'))
        for must in ('Simplest first', 'Reuse before writing', 'Match the codebase', 'No pattern yet',
                     'Decisions live in the project', '## Code conventions', "Don't change files", 'never consult the advisor'):
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_plan_reviewer_checks_nothing_required_was_cut_and_leaves_weight_to_the_simplifier(self):
        _, body = frontmatter(read('agents/plan-reviewer.md'))
        self.assertIn('nothing the spec requires was cut', body)
        self.assertNotIn('## Code conventions', body)
        self.assertNotIn("doesn't require, as a separate list", body)

    def test_implementers_keep_conventions_in_the_report_on_a_wave_task(self):
        for name in ('implementer', 'implementer-copy', 'implementer-escalated'):
            _, body = frontmatter(read(os.path.join('agents', name + '.md')))
            for must in ('**Wave:**', 'own section of the brief', 'right under the task heading', 'Conventions:', "don't edit"):
                with self.subTest(agent=name, must=must):
                    self.assertIn(must, body)

    def test_task_reviewer_reviews_wave_tasks_and_merged_waves(self):
        _, body = frontmatter(read('agents/task-reviewer.md'))
        for must in ('**Wave:**', 'own section of the brief', 'right under the task heading', 'Conventions:', 'merged wave', 'duplicate', 'fit together'):
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_plan_reviewer_checks_each_wave(self):
        _, body = frontmatter(read('agents/plan-reviewer.md'))
        for must in ('**Wave:**', 'same part', 'sibling', 'at most 3'):
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_section_points_to_the_kits_rules(self):
        text = read('claude-md/agentic-workflow.md')
        for must in ('**Kits:**', '## Kits', '**Kit:**', '~/.claude/docs/kits.md',
                     'session-start hook', 'kit.py list', 'neither names nor declines', 'the list names a refused kit',
                     '`- pages`', 'designs a kit or a stack'):
            self.assertIn(must, text)
        self.assertLessEqual(len(text.splitlines()), 30)

    def test_section_offers_the_skills_check(self):
        text = read('claude-md/agentic-workflow.md')
        for must in ('`/skills-check`', 'started from a plan, a handoff or by another session'):
            with self.subTest(must=must):
                self.assertIn(must, text)
        self.assertLessEqual(len(text.splitlines()), 30)

    def test_section_keeps_the_full_pipeline_and_the_app_worktrees(self):
        # brainstorming builds a change shown whole with no design doc or plan, and the worktree cleanup of
        # finishing-a-development-branch takes any path holding `worktrees/`, as the app's session worktrees do.
        text = read('claude-md/agentic-workflow.md')
        for must in ('its spec and plan included', 'shown whole', 'one-file tool', '`.claude/worktrees/<name>`',
                     'only archiving that session removes it', '`finishing-a-development-branch`',
                     '`using-git-worktrees`'):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_skills_check_skill_holds_the_contract(self):
        fields, body = frontmatter(read('skills/skills-check/SKILL.md'))
        self.assertEqual(fields['name'], 'skills-check')
        # A yes to its offer and a kit design run it through the Skill tool, so only its description keeps it from
        # loading by itself.
        self.assertNotIn('disable-model-invocation', fields)
        self.assertIn('Runs only when the owner types', fields['description'])
        self.assertFalse('pipe' in body or 'piping' in body, 'JSON goes to a command in a quoted heredoc')
        command = '/usr/bin/python3 -I ~/.claude/scripts/skills_check.py '
        for must in [command + sub for sub in ('list', 'diff', 'cli', 'backup', 'restore', 'stamp', 'search-record')] \
                + ['never `npx`', 'skills update -g -y', 'skills find', 'npm i -g skills@1.11.0', 'skillOverrides',
                   'find-skills', '`kit_design`', '`check`', '`owner`', '`adopted`', '`pointed_to`', '`left`',
                   'Install nothing', 'version_before', 'version_after', 'upstream_changed', 'redirect', 'overlaps',
                   'conflicts', 'role', 'install.py section', 'restore', 'hold until a redirect lands',
                   'audit warning', 'skills add <owner/repo> --skill <name> -g -a claude-code -y',
                   'skills remove <name> -g -y', 'shows or runs no `npx` command', '"skillOverrides": {"<name>": "off"}',
                   '~/.claude/settings.json', 'acts on what the owner said yes to', 'bumps the pinned version',
                   "in a quoted heredoc (`<<'EOF'`)"]:
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_summary_skills_hold_the_contract(self):
        shared = ['`summariser`', 'record: yes']
        typed = ['record: no', 'relay the link', 'never write the page yourself', 'no run record']
        own = {'run-summary': typed + ['kind: run', '`date`, `project` and `branch`', 'linked to the current session',
                                       'the folder the run worked in', 'whose `archive` is that ledger', 'by file name',
                                       'by its `Started:` line', 'only when nothing but a branch is known'],
               'change-summary': typed + ['kind: change', '`spec`'],
               'summaries-catch-up': ['summary.py due', 'get_usage', '90%', 'at most five at once', 'changes first',
                                      'Failed:']}
        runs_when = {'run-summary': 'Runs only when the owner types', 'change-summary': 'Runs only when the owner types',
                     'summaries-catch-up': 'daily scheduled task'}
        for name, musts in own.items():
            fields, body = frontmatter(read(f'skills/{name}/SKILL.md'))
            with self.subTest(skill=name):
                self.assertEqual(fields['name'], name)
                self.assertNotIn('disable-model-invocation', fields)
                self.assertIn(runs_when[name], fields['description'])
                self.assertNotIn('## What the page contains', body)  # the page rules live in the agent
            for must in shared + musts:
                with self.subTest(skill=name, must=must):
                    self.assertIn(must, body)

    def test_the_readmes_pin_the_skills_command(self):
        for name in ('README.md',):
            with self.subTest(readme=name):
                self.assertIn('npm i -g skills@1.11.0', read(name))

    def test_kits_rules_hold_the_contract(self):
        text = read('claude-md/kits.md')
        for must in ('kit.py show', 'applies_when', '**Kit:** exempt:', '; tags:', 'kit-reviewer', 'task-reviewer',
                     'final-reviewer', 'starts with `Re-check`', 'not verified', 'never stops a run', 'start no server',
                     'kits', 'kit_checks', 'kit_review', 'fix_check', 'workflow-archive', 'offer no pull request',
                     'kit.py list', '**Suggest:**', '`Use it`', '`Not now`', '`Never here`', '- <name>: declined',
                     'Kit offer: <name> | <answer>', '"skill": "kit:<name>"', 'makes no offer', 'names no kit',
                     'the list names a refused kit',
                     '**Kinds:**', 'design kit', 'no task carries its name', '- pages', 'is not a kit',
                     'never looked up', 'no kit may take that name',
                     'under `pages` first, then under the kit\'s own line', 'which one stands',
                     '**Kit:** <name> exempt: <reason>', 'one `**Kit:**` line per kit', 'task-<N>/<kit>',
                     'branch/<kit>', 'Kit: <kit> task <N> base also fails', 'Kit: <kit> task <N> not verified',
                     '<kit>: <line\'s name>', 'one `kit-reviewer` dispatch per task', '**Already served:**',
                     'no `{port}`', 'starts and stops nothing', 'before it dispatches the implementer',
                     'never marked into a wave', '`stages`', 'carries `kits`', 'the plan record on the Full path',
                     'there is no dispatch', 'one server', '`Kits: none fit`', 'remind-kit-offer.py',
                     '**New kit:**', '/skills-check search <its area>', '**Prior art**', 'kit_search',
                     '"not a new kit"', 'designs a kit or a stack'):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_the_ended_plan_pairs_measure_leaves_the_section(self):
        text = read('claude-md/agentic-workflow.md')
        for gone in ('plan-pairs.md', 'plan pairs', '`plan-writer`'):
            self.assertNotIn(gone, text)
        self.assertFalse(os.path.exists(os.path.join(ROOT, 'claude-md', 'plan-pairs.md')))

    def test_section_points_to_the_replay_rules(self):
        text = read('claude-md/agentic-workflow.md')
        for must in ('~/.claude/docs/replay.md', 'A replay batch needs the same OK'):
            self.assertIn(must, text)
        self.assertLessEqual(len(text.splitlines()), 30)

    def test_replay_rules_hold_the_contract(self):
        text = read('claude-md/replay.md')
        for must in ('/usr/bin/python3 -I ~/.claude/scripts/replay.py', 'get_usage', '`probe`', '`prepare`', '`run`',
                     '`judge`', '`report`', '`later_fix`', '`original.model`', '`url`', '`outside`', '`severe`',
                     '`by_original`', 'budget', 'only when the owner asks', 'results.jsonl',
                     'judging included', 'what is left'):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_plan_writer_writes_from_the_spec_alone_and_asks_on_gaps(self):
        _, body = frontmatter(read('agents/plan-writer.md'))
        for must in ('NEEDS_CONTEXT', '~/.claude/docs/kits.md', 'kit.py', 'no other plan', 'never consult the advisor',
                     'not the brainstorm', 'plan-pairs.md', 'but your output path, and nothing under',
                     'one line per kit', '- pages', 'design kit'):
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_plan_reviewer_checks_kit_tasks_both_ways(self):
        _, body = frontmatter(read('agents/plan-reviewer.md'))
        for must in ('## Kits', 'kit.py show', 'applies_when', '**Kit:** exempt:', 'unmarked', 'declined', '- pages',
                     'never looked up', '**Kit:** <name> exempt:', 'design kit', 'no `serve`', 'one per kit'):
            self.assertIn(must, body)

    def test_section_holds_the_rules_and_monitoring_contract(self):
        text = read('claude-md/agentic-workflow.md')
        for must in ('Simplest first', 'Reuse before writing', 'Match the codebase', 'No pattern yet',
                     '## Code conventions', 'fixed, not proportionate', 'not found', 'restart',
                     'simplify.ran', 'fix_growth', 'WARN', 'workflow-report.py --health', 'plan-simplifier',
                     'at least Important', "`simplify`'s four agents: `simplifier`",
                     "(`code-review`) passes `model: opus` and `effort: high`"):
            with self.subTest(must=must):
                self.assertIn(must, text)

    def test_the_section_offers_a_handoff_to_the_other_account(self):
        text = read('claude-md/agentic-workflow.md')
        for phrase in ('Hand off to other account', 'workflow-accounts.json', 'CLAUDE_CODE_ORGANIZATION_UUID',
                       'git rev-parse --show-toplevel'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_the_readme_tells_the_owner_to_label_each_account(self):
        self.assertIn('workflow-accounts.json', read('README.md'))


if __name__ == '__main__':
    unittest.main()
