# RISCV-X ISA Specification (v2)

A small, self-contained extension of RV32I + RV32M designed for zkVM-style
cost models where memory access (load/store) is far more expensive than
register access.

The two changes vs. RV32I: the general-purpose register file is widened from
32 entries to **1024**, and the fixed instruction width grows from 32 to **64**
bits to make room for the 10-bit register index fields. The integer multiply/
divide subset (RV32M) is included because real programs need it.

This document is the **shared contract** between the assembler, the simulator,
the benchmark programs, and the runner. Implementations MUST agree on every
detail below.

**Changes since v1**: added RV32M, `.text`/`.data` sections + data directives,
new pseudo-instructions (`la`, `call`, `tail`, `neg`, `not`, `seqz`, `snez`,
`b{eq,ne,lt,ge,gt,le}z`), expanded syscall ABI dispatched on `x17`, and a v2
binary format with explicit `image_addr` / `data_len` fields. v2 binaries are
not backwards-compatible with v1 loaders.

---

## 1. Architectural state

| Element | Width | Notes |
|---|---|---|
| `x0` .. `x1023` | 32 bits | `x0` reads as 0, writes are ignored |
| `pc` | 32 bits | byte address; advances by 8 each instruction |
| memory | byte addressable | little-endian; size is implementation-defined (>= 64 KiB) |

ABI register names (`zero`, `ra`, `sp`, ...) are **not** required. Only
`zero` is recognised as an alias for `x0`.

## 2. Instruction encoding (64-bit, little-endian)

All formats place the 7-bit RV32I opcode in bits `[6:0]`, the 10-bit `rd` field
in bits `[16:7]`, and `funct3` in bits `[19:17]` so that decoders can dispatch
on opcode/funct3 with the same logic as RV32I.

```
R-type:  [63:47 rsvd] [46:40 funct7] [39:30 rs2] [29:20 rs1] [19:17 funct3] [16:7 rd]    [6:0 opcode]
I-type:  [63:42 rsvd] [41:30 imm12]              [29:20 rs1] [19:17 funct3] [16:7 rd]    [6:0 opcode]
S-type:  [63:52 rsvd] [51:40 imm12] [39:30 rs2]  [29:20 rs1] [19:17 funct3] [16:10 rsvd] [6:0 opcode]
B-type:  [63:53 rsvd] [52:40 imm13] [39:30 rs2]  [29:20 rs1] [19:17 funct3] [16:10 rsvd] [6:0 opcode]
U-type:  [63:37 rsvd] [36:17 imm20]                                         [16:7 rd]    [6:0 opcode]
J-type:  [63:38 rsvd] [37:17 imm21]                                         [16:7 rd]    [6:0 opcode]
```

Field semantics:

- All `rsvd` bits MUST be zero. Decoders MAY treat non-zero rsvd as illegal.
- `imm12` is sign-extended to 32 bits.
- `imm13` (B-type) is sign-extended; bit 0 is implicit zero (offset is bytes).
- `imm20` (U-type) becomes the upper 20 bits of a 32-bit immediate (`imm << 12`).
- `imm21` (J-type) is sign-extended; bit 0 is implicit zero.
- Register fields are 10 bits → values `0..1023`.
- `funct3` is 3 bits, `funct7` is 7 bits — same values as RV32I.

## 3. Instruction set (RV32I subset)

Opcodes, funct3, and funct7 match RV32I exactly. PC-increment is **8** bytes
(one RISCV-X instruction), not 4.

