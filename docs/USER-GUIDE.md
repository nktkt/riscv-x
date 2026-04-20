# RISCV-X User Guide (v2)

A hands-on walkthrough for writing, assembling, and running RISCV-X
programs. This is a tutorial, not a reference — for the authoritative
contract see [`ISA-SPEC.md`](ISA-SPEC.md).

Assumes you know RV32I basics (registers, load/store, branches).

---

## 1. What RISCV-X is, in one page

RISCV-X is an experimental ISA that takes RV32I + RV32M and changes
exactly two things:

- The general-purpose register file grows from 32 to **1024** entries
  (`x0`..`x1023`).
- The fixed instruction width grows from 32 to **64** bits, to make room
  for the 10-bit register index fields. `pc` advances by 8 per
  instruction.

Everything else — opcodes, `funct3`, `funct7`, encoding layout — matches
RV32I. A decoder for one can dispatch the other with the same logic.

**Why**: in a zkVM, every executed load/store costs noticeably more
proof time than an in-register ALU op. Standard RV32I forces register
spills around ~32 live values; widening the file eliminates those
spills at the cost of a ~2x larger instruction stream. For kernels
like Keccak-f (25 lanes + temporaries) the trade pays off.

**What this repo is not**: a production zkVM, a compiler target, or a
fast simulator. This is a pedagogical / experimental toolchain —
Python assembler, Python interpreter, hand-written assembly. See the
"Limitations" section of the top-level [`README.md`](../README.md) for
the full caveat list.

---

## 2. Installing

Two-line quickstart:

```
git clone <repo-url> && cd riscv-x
pip install -e .
rvxas --selftest
```

That installs `rvxas`, `rvxsim`, and `rvx-run` as console scripts on
your `$PATH`. See [`INSTALL.md`](../INSTALL.md) for requirements,
troubleshooting, and non-editable install notes.

The rest of this guide assumes those three commands are on `$PATH`.

---

## 3. Your first program

Here is `examples/hello.s`, annotated:

```
# hello.s -- print "hello, world\n" and exit 0.
# USES: stdlib/print.s

.image_addr 0x00010000
.entry start

.data
msg:    .string "hello, world\n"

.text
start:
    la    x10, msg         # x10 = address of msg
    call  print_str        # print_str(x10): writes until NUL
    li    x10, 0           # exit code 0
    li    x17, 93          # syscall = exit
    ecall
```

Line by line:

- `# USES: stdlib/print.s` — a convention parsed by `rvx-run` (not by
  the assembler). When `rvx-run` concatenates sources for a one-shot
  build, it prepends every file listed in `# USES:` directives.
- `.image_addr 0x00010000` — sets the base load address in the binary
  header. The assembler's default is already `0x00010000`; the line
  here is explicit for clarity.
- `.entry start` — names the label where execution begins. Without it
  the entry point is the first instruction assembled.
- `.data` / `.text` — section switches. `.data` goes into the trailing
  data section of the image; `.text` goes into the code section.
  Labels declared in `.data` resolve to **absolute addresses**; labels
  in `.text` resolve to PC values.
- `msg: .string "hello, world\n"` — emits 14 bytes into the data
  section (13 characters + NUL terminator).
- `la x10, msg` — load-address pseudo. Expands to
  `lui x10, %hi(addr); addi x10, x10, %lo(addr)` (2 insns, with the
  standard lo12 sign-extension correction). After this, `x10` holds
  the absolute byte address of `msg`.
- `call print_str` — pseudo for `jal x1, print_str`. Puts the return
  address (pc + 8) in `x1` and jumps to the stdlib function.
- `li x10, 0` — load immediate into `x10`. This is the exit code.
- `li x17, 93` — load syscall number 93 (exit) into `x17`. ECALL
  dispatches on `x17`.
- `ecall` — halt, reporting exit code from `x10`.

Run it:

```
$ rvx-run examples/hello.s
hello, world
```

With stats:

```
$ rvx-run --stats examples/hello.s
hello, world
=== RISCV-X simulation result ===
cycles: ...
loads: ...
stores: 0
mem_ops: ...
branches: ...
taken: ...
jumps: ...
exit_code: 0
halt: EXIT code 0
```

(The exact counters depend on stdlib internals; the important thing is
`exit_code: 0` and `halt: EXIT code 0`.)

---

## 4. Assembly syntax cheat sheet

| Construct | Form | Example |
|---|---|---|
| Line comment | `# ...` or `; ...` | `# end of loop` |
| Label | `name:` at start of line | `loop:` |
| Register | `x0`..`x1023`, or `zero` for `x0` | `add x100, x0, x200` |
| Decimal immediate | signed integer | `addi x5, x0, -12` |
| Hex immediate | `0x`-prefixed | `li x5, 0x2a` |
| Binary immediate | `0b`-prefixed | `andi x5, x5, 0b1111` |
| Memory operand | `imm(rs1)` | `lw x5, -4(x100)` |
| Branch/jump target | label name | `beq x5, x6, loop` |

