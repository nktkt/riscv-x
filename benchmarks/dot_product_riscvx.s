# dot_product_riscvx.s
# ----------------------------------------------------------------------
# 64-element dot product, RISCV-X-style. Same algorithm and same final
# memory state as dot_product_baseline.s, but the multiply-accumulate
# kernel runs entirely in the wide register file:
#
#   x100..x163  hold a[0..63]   (64 registers)
#   x200..x263  hold b[0..63]   (64 registers)
#   x300..x363  hold partial products a[i]*b[i]
#   x400        holds the per-pass running sum
#   x11         holds the grand total across K=8 passes
#
# Each lane is loaded from memory ONCE up front. We then run the
# multiply-accumulate kernel K=8 times, accumulating into a grand
# total. Because a[]/b[] live in the wide register file, those K=8
# passes do NOT re-LW any inputs — they reuse register-resident data.
# The grand total is stored ONCE at the end.
#
# Memory layout (identical to baseline so a runner can diff):
#   0x10000 .. 0x100FF : a[0..63]    (256 bytes)
#   0x10100 .. 0x101FF : b[0..63]    (256 bytes)
#   0x10200            : grand total (4 bytes)
#
# Per-pass result: 6240 = 0x1860. Grand total (8 passes): 49920 = 0xC300.
#
# Kernel mem ops: 64 LW (preload a) + 64 LW (preload b) + 1 SW (final)
# = 129 mem ops, INDEPENDENT of K (the wide reg file absorbs the reuse).
# Init writes the same 128 SW the baseline does.
# ----------------------------------------------------------------------

# Load code at low addresses so the benchmark's hard-coded data area at
# 0x00010000 doesn't collide with the instruction image (v2 default would).
.image_addr 0
.entry start

start:
    # ---- Set up base pointers (low-numbered scratch regs) ----
    lui   x1, 0x10               # x1 = 0x00010000  (a[] base)
    addi  x2, x1, 0x100          # x2 = 0x00010100  (b[] base)
    addi  x3, x1, 0x200          # x3 = 0x00010200  (sum address)

    # ---- Initialise a[i] = i+1 in memory (matches baseline) ----
    addi  x4, x0, 0
    addi  x5, x0, 64
init_a_loop:
    addi  x6, x4, 1
    slli  x7, x4, 2
    add   x8, x1, x7
    sw    x6, 0(x8)              # init store a[i]
    addi  x4, x4, 1
    bne   x4, x5, init_a_loop

    # ---- Initialise b[i] = 3 in memory (matches baseline) ----
    addi  x4, x0, 0
    addi  x9, x0, 3
