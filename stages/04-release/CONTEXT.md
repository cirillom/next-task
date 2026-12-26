# 04 Release

Publish an approved change and update production.

## Inputs

| Source | File/Location | Section/Scope | Why |
| --- | --- | --- | --- |
| Review notes | `../03-review/output/<slug>-review.md` | Full file, if it exists | Approval, migration, bump |
| Release paths | `references/release-paths.md` | Full file | Which command fits the approval |
| Production | `../../.agents/skills/next-task-deploy/SKILL.md` | Full file, when touching the VM | Live layout, backup, verification |

## Process

1. Confirm the user approved the change in review and which release steps they want.
2. Describe the change in `jj`, push a bookmark and open a PR to `main`.
3. Wait for CI to pass.
4. Checkpoint.
5. If production will be updated, back up its database and configuration first.
6. Run the matching path from `references/release-paths.md`.
7. Verify the result, then write the release notes.

## Checkpoints

| After Step | Agent Presents | Human Decides |
| --- | --- | --- |
| 4 | PR link, CI result, bump, migration risk | Merge only, release, or release and deploy |

## Audit

| Check | Pass Condition |
| --- | --- |
| Release | The GitHub release, tag and versioned image exist |
| Production | Both containers run the new version, and local and public health checks pass |
| Database | Migration is at head and `PRAGMA quick_check` returns `ok` |

## Outputs

| Artifact | Location | Format |
| --- | --- | --- |
| Release notes | `output/<slug>-release.md` | PR, version, checks, backup location, anything unverified |
