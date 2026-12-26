# Release paths

Merging, publishing an image and updating production are separate outcomes. Run only what the user approved.

## Release and update production

```
uv run --frozen python deployment/ship.py <pr-number> <patch|minor|major>
```

This checks CI, squash-merges the PR, runs the release workflow, waits for it, then updates the VM. It stops at the first failure.

It does not back up production. The new image migrates the database when it starts, so make the backup described in the deploy skill before running it.

If it stops partway, do not rerun it: the PR may already be merged. Find the last completed step and continue from there.

## Release only

```
gh pr checks <pr-number> --repo cirillom/next-task
gh pr merge <pr-number> --repo cirillom/next-task --squash
gh workflow run release.yml --repo cirillom/next-task --ref main -f bump=<patch|minor|major>
gh run list --repo cirillom/next-task --workflow release.yml --limit 1
gh run watch <run-id> --repo cirillom/next-task --exit-status
```

Do not edit version files by hand: the workflow bumps them and creates the tag. Production keeps its current image until it is updated separately.

## Afterwards

- Run `jj git fetch`, then `jj new main` to start from the released version.
- Delete the merged remote branch only if the user asks.
