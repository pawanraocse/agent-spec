# agent-spec-remember — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

## Do not record

- Anything the repository already records: structure, past fixes, commit history, the
  contents of `AGENTS.md` and `.cursor/rules/`.
- Anything true only inside this conversation.
- A guess. A remembered fact is read as established every session; a wrong one is wrong
  forever, and cheaper never written than corrected later.

Always cite `--source`: a file and line, a commit, a URL, or `conversation`. A fact whose
origin nobody can check cannot be re-verified when it starts to look wrong.

When the fact exists to stop a mistake the session reviewer reports, add
`--addresses <category>` (one or more of the categories in `agent-spec-session-review`, for
example `whole_file_read`). You choose the category; the dashboard's Learning view then
counts that finding in the sessions before and after this fact, so the fact's effect is
measured rather than assumed.