### Section / header directives

| Directive | Effect |
|---|---|
| `.text` | subsequent lines emit instructions (default) |
| `.data` | subsequent lines emit data bytes |
| `.image_addr N` | sets load base address (u32). Default `0x00010000` |
| `.entry label` | sets entry-point label (must be in `.text`) |

### Data directives (inside `.data`)

| Directive | Emits |
|---|---|
| `.word v1, v2, ...` | little-endian u32 per value; v may be an integer or a label |
| `.half v1, ...` | little-endian u16 |
| `.byte v1, ...` | raw bytes, range `-128..255` |
| `.string "text"` | raw bytes, NUL-terminated. Escapes: `\n \t \r \\ \" \0` |
| `.ascii "text"` | raw bytes, no NUL |
| `.zero N` | N zero bytes |
| `.align N` | pad with zeros until offset is a multiple of `2^N`, `N` in `0..12` |

### Pseudo-instructions (full list in ISA-SPEC §5.3)

| Pseudo | Expands to |
|---|---|
| `nop` | `addi x0, x0, 0` |
| `mv rd, rs` | `addi rd, rs, 0` |
| `li rd, imm` | 1 or 2 insns (`addi`, or `lui`+`addi`) |
| `la rd, label` | `lui rd, %hi(addr); addi rd, rd, %lo(addr)` (always 2 insns) |
| `j label` | `jal x0, label` |
| `call label` | `jal x1, label` |
| `tail label` | `jal x0, label` |
| `ret` | `jalr x0, x1, 0` |
| `neg rd, rs` | `sub rd, x0, rs` |
| `not rd, rs` | `xori rd, rs, -1` |
| `seqz rd, rs` | `sltiu rd, rs, 1` |
| `snez rd, rs` | `sltu rd, x0, rs` |
| `beqz rs, label` | `beq rs, x0, label` |
| `bnez rs, label` | `bne rs, x0, label` |
| `bltz / bgez rs, label` | `blt / bge rs, x0, label` |
| `bgtz / blez rs, label` | `blt / bge x0, rs, label` (operands swapped) |

---

## 5. The 1024-register mental model

The whole point of RISCV-X is: **stop spilling**. With 32 registers,
any kernel with more than ~28 live values ends up shuttling data
through the stack every few instructions. With 1024 registers, you
can keep the entire working set resident for the duration of a
kernel, and store back only once at the end.

How to actually use the wide file in practice:

- **Allocate register windows by convention.** The benchmark style
  partitions the file into disjoint ranges: `x1..x31` for return-addr
  and a few scratches, `x100..x199` for "array A", `x200..x299` for
  "array B", `x300..x399` for accumulators, etc. No hardware
  enforcement — it's just a coding discipline.
- **Keep hot loop state resident.** If a loop touches 40 values
  repeatedly, put all 40 in dedicated registers before the loop and
  never store them until the loop exits.
- **Avoid spills even at the cost of instruction count.** Unrolling a
  64-iteration multiply-accumulate into 64 fresh register partials
  costs you 64 extra add/mul instructions but saves 64 loads + 64
  stores. In a zkVM cost model where a load costs many times what an
  add costs, that's a clear win.

### Before / after: holding 20 values through a loop

Baseline (RV32I-shaped, only `x1..x31` available): 20 accumulators in
`x10..x29`, plus `x5,x6` for loop control. Adding any scratch puts us
over budget, so we spill:

```
loop:
    sw    x29, 0(x31)              # spill acc[19] to free a reg
    lw    x7, 0(x4)                # input[i]
    # ... use x29 as a scratch ...
    lw    x29, 0(x31)              # reload acc[19]
    add   x10, x10, x7             # acc[0] += input[i]
    addi  x5, x5, 1
    bne   x5, x6, loop
```

RISCV-X: scratch lives at `x200..x209`, accumulators at `x100..x119`.
No spill, no reload:

```
loop:
    lw    x200, 0(x4)              # input[i]
    add   x100, x100, x200         # acc[0] += input[i]
    addi  x5, x5, 1
    bne   x5, x6, loop
```

Two extra mem ops per iteration in the baseline. Over 100 iterations
that's 200 extra `mem_ops`. Instruction counts are similar; only mem
traffic differs.

See [`benchmarks/keccak_round_riscvx.s`](../benchmarks/keccak_round_riscvx.s)
and [`benchmarks/dot_product_riscvx.s`](../benchmarks/dot_product_riscvx.s)
for the scaled-up versions of this pattern.

---

