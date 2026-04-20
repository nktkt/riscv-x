# RISCV-X

A proof-of-concept ISA that extends RV32I with **1024 general-purpose
registers** and a **64-bit fixed instruction width**, built to study how
much memory traffic disappears when register pressure stops forcing spills.
The motivation is zero-knowledge virtual machines, where each executed
load or store costs noticeably more proof time than an in-register ALU
op, so reducing `mem_ops` is a direct cost win.

This repo is an independent reimplementation for educational purposes,
inspired by Leonardo Alt's blog post on the same idea
(<https://leonardoalt.github.io/riscv-x>). It is not a fork and shares
no code with the original; the goal here is a single self-contained
Python toolchain that an outsider can read end-to-end in an afternoon.

The ISA is now at **v2** — see [`docs/ISA-SPEC.md`](docs/ISA-SPEC.md)
for the authoritative contract and [`docs/USER-GUIDE.md`](docs/USER-GUIDE.md)
for a hands-on tutorial. v2 adds RV32M, `.text`/`.data` sections with
data directives, an ECALL syscall ABI dispatched on `x17`, and a v2
binary format. v2 binaries are not backwards-compatible with v1.

## Repository layout

```
riscv-x/
  docs/
    ISA-SPEC.md          shared contract: encoding, opcodes, object format
    USER-GUIDE.md        hands-on tutorial: hello-world, stdlib, syscalls
  assembler/
    rvxas.py             text .s -> binary .rvxb assembler
  simulator/
    rvxsim.py            .rvxb interpreter; emits a stats block on halt
  riscv_x/               installable Python package (CLI wrappers)
  stdlib/                print_int / print_str / memcpy / exit / ...
  examples/              hello, fibonacci, factorial, bubblesort, primes
  benchmarks/
    keccak_round_baseline.s    32-register Keccak-f round (spills)
    keccak_round_riscvx.s      1024-register Keccak-f round (no spills)
    dot_product_baseline.s     unrolled dot-product, 32-register
    dot_product_riscvx.s       unrolled dot-product, 1024-register
    selftest.s                 minimal end-to-end smoke test
  scripts/
    compare.py           assembles + runs each pair and prints diffs
    rvx-run              one-shot "assemble and run" helper
  pyproject.toml         packaging metadata
  INSTALL.md             pip install instructions and troubleshooting
  CHANGELOG.md           v1 / v2 changelog
  Makefile               selftest / smoke / bench / clean / all
```

## Quick start

Install the toolchain (editable mode) so `rvxas`, `rvxsim`, and
`rvx-run` land on your `$PATH`:

```
pip install -e .
```

See [`INSTALL.md`](INSTALL.md) for requirements and troubleshooting.
After install:

```
rvxas --selftest                     # assembler self-test
rvx-run examples/hello.s             # assemble and run a one-shot
make all                             # full bench/compare run
```

`make all` runs, in order:

1. `make selftest` — assembler and simulator built-in self tests.
2. `make smoke` — assembles `benchmarks/selftest.s` and executes it;
   expects exit code 0 and a clean halt.
3. `make bench` — runs `scripts/compare.py` over both benchmark pairs.

The compare step prints one ASCII table per pair and one summary table:

```
=== keccak_round (baseline vs riscvx) ===
metric         baseline     riscvx    delta        pct
cycles             1234        567     -667    -54.05%
mem_ops             312         50     -262    -83.97%
loads               ...        ...      ...        ...
stores              ...        ...      ...        ...
...

=== summary: mem_ops reduction ===
benchmark             baseline     riscvx    delta        pct
keccak_round              312         50     -262    -83.97%
dot_product               ...        ...      ...        ...
```

The runner exits non-zero if any benchmark fails to assemble, fails to
halt cleanly, or if a RISCV-X variant does not actually beat its baseline
on `mem_ops` (the entire claim of the experiment).

To run only one pair:

```
python3 scripts/compare.py --bench keccak
python3 scripts/compare.py --bench dot
```

`--keep-tmp` preserves the assembled `.rvxb` files for inspection.

## The ISA at a glance

See [`docs/ISA-SPEC.md`](docs/ISA-SPEC.md) for the full v2 contract and
[`docs/USER-GUIDE.md`](docs/USER-GUIDE.md) for the tutorial. Summary
of what changed vs. RV32I:

- Register file widened from 32 to **1024** entries (`x0`..`x1023`).
- Register fields in the encoding are **10 bits** (not 5).
- Fixed instruction width is **64 bits**, little-endian.
- `pc` advances by **8** per instruction, not 4 (and B/J offsets are bytes).
- Opcodes, `funct3`, and `funct7` values are unchanged from RV32I, so a
  decoder can dispatch with the same logic.
- v2 implements RV32I + **RV32M** (mul/div/rem), `.text`/`.data`
  sections with data directives (`.word`, `.string`, `.zero`, ...),
  and an ECALL syscall ABI dispatched on `x17`
  (`print_int`, `print_char`, `write`, `exit`, ...).
- Still no F/D/A/C, no Zicsr, no privileged modes, no interrupts.

## The benchmarks

Each benchmark exists in two variants that compute the exact same result.

- **keccak_round** — one round of Keccak-f[1600] over the 25-lane state.
  The baseline holds the lanes in memory and reloads them through theta /
  rho-pi / chi / iota. The RISCV-X variant keeps all 25 lanes plus the
  C and D auxiliaries in registers from start to finish. Mem traffic
  collapses to the initial load and final store.
- **dot_product** — a length-N integer dot product, manually unrolled.
  The baseline runs out of registers and spills the accumulator partials
  every few iterations; the RISCV-X variant uses a fresh register per
  partial and reduces only at the end.

In both cases the RISCV-X variant should report substantially lower
`loads` + `stores` (and therefore `mem_ops`) at the cost of a longer
instruction stream.

## Limitations

This is a proof of concept and inherits the caveats of the original
write-up:

- Only intra-function register pressure is exercised. There is no real
  cross-function calling convention.
- The 1024 registers form a single flat file; there is no notion of
  caller-/callee-saved partitioning, frame windows, or register
  allocation across calls.
- "Memory cost" is approximated by counting `mem_ops`. Actual proof time
  in a concrete zkVM is not measured here, only the proxy metric.
- The instruction stream doubles in size, which would matter for any cost
  model that charges per fetched byte; this PoC ignores that axis.
- Only the RV32I + RV32M integer subset runs — no atomics, floats,
  compressed encoding, or system/privileged instructions beyond
  `ECALL` and `EBREAK`.
- No real linker; multi-file programs are stitched together via the
  `# USES: stdlib/print.s` convention parsed by `rvx-run`.
- The simulator is a Python interpreter — fast enough for educational
  benchmarks, slow for anything realistic.

## License / attribution

MIT-style. Inspired by <https://leonardoalt.github.io/riscv-x>;
independently reimplemented from the public ISA description.
