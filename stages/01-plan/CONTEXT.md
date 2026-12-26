# 01 Plan

Agree on what changes before code is written.

## Inputs

| Source | File/Location | Section/Scope | Why |
| --- | --- | --- | --- |
| Request | User message or `gh issue view <number>` | Full | What is wanted |
| Coding rules | `../../_config/ponytail.md` | "The smallest complete change" | Keep the scope small |
| Code map | `../02-build/references/code-map.md` | Full file | Find affected code |
| Current behavior | `../../README.md` | Sections for the affected feature | What users rely on |

## Process

1. Read the request and the code it touches.
2. List every place the change must reach, including migrations, translations, API clients and tests.
3. Draft the user-visible behavior, the approach, what is out of scope and how to verify it.
4. Checkpoint, then save the agreed plan.

## Checkpoints

| After Step | Agent Presents | Human Decides |
| --- | --- | --- |
| 3 | Behavior, approach and open questions | Scope and approach |

## Outputs

| Artifact | Location | Format |
| --- | --- | --- |
| Plan | `output/<slug>-plan.md` | Behavior, approach, out of scope, verification |

If the design is worth keeping after release, also save it to `../../docs/plans/`.
