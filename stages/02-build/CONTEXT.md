# 02 Build

Implement the change with its tests.

## Inputs

| Source | File/Location | Section/Scope | Why |
| --- | --- | --- | --- |
| Plan | `../01-plan/output/<slug>-plan.md` | Full file, if it exists | Agreed scope |
| Coding rules | `../../_config/ponytail.md` | Full file | How to write the change |
| Code map | `references/code-map.md` | Full file | Where things live |
| Migrations | `../../README.md` | "Migrations", if models change | Schema workflow |
| Translations | `../../README.md` | "Translation maintenance", if UI text changes | Catalog rules |

## Process

1. Run `jj st`. If it shows unrelated work, ask before mixing changes.
2. Make the change and update its callers, tests, translations and README section.
3. Run the tests closest to the change while working.
4. Run the audit, then write the build notes.

## Audit

| Check | Pass Condition |
| --- | --- |
| Scope | Every changed line in `jj diff` serves the plan or request |
| Tests | New logic has a test, and it passes |
| Schema | Every model change has an inspected Alembic migration |
| Secrets | The diff has no secrets or personal data |

## Outputs

| Artifact | Location | Format |
| --- | --- | --- |
| Change | Repository working copy | Code and tests |
| Build notes | `output/<slug>-build.md` | What changed, migration yes/no, what the user should try |
