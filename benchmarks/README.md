# RISCV-X Benchmarks

Five `.s` programs under `benchmarks/`, written against the shared
contract in `../docs/ISA-SPEC.md`. They are designed to highlight the
register-pressure vs. memory-traffic trade-off that motivates RISCV-X's
1024-register file in zkVM-style cost models.

## Files

| File | Purpose |
|---|---|
| `selftest.s` | Tiny end-to-end sanity check covering ADDI/ADD/BEQ/BNE/JAL/LW/SW/LUI/AUIPC/SRA. Exits via `ECALL` with `x10 = 0` on success, `x10 = 1` on any failed assertion. |
| `keccak_round_baseline.s` | Simplified Keccak-f-style permutation (8 rounds over 25 32-bit lanes), restricted to `x1..x31` working regs - so most lanes spend most of each round on the stack. ~352 mem ops per round (~2.8k across 8 rounds), dominated by the theta/chi shadow copies and the per-lane reload triplets. |
| `keccak_round_riscvx.s` | Same algorithm and same final memory state, but loads all 25 lanes once into `x100..x124`, runs the 8 rounds entirely in fresh high-numbered register windows (`x200..x599`), and stores back once. **50 mem ops total** regardless of round count. |
| `dot_product_baseline.s` | 64-element integer dot product with a software 32-iteration shift-and-add multiplier. Reloads `a[i]` and `b[i]` from memory each outer iteration: ~128 LWs per pass, plus 1 SW for the final result. (Plus 128 init SWs.) |
| `dot_product_riscvx.s` | Same dot product, but pre-loads all 64 `a[i]` into `x100..x163` and all 64 `b[i]` into `x200..x263` once, fully unrolls the multiply-accumulate over 64 lanes, and stores the sum once. **129 kernel mem ops** (128 preload LWs + 1 SW). |

## Determinism / cross-checking

Each benchmark pair leaves identical bytes at the agreed memory layout
so a runner can sanity-check the RISCV-X version against the baseline
by `memcmp`-ing the relevant regions:

- Keccak pair: lanes at `0x10000..0x10063` (25 * 4 bytes). Initial state
  `lane[i] = (i+1) * 0x01010101`. Round constants `RC[r] = (r+1) * 0x01010101`.
- Dot product pair: `a[]` at `0x10000`, `b[]` at `0x10100`, final sum at
  `0x10200`. With `a[i] = i+1` and `b[i] = 3` the sum is
  `3 * (1+2+...+64) = 6240 = 0x1860`.

## Termination

All four kernels end with `ebreak`. `selftest.s` ends with `ecall` and
the exit code in `x10`.

## Notes

- All branch / jump targets are written as label names; the assembler
  resolves them to PC-relative byte offsets per spec section 5.
- PC advances by 8 bytes per instruction (spec section 1).
- No `.data` section is used - data is initialised inline at the start
  of each program with `lui` + `addi` + `sw` sequences.
- The baseline programs deliberately stay inside `x1..x31` for working
  values to model the register pressure RV32I would see.
- The RISCV-X programs use disjoint high-numbered register windows so
  no live value is ever overwritten by an unrelated computation.