## 6. Using the stdlib

The `stdlib/` directory ships a handful of helpers so you are not
re-writing `print_int` in every program. All functions follow a
simple convention:

- Arguments in `x10`, `x11`, `x12` (typical first three).
- Return value in `x10`.
- Return address in `x1` (set by `call`).
- Caller-saved model: the callee may clobber anything. Save what you
  need before calling.

| Function | Inputs | Effect |
|---|---|---|
| `print_char` | `x10 = byte` | write one byte to stdout |
| `print_newline` | — | write `'\n'` |
| `print_int` | `x10 = signed int` | write decimal, no newline |
| `print_uint` | `x10 = unsigned` | write decimal, no newline |
| `print_hex` | `x10 = u32` | write 8-digit hex, no newline |
| `print_str` | `x10 = addr` | write until NUL |
| `strlen` | `x10 = addr` | returns length in `x10` |
| `memcpy` | `x10 = dst, x11 = src, x12 = n` | copy n bytes |
| `memset` | `x10 = dst, x11 = byte, x12 = n` | fill n bytes |
| `exit` | `x10 = code` | halt with exit code |

Typical call site:

```
    li    x10, 42
    call  print_int          # prints "42"
    call  print_newline      # prints "\n"
```

### The `# USES:` convention

`rvx-run` (and nothing else) understands a comment like:

```
# USES: stdlib/print.s
```

as "concatenate this file before mine when building the one-shot
image". It's purely textual — paths are resolved relative to the repo
root, and there is no real linker. The assembler sees the
concatenation as a single source file.

If you are calling `rvxas` directly instead of `rvx-run`, you are
responsible for supplying the concatenated source yourself (for
example via `cat stdlib/print.s yourprog.s | rvxas /dev/stdin -o
...`).

---

## 7. ECALL syscalls

ECALL dispatches on `x17`. See ISA-SPEC §3 for the full table. Four
worked examples:

### `print_int` (x17 = 1)

```
    li    x10, -7
    li    x17, 1
    ecall                   # expected output: -7
```

### `print_char` (x17 = 11)

```
    li    x10, 0x41         # 'A'
    li    x17, 11
    ecall                   # expected output: A
```

### `write` (x17 = 64)

```
.data
hi: .ascii "hi!\n"
.text
    li    x10, 1            # fd = 1 (stdout)
    la    x11, hi           # buffer
    li    x12, 4            # length
    li    x17, 64
    ecall                   # expected output: hi!
```

### `exit` (x17 = 93)

```
    li    x10, 0            # exit code
    li    x17, 93
    ecall                   # does not return
```

Note that syscall `0` (legacy_exit) behaves like `93` but reads
`exit_code` from `x10` without needing `x17=93`. Old benchmarks that
`ecall` with `x17=0` still work.

---

## 8. Data section recipes

```
.data
greeting:   .string "hello\n"       # NUL-terminated C string (7 bytes)
bytes:      .ascii  "ABCD"          # raw bytes, no NUL (4 bytes)
nums:       .word   1, 2, 3, 5, 8   # array of u32, little-endian
table:      .word   case_a, case_b  # jump table (label addrs)
buf:        .zero   256             # 256 zero bytes
            .align  3               # pad to 8-byte boundary
dblbuf:     .zero   64
```

Read an array from `.text`:

```
    la    x5, nums
    lw    x10, 0(x5)                # x10 = 1
    lw    x11, 4(x5)                # x11 = 2
    lw    x12, 16(x5)               # x12 = 8
```

`.word label` emits the absolute address of the label at assembly
time, which is what makes a jump table work. `.align N` pads the
section to `2^N`-byte alignment, `N` in `0..12`.

---

## 9. RV32M

Use `mul` / `div` / `rem` when you would otherwise need a
shift-and-add multiplier or a repeated-subtraction divider. The
baseline `dot_product_baseline.s` does multiplies in software
precisely because the benchmark pair pre-dates RV32M support; in new
code just use `mul`.

All operands are 32-bit. `MULH` / `MULHSU` / `MULHU` give you the
upper 32 bits of a 64-bit product (signed×signed, signed×unsigned,
unsigned×unsigned).

**Non-obvious edge cases** (from ISA-SPEC §3, RV32M table):

| Case | DIV | DIVU | REM | REMU |
|---|---|---|---|---|
| divisor == 0 | `-1` (`0xFFFFFFFF`) | `0xFFFFFFFF` | dividend | dividend |
| `INT_MIN / -1` (signed overflow) | `INT_MIN` | n/a | `0` | n/a |

Divide-by-zero does **not** trap. It produces those sentinels and
keeps executing. If you care about the caller observing a div-by-0,
check the divisor first:

```
    beqz  x11, div_by_zero
    div   x12, x10, x11
```