### R-type (opcode `0x33`)
| Mnemonic | funct3 | funct7 | Operation |
|---|---|---|---|
| ADD  | 0 | 0x00 | rd = rs1 + rs2 |
| SUB  | 0 | 0x20 | rd = rs1 - rs2 |
| SLL  | 1 | 0x00 | rd = rs1 << (rs2 & 31) |
| SLT  | 2 | 0x00 | rd = (signed) rs1 < rs2 ? 1 : 0 |
| SLTU | 3 | 0x00 | rd = (unsigned) rs1 < rs2 ? 1 : 0 |
| XOR  | 4 | 0x00 | rd = rs1 ^ rs2 |
| SRL  | 5 | 0x00 | rd = rs1 >> (rs2 & 31) (logical) |
| SRA  | 5 | 0x20 | rd = rs1 >> (rs2 & 31) (arithmetic) |
| OR   | 6 | 0x00 | rd = rs1 \| rs2 |
| AND  | 7 | 0x00 | rd = rs1 & rs2 |

### RV32M (R-type, opcode `0x33`, funct7 = `0x01`)

All operands are 32-bit. Edge cases follow RISC-V exactly — in particular,
DIV/REM truncate **toward zero** (not toward negative infinity like Python's
`//`), and divide-by-zero plus signed-overflow have explicit sentinel values.

| Mnemonic | funct3 | Operation |
|---|---|---|
| MUL    | 0 | rd = (rs1 * rs2)[31:0] |
| MULH   | 1 | rd = (sext(rs1) * sext(rs2))[63:32]   (signed × signed) |
| MULHSU | 2 | rd = (sext(rs1) * zext(rs2))[63:32]   (signed × unsigned) |
| MULHU  | 3 | rd = (zext(rs1) * zext(rs2))[63:32]   (unsigned × unsigned) |
| DIV    | 4 | signed division, truncated toward zero |
| DIVU   | 5 | unsigned division |
| REM    | 6 | signed remainder; sign tracks the dividend |
| REMU   | 7 | unsigned remainder |

Edge cases:

| Case | DIV | DIVU | REM | REMU |
|---|---|---|---|---|
| divisor == 0 | `-1` (`0xFFFFFFFF`) | `0xFFFFFFFF` | dividend (rs1) | dividend (rs1) |
| INT_MIN / -1 (signed overflow) | INT_MIN (`0x80000000`) | n/a | `0` | n/a |

### I-type ALU (opcode `0x13`)
| Mnemonic | funct3 | imm[11:5] | Operation |
|---|---|---|---|
| ADDI  | 0 |  —    | rd = rs1 + sext(imm) |
| SLTI  | 2 |  —    | rd = (signed) rs1 < imm |
| SLTIU | 3 |  —    | rd = (unsigned) rs1 < imm |
| XORI  | 4 |  —    | rd = rs1 ^ sext(imm) |
| ORI   | 6 |  —    | rd = rs1 \| sext(imm) |
| ANDI  | 7 |  —    | rd = rs1 & sext(imm) |
| SLLI  | 1 | 0x00  | rd = rs1 << shamt (shamt = imm[4:0]) |
| SRLI  | 5 | 0x00  | rd = rs1 >> shamt (logical) |
| SRAI  | 5 | 0x20  | rd = rs1 >> shamt (arithmetic) |

### Loads (I-type, opcode `0x03`)
| Mnemonic | funct3 | Operation |
|---|---|---|
| LB  | 0 | rd = sext(mem8 [rs1+imm]) |
| LH  | 1 | rd = sext(mem16[rs1+imm]) |
| LW  | 2 | rd =       mem32[rs1+imm]  |
| LBU | 4 | rd = zext(mem8 [rs1+imm]) |
| LHU | 5 | rd = zext(mem16[rs1+imm]) |

### Stores (S-type, opcode `0x23`)
| Mnemonic | funct3 | Operation |
|---|---|---|
| SB | 0 | mem8 [rs1+imm] = rs2[7:0]  |
| SH | 1 | mem16[rs1+imm] = rs2[15:0] |
| SW | 2 | mem32[rs1+imm] = rs2       |

### Branches (B-type, opcode `0x63`) — taken: `pc = pc + sext(imm13)`
| Mnemonic | funct3 | Condition |
|---|---|---|
| BEQ  | 0 | rs1 == rs2 |
| BNE  | 1 | rs1 != rs2 |
| BLT  | 4 | rs1 < rs2 (signed) |
| BGE  | 5 | rs1 >= rs2 (signed) |
| BLTU | 6 | rs1 < rs2 (unsigned) |
| BGEU | 7 | rs1 >= rs2 (unsigned) |

