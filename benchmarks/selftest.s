# selftest.s
# ----------------------------------------------------------------------
# Tiny end-to-end sanity check for the RISCV-X toolchain.
# Exercises: ADDI, ADD, BEQ, BNE, JAL, LW, SW, LUI, AUIPC, SRA.
# Exits via ECALL with x10 = 0 on success, x10 = 1 on any failure.
# Memory traffic: 1 SW + 1 LW (just enough to prove load/store works).
# ----------------------------------------------------------------------

.entry start

start:
    # ---- ADDI / ADD ----
    addi  x5, x0, 7              # x5 = 7
    addi  x6, x0, 35             # x6 = 35
    add   x7, x5, x6             # x7 = 42
    addi  x8, x0, 42             # x8 = 42 (expected)
    bne   x7, x8, fail           # require x7 == x8

    # ---- LUI: build 0x12345000 ----
    lui   x9, 0x12345            # x9 = 0x12345000
    # Verify low 12 bits are zero by SRA: arithmetic-shift right by 12
    # then shift back left and compare with original.
    addi  x11, x0, 12
    sra   x12, x9, x11           # x12 = 0x12345000 >> 12  (sign-extending; top bit is 0)
    addi  x13, x0, 0x123         # build 0x12345 in x14
    # 0x12345 = 0x123 << 8 | 0x45
    addi  x14, x0, 8
    sll   x15, x13, x14          # x15 = 0x12300
    addi  x15, x15, 0x45         # x15 = 0x12345
    bne   x12, x15, fail

    # ---- SRA sign extension: shift -8 right by 1 should give -4 ----
    addi  x16, x0, -8            # x16 = 0xFFFFFFF8
    addi  x17, x0, 1
    sra   x18, x16, x17          # x18 = -4 (0xFFFFFFFC)
    addi  x19, x0, -4
    bne   x18, x19, fail

    # ---- AUIPC: capture pc-relative address ----
    auipc x20, 0                 # x20 = pc of this instruction
    # No semantic check (pc value is implementation specific), just
    # ensure it executed and produced a non-zero value.
    beq   x20, x0, fail

    # ---- SW / LW round trip ----
    # Use a small scratch slot. Build base = 0x00010000 (well above code).
    lui   x21, 0x10              # x21 = 0x00010000
    addi  x22, x0, 0x5A          # x22 = 90
    sw    x22, 0(x21)            # mem[0x10000] = 0x5A
    lw    x23, 0(x21)            # x23 = mem[0x10000]
    bne   x22, x23, fail

    # ---- JAL forward branch ----
    jal   x24, after_jal         # x24 = return addr (unused)
    # If JAL falls through (didn't jump), fail.
    jal   x0, fail

after_jal:
    # ---- BEQ taken ----
    addi  x25, x0, 1
    addi  x26, x0, 1
    beq   x25, x26, success
    jal   x0, fail

success:
    addi  x10, x0, 0             # exit code 0
    addi  x17, x0, 0             # syscall = legacy_exit
    ecall

fail:
    addi  x10, x0, 1             # exit code 1
    addi  x17, x0, 0             # syscall = legacy_exit
    ecall
