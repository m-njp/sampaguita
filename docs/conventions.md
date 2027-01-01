# Conventions

## Names

| Thing | Rule | Example |
|---|---|---|
| Variables, parameters | camelCase, fully descriptive | `currentDate`, `workbookPath`, `foldMatrix` |
| Loop variables | descriptive, like any variable | `for workbookPath in workbookPaths` |
| Coordinates | `x`, `y` only for real coordinates | `rect(x, y, width, height)` |
| Functions, methods | snake_case, named for what they do | `build_all`, `build_findings_page` |
| Classes | PascalCase | `ConformalPredictor` |
| Module constants | UPPER_SNAKE | `RESULTS`, `FREEZE` |
| Python files, packages | camelCase | `qwenClassifier.py`, `blindValidation/` |
| Tests | `test<Subject>.py`, functions `test_<behaviour>` | `testFundReview.py`, `test_scope_years` |
| Docs | lowercase kebab-case under `docs/` | `architecture.md` |
| Data files | camelCase | `reference/fundReview.csv` |
| CLI commands | kebab-case | `run.py disk-usage` |

Names carry no version tags.

The aliases `np` and `nn` stay.

## Data keeps its spelling

These are data, and renaming them changes outputs or breaks records:

- JSON keys, CSV headers, `dict(key=...)` keywords that become JSON keys
- argparse flags and blind modes (`--blind v25p`, `audit-package`)
- the stored system ID `v25p` and the files named from it (`learned_v25p.json`)
- torch `state_dict` keys, pickled class paths, ctypes `_fields_`, NamedTuple fields
- member names inside evidence ZIPs, and paths recorded in seals, locks, freezes and input manifests

Recorded paths resolve through `pathMap.json` with `sampaguita.core.movedPaths.current_path`.

## Structure

- Packages are folders; there are no `__init__.py` files.
- Entry points are functions in `sampaguita/commands/`, dispatched by `run.py`. Modules hold no
  `if __name__ == "__main__"` blocks. The one exception is the portable package verifiers
  (`verification/packages/`, `sampaguita/pdfReview/fiscalYearFollowup.py`), which ship inside evidence ZIPs
  and run as bare scripts.
- Classes are `@dataclass`es or functions; `nn.Module` subclasses keep `__init__` because PyTorch requires it.
- Page layout and static prose are hand-written HTML in `sampaguita/reports/pages/`; Python computes the
  data and fills the slots (`$name` in older templates, `{{name}}` where the page contains `$`).

## Comments

- A comment or docstring states something the code cannot show: an accounting or statistical rule, what a return value means,
  a hazard in the data. At most two lines for a function or class.
- It never narrates the code, repeats the name, defends a design or keeps old code. Rewrite the code instead.

## Tooling

- `python -B` always; `ruff check --no-cache` must pass.
- `verification/tests/testNamingConventions.py` and `verification/tests/testCodeHygiene.py` enforce the rules above.