`DIV`/`REM` truncate **toward zero** (RISC-V semantics). This differs
from Python's `//` which truncates toward negative infinity. E.g.
`-7 / 2 = -3` (not `-4`), and `-7 % 2 = -1` (not `1`).

---

## 10. Running and measuring

### The stats block

After every run, `rvxsim` prints:

```
=== RISCV-X simulation result ===
cycles:    1234
loads:      200
stores:     100
mem_ops:    300
branches:   500
taken:      450
jumps:       20
exit_code:    0
halt: EXIT code 0
```

What each counter means:

| Key | Meaning |
|---|---|
| `cycles` | instructions executed (one per simulator step) |
| `loads` | LB/LH/LW/LBU/LHU executed |
| `stores` | SB/SH/SW executed |
| `mem_ops` | `loads + stores` — the headline proxy metric |
| `branches` | B-type branches evaluated (taken or not) |
| `taken` | branches where the condition was true |
| `jumps` | JAL / JALR executed |
| `exit_code` | value in `x10` at halt |
| `halt` | one of `EBREAK`, `ECALL with exit code N`, `EXIT code N`, `ILLEGAL ...` |

### Controlling where stats go

By default `rvxsim` writes the stats block to stdout. To mix program
output and stats cleanly, route stats to stderr:

```
rvxsim prog.rvxb --stats-fd stderr
```

Or suppress it entirely:

```
rvxsim prog.rvxb --stats-fd none
```

### One-shot with `rvx-run`

`rvx-run` is a convenience wrapper: assemble `file.s` into a temp
binary, run it, clean up. By default stats are suppressed so the
program's stdout is the only output. Pass `--stats` to see them:

```
rvx-run examples/hello.s             # just the program output
rvx-run --stats examples/hello.s     # program output + stats block
```

`rvx-run` also parses `# USES:` directives to pull in stdlib files
automatically.

---

## 11. Writing your own benchmark

The repo's pattern for "did the wide register file actually help" is
a two-file pair:

- `mykernel_baseline.s` — restricted to `x1..x31` working regs so it
  models RV32I register pressure.
- `mykernel_riscvx.s` — same algorithm, same final memory state, but
  free to spread hot state across `x100..x1023`.

Both end with `ebreak` (or `ecall` with `x10=0`). Then:

```
python3 scripts/compare.py --bench mykernel
```

will assemble and run both, parse the stats blocks, and print a per-
metric comparison table plus a mem_ops summary row. `compare.py`
enforces a clean halt and treats "riscvx fails to beat baseline on
mem_ops" as a regression (non-zero exit).

To register your pair as part of the default run, drop both `.s`
files in `benchmarks/` and add
`("mykernel", "mykernel_baseline.s", "mykernel_riscvx.s")` to
`DEFAULT_PAIRS` in `scripts/compare.py`. Verify each variant halts
cleanly on its own first (`rvx-run --stats`).

Keep both variants algorithmically identical — same arithmetic, same
input, same output. The only difference should be where the working
set lives.

---

## 12. Limitations and what's NOT included

- **No compiler.** No C / Rust / HLL front end — hand-written assembly only.
- **No floating point, no atomics.** No F/D, no A, no fences.
- **No privileged ISA, no CSRs.** No `mret`, no `csrrw`, no traps, no
  timers. Only system insns are `ECALL` and `EBREAK`.
- **No real linker.** Multi-file programs are built by textual
  concatenation via `# USES:`. No relocation table, no symbol exports,
  no separate compilation.
- **No actual zkVM backend.** `mem_ops` is a *proxy* for proof cost.
  Real zkVM proof time depends on a concrete arithmetisation you
  would plug in later.
- **The simulator is a Python interpreter** — slow for large programs
  (millions of cycles take noticeable wall-clock time).
- **Calling convention is convention-only.** No hardware partitioning
  of caller-/callee-saved, no enforced `sp`/`ra`/`fp` behaviour.
  Benchmarks use `x1` as return address by agreement; you can pick
  differently in your own code.

---

## 13. Where to go next

- [`docs/ISA-SPEC.md`](ISA-SPEC.md) — the authoritative contract.
  Every instruction, every directive, every edge case.
- [`benchmarks/`](../benchmarks/) — full worked examples of the
  register-pressure win (`keccak_round`, `dot_product`). Read both
  the baseline and the riscvx variant side by side.
- [`examples/`](../examples/) — small programs: `hello`, `fibonacci`,
  `factorial`, `bubblesort`, `primes`. Good starting points for your
  own code.
- [`stdlib/`](../stdlib/) — the source for `print_int`, `strlen`, and
  friends. Short enough to read end-to-end.
- The blog post that inspired this project:
  <https://leonardoalt.github.io/riscv-x>
