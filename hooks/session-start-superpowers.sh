#!/bin/sh
# SessionStart hook: puts the using-superpowers rules and the karpathy guidelines in context, so they don't
# depend on Claude choosing to load them. Claude Code adds this stdout
# as context. Each file is handled on its own: a missing one is noted on stderr and the other still prints.

payload=$(cat)

# load TAG FILE INTRO WHAT: prints FILE wrapped in <TAG> after INTRO, or notes on stderr that WHAT didn't load.
load() {
  if [ -r "$2" ]; then
    echo "<$1>"
    echo "$3"
    cat "$2"
    echo "</$1>"
  else
    echo "session-start-superpowers: cannot read $2, so $4 not loaded" >&2
  fi
}

load using-superpowers-session-start "$HOME/.claude/skills/using-superpowers/SKILL.md" \
  'The using-superpowers skill is already loaded below, so it does not need invoking. Use the Skill tool for every other skill.' \
  'the using-superpowers rules were'
load karpathy-guidelines-session-start "$HOME/.claude/plugins/marketplaces/karpathy-skills/skills/karpathy-guidelines/SKILL.md" \
  'The karpathy-guidelines skill is already loaded below, so it does not need invoking.' \
  'the karpathy-guidelines were'

# Prints the installed kits as kit.py list prints them, empty lists included; a session with no block runs kit.py list itself.
if kits=$(/usr/bin/python3 -I "$HOME/.claude/scripts/kit.py" list 2>/dev/null); then
  echo '<kits-session-start>'
  echo 'The kits installed on this machine, as `kit.py list` prints them. The **Kits** bullet of the agentic workflow says when to offer one. The message that names a Small or Full path offers each kit below that fits and that `## Kits` in the project `CLAUDE.md` neither names nor declines, or carries the line `Kits: none fit`.'
  printf '%s\n' "$kits"
  echo '</kits-session-start>'
else
  echo 'session-start-superpowers: kit.py list failed, so the kit list was not loaded' >&2
fi

# On a fresh start only, says when skills_check.py due finds a skills check due; any failure prints nothing.
if printf '%s' "$payload" | grep -Eq '"source"[[:space:]]*:[[:space:]]*"startup"' &&
  due=$(/usr/bin/python3 -I "$HOME/.claude/scripts/skills_check.py" due 2>/dev/null) &&
  case $due in *'"due": true'*) true ;; *) false ;; esac; then
  echo "A skills check is due: skills_check.py due printed $due. Offer /skills-check once, at your first stopping point, with yes/skip buttons, unless this session was started from a plan, a handoff or by another session, which makes no offer."
fi

exit 0