### Jumps
| Mnemonic | Format | Opcode | Operation |
|---|---|---|---|
| JAL  | J | 0x6F | rd = pc + 8; pc = pc + sext(imm21) |
| JALR | I | 0x67 | tmp = (rs1 + sext(imm12)) & ~1; rd = pc + 8; pc = tmp |

### Upper immediate
| Mnemonic | Opcode | Operation |
|---|---|---|
| LUI   | 0x37 | rd = imm20 << 12 |
| AUIPC | 0x17 | rd = pc + (imm20 << 12) |

### System (I-type, opcode `0x73`, rd=0, rs1=0, funct3=0)
| Mnemonic | imm12 | Effect |
|---|---|---|
| ECALL  | 0x000 | environment call; dispatched on `x17` (see §4) |
| EBREAK | 0x001 | breakpoint; halts cleanly with exit_code = 0 |

#### ECALL syscall ABI

`ECALL` reads the syscall number from `x17` and dispatches:

| x17 | name        | inputs           | semantics |
|----:|-------------|------------------|-----------|
| 0   | legacy_exit | x10 = exit_code  | halt; exit_code from x10 (matches v1 ECALL behaviour, so old benchmarks that ecall with x17=0 implicitly still work) |
| 1   | print_int   | x10 = signed int | write decimal of x10 to stdout (no newline); return |
| 2   | print_uint  | x10 = unsigned   | write decimal of x10 to stdout; return |
| 11  | print_char  | x10 = byte       | write x10 & 0xFF to stdout as a raw byte; return |
| 64  | write       | x10 = fd, x11 = addr, x12 = len | write `len` bytes from memory[addr..addr+len) to fd (1=stdout, 2=stderr); return |
| 93  | exit        | x10 = exit_code  | halt; exit_code from x10 |
| any other | illegal | —              | halt with ILLEGAL |

For non-halting syscalls (1, 2, 11, 64) the simulator advances PC by 8 after
performing the I/O, so the program continues. For halting syscalls (0, 93)
the simulator stops; its stats block reports `halt: ECALL with exit code N`
or `halt: EXIT code N` respectively.

## 4. Object file format (`.rvxb` v2)

A flat binary, all little-endian. **v2 is not backwards-compatible with v1**:
v1 blobs will be rejected at load time. v1 programs must be re-assembled.

```
offset  size     field
0       8        magic       = b"RVXBIN\0\0"
8       4        version     = 2
12      4        n_instr     (number of 64-bit instructions)
16      8        entry_pc    (byte address at which to begin execution)
24      8        image_addr  (byte address where code is loaded;
                              data section follows immediately after code)
32      4        data_len    (bytes in the trailing data section; may be 0)
36      4        reserved    = 0
40      n_instr*8        instructions (u64 LE each)
40+n_instr*8  data_len    raw data bytes
```

The PC of instruction `i` is `image_addr + 8*i`. The simulator:

1. loads the instruction stream contiguously starting at `image_addr`,
2. loads `data_len` raw data bytes immediately after the code (at
   `image_addr + 8*n_instr`),
3. sets `pc = entry_pc`,
4. begins execution.

`entry_pc` must fall inside `[image_addr, image_addr + 8*n_instr)`.

Assemblers default `image_addr` to `0x00010000` and `entry_pc` to `image_addr`
(the first instruction) unless the source overrides them with `.image_addr`
or `.entry` respectively.

## 5. Assembly syntax

- Lines are tokenised on whitespace and commas.
- `#` or `;` starts a line comment.
- Identifiers followed by `:` are labels.
- Register operands are `x0`..`x1023` (and the alias `zero` for `x0`).
- Immediates accept decimal (`-12`), hex (`0x2a`), and binary (`0b1010`).
- Memory operands use the form `imm(rs1)`, e.g. `lw x5, -4(x100)`.
- Branch and jump targets are label names; the assembler resolves them to
  PC-relative offsets in bytes.
