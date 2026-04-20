# Changelog

All notable changes to RISCV-X. See [`docs/ISA-SPEC.md`](docs/ISA-SPEC.md)
for the authoritative ISA contract at the current version.

## v2.0 (current)

ISA, toolchain, and packaging overhaul. v2 binaries (`.rvxb` with
`version = 2` in the header) are **not** backwards-compatible with v1
loaders; v1 sources must be re-assembled.

- ISA: added the **RV32M** integer multiply/divide subset
  (`mul`, `mulh`, `mulhsu`, `mulhu`, `div`, `divu`, `rem`, `remu`)
  with explicit edge-case sentinels for divide-by-zero and signed
  overflow.
- Assembler: added `.text` / `.data` section directives and the
  `.word`, `.half`, `.byte`, `.string`, `.ascii`, `.zero`, `.align`,
  `.image_addr`, `.entry` directives.
- Assembler: added pseudo-instructions `la`, `call`, `tail`, `neg`,
  `not`, `seqz`, `snez`, and the `b{eq,ne,lt,ge,gt,le}z` family.
- Simulator: added an ECALL syscall ABI dispatched on `x17`
  (`print_int=1`, `print_uint=2`, `print_char=11`, `write=64`,
  `exit=93`, plus the v1-compatible `legacy_exit=0`).
- Object format: bumped to v2 with explicit `image_addr` and
  `data_len` fields in the header so the loader can place code +
  data correctly.
- Packaging: added `pyproject.toml`, the `riscv_x/` Python package,
  and the `rvxas` / `rvxsim` / `rvx-run` console-script entry points
  installed by `pip install -e .`.
- Stdlib: added `stdlib/` with `print_char`, `print_newline`,
  `print_int`, `print_uint`, `print_hex`, `print_str`, `strlen`,
  `memcpy`, `memset`, `exit`. Calling convention: args in `x10..`,
  return in `x10`, return address in `x1`.
- Examples: added `examples/{hello,fibonacci,factorial,bubblesort,
  primes}.s` and the `# USES: stdlib/...` convention parsed by
  `rvx-run` to concatenate dependencies before assembly.
- Runner: `scripts/compare.py` now accepts `EXIT code N` halts (in
  addition to `EBREAK` and `ECALL with exit code N`) so kernels that
  use the new `exit` syscall pass clean-halt validation.
- Docs: added `docs/USER-GUIDE.md` (tutorial), `INSTALL.md`,
  `CHANGELOG.md`. Bumped `docs/ISA-SPEC.md` to v2.

## v1.0 (initial PoC)

Initial proof-of-concept release.

- ISA: RV32I integer subset only, with the register file widened to
  1024 and the fixed instruction width grown to 64 bits.
- Tools: `assembler/rvxas.py` (text `.s` to `.rvxb`) and
  `simulator/rvxsim.py` (interpreter that emits a stats block on
  halt) — invoked directly via `python3`, no packaging.
- Benchmarks: `keccak_round` and `dot_product` pairs (baseline vs.
  riscvx) plus `selftest.s`, all using inline `lui`+`addi`+`sw`
  initialisation (no data section).
- Runner: `scripts/compare.py` over the two benchmark pairs with
  per-pair tables and a mem_ops summary; required `EBREAK` or legacy
  `ECALL` halts.
