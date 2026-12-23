#!/usr/bin/env bash
# agent-spec — Cursor uninstall
#
#   ./uninstall.sh                  # remove machine-wide agent-spec-* skills only
#   ./uninstall.sh --unregister <ws>  # remove our .cursor harness from one workspace + registry line
#   ./uninstall.sh --full           # skills + unregister every known workspace
#
# Never deletes user source code. Never touches .env.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CURSOR_SKILLS="${HOME}/.cursor/skills"
PROJECTS_FILE="${CURSOR_SKILLS}/.agent-spec-projects"
ROOT_MARKER="${CURSOR_SKILLS}/.agent-spec-root"
AGENTS_POINTER="<!-- agent-spec: see .cursor/rules/agent-spec.mdc and .agent-spec/ -->"  # install.sh appends it

MODE="skills"
UNREGISTER=""

while [ $# -gt 0 ]; do
  case "$1" in
    --skills-only) MODE="skills"; shift ;;
    --full) MODE="full"; shift ;;
    --unregister)
      shift
      [ $# -gt 0 ] || { echo "ERROR: --unregister requires a path"; exit 1; }
      MODE="unregister"
      UNREGISTER="$1"
      shift
      ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "unknown: $1"; exit 1 ;;
  esac
done

remove_skills() {
  echo "Removing agent-spec-* skills from $CURSOR_SKILLS"
  for skill_dir in "$REPO_DIR/skills"/*/; do
    [ -d "$skill_dir" ] || continue
    name="$(basename "$skill_dir")"
    if [ -d "$CURSOR_SKILLS/$name" ]; then
      rm -rf "$CURSOR_SKILLS/$name"
      echo "  removed skill $name"
    fi
  done
  rm -f "$ROOT_MARKER"
  rm -f "${CURSOR_SKILLS}/.agent-spec-lean" "${CURSOR_SKILLS}/.agent-spec-full" "${CURSOR_SKILLS}/.agent-spec-internal"
  rm -f "${CURSOR_SKILLS}"/.*-agent-spec-root "${CURSOR_SKILLS}"/.*-agent-spec-lean "${CURSOR_SKILLS}"/.*-agent-spec-full
}

unregister_workspace() {
  local root="$1"
  if [ ! -d "$root" ]; then
    # The folder is gone (a deleted demo or temp dir): there is nothing to clean, but its
    # registry line would otherwise stay forever and check-install would keep warning about it.
    if [ -f "$PROJECTS_FILE" ]; then
      tmp="$(mktemp)"
      grep -Fxv "$root" "$PROJECTS_FILE" > "$tmp" || true
      mv "$tmp" "$PROJECTS_FILE"
    fi
    echo "Unregister $root (folder no longer exists): removed from registry"
    return 0
  fi
  root="$(cd "$root" && pwd)"
  echo "Unregister $root"
  rm -f "$root/.cursor/rules/agent-spec.mdc" "$root/.cursor/rules/agent-spec-workflow.mdc"
  rm -f "$root/.cursor/hooks/agent-spec-session-start.py"
  rm -f "$root/.cursor/hooks/agent-spec-pre-tool-use.py"
  rm -f "$root/.cursor/hooks/agent-spec-session-end.py"
  rm -f "$root/.cursor/hooks/agent-spec-cursor-event.py"
  rm -f "$root/.cursor/hooks/agent-spec-digest.py"
  rm -f "$root/.cursor/agents/agent-spec-search.md"
  rm -f "$root/.cursor/agents/agent-spec-verify.md"
  rm -f "$root/.cursor/agents/agent-spec-reviewer.md"
  rm -f "$root/.cursor/agents/handoffs/agent-spec-"*.json
  rmdir "$root/.cursor/agents/handoffs" 2>/dev/null || true

  if [ -f "$root/.cursor/hooks.json" ]; then
    PY=python3
    [ -x /usr/bin/python3 ] && PY=/usr/bin/python3
    if [ -x /usr/bin/python3 ] || command -v python3 >/dev/null 2>&1; then
      "$PY" "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/hooks/unmerge-hooks-json.py" \
        "$root/.cursor/hooks.json" && echo "  cleaned hooks.json markers"
    fi
  fi

  PY=python3
  [ -x /usr/bin/python3 ] && PY=/usr/bin/python3
  if [ -x /usr/bin/python3 ] || command -v python3 >/dev/null 2>&1; then
    "$PY" "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/hooks/manage-git-hooks.py" uninstall "$root" \
      && echo "  cleaned git auto-index hooks"
  fi

  # AGENTS.md: delete it only while it is still exactly what install.sh wrote (the template, or
  # this repository's own copy before 2.2.1). In a file the user owns, drop only our pointer.
  # A clone or worktree of agent-spec itself (it has the selftest) keeps its tracked original.
  local agents="$root/AGENTS.md"
  if [ -f "$agents" ] && [ ! -f "$root/bin/agent-spec-selftest.sh" ]; then
    if cmp -s "$agents" "$REPO_DIR/templates/AGENTS.md" || cmp -s "$agents" "$REPO_DIR/AGENTS.md"; then
      rm -f "$agents"
      echo "  removed AGENTS.md"
    elif grep -qF "$AGENTS_POINTER" "$agents"; then
      tmp="$(mktemp)"
      awk -v pointer="$AGENTS_POINTER" '
        $0 == pointer { if (held == 2) held = 0; next }
        held == 2 { print ""; print "---"; held = 0 }
        held == 1 { if ($0 == "---") { held = 2; next } print ""; held = 0 }
        $0 == "" { held = 1; next }
        { print }
        END { if (held) print ""; if (held == 2) print "---" }' "$agents" > "$tmp"
      cat "$tmp" > "$agents"
      rm -f "$tmp"
      echo "  removed the agent-spec pointer from AGENTS.md"
    fi
  fi

  if [ -f "$PROJECTS_FILE" ]; then
    tmp="$(mktemp)"
    grep -Fxv "$root" "$PROJECTS_FILE" > "$tmp" || true
    mv "$tmp" "$PROJECTS_FILE"
    echo "  removed from registry"
  fi
  echo "  note: left .agent-spec/ (constitution, sdlc, memory) intact"
}

case "$MODE" in
  skills)
    remove_skills
    ;;
  unregister)
    unregister_workspace "$UNREGISTER"
    ;;
  full)
    if [ -f "$PROJECTS_FILE" ]; then
      while IFS= read -r line || [ -n "$line" ]; do
        [ -z "$line" ] && continue
        [ -d "$line" ] && unregister_workspace "$line"
      done < "$PROJECTS_FILE"
    fi
    remove_skills
    rm -f "$PROJECTS_FILE"
    ;;
esac

echo "Done."