- Labels declared in `.text` resolve to their byte PC (usable as branch/jump
  targets). Labels declared in `.data` resolve to their **absolute address**
  (`image_addr + 8*n_instr + data_offset`) and can only be used as `la`
  targets or `.word` payloads — not as branch/jump targets.

### 5.1. Section directives

- `.text`            — subsequent instructions go into the code section
  (this is the default).
- `.data`            — subsequent directives emit bytes into the data
  section, which follows the code in the loaded image.
- `.text` / `.data`  may be switched any number of times; each section is
  concatenated in source order.
- `.image_addr N`    — set the base `image_addr` in the binary header to
  the u32 `N`. Default is `0x00010000`. Must appear before any use that
  depends on absolute addresses (e.g. `la`, `.word label`).
- `.entry <label>`   — set the entry point to the given label (which must
  live in `.text`). If absent, the entry point is the first instruction.

### 5.2. Data directives (only inside `.data`)

- `.word v1, v2, ...`   — little-endian u32 per value. Values may be integer
  literals or **label names** (the absolute address of the label is emitted).
- `.half v1, ...`       — little-endian u16. Values are integers only.
- `.byte v1, ...`       — single bytes. Integer values in -128..255.
- `.string "text"`      — raw bytes of the string literal, NUL-terminated.
  Supports the escapes `\n \t \r \\ \" \0`.
- `.ascii "text"`       — raw bytes, NO NUL terminator. Same escapes.
- `.zero N`             — N zero bytes.
- `.align N`            — pad the data section with zero bytes until its
  current offset is aligned to `2^N`. `N` must be in `0..12`.

### 5.3. Pseudo-instructions

Assembler expands these into real instructions:

- `nop`             → `addi x0, x0, 0`
- `mv  rd, rs`      → `addi rd, rs, 0`
- `li  rd, imm`     → `addi rd, x0, imm` if `imm` fits in 12 bits, else
                      `lui rd, hi20; addi rd, rd, lo12` with the standard
                      "lo12 sign extension" correction.
- `la  rd, label`   → `lui rd, %hi(addr); addi rd, rd, %lo(addr)`  (2 insns).
                      `addr` is the absolute address of the label (text or
                      data). Uses the same lo12 sign-extension correction
                      as `li`. Always emits 2 instructions, for predictable
                      addressing.
- `j   label`       → `jal x0, label`
- `call label`      → `jal x1, label`
- `tail label`      → `jal x0, label`
- `ret`             → `jalr x0, x1, 0`
- `neg  rd, rs`     → `sub  rd, x0, rs`
- `not  rd, rs`     → `xori rd, rs, -1`
- `seqz rd, rs`     → `sltiu rd, rs, 1`
- `snez rd, rs`     → `sltu  rd, x0, rs`
- `beqz rs, label`  → `beq rs, x0, label`
- `bnez rs, label`  → `bne rs, x0, label`
- `bltz rs, label`  → `blt rs, x0, label`
- `bgez rs, label`  → `bge rs, x0, label`
- `bgtz rs, label`  → `blt x0, rs, label`   (operands swapped)
- `blez rs, label`  → `bge x0, rs, label`   (operands swapped)

## 6. Calling convention (informational)

The PoC does not enforce an ABI. Benchmarks treat all writes as caller-saved
and use disjoint register windows for distinct loop bodies, which is the whole
point of having 1024 registers.

## 7. Why this exists

In a zkVM, every executed memory operation costs proof time. Standard RV32I
forces register spills at ~32-live-value pressure; in a kernel like Keccak-f
that holds 25 lanes plus temporaries, the spill traffic dominates. RISCV-X
keeps the entire working set in the register file, eliminating those spills
at the cost of a 2× larger instruction stream — a worthwhile trade when
proof-cost-per-load greatly exceeds proof-cost-per-instruction.