init_b_loop:
    slli  x7, x4, 2
    add   x8, x2, x7
    sw    x9, 0(x8)              # init store b[i]
    addi  x4, x4, 1
    bne   x4, x5, init_b_loop

    # ==================================================================
    # KERNEL BEGIN: 64 LWs to preload everything into the wide reg file.
    # ==================================================================

    # ---- Preload a[0..63] into x100..x163 ----
    lw    x100, 0(x1)
    lw    x101, 4(x1)
    lw    x102, 8(x1)
    lw    x103, 12(x1)
    lw    x104, 16(x1)
    lw    x105, 20(x1)
    lw    x106, 24(x1)
    lw    x107, 28(x1)
    lw    x108, 32(x1)
    lw    x109, 36(x1)
    lw    x110, 40(x1)
    lw    x111, 44(x1)
    lw    x112, 48(x1)
    lw    x113, 52(x1)
    lw    x114, 56(x1)
    lw    x115, 60(x1)
    lw    x116, 64(x1)
    lw    x117, 68(x1)
    lw    x118, 72(x1)
    lw    x119, 76(x1)
    lw    x120, 80(x1)
    lw    x121, 84(x1)
    lw    x122, 88(x1)
    lw    x123, 92(x1)
    lw    x124, 96(x1)
    lw    x125, 100(x1)
    lw    x126, 104(x1)
    lw    x127, 108(x1)
    lw    x128, 112(x1)
    lw    x129, 116(x1)
    lw    x130, 120(x1)
    lw    x131, 124(x1)
    lw    x132, 128(x1)
    lw    x133, 132(x1)
    lw    x134, 136(x1)
    lw    x135, 140(x1)
    lw    x136, 144(x1)
    lw    x137, 148(x1)
    lw    x138, 152(x1)
    lw    x139, 156(x1)
    lw    x140, 160(x1)
    lw    x141, 164(x1)
    lw    x142, 168(x1)
    lw    x143, 172(x1)
    lw    x144, 176(x1)
    lw    x145, 180(x1)
    lw    x146, 184(x1)
    lw    x147, 188(x1)
    lw    x148, 192(x1)
    lw    x149, 196(x1)
    lw    x150, 200(x1)
    lw    x151, 204(x1)
    lw    x152, 208(x1)
    lw    x153, 212(x1)
    lw    x154, 216(x1)
    lw    x155, 220(x1)
    lw    x156, 224(x1)
    lw    x157, 228(x1)
    lw    x158, 232(x1)
    lw    x159, 236(x1)
    lw    x160, 240(x1)
    lw    x161, 244(x1)
    lw    x162, 248(x1)
    lw    x163, 252(x1)

    # ---- Preload b[0..63] into x200..x263 ----
    lw    x200, 0(x2)
    lw    x201, 4(x2)
    lw    x202, 8(x2)
    lw    x203, 12(x2)
    lw    x204, 16(x2)
    lw    x205, 20(x2)
    lw    x206, 24(x2)
    lw    x207, 28(x2)
    lw    x208, 32(x2)
    lw    x209, 36(x2)
    lw    x210, 40(x2)
    lw    x211, 44(x2)
    lw    x212, 48(x2)
    lw    x213, 52(x2)
    lw    x214, 56(x2)
    lw    x215, 60(x2)
    lw    x216, 64(x2)
    lw    x217, 68(x2)
    lw    x218, 72(x2)
    lw    x219, 76(x2)
    lw    x220, 80(x2)
    lw    x221, 84(x2)
    lw    x222, 88(x2)
    lw    x223, 92(x2)
    lw    x224, 96(x2)
    lw    x225, 100(x2)
    lw    x226, 104(x2)
    lw    x227, 108(x2)
    lw    x228, 112(x2)
    lw    x229, 116(x2)
    lw    x230, 120(x2)
    lw    x231, 124(x2)
    lw    x232, 128(x2)
    lw    x233, 132(x2)
    lw    x234, 136(x2)
    lw    x235, 140(x2)
    lw    x236, 144(x2)
    lw    x237, 148(x2)
    lw    x238, 152(x2)
    lw    x239, 156(x2)
    lw    x240, 160(x2)
    lw    x241, 164(x2)
    lw    x242, 168(x2)
    lw    x243, 172(x2)
    lw    x244, 176(x2)
    lw    x245, 180(x2)
    lw    x246, 184(x2)
    lw    x247, 188(x2)
    lw    x248, 192(x2)
    lw    x249, 196(x2)
    lw    x250, 200(x2)
    lw    x251, 204(x2)
    lw    x252, 208(x2)
    lw    x253, 212(x2)
    lw    x254, 216(x2)
    lw    x255, 220(x2)
    lw    x256, 224(x2)
    lw    x257, 228(x2)
    lw    x258, 232(x2)
    lw    x259, 236(x2)
    lw    x260, 240(x2)
    lw    x261, 244(x2)
    lw    x262, 248(x2)
    lw    x263, 252(x2)

    # ==================================================================
    # Multiply-accumulate. We loop over 64 pairs by index, but indexing
    # registers is not directly addressable. Instead we use a chain of
    # 64 unrolled MAC blocks, each using a fresh result register
    # x300..x363 for its product so nothing aliases.
    # The shift-and-add multiplier is implemented by a small subroutine
    # we inline 64 times via JAL — but to keep the source compact and
    # since "no MUL" is the only constraint, we instead use a single
    # software-multiply loop per pair that lives entirely in registers.
    # ==================================================================

    # ---- Outer K=8 pass loop setup ----
    # x10 = pass counter k, x11 = grand total, x12 = K = 8.
    # These low scratch regs don't alias x100..x163/x200..x263/x300..x363,
    # x400, x600..x607, or x999.
    addi  x10, x0, 0
    addi  x11, x0, 0
    addi  x12, x0, 8

