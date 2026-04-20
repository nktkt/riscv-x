# Installing RISCV-X

RISCV-X ships as a pure-Python package with stdlib-only runtime
dependencies. Installing it exposes three console scripts on your
`$PATH`: `rvxas`, `rvxsim`, and `rvx-run`.

## Requirements

- Python >= 3.10 (for `tomllib` and modern typing features).
- `pip` (any recent version; the build uses `setuptools >= 61`).
- No compile step, no C toolchain, no runtime pip dependencies.

## Install (recommended: editable mode)

From the repo root:

```
pip install -e .
```

Editable mode is the recommended workflow: the console-script wrappers
resolve `../assembler/rvxas.py`, `../simulator/rvxsim.py`, and
`../scripts/rvx-run` relative to the installed package, which only
works when the package lives in the source tree. Any edits to the real
scripts are picked up immediately with no reinstall.

## Smoke test

```
rvxas --selftest
rvxsim --selftest
rvx-run examples/hello.s      # once examples/ is populated
```

Each command should print a success message and exit 0.

## Uninstall

```
pip uninstall riscv-x
```

## Troubleshooting

- **`rvxas: command not found`** - the console-script landed in a
  directory that is not on your `$PATH`. Run
  `pip show -f riscv-x` to see where the entry points were written
  (look for `bin/` paths near the end of the `Files:` listing) and
  add that directory to your shell's `$PATH`. On macOS with Homebrew
  Python, this is often `/opt/homebrew/bin` or
  `~/Library/Python/3.xx/bin`; with `--user` installs it is
  `$(python3 -m site --user-base)/bin`.
- **`cannot locate assembler script`** - the wrapper could not find
  `../assembler/rvxas.py`. This means you installed via `pip install
  .` (non-editable) instead of `pip install -e .`. Reinstall with
  `-e`, or invoke the scripts directly:
  `python3 assembler/rvxas.py ...`.
- **Makefile targets still use direct paths** - `make selftest`,
  `make smoke`, and `make bench` intentionally call
  `python3 assembler/rvxas.py` and `python3 simulator/rvxsim.py`.
  They work without `pip install` and continue to work after it.
