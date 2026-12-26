# Task routing

| Task | Go to |
| --- | --- |
| New feature, unclear request, schema or security change | `stages/01-plan/CONTEXT.md` |
| Small, clear fix, or an approved plan | `stages/02-build/CONTEXT.md` |
| Check a change and try it in local Docker | `stages/03-review/CONTEXT.md` |
| Open a PR, merge, release, update production | `stages/04-release/CONTEXT.md` |
| Inspect, repair or roll back production | `.agents/skills/next-task-deploy/SKILL.md` |
| Question about how a feature behaves | The matching section of `README.md` |

## Handoffs

Each stage writes `output/<slug>-<artifact>.md` and the next stage reads it. Use one slug for the whole change, such as `issue-98-scheduled-events`. The user may edit an output before the next stage starts, so always reread it.

Outputs are local working notes ignored by Git. If a stage was skipped, use the user's request in place of its output. Small fixes need no build notes: the diff is enough.