pass_loop:
    addi  x400, x0, 0            # per-pass running sum (reset each pass)

    # Macro pattern per lane i:
    #   * pick a fresh "iter index" register (x500..x563) so loop state
    #     of one MAC never aliases another.
    # To keep the file readable we use a single shared inner-loop body
    # parameterised by (a-reg, b-reg, prod-reg). We jump back to a
    # common multiply routine.  All scratch lives in x600..x607 — these
    # ARE reused across calls (allowed: nothing live across the call).

    # --- lane 0 ---
    addi  x600, x100, 0          # multiplicand a[0]
    addi  x601, x200, 0          # multiplier  b[0]
    jal   x999, mul32              # x602 = x600 * x601
    add   x300, x602, x0
    add   x400, x400, x300

    # --- lane 1 ---
    addi  x600, x101, 0
    addi  x601, x201, 0
    jal   x999, mul32
    add   x301, x602, x0
    add   x400, x400, x301

    # --- lane 2 ---
    addi  x600, x102, 0
    addi  x601, x202, 0
    jal   x999, mul32
    add   x302, x602, x0
    add   x400, x400, x302

    # --- lane 3 ---
    addi  x600, x103, 0
    addi  x601, x203, 0
    jal   x999, mul32
    add   x303, x602, x0
    add   x400, x400, x303

    # --- lane 4 ---
    addi  x600, x104, 0
    addi  x601, x204, 0
    jal   x999, mul32
    add   x304, x602, x0
    add   x400, x400, x304

    # --- lane 5 ---
    addi  x600, x105, 0
    addi  x601, x205, 0
    jal   x999, mul32
    add   x305, x602, x0
    add   x400, x400, x305

    # --- lane 6 ---
    addi  x600, x106, 0
    addi  x601, x206, 0
    jal   x999, mul32
    add   x306, x602, x0
    add   x400, x400, x306

    # --- lane 7 ---
    addi  x600, x107, 0
    addi  x601, x207, 0
    jal   x999, mul32
    add   x307, x602, x0
    add   x400, x400, x307

    # --- lane 8 ---
    addi  x600, x108, 0
    addi  x601, x208, 0
    jal   x999, mul32
    add   x308, x602, x0
    add   x400, x400, x308

    # --- lane 9 ---
    addi  x600, x109, 0
    addi  x601, x209, 0
    jal   x999, mul32
    add   x309, x602, x0
    add   x400, x400, x309

    # --- lane 10 ---
    addi  x600, x110, 0
    addi  x601, x210, 0
    jal   x999, mul32
    add   x310, x602, x0
    add   x400, x400, x310

    # --- lane 11 ---
    addi  x600, x111, 0
    addi  x601, x211, 0
    jal   x999, mul32
    add   x311, x602, x0
    add   x400, x400, x311

    # --- lane 12 ---
    addi  x600, x112, 0
    addi  x601, x212, 0
    jal   x999, mul32
    add   x312, x602, x0
    add   x400, x400, x312

    # --- lane 13 ---
    addi  x600, x113, 0
    addi  x601, x213, 0
    jal   x999, mul32
    add   x313, x602, x0
    add   x400, x400, x313

    # --- lane 14 ---
    addi  x600, x114, 0
    addi  x601, x214, 0
    jal   x999, mul32
    add   x314, x602, x0
    add   x400, x400, x314

    # --- lane 15 ---
    addi  x600, x115, 0
    addi  x601, x215, 0
    jal   x999, mul32
    add   x315, x602, x0
    add   x400, x400, x315

    # --- lane 16 ---
    addi  x600, x116, 0
    addi  x601, x216, 0
    jal   x999, mul32
    add   x316, x602, x0
    add   x400, x400, x316

    # --- lane 17 ---
    addi  x600, x117, 0
    addi  x601, x217, 0
    jal   x999, mul32
    add   x317, x602, x0
    add   x400, x400, x317

    # --- lane 18 ---
    addi  x600, x118, 0
    addi  x601, x218, 0
    jal   x999, mul32
    add   x318, x602, x0
    add   x400, x400, x318

    # --- lane 19 ---
    addi  x600, x119, 0
    addi  x601, x219, 0
    jal   x999, mul32
    add   x319, x602, x0
    add   x400, x400, x319

    # --- lane 20 ---
    addi  x600, x120, 0
    addi  x601, x220, 0
    jal   x999, mul32
    add   x320, x602, x0
    add   x400, x400, x320

    # --- lane 21 ---
    addi  x600, x121, 0
    addi  x601, x221, 0
    jal   x999, mul32
    add   x321, x602, x0
    add   x400, x400, x321

    # --- lane 22 ---
    addi  x600, x122, 0
    addi  x601, x222, 0
    jal   x999, mul32
    add   x322, x602, x0
    add   x400, x400, x322

    # --- lane 23 ---
    addi  x600, x123, 0
    addi  x601, x223, 0
    jal   x999, mul32
    add   x323, x602, x0
    add   x400, x400, x323

    # --- lane 24 ---
    addi  x600, x124, 0
    addi  x601, x224, 0
    jal   x999, mul32
    add   x324, x602, x0
    add   x400, x400, x324

    # --- lane 25 ---
    addi  x600, x125, 0
    addi  x601, x225, 0
    jal   x999, mul32
    add   x325, x602, x0
    add   x400, x400, x325

    # --- lane 26 ---
    addi  x600, x126, 0
    addi  x601, x226, 0
    jal   x999, mul32
    add   x326, x602, x0
    add   x400, x400, x326

    # --- lane 27 ---
    addi  x600, x127, 0
    addi  x601, x227, 0
    jal   x999, mul32
    add   x327, x602, x0
    add   x400, x400, x327

    # --- lane 28 ---
    addi  x600, x128, 0
    addi  x601, x228, 0
    jal   x999, mul32
    add   x328, x602, x0
    add   x400, x400, x328

    # --- lane 29 ---
    addi  x600, x129, 0
    addi  x601, x229, 0
    jal   x999, mul32
    add   x329, x602, x0
    add   x400, x400, x329

    # --- lane 30 ---
    addi  x600, x130, 0
    addi  x601, x230, 0
    jal   x999, mul32
    add   x330, x602, x0
    add   x400, x400, x330

    # --- lane 31 ---
    addi  x600, x131, 0
    addi  x601, x231, 0
    jal   x999, mul32
    add   x331, x602, x0
    add   x400, x400, x331

    # --- lane 32 ---
    addi  x600, x132, 0
    addi  x601, x232, 0
    jal   x999, mul32
    add   x332, x602, x0
    add   x400, x400, x332

    # --- lane 33 ---
    addi  x600, x133, 0
    addi  x601, x233, 0
    jal   x999, mul32
    add   x333, x602, x0
    add   x400, x400, x333

    # --- lane 34 ---
    addi  x600, x134, 0
    addi  x601, x234, 0
    jal   x999, mul32
    add   x334, x602, x0
    add   x400, x400, x334

    # --- lane 35 ---
    addi  x600, x135, 0
    addi  x601, x235, 0
    jal   x999, mul32
    add   x335, x602, x0
    add   x400, x400, x335

    # --- lane 36 ---
    addi  x600, x136, 0
    addi  x601, x236, 0
    jal   x999, mul32
    add   x336, x602, x0
    add   x400, x400, x336

    # --- lane 37 ---
    addi  x600, x137, 0
    addi  x601, x237, 0
    jal   x999, mul32
    add   x337, x602, x0
    add   x400, x400, x337

    # --- lane 38 ---
    addi  x600, x138, 0
    addi  x601, x238, 0
    jal   x999, mul32
    add   x338, x602, x0
    add   x400, x400, x338

    # --- lane 39 ---
    addi  x600, x139, 0
    addi  x601, x239, 0
    jal   x999, mul32
    add   x339, x602, x0
    add   x400, x400, x339

    # --- lane 40 ---
    addi  x600, x140, 0
    addi  x601, x240, 0
    jal   x999, mul32
    add   x340, x602, x0
    add   x400, x400, x340

    # --- lane 41 ---
    addi  x600, x141, 0
    addi  x601, x241, 0
    jal   x999, mul32
    add   x341, x602, x0
    add   x400, x400, x341

    # --- lane 42 ---
    addi  x600, x142, 0
    addi  x601, x242, 0
    jal   x999, mul32
    add   x342, x602, x0
    add   x400, x400, x342

    # --- lane 43 ---
    addi  x600, x143, 0
    addi  x601, x243, 0
    jal   x999, mul32
    add   x343, x602, x0
    add   x400, x400, x343

    # --- lane 44 ---
    addi  x600, x144, 0
    addi  x601, x244, 0
    jal   x999, mul32
    add   x344, x602, x0
    add   x400, x400, x344

    # --- lane 45 ---
    addi  x600, x145, 0
    addi  x601, x245, 0
    jal   x999, mul32
    add   x345, x602, x0
    add   x400, x400, x345

    # --- lane 46 ---
    addi  x600, x146, 0
    addi  x601, x246, 0
    jal   x999, mul32
    add   x346, x602, x0
    add   x400, x400, x346

    # --- lane 47 ---
    addi  x600, x147, 0
    addi  x601, x247, 0
    jal   x999, mul32
    add   x347, x602, x0
    add   x400, x400, x347

    # --- lane 48 ---
    addi  x600, x148, 0
    addi  x601, x248, 0
    jal   x999, mul32
    add   x348, x602, x0
    add   x400, x400, x348

    # --- lane 49 ---
    addi  x600, x149, 0
    addi  x601, x249, 0
    jal   x999, mul32
    add   x349, x602, x0
    add   x400, x400, x349

    # --- lane 50 ---
    addi  x600, x150, 0
    addi  x601, x250, 0
    jal   x999, mul32
    add   x350, x602, x0
    add   x400, x400, x350

    # --- lane 51 ---
    addi  x600, x151, 0
    addi  x601, x251, 0
    jal   x999, mul32
    add   x351, x602, x0
    add   x400, x400, x351

    # --- lane 52 ---
    addi  x600, x152, 0
    addi  x601, x252, 0
    jal   x999, mul32
    add   x352, x602, x0
    add   x400, x400, x352

    # --- lane 53 ---
    addi  x600, x153, 0
    addi  x601, x253, 0
    jal   x999, mul32
    add   x353, x602, x0
    add   x400, x400, x353

    # --- lane 54 ---
    addi  x600, x154, 0
    addi  x601, x254, 0
    jal   x999, mul32
    add   x354, x602, x0
    add   x400, x400, x354

    # --- lane 55 ---
    addi  x600, x155, 0
    addi  x601, x255, 0
    jal   x999, mul32
    add   x355, x602, x0
    add   x400, x400, x355

    # --- lane 56 ---
    addi  x600, x156, 0
    addi  x601, x256, 0
    jal   x999, mul32
    add   x356, x602, x0
    add   x400, x400, x356

    # --- lane 57 ---
    addi  x600, x157, 0
    addi  x601, x257, 0
    jal   x999, mul32
    add   x357, x602, x0
    add   x400, x400, x357

    # --- lane 58 ---
    addi  x600, x158, 0
    addi  x601, x258, 0
    jal   x999, mul32
    add   x358, x602, x0
    add   x400, x400, x358

    # --- lane 59 ---
    addi  x600, x159, 0
    addi  x601, x259, 0
    jal   x999, mul32
    add   x359, x602, x0
    add   x400, x400, x359

    # --- lane 60 ---
    addi  x600, x160, 0
    addi  x601, x260, 0
    jal   x999, mul32
    add   x360, x602, x0
    add   x400, x400, x360

    # --- lane 61 ---
    addi  x600, x161, 0
    addi  x601, x261, 0
    jal   x999, mul32
    add   x361, x602, x0
    add   x400, x400, x361

    # --- lane 62 ---
    addi  x600, x162, 0
    addi  x601, x262, 0
    jal   x999, mul32
    add   x362, x602, x0
    add   x400, x400, x362

    # --- lane 63 ---
    addi  x600, x163, 0
    addi  x601, x263, 0
    jal   x999, mul32
    add   x363, x602, x0
    add   x400, x400, x363

    # ---- End of pass: fold per-pass sum into grand total, loop K=8 ----
    add   x11, x11, x400
    addi  x10, x10, 1
    bne   x10, x12, pass_loop

    # ---- Final store: single SW for the grand total. ----
    sw    x11, 0(x3)             # mem[0x10200] = grand total

    ebreak

# ----------------------------------------------------------------------
# mul32: 32-bit unsigned multiply by shift-and-add.
#   inputs : x600 (multiplicand), x601 (multiplier)
#   output : x602 (product)
#   trashes: x603, x604, x605, x606, x607
#   link reg: x999 (used as the return-address register; x1 is reserved
#             throughout the program for the a[] base pointer, so a
#             standard `jal x1` would clobber it)
#   return : jalr x0, x999, 0
# All scratch is register-resident; zero memory traffic per call.
# ----------------------------------------------------------------------
mul32:
    addi  x602, x0, 0            # product = 0
    addi  x603, x0, 0            # bit index k = 0
    addi  x604, x0, 32           # max bits
    addi  x605, x601, 0          # working multiplier copy
mul32_loop:
    andi  x606, x605, 1
    beq   x606, x0, mul32_skip
    sll   x607, x600, x603       # multiplicand << k
    add   x602, x602, x607       # product += that
mul32_skip:
    srli  x605, x605, 1
    addi  x603, x603, 1
    bne   x603, x604, mul32_loop
    jalr  x0, x999, 0              # return
