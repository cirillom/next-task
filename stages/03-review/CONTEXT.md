# 03 Review

Check the change and let the user try it in local Docker.

## Inputs

| Source | File/Location | Section/Scope | Why |
| --- | --- | --- | --- |
| Change | `jj diff` | Full | What is being reviewed |
| Build notes | `../02-build/output/<slug>-build.md` | Full file, if it exists | What to try |
| Coding rules | `../../_config/ponytail.md` | Full file | Review standard |
| Checks | `references/local-checks.md` | Full file | Commands and Windows caveats |

## Process

1. Review the diff for bugs and unneeded code.
2. Run the checks. Report failures with their output, and say which also fail without the change.
3. Start the local Docker build and wait for `http://localhost:8000/api/health`.
4. Checkpoint. If changes are requested, return to `02-build` and repeat this stage.
5. Write the review notes.

## Checkpoints

| After Step | Agent Presents | Human Decides |
| --- | --- | --- |
| 3 | Check results, local URL and what to try | Approve or request changes |

## Outputs

| Artifact | Location | Format |
| --- | --- | --- |
| Review notes | `output/<slug>-review.md` | Check results, user's decision, migration yes/no, suggested bump |
