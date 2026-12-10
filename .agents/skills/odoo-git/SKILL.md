---lo cuantas fases son/?

name: odoo-git
description: >-
  Odoo Git conventions for commit messages, branch naming, and PR hygiene
  (tags like [FIX], [IMP], [ADD], [REF], [REM], [MOV], [MERGE], module scope,
  and clear commit summaries). Use when committing or reviewing Git history
  in an Odoo repository.
---

# Odoo Git Conventions

## Commit message format

```text
[TAG] module_name: short summary of the change

Longer explanation if needed (why the change was made, context,
and any side effects).
```

### Standard tags
- `[FIX]`: bug fix.
- `[IMP]`: improvement to an existing feature.
- `[ADD]`: new module, file, or feature.
- `[REF]`: refactoring without changing behaviour.
- `[REM]`: removal of dead code, files, or features.
- `[MOV]`: moving or renaming files/code.
- `[MERGE]`: merge commit.
- `[REV]`: revert of a previous commit.

## Guidelines
- Keep the first line concise (around 50–72 characters) in imperative mood.
- Prefix the summary with the affected module name (e.g. `la_recaida_branding:`).
- Explain **why** in the body rather than repeating what the diff already shows.
