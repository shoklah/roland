---
name: skills-check
description: Review the installed skills against their upstream changes and what depends on them, update them source by source on the owner's yes, and search the skills ecosystem for new ones. Runs only when the owner types /skills-check, says yes to its offer, or a kit design runs its search.
argument-hint: "[search <topic>]"
---

Two modes: **Check** with no arguments, **Search** when `$ARGUMENTS` starts with `search`. Nothing is installed, updated or replaced without the owner's yes, and no upstream skill is ever edited: a change the workflow needs is a redirect in its own rules.

Every script call is `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py <subcommand>`, which prints one JSON object; on exit 1 show its `reason` and stop that step.

## Before anything

Check that the pinned `skills` binary is on PATH (`command -v skills`). When it is missing, stop and tell the owner to install it with `npm i -g skills@1.11.0`. Use only that binary, never `npx`, not even as a fallback: it fetches and runs the latest published package each time.

## Check

1. Run `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py list` and `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py cli`. The `skills` binary is a source like any other: when `cli` says `newer`, show what changed between `installed` and `latest` and treat it as one more source in steps 5 and 6, updated with `npm i -g skills@<latest>` only on the owner's yes. The same yes bumps the pinned version, all together, in this repo's `skills/skills-check/SKILL.md`, `README.md` and `public/README.md` and in the tests that check them, and compares the new version's `getSkillLockPath` (in its `dist/_chunks/global.mjs`) with `default_lock` in `scripts/skills_check.py` and the reporter, changing both copies when it moved.
2. For each skill whose `upstream` is `true`, show its upstream change with `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py diff <skill>`, then its `dependents`, and say for each dependent whether the change touches what it relies on: a name, a step the rules redirect, a file read by path. An `upstream` of `null` means it could not be read: say so, never read it as unchanged.
3. Check overlap and conflict: compare the description of each skill that changed, and of each skill the session's skill list shows, for requests two skills would both answer (an overlap), and for text that works against the workflow's rules (a conflict). Note each as `{"skill": <the other skill>, "reason": <one line>}`, a kit named `kit:<name>`.
4. Look for better skills: for each skill with non-empty `dependents`, search as in **Search** with its purpose as the topic, recorded with `why` set to `check`. Show a match only when it answers the same requests and clearly beats the installed skill, on install count or on being maintained when the installed one is not. Replacing a skill is the owner's decision, shown with the dependents it would touch; never replace one yourself.
5. Group the changes by source: a source's skills hand off to each other, so they move together and never mix versions. Per source, recommend one of: update; hold until a redirect lands, naming the rule change it waits for; hold; or turn a skill off. Then ask the owner source by source, showing each skill's change and dependents inside it, with one button per action and the recommended one first.
6. Each source acts on what the owner said yes to, and only that:
   - **Hold**, or **hold until a redirect lands**: change nothing; for a redirect, step 7.
   - **Turn a skill off**: add `"skillOverrides": {"<name>": "off"}` to `~/.claude/settings.json`, keeping every other key, so the skill is hidden from Claude and from `/` in every project; to turn it back on, remove its entry. It does not apply to a plugin skill installed from a marketplace, which is managed through `/plugin`.
   - **Update**, in this order:
     - Run `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py backup <source>` and keep the `folder` it prints.
     - Update that source's skills only, naming each one: `skills update -g -y <each skill of that source>`.
     - Read the update's output. `-y` installs an update the skills.sh security audit flagged and only prints the warning, so show the owner any audit warning, with an offer to `restore`.
     - Run `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py list` again. Check that no other source's `updated_at` changed and that every dependent still finds what it relies on. When one doesn't, offer to restore: `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py restore <folder> [<skill>...]`.
7. A source held until a redirect lands is not updated. Propose the redirect as its own session: a change in this repo, merged and installed with `install.py section`. The next check offers that update again once the redirect is installed.
8. Build the result, even when nothing was updated, since the check happened, and give it to `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py stamp` in a quoted heredoc (`<<'EOF'`), since descriptions hold apostrophes. It is one JSON object, `{"skills": [...]}`, with one entry per skill on disk (the `skills` and `elsewhere` of `list`) and per built-in skill the session's skill list shows, each with exactly these keys:
   - `name`; `description`, from its `SKILL.md` or the skill list;
   - `role`: one line on what the workflow relies on it for, from its dependents;
   - `kind`: `lock`, `plugin`, `local` or `builtin`;
   - `source`: the lock's `owner/repo` for a `lock` skill, `<plugin>@<marketplace>` for a `plugin` one, `null` for `local` and `builtin`, never a path;
   - `version_before` and `version_after`: the skill folder's git tree SHA (`hash` in `list`) before and after the check, `null` outside the lock file;
   - `upstream_changed`: `list`'s `upstream`, `null` when unknown;
   - `decision`: `updated`, `held` or `turned_off`, `null` when nothing changed;
   - `redirect`: for a hold until a redirect lands, one line naming the rule change it waits for, else `null`;
   - `overlaps` and `conflicts`: the lists from step 3, `[]` when none.

## Search

1. Load `find-skills` and follow its steps to understand the need, check the leaderboard, search and verify quality, but run the pinned `skills find <topic>` wherever it says `npx skills find`. Its steps that present an install command and offer to install are replaced by step 2 and step 5 here, and its `npx skills init` suggestion is left out, so a search shows or runs no `npx` command.
2. Report each match worth a look: what it does, its source and install count, and its overlap with the installed skills and kits. Install nothing: a skill worth having is adopted only on the owner's yes, as a skill, as a reference in a kit, or as an idea borrowed into a kit's text.
3. Record the search, a match list empty when nothing was found, by giving it to `/usr/bin/python3 -I ~/.claude/scripts/skills_check.py search-record` in a quoted heredoc (`<<'EOF'`): `{"topic": <topic>, "why": <why>, "matches": [{"skill", "source", "installs", "what", "overlaps"}]}`, `why` being `kit_design` in a kit design, `check` in step 4 of a check and `owner` otherwise, `source` the match's `owner/repo`, `installs` a number, `what` one line on what it does, and `overlaps` a list of `{"skill": <name>, "reason": <one line>}`, a kit named `kit:<name>`. Give the `time` it prints: it is the search's id, and a kit design's `kit_search`.
4. Record each decision the owner makes on a match, then or later, with one more line through `search-record`: `{"search": <the search's time>, "skill": <the match>, "decision": <decision>}`, the decision `adopted`, `pointed_to` or `left`. The file only grows.
5. When the owner says yes to adopting a match as a skill, install it with the pinned binary: `skills add <owner/repo> --skill <name> -g -a claude-code -y`. Read its output and show the owner any audit warning from the skills.sh security audit, with an offer to remove the skill with `skills remove <name> -g -y`. Then record the decision as `adopted`.
