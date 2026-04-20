# keccak_round_riscvx.s
# ----------------------------------------------------------------------
# Same simplified Keccak-f-style permutation as keccak_round_baseline.s,
# but exploiting RISCV-X's 1024 registers. The 25 lanes are loaded into
# registers ONCE, the entire 8-round permutation runs out of the wide
# register file, and the lanes are stored back to memory ONCE at the
# end.
#
# Algorithm (identical to baseline, so final memory state matches):
#   theta : new[i] = old[i] ^ rotl(old[(i+1)%25], 1) ^ old[(i+24)%25]
#   pi    : shuf[i] = new[(i+7) % 25]      (gcd(7,25)=1, single cycle)
#   chi   : out[i] = shuf[i] ^ ((~shuf[(i+1)%25]) & shuf[(i+2)%25])
#   iota  : out[0] ^= RC[r]                with RC[r] = (r+1)*0x01010101
#
# Initial state: lane[i] = (i+1) * 0x01010101  for i = 0..24.
#
# Register windows (all 8 rounds fully unrolled, fresh windows per
# round so nothing aliases - the whole point of having 1024 regs):
#   L0   : x100..x124   (lanes from memory)
#   T0   : x200..x224   (theta result, round 0)
#   C0   : x225..x249   (chi+iota result, round 0; also L1)
#   T1   : x250..x274
#   C1   : x275..x299   (also L2)
#   T2   : x300..x324
#   C2   : x325..x349   (also L3)
#   T3   : x350..x374
#   C3   : x375..x399
#   T4   : x400..x424
#   C4   : x425..x449
#   T5   : x450..x474
#   C5   : x475..x499
#   T6   : x500..x524
#   C6   : x525..x549
#   T7   : x550..x574
#   C7   : x575..x599   (final lanes after round 7)
#   scratch rotl temps : x600..x624  (reused across rounds)
#   scratch chi temps  : x650, x651  (reused across rounds)
#   round-constant tmp : x700        (reused)
# Pi is pure register renaming - C reads "shuf[i]" by reading the
# T_r register at index (i+7)%25 directly. No data movement.
#
# Memory layout (matches baseline):
#   0x10000 .. 0x10063 : lane[0..24]   (100 bytes)
#
# Memory traffic in the kernel proper:
#   25 LW (preload) + 25 SW (final store) = 50 mem ops total.
#   Independent of N (round count). Theta/pi/chi/iota use ZERO memory.
#
# Exit: ebreak after the final 25 stores.
# ----------------------------------------------------------------------

# Load code at low addresses so the benchmark's hard-coded data area at
# 0x00010000 doesn't collide with the instruction image (v2 default would).
.image_addr 0
.entry start

start:
    # ---- Base pointer ----
    lui   x1, 0x10               # x1 = 0x00010000  (LANES_BASE)

    # ---- Initialise lanes in memory: lane[i] = (i+1) * 0x01010101 ----
    addi  x3, x0, 0
    addi  x4, x0, 25
init_loop:
    addi  x5, x3, 1
    slli  x6, x5, 8
    or    x6, x6, x5
    slli  x7, x6, 16
    or    x6, x6, x7             # rep_byte(i+1)
    slli  x8, x3, 2
    add   x9, x1, x8
    sw    x6, 0(x9)              # init store lane[i]
    addi  x3, x3, 1
    bne   x3, x4, init_loop

    # ==================================================================
    # KERNEL: 25 LWs to pull every lane into the wide register file.
    # ==================================================================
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

    # ==================================================================
    # ROUND 0  (L = x100..x124, T = x200..x224, C = x225..x249)
    # ==================================================================
    # ---- theta rotl temps: x600..x624, where x600+i = rotl(L[(i+1)%25],1) ----
    slli x600, x101, 1
    srli x650, x101, 31
    or x600, x600, x650
    slli x601, x102, 1
    srli x650, x102, 31
    or x601, x601, x650
    slli x602, x103, 1
    srli x650, x103, 31
    or x602, x602, x650
    slli x603, x104, 1
    srli x650, x104, 31
    or x603, x603, x650
    slli x604, x105, 1
    srli x650, x105, 31
    or x604, x604, x650
    slli x605, x106, 1
    srli x650, x106, 31
    or x605, x605, x650
    slli x606, x107, 1
    srli x650, x107, 31
    or x606, x606, x650
    slli x607, x108, 1
    srli x650, x108, 31
    or x607, x607, x650
    slli x608, x109, 1
    srli x650, x109, 31
    or x608, x608, x650
    slli x609, x110, 1
    srli x650, x110, 31
    or x609, x609, x650
    slli x610, x111, 1
    srli x650, x111, 31
    or x610, x610, x650
    slli x611, x112, 1
    srli x650, x112, 31
    or x611, x611, x650
    slli x612, x113, 1
    srli x650, x113, 31
    or x612, x612, x650
    slli x613, x114, 1
    srli x650, x114, 31
    or x613, x613, x650
    slli x614, x115, 1
    srli x650, x115, 31
    or x614, x614, x650
    slli x615, x116, 1
    srli x650, x116, 31
    or x615, x615, x650
    slli x616, x117, 1
    srli x650, x117, 31
    or x616, x616, x650
    slli x617, x118, 1
    srli x650, x118, 31
    or x617, x617, x650
    slli x618, x119, 1
    srli x650, x119, 31
    or x618, x618, x650
    slli x619, x120, 1
    srli x650, x120, 31
    or x619, x619, x650
    slli x620, x121, 1
    srli x650, x121, 31
    or x620, x620, x650
    slli x621, x122, 1
    srli x650, x122, 31
    or x621, x621, x650
    slli x622, x123, 1
    srli x650, x123, 31
    or x622, x622, x650
    slli x623, x124, 1
    srli x650, x124, 31
    or x623, x623, x650
    slli x624, x100, 1
    srli x650, x100, 31
    or x624, x624, x650
    # ---- T[i] = L[i] ^ rotl(L[(i+1)%25],1) ^ L[(i+24)%25] ----
    xor x200, x100, x600
    xor x200, x200, x124
    xor x201, x101, x601
    xor x201, x201, x100
    xor x202, x102, x602
    xor x202, x202, x101
    xor x203, x103, x603
    xor x203, x203, x102
    xor x204, x104, x604
    xor x204, x204, x103
    xor x205, x105, x605
    xor x205, x205, x104
    xor x206, x106, x606
    xor x206, x206, x105
    xor x207, x107, x607
    xor x207, x207, x106
    xor x208, x108, x608
    xor x208, x208, x107
    xor x209, x109, x609
    xor x209, x209, x108
    xor x210, x110, x610
    xor x210, x210, x109
    xor x211, x111, x611
    xor x211, x211, x110
    xor x212, x112, x612
    xor x212, x212, x111
    xor x213, x113, x613
    xor x213, x213, x112
    xor x214, x114, x614
    xor x214, x214, x113
    xor x215, x115, x615
    xor x215, x215, x114
    xor x216, x116, x616
    xor x216, x216, x115
    xor x217, x117, x617
    xor x217, x217, x116
    xor x218, x118, x618
    xor x218, x218, x117
    xor x219, x119, x619
    xor x219, x219, x118
    xor x220, x120, x620
    xor x220, x220, x119
    xor x221, x121, x621
    xor x221, x221, x120
    xor x222, x122, x622
    xor x222, x222, x121
    xor x223, x123, x623
    xor x223, x223, x122
    xor x224, x124, x624
    xor x224, x224, x123
    # ---- pi+chi: shuf[i]=T[(i+7)%25], C[i]=shuf[i]^((~shuf[(i+1)%25])&shuf[(i+2)%25]) ----
    # For i=0..24, source indices (i+7,i+8,i+9) mod 25:
    xori x650, x208, -1                      # i=0
    and x651, x650, x209
    xor x225, x207, x651
    xori x650, x209, -1                      # i=1
    and x651, x650, x210
    xor x226, x208, x651
    xori x650, x210, -1                      # i=2
    and x651, x650, x211
    xor x227, x209, x651
    xori x650, x211, -1                      # i=3
    and x651, x650, x212
    xor x228, x210, x651
    xori x650, x212, -1                      # i=4
    and x651, x650, x213
    xor x229, x211, x651
    xori x650, x213, -1                      # i=5
    and x651, x650, x214
    xor x230, x212, x651
    xori x650, x214, -1                      # i=6
    and x651, x650, x215
    xor x231, x213, x651
    xori x650, x215, -1                      # i=7
    and x651, x650, x216
    xor x232, x214, x651
    xori x650, x216, -1                      # i=8
    and x651, x650, x217
    xor x233, x215, x651
    xori x650, x217, -1                      # i=9
    and x651, x650, x218
    xor x234, x216, x651
    xori x650, x218, -1                      # i=10
    and x651, x650, x219
    xor x235, x217, x651
    xori x650, x219, -1                      # i=11
    and x651, x650, x220
    xor x236, x218, x651
    xori x650, x220, -1                      # i=12
    and x651, x650, x221
    xor x237, x219, x651
    xori x650, x221, -1                      # i=13
    and x651, x650, x222
    xor x238, x220, x651
    xori x650, x222, -1                      # i=14
    and x651, x650, x223
    xor x239, x221, x651
    xori x650, x223, -1                      # i=15
    and x651, x650, x224
    xor x240, x222, x651
    xori x650, x224, -1                      # i=16
    and x651, x650, x200
    xor x241, x223, x651
    xori x650, x200, -1                      # i=17
    and x651, x650, x201
    xor x242, x224, x651
    xori x650, x201, -1                      # i=18
    and x651, x650, x202
    xor x243, x200, x651
    xori x650, x202, -1                      # i=19
    and x651, x650, x203
    xor x244, x201, x651
    xori x650, x203, -1                      # i=20
    and x651, x650, x204
    xor x245, x202, x651
    xori x650, x204, -1                      # i=21
    and x651, x650, x205
    xor x246, x203, x651
    xori x650, x205, -1                      # i=22
    and x651, x650, x206
    xor x247, x204, x651
    xori x650, x206, -1                      # i=23
    and x651, x650, x207
    xor x248, x205, x651
    xori x650, x207, -1                      # i=24
    and x651, x650, x208
    xor x249, x206, x651
    # ---- iota: C[0] ^= RC0 = 1 * 0x01010101 = 0x01010101 ----
    li   x700, 0x01010101
    xor  x225, x225, x700

    # ==================================================================
    # ROUND 1  (L = C0 = x225..x249, T = x250..x274, C = x275..x299)
    # ==================================================================
    slli x600, x226, 1
    srli x650, x226, 31
    or x600, x600, x650
    slli x601, x227, 1
    srli x650, x227, 31
    or x601, x601, x650
    slli x602, x228, 1
    srli x650, x228, 31
    or x602, x602, x650
    slli x603, x229, 1
    srli x650, x229, 31
    or x603, x603, x650
    slli x604, x230, 1
    srli x650, x230, 31
    or x604, x604, x650
    slli x605, x231, 1
    srli x650, x231, 31
    or x605, x605, x650
    slli x606, x232, 1
    srli x650, x232, 31
    or x606, x606, x650
    slli x607, x233, 1
    srli x650, x233, 31
    or x607, x607, x650
    slli x608, x234, 1
    srli x650, x234, 31
    or x608, x608, x650
    slli x609, x235, 1
    srli x650, x235, 31
    or x609, x609, x650
    slli x610, x236, 1
    srli x650, x236, 31
    or x610, x610, x650
    slli x611, x237, 1
    srli x650, x237, 31
    or x611, x611, x650
    slli x612, x238, 1
    srli x650, x238, 31
    or x612, x612, x650
    slli x613, x239, 1
    srli x650, x239, 31
    or x613, x613, x650
    slli x614, x240, 1
    srli x650, x240, 31
    or x614, x614, x650
    slli x615, x241, 1
    srli x650, x241, 31
    or x615, x615, x650
    slli x616, x242, 1
    srli x650, x242, 31
    or x616, x616, x650
    slli x617, x243, 1
    srli x650, x243, 31
    or x617, x617, x650
    slli x618, x244, 1
    srli x650, x244, 31
    or x618, x618, x650
    slli x619, x245, 1
    srli x650, x245, 31
    or x619, x619, x650
    slli x620, x246, 1
    srli x650, x246, 31
    or x620, x620, x650
    slli x621, x247, 1
    srli x650, x247, 31
    or x621, x621, x650
    slli x622, x248, 1
    srli x650, x248, 31
    or x622, x622, x650
    slli x623, x249, 1
    srli x650, x249, 31
    or x623, x623, x650
    slli x624, x225, 1
    srli x650, x225, 31
    or x624, x624, x650
    xor x250, x225, x600
    xor x250, x250, x249
    xor x251, x226, x601
    xor x251, x251, x225
    xor x252, x227, x602
    xor x252, x252, x226
    xor x253, x228, x603
    xor x253, x253, x227
    xor x254, x229, x604
    xor x254, x254, x228
    xor x255, x230, x605
    xor x255, x255, x229
    xor x256, x231, x606
    xor x256, x256, x230
    xor x257, x232, x607
    xor x257, x257, x231
    xor x258, x233, x608
    xor x258, x258, x232
    xor x259, x234, x609
    xor x259, x259, x233
    xor x260, x235, x610
    xor x260, x260, x234
    xor x261, x236, x611
    xor x261, x261, x235
    xor x262, x237, x612
    xor x262, x262, x236
    xor x263, x238, x613
    xor x263, x263, x237
    xor x264, x239, x614
    xor x264, x264, x238
    xor x265, x240, x615
    xor x265, x265, x239
    xor x266, x241, x616
    xor x266, x266, x240
    xor x267, x242, x617
    xor x267, x267, x241
    xor x268, x243, x618
    xor x268, x268, x242
    xor x269, x244, x619
    xor x269, x269, x243
    xor x270, x245, x620
    xor x270, x270, x244
    xor x271, x246, x621
    xor x271, x271, x245
    xor x272, x247, x622
    xor x272, x272, x246
    xor x273, x248, x623
    xor x273, x273, x247
    xor x274, x249, x624
    xor x274, x274, x248
    # T1 base = 250
    xori x650, x258, -1
    and x651, x650, x259
    xor x275, x257, x651
    xori x650, x259, -1
    and x651, x650, x260
    xor x276, x258, x651
    xori x650, x260, -1
    and x651, x650, x261
    xor x277, x259, x651
    xori x650, x261, -1
    and x651, x650, x262
    xor x278, x260, x651
    xori x650, x262, -1
    and x651, x650, x263
    xor x279, x261, x651
    xori x650, x263, -1
    and x651, x650, x264
    xor x280, x262, x651
    xori x650, x264, -1
    and x651, x650, x265
    xor x281, x263, x651
    xori x650, x265, -1
    and x651, x650, x266
    xor x282, x264, x651
    xori x650, x266, -1
    and x651, x650, x267
    xor x283, x265, x651
    xori x650, x267, -1
    and x651, x650, x268
    xor x284, x266, x651
    xori x650, x268, -1
    and x651, x650, x269
    xor x285, x267, x651
    xori x650, x269, -1
    and x651, x650, x270
    xor x286, x268, x651
    xori x650, x270, -1
    and x651, x650, x271
    xor x287, x269, x651
    xori x650, x271, -1
    and x651, x650, x272
    xor x288, x270, x651
    xori x650, x272, -1
    and x651, x650, x273
    xor x289, x271, x651
    xori x650, x273, -1
    and x651, x650, x274
    xor x290, x272, x651
    xori x650, x274, -1
    and x651, x650, x250
    xor x291, x273, x651
    xori x650, x250, -1
    and x651, x650, x251
    xor x292, x274, x651
    xori x650, x251, -1
    and x651, x650, x252
    xor x293, x250, x651
    xori x650, x252, -1
    and x651, x650, x253
    xor x294, x251, x651
    xori x650, x253, -1
    and x651, x650, x254
    xor x295, x252, x651
    xori x650, x254, -1
    and x651, x650, x255
    xor x296, x253, x651
    xori x650, x255, -1
    and x651, x650, x256
    xor x297, x254, x651
    xori x650, x256, -1
    and x651, x650, x257
    xor x298, x255, x651
    xori x650, x257, -1
    and x651, x650, x258
    xor x299, x256, x651
    li   x700, 0x02020202
    xor  x275, x275, x700

    # ==================================================================
    # ROUND 2  (L = C1 = x275..x299, T = x300..x324, C = x325..x349)
    # ==================================================================
    slli x600, x276, 1
    srli x650, x276, 31
    or x600, x600, x650
    slli x601, x277, 1
    srli x650, x277, 31
    or x601, x601, x650
    slli x602, x278, 1
    srli x650, x278, 31
    or x602, x602, x650
    slli x603, x279, 1
    srli x650, x279, 31
    or x603, x603, x650
    slli x604, x280, 1
    srli x650, x280, 31
    or x604, x604, x650
    slli x605, x281, 1
    srli x650, x281, 31
    or x605, x605, x650
    slli x606, x282, 1
    srli x650, x282, 31
    or x606, x606, x650
    slli x607, x283, 1
    srli x650, x283, 31
    or x607, x607, x650
    slli x608, x284, 1
    srli x650, x284, 31
    or x608, x608, x650
    slli x609, x285, 1
    srli x650, x285, 31
    or x609, x609, x650
    slli x610, x286, 1
    srli x650, x286, 31
    or x610, x610, x650
    slli x611, x287, 1
    srli x650, x287, 31
    or x611, x611, x650
    slli x612, x288, 1
    srli x650, x288, 31
    or x612, x612, x650
    slli x613, x289, 1
    srli x650, x289, 31
    or x613, x613, x650
    slli x614, x290, 1
    srli x650, x290, 31
    or x614, x614, x650
    slli x615, x291, 1
    srli x650, x291, 31
    or x615, x615, x650
    slli x616, x292, 1
    srli x650, x292, 31
    or x616, x616, x650
    slli x617, x293, 1
    srli x650, x293, 31
    or x617, x617, x650
    slli x618, x294, 1
    srli x650, x294, 31
    or x618, x618, x650
    slli x619, x295, 1
    srli x650, x295, 31
    or x619, x619, x650
    slli x620, x296, 1
    srli x650, x296, 31
    or x620, x620, x650
    slli x621, x297, 1
    srli x650, x297, 31
    or x621, x621, x650
    slli x622, x298, 1
    srli x650, x298, 31
    or x622, x622, x650
    slli x623, x299, 1
    srli x650, x299, 31
    or x623, x623, x650
    slli x624, x275, 1
    srli x650, x275, 31
    or x624, x624, x650
    xor x300, x275, x600
    xor x300, x300, x299
    xor x301, x276, x601
    xor x301, x301, x275
    xor x302, x277, x602
    xor x302, x302, x276
    xor x303, x278, x603
    xor x303, x303, x277
    xor x304, x279, x604
    xor x304, x304, x278
    xor x305, x280, x605
    xor x305, x305, x279
    xor x306, x281, x606
    xor x306, x306, x280
    xor x307, x282, x607
    xor x307, x307, x281
    xor x308, x283, x608
    xor x308, x308, x282
    xor x309, x284, x609
    xor x309, x309, x283
    xor x310, x285, x610
    xor x310, x310, x284
    xor x311, x286, x611
    xor x311, x311, x285
    xor x312, x287, x612
    xor x312, x312, x286
    xor x313, x288, x613
    xor x313, x313, x287
    xor x314, x289, x614
    xor x314, x314, x288
    xor x315, x290, x615
    xor x315, x315, x289
    xor x316, x291, x616
    xor x316, x316, x290
    xor x317, x292, x617
    xor x317, x317, x291
    xor x318, x293, x618
    xor x318, x318, x292
    xor x319, x294, x619
    xor x319, x319, x293
    xor x320, x295, x620
    xor x320, x320, x294
    xor x321, x296, x621
    xor x321, x321, x295
    xor x322, x297, x622
    xor x322, x322, x296
    xor x323, x298, x623
    xor x323, x323, x297
    xor x324, x299, x624
    xor x324, x324, x298
    xori x650, x308, -1
    and x651, x650, x309
    xor x325, x307, x651
    xori x650, x309, -1
    and x651, x650, x310
    xor x326, x308, x651
    xori x650, x310, -1
    and x651, x650, x311
    xor x327, x309, x651
    xori x650, x311, -1
    and x651, x650, x312
    xor x328, x310, x651
    xori x650, x312, -1
    and x651, x650, x313
    xor x329, x311, x651
    xori x650, x313, -1
    and x651, x650, x314
    xor x330, x312, x651
    xori x650, x314, -1
    and x651, x650, x315
    xor x331, x313, x651
    xori x650, x315, -1
    and x651, x650, x316
    xor x332, x314, x651
    xori x650, x316, -1
    and x651, x650, x317
    xor x333, x315, x651
    xori x650, x317, -1
    and x651, x650, x318
    xor x334, x316, x651
    xori x650, x318, -1
    and x651, x650, x319
    xor x335, x317, x651
    xori x650, x319, -1
    and x651, x650, x320
    xor x336, x318, x651
    xori x650, x320, -1
    and x651, x650, x321
    xor x337, x319, x651
    xori x650, x321, -1
    and x651, x650, x322
    xor x338, x320, x651
    xori x650, x322, -1
    and x651, x650, x323
    xor x339, x321, x651
    xori x650, x323, -1
    and x651, x650, x324
    xor x340, x322, x651
    xori x650, x324, -1
    and x651, x650, x300
    xor x341, x323, x651
    xori x650, x300, -1
    and x651, x650, x301
    xor x342, x324, x651
    xori x650, x301, -1
    and x651, x650, x302
    xor x343, x300, x651
    xori x650, x302, -1
    and x651, x650, x303
    xor x344, x301, x651
    xori x650, x303, -1
    and x651, x650, x304
    xor x345, x302, x651
    xori x650, x304, -1
    and x651, x650, x305
    xor x346, x303, x651
    xori x650, x305, -1
    and x651, x650, x306
    xor x347, x304, x651
    xori x650, x306, -1
    and x651, x650, x307
    xor x348, x305, x651
    xori x650, x307, -1
    and x651, x650, x308
    xor x349, x306, x651
    li   x700, 0x03030303
    xor  x325, x325, x700

    # ==================================================================
    # ROUND 3  (L = C2 = x325..x349, T = x350..x374, C = x375..x399)
    # ==================================================================
    slli x600, x326, 1
    srli x650, x326, 31
    or x600, x600, x650
    slli x601, x327, 1
    srli x650, x327, 31
    or x601, x601, x650
    slli x602, x328, 1
    srli x650, x328, 31
    or x602, x602, x650
    slli x603, x329, 1
    srli x650, x329, 31
    or x603, x603, x650
    slli x604, x330, 1
    srli x650, x330, 31
    or x604, x604, x650
    slli x605, x331, 1
    srli x650, x331, 31
    or x605, x605, x650
    slli x606, x332, 1
    srli x650, x332, 31
    or x606, x606, x650
    slli x607, x333, 1
    srli x650, x333, 31
    or x607, x607, x650
    slli x608, x334, 1
    srli x650, x334, 31
    or x608, x608, x650
    slli x609, x335, 1
    srli x650, x335, 31
    or x609, x609, x650
    slli x610, x336, 1
    srli x650, x336, 31
    or x610, x610, x650
    slli x611, x337, 1
    srli x650, x337, 31
    or x611, x611, x650
    slli x612, x338, 1
    srli x650, x338, 31
    or x612, x612, x650
    slli x613, x339, 1
    srli x650, x339, 31
    or x613, x613, x650
    slli x614, x340, 1
    srli x650, x340, 31
    or x614, x614, x650
    slli x615, x341, 1
    srli x650, x341, 31
    or x615, x615, x650
    slli x616, x342, 1
    srli x650, x342, 31
    or x616, x616, x650
    slli x617, x343, 1
    srli x650, x343, 31
    or x617, x617, x650
    slli x618, x344, 1
    srli x650, x344, 31
    or x618, x618, x650
    slli x619, x345, 1
    srli x650, x345, 31
    or x619, x619, x650
    slli x620, x346, 1
    srli x650, x346, 31
    or x620, x620, x650
    slli x621, x347, 1
    srli x650, x347, 31
    or x621, x621, x650
    slli x622, x348, 1
    srli x650, x348, 31
    or x622, x622, x650
    slli x623, x349, 1
    srli x650, x349, 31
    or x623, x623, x650
    slli x624, x325, 1
    srli x650, x325, 31
    or x624, x624, x650
    xor x350, x325, x600
    xor x350, x350, x349
    xor x351, x326, x601
    xor x351, x351, x325
    xor x352, x327, x602
    xor x352, x352, x326
    xor x353, x328, x603
    xor x353, x353, x327
    xor x354, x329, x604
    xor x354, x354, x328
    xor x355, x330, x605
    xor x355, x355, x329
    xor x356, x331, x606
    xor x356, x356, x330
    xor x357, x332, x607
    xor x357, x357, x331
    xor x358, x333, x608
    xor x358, x358, x332
    xor x359, x334, x609
    xor x359, x359, x333
    xor x360, x335, x610
    xor x360, x360, x334
    xor x361, x336, x611
    xor x361, x361, x335
    xor x362, x337, x612
    xor x362, x362, x336
    xor x363, x338, x613
    xor x363, x363, x337
    xor x364, x339, x614
    xor x364, x364, x338
    xor x365, x340, x615
    xor x365, x365, x339
    xor x366, x341, x616
    xor x366, x366, x340
    xor x367, x342, x617
    xor x367, x367, x341
    xor x368, x343, x618
    xor x368, x368, x342
    xor x369, x344, x619
    xor x369, x369, x343
    xor x370, x345, x620
    xor x370, x370, x344
    xor x371, x346, x621
    xor x371, x371, x345
    xor x372, x347, x622
    xor x372, x372, x346
    xor x373, x348, x623
    xor x373, x373, x347
    xor x374, x349, x624
    xor x374, x374, x348
    xori x650, x358, -1
    and x651, x650, x359
    xor x375, x357, x651
    xori x650, x359, -1
    and x651, x650, x360
    xor x376, x358, x651
    xori x650, x360, -1
    and x651, x650, x361
    xor x377, x359, x651
    xori x650, x361, -1
    and x651, x650, x362
    xor x378, x360, x651
    xori x650, x362, -1
    and x651, x650, x363
    xor x379, x361, x651
    xori x650, x363, -1
    and x651, x650, x364
    xor x380, x362, x651
    xori x650, x364, -1
    and x651, x650, x365
    xor x381, x363, x651
    xori x650, x365, -1
    and x651, x650, x366
    xor x382, x364, x651
    xori x650, x366, -1
    and x651, x650, x367
    xor x383, x365, x651
    xori x650, x367, -1
    and x651, x650, x368
    xor x384, x366, x651
    xori x650, x368, -1
    and x651, x650, x369
    xor x385, x367, x651
    xori x650, x369, -1
    and x651, x650, x370
    xor x386, x368, x651
    xori x650, x370, -1
    and x651, x650, x371
    xor x387, x369, x651
    xori x650, x371, -1
    and x651, x650, x372
    xor x388, x370, x651
    xori x650, x372, -1
    and x651, x650, x373
    xor x389, x371, x651
    xori x650, x373, -1
    and x651, x650, x374
    xor x390, x372, x651
    xori x650, x374, -1
    and x651, x650, x350
    xor x391, x373, x651
    xori x650, x350, -1
    and x651, x650, x351
    xor x392, x374, x651
    xori x650, x351, -1
    and x651, x650, x352
    xor x393, x350, x651
    xori x650, x352, -1
    and x651, x650, x353
    xor x394, x351, x651
    xori x650, x353, -1
    and x651, x650, x354
    xor x395, x352, x651
    xori x650, x354, -1
    and x651, x650, x355
    xor x396, x353, x651
    xori x650, x355, -1
    and x651, x650, x356
    xor x397, x354, x651
    xori x650, x356, -1
    and x651, x650, x357
    xor x398, x355, x651
    xori x650, x357, -1
    and x651, x650, x358
    xor x399, x356, x651
    li   x700, 0x04040404
    xor  x375, x375, x700

    # ==================================================================
    # ROUND 4  (L = C3 = x375..x399, T = x400..x424, C = x425..x449)
    # ==================================================================
    slli x600, x376, 1
    srli x650, x376, 31
    or x600, x600, x650
    slli x601, x377, 1
    srli x650, x377, 31
    or x601, x601, x650
    slli x602, x378, 1
    srli x650, x378, 31
    or x602, x602, x650
    slli x603, x379, 1
    srli x650, x379, 31
    or x603, x603, x650
    slli x604, x380, 1
    srli x650, x380, 31
    or x604, x604, x650
    slli x605, x381, 1
    srli x650, x381, 31
    or x605, x605, x650
    slli x606, x382, 1
    srli x650, x382, 31
    or x606, x606, x650
    slli x607, x383, 1
    srli x650, x383, 31
    or x607, x607, x650
    slli x608, x384, 1
    srli x650, x384, 31
    or x608, x608, x650
    slli x609, x385, 1
    srli x650, x385, 31
    or x609, x609, x650
    slli x610, x386, 1
    srli x650, x386, 31
    or x610, x610, x650
    slli x611, x387, 1
    srli x650, x387, 31
    or x611, x611, x650
    slli x612, x388, 1
    srli x650, x388, 31
    or x612, x612, x650
    slli x613, x389, 1
    srli x650, x389, 31
    or x613, x613, x650
    slli x614, x390, 1
    srli x650, x390, 31
    or x614, x614, x650
    slli x615, x391, 1
    srli x650, x391, 31
    or x615, x615, x650
    slli x616, x392, 1
    srli x650, x392, 31
    or x616, x616, x650
    slli x617, x393, 1
    srli x650, x393, 31
    or x617, x617, x650
    slli x618, x394, 1
    srli x650, x394, 31
    or x618, x618, x650
    slli x619, x395, 1
    srli x650, x395, 31
    or x619, x619, x650
    slli x620, x396, 1
    srli x650, x396, 31
    or x620, x620, x650
    slli x621, x397, 1
    srli x650, x397, 31
    or x621, x621, x650
    slli x622, x398, 1
    srli x650, x398, 31
    or x622, x622, x650
    slli x623, x399, 1
    srli x650, x399, 31
    or x623, x623, x650
    slli x624, x375, 1
    srli x650, x375, 31
    or x624, x624, x650
    xor x400, x375, x600
    xor x400, x400, x399
    xor x401, x376, x601
    xor x401, x401, x375
    xor x402, x377, x602
    xor x402, x402, x376
    xor x403, x378, x603
    xor x403, x403, x377
    xor x404, x379, x604
    xor x404, x404, x378
    xor x405, x380, x605
    xor x405, x405, x379
    xor x406, x381, x606
    xor x406, x406, x380
    xor x407, x382, x607
    xor x407, x407, x381
    xor x408, x383, x608
    xor x408, x408, x382
    xor x409, x384, x609
    xor x409, x409, x383
    xor x410, x385, x610
    xor x410, x410, x384
    xor x411, x386, x611
    xor x411, x411, x385
    xor x412, x387, x612
    xor x412, x412, x386
    xor x413, x388, x613
    xor x413, x413, x387
    xor x414, x389, x614
    xor x414, x414, x388
    xor x415, x390, x615
    xor x415, x415, x389
    xor x416, x391, x616
    xor x416, x416, x390
    xor x417, x392, x617
    xor x417, x417, x391
    xor x418, x393, x618
    xor x418, x418, x392
    xor x419, x394, x619
    xor x419, x419, x393
    xor x420, x395, x620
    xor x420, x420, x394
    xor x421, x396, x621
    xor x421, x421, x395
    xor x422, x397, x622
    xor x422, x422, x396
    xor x423, x398, x623
    xor x423, x423, x397
    xor x424, x399, x624
    xor x424, x424, x398
    xori x650, x408, -1
    and x651, x650, x409
    xor x425, x407, x651
    xori x650, x409, -1
    and x651, x650, x410
    xor x426, x408, x651
    xori x650, x410, -1
    and x651, x650, x411
    xor x427, x409, x651
    xori x650, x411, -1
    and x651, x650, x412
    xor x428, x410, x651
    xori x650, x412, -1
    and x651, x650, x413
    xor x429, x411, x651
    xori x650, x413, -1
    and x651, x650, x414
    xor x430, x412, x651
    xori x650, x414, -1
    and x651, x650, x415
    xor x431, x413, x651
    xori x650, x415, -1
    and x651, x650, x416
    xor x432, x414, x651
    xori x650, x416, -1
    and x651, x650, x417
    xor x433, x415, x651
    xori x650, x417, -1
    and x651, x650, x418
    xor x434, x416, x651
    xori x650, x418, -1
    and x651, x650, x419
    xor x435, x417, x651
    xori x650, x419, -1
    and x651, x650, x420
    xor x436, x418, x651
    xori x650, x420, -1
    and x651, x650, x421
    xor x437, x419, x651
    xori x650, x421, -1
    and x651, x650, x422
    xor x438, x420, x651
    xori x650, x422, -1
    and x651, x650, x423
    xor x439, x421, x651
    xori x650, x423, -1
    and x651, x650, x424
    xor x440, x422, x651
    xori x650, x424, -1
    and x651, x650, x400
    xor x441, x423, x651
    xori x650, x400, -1
    and x651, x650, x401
    xor x442, x424, x651
    xori x650, x401, -1
    and x651, x650, x402
    xor x443, x400, x651
    xori x650, x402, -1
    and x651, x650, x403
    xor x444, x401, x651
    xori x650, x403, -1
    and x651, x650, x404
    xor x445, x402, x651
    xori x650, x404, -1
    and x651, x650, x405
    xor x446, x403, x651
    xori x650, x405, -1
    and x651, x650, x406
    xor x447, x404, x651
    xori x650, x406, -1
    and x651, x650, x407
    xor x448, x405, x651
    xori x650, x407, -1
    and x651, x650, x408
    xor x449, x406, x651
    li   x700, 0x05050505
    xor  x425, x425, x700

    # ==================================================================
    # ROUND 5  (L = C4 = x425..x449, T = x450..x474, C = x475..x499)
    # ==================================================================
    slli x600, x426, 1
    srli x650, x426, 31
    or x600, x600, x650
    slli x601, x427, 1
    srli x650, x427, 31
    or x601, x601, x650
    slli x602, x428, 1
    srli x650, x428, 31
    or x602, x602, x650
    slli x603, x429, 1
    srli x650, x429, 31
    or x603, x603, x650
    slli x604, x430, 1
    srli x650, x430, 31
    or x604, x604, x650
    slli x605, x431, 1
    srli x650, x431, 31
    or x605, x605, x650
    slli x606, x432, 1
    srli x650, x432, 31
    or x606, x606, x650
    slli x607, x433, 1
    srli x650, x433, 31
    or x607, x607, x650
    slli x608, x434, 1
    srli x650, x434, 31
    or x608, x608, x650
    slli x609, x435, 1
    srli x650, x435, 31
    or x609, x609, x650
    slli x610, x436, 1
    srli x650, x436, 31
    or x610, x610, x650
    slli x611, x437, 1
    srli x650, x437, 31
    or x611, x611, x650
    slli x612, x438, 1
    srli x650, x438, 31
    or x612, x612, x650
    slli x613, x439, 1
    srli x650, x439, 31
    or x613, x613, x650
    slli x614, x440, 1
    srli x650, x440, 31
    or x614, x614, x650
    slli x615, x441, 1
    srli x650, x441, 31
    or x615, x615, x650
    slli x616, x442, 1
    srli x650, x442, 31
    or x616, x616, x650
    slli x617, x443, 1
    srli x650, x443, 31
    or x617, x617, x650
    slli x618, x444, 1
    srli x650, x444, 31
    or x618, x618, x650
    slli x619, x445, 1
    srli x650, x445, 31
    or x619, x619, x650
    slli x620, x446, 1
    srli x650, x446, 31
    or x620, x620, x650
    slli x621, x447, 1
    srli x650, x447, 31
    or x621, x621, x650
    slli x622, x448, 1
    srli x650, x448, 31
    or x622, x622, x650
    slli x623, x449, 1
    srli x650, x449, 31
    or x623, x623, x650
    slli x624, x425, 1
    srli x650, x425, 31
    or x624, x624, x650
    xor x450, x425, x600
    xor x450, x450, x449
    xor x451, x426, x601
    xor x451, x451, x425
    xor x452, x427, x602
    xor x452, x452, x426
    xor x453, x428, x603
    xor x453, x453, x427
    xor x454, x429, x604
    xor x454, x454, x428
    xor x455, x430, x605
    xor x455, x455, x429
    xor x456, x431, x606
    xor x456, x456, x430
    xor x457, x432, x607
    xor x457, x457, x431
    xor x458, x433, x608
    xor x458, x458, x432
    xor x459, x434, x609
    xor x459, x459, x433
    xor x460, x435, x610
    xor x460, x460, x434
    xor x461, x436, x611
    xor x461, x461, x435
    xor x462, x437, x612
    xor x462, x462, x436
    xor x463, x438, x613
    xor x463, x463, x437
    xor x464, x439, x614
    xor x464, x464, x438
    xor x465, x440, x615
    xor x465, x465, x439
    xor x466, x441, x616
    xor x466, x466, x440
    xor x467, x442, x617
    xor x467, x467, x441
    xor x468, x443, x618
    xor x468, x468, x442
    xor x469, x444, x619
    xor x469, x469, x443
    xor x470, x445, x620
    xor x470, x470, x444
    xor x471, x446, x621
    xor x471, x471, x445
    xor x472, x447, x622
    xor x472, x472, x446
    xor x473, x448, x623
    xor x473, x473, x447
    xor x474, x449, x624
    xor x474, x474, x448
    xori x650, x458, -1
    and x651, x650, x459
    xor x475, x457, x651
    xori x650, x459, -1
    and x651, x650, x460
    xor x476, x458, x651
    xori x650, x460, -1
    and x651, x650, x461
    xor x477, x459, x651
    xori x650, x461, -1
    and x651, x650, x462
    xor x478, x460, x651
    xori x650, x462, -1
    and x651, x650, x463
    xor x479, x461, x651
    xori x650, x463, -1
    and x651, x650, x464
    xor x480, x462, x651
    xori x650, x464, -1
    and x651, x650, x465
    xor x481, x463, x651
    xori x650, x465, -1
    and x651, x650, x466
    xor x482, x464, x651
    xori x650, x466, -1
    and x651, x650, x467
    xor x483, x465, x651
    xori x650, x467, -1
    and x651, x650, x468
    xor x484, x466, x651
    xori x650, x468, -1
    and x651, x650, x469
    xor x485, x467, x651
    xori x650, x469, -1
    and x651, x650, x470
    xor x486, x468, x651
    xori x650, x470, -1
    and x651, x650, x471
    xor x487, x469, x651
    xori x650, x471, -1
    and x651, x650, x472
    xor x488, x470, x651
    xori x650, x472, -1
    and x651, x650, x473
    xor x489, x471, x651
    xori x650, x473, -1
    and x651, x650, x474
    xor x490, x472, x651
    xori x650, x474, -1
    and x651, x650, x450
    xor x491, x473, x651
    xori x650, x450, -1
    and x651, x650, x451
    xor x492, x474, x651
    xori x650, x451, -1
    and x651, x650, x452
    xor x493, x450, x651
    xori x650, x452, -1
    and x651, x650, x453
    xor x494, x451, x651
    xori x650, x453, -1
    and x651, x650, x454
    xor x495, x452, x651
    xori x650, x454, -1
    and x651, x650, x455
    xor x496, x453, x651
    xori x650, x455, -1
    and x651, x650, x456
    xor x497, x454, x651
    xori x650, x456, -1
    and x651, x650, x457
    xor x498, x455, x651
    xori x650, x457, -1
    and x651, x650, x458
    xor x499, x456, x651
    li   x700, 0x06060606
    xor  x475, x475, x700

    # ==================================================================
    # ROUND 6  (L = C5 = x475..x499, T = x500..x524, C = x525..x549)
    # ==================================================================
    slli x600, x476, 1
    srli x650, x476, 31
    or x600, x600, x650
    slli x601, x477, 1
    srli x650, x477, 31
    or x601, x601, x650
    slli x602, x478, 1
    srli x650, x478, 31
    or x602, x602, x650
    slli x603, x479, 1
    srli x650, x479, 31
    or x603, x603, x650
    slli x604, x480, 1
    srli x650, x480, 31
    or x604, x604, x650
    slli x605, x481, 1
    srli x650, x481, 31
    or x605, x605, x650
    slli x606, x482, 1
    srli x650, x482, 31
    or x606, x606, x650
    slli x607, x483, 1
    srli x650, x483, 31
    or x607, x607, x650
    slli x608, x484, 1
    srli x650, x484, 31
    or x608, x608, x650
    slli x609, x485, 1
    srli x650, x485, 31
    or x609, x609, x650
    slli x610, x486, 1
    srli x650, x486, 31
    or x610, x610, x650
    slli x611, x487, 1
    srli x650, x487, 31
    or x611, x611, x650
    slli x612, x488, 1
    srli x650, x488, 31
    or x612, x612, x650
    slli x613, x489, 1
    srli x650, x489, 31
    or x613, x613, x650
    slli x614, x490, 1
    srli x650, x490, 31
    or x614, x614, x650
    slli x615, x491, 1
    srli x650, x491, 31
    or x615, x615, x650
    slli x616, x492, 1
    srli x650, x492, 31
    or x616, x616, x650
    slli x617, x493, 1
    srli x650, x493, 31
    or x617, x617, x650
    slli x618, x494, 1
    srli x650, x494, 31
    or x618, x618, x650
    slli x619, x495, 1
    srli x650, x495, 31
    or x619, x619, x650
    slli x620, x496, 1
    srli x650, x496, 31
    or x620, x620, x650
    slli x621, x497, 1
    srli x650, x497, 31
    or x621, x621, x650
    slli x622, x498, 1
    srli x650, x498, 31
    or x622, x622, x650
    slli x623, x499, 1
    srli x650, x499, 31
    or x623, x623, x650
    slli x624, x475, 1
    srli x650, x475, 31
    or x624, x624, x650
    xor x500, x475, x600
    xor x500, x500, x499
    xor x501, x476, x601
    xor x501, x501, x475
    xor x502, x477, x602
    xor x502, x502, x476
    xor x503, x478, x603
    xor x503, x503, x477
    xor x504, x479, x604
    xor x504, x504, x478
    xor x505, x480, x605
    xor x505, x505, x479
    xor x506, x481, x606
    xor x506, x506, x480
    xor x507, x482, x607
    xor x507, x507, x481
    xor x508, x483, x608
    xor x508, x508, x482
    xor x509, x484, x609
    xor x509, x509, x483
    xor x510, x485, x610
    xor x510, x510, x484
    xor x511, x486, x611
    xor x511, x511, x485
    xor x512, x487, x612
    xor x512, x512, x486
    xor x513, x488, x613
    xor x513, x513, x487
    xor x514, x489, x614
    xor x514, x514, x488
    xor x515, x490, x615
    xor x515, x515, x489
    xor x516, x491, x616
    xor x516, x516, x490
    xor x517, x492, x617
    xor x517, x517, x491
    xor x518, x493, x618
    xor x518, x518, x492
    xor x519, x494, x619
    xor x519, x519, x493
    xor x520, x495, x620
    xor x520, x520, x494
    xor x521, x496, x621
    xor x521, x521, x495
    xor x522, x497, x622
    xor x522, x522, x496
    xor x523, x498, x623
    xor x523, x523, x497
    xor x524, x499, x624
    xor x524, x524, x498
    xori x650, x508, -1
    and x651, x650, x509
    xor x525, x507, x651
    xori x650, x509, -1
    and x651, x650, x510
    xor x526, x508, x651
    xori x650, x510, -1
    and x651, x650, x511
    xor x527, x509, x651
    xori x650, x511, -1
    and x651, x650, x512
    xor x528, x510, x651
    xori x650, x512, -1
    and x651, x650, x513
    xor x529, x511, x651
    xori x650, x513, -1
    and x651, x650, x514
    xor x530, x512, x651
    xori x650, x514, -1
    and x651, x650, x515
    xor x531, x513, x651
    xori x650, x515, -1
    and x651, x650, x516
    xor x532, x514, x651
    xori x650, x516, -1
    and x651, x650, x517
    xor x533, x515, x651
    xori x650, x517, -1
    and x651, x650, x518
    xor x534, x516, x651
    xori x650, x518, -1
    and x651, x650, x519
    xor x535, x517, x651
    xori x650, x519, -1
    and x651, x650, x520
    xor x536, x518, x651
    xori x650, x520, -1
    and x651, x650, x521
    xor x537, x519, x651
    xori x650, x521, -1
    and x651, x650, x522
    xor x538, x520, x651
    xori x650, x522, -1
    and x651, x650, x523
    xor x539, x521, x651
    xori x650, x523, -1
    and x651, x650, x524
    xor x540, x522, x651
    xori x650, x524, -1
    and x651, x650, x500
    xor x541, x523, x651
    xori x650, x500, -1
    and x651, x650, x501
    xor x542, x524, x651
    xori x650, x501, -1
    and x651, x650, x502
    xor x543, x500, x651
    xori x650, x502, -1
    and x651, x650, x503
    xor x544, x501, x651
    xori x650, x503, -1
    and x651, x650, x504
    xor x545, x502, x651
    xori x650, x504, -1
    and x651, x650, x505
    xor x546, x503, x651
    xori x650, x505, -1
    and x651, x650, x506
    xor x547, x504, x651
    xori x650, x506, -1
    and x651, x650, x507
    xor x548, x505, x651
    xori x650, x507, -1
    and x651, x650, x508
    xor x549, x506, x651
    li   x700, 0x07070707
    xor  x525, x525, x700

    # ==================================================================
    # ROUND 7  (L = C6 = x525..x549, T = x550..x574, C = x575..x599)
    # ==================================================================
    slli x600, x526, 1
    srli x650, x526, 31
    or x600, x600, x650
    slli x601, x527, 1
    srli x650, x527, 31
    or x601, x601, x650
    slli x602, x528, 1
    srli x650, x528, 31
    or x602, x602, x650
    slli x603, x529, 1
    srli x650, x529, 31
    or x603, x603, x650
    slli x604, x530, 1
    srli x650, x530, 31
    or x604, x604, x650
    slli x605, x531, 1
    srli x650, x531, 31
    or x605, x605, x650
    slli x606, x532, 1
    srli x650, x532, 31
    or x606, x606, x650
    slli x607, x533, 1
    srli x650, x533, 31
    or x607, x607, x650
    slli x608, x534, 1
    srli x650, x534, 31
    or x608, x608, x650
    slli x609, x535, 1
    srli x650, x535, 31
    or x609, x609, x650
    slli x610, x536, 1
    srli x650, x536, 31
    or x610, x610, x650
    slli x611, x537, 1
    srli x650, x537, 31
    or x611, x611, x650
    slli x612, x538, 1
    srli x650, x538, 31
    or x612, x612, x650
    slli x613, x539, 1
    srli x650, x539, 31
    or x613, x613, x650
    slli x614, x540, 1
    srli x650, x540, 31
    or x614, x614, x650
    slli x615, x541, 1
    srli x650, x541, 31
    or x615, x615, x650
    slli x616, x542, 1
    srli x650, x542, 31
    or x616, x616, x650
    slli x617, x543, 1
    srli x650, x543, 31
    or x617, x617, x650
    slli x618, x544, 1
    srli x650, x544, 31
    or x618, x618, x650
    slli x619, x545, 1
    srli x650, x545, 31
    or x619, x619, x650
    slli x620, x546, 1
    srli x650, x546, 31
    or x620, x620, x650
    slli x621, x547, 1
    srli x650, x547, 31
    or x621, x621, x650
    slli x622, x548, 1
    srli x650, x548, 31
    or x622, x622, x650
    slli x623, x549, 1
    srli x650, x549, 31
    or x623, x623, x650
    slli x624, x525, 1
    srli x650, x525, 31
    or x624, x624, x650
    xor x550, x525, x600
    xor x550, x550, x549
    xor x551, x526, x601
    xor x551, x551, x525
    xor x552, x527, x602
    xor x552, x552, x526
    xor x553, x528, x603
    xor x553, x553, x527
    xor x554, x529, x604
    xor x554, x554, x528
    xor x555, x530, x605
    xor x555, x555, x529
    xor x556, x531, x606
    xor x556, x556, x530
    xor x557, x532, x607
    xor x557, x557, x531
    xor x558, x533, x608
    xor x558, x558, x532
    xor x559, x534, x609
    xor x559, x559, x533
    xor x560, x535, x610
    xor x560, x560, x534
    xor x561, x536, x611
    xor x561, x561, x535
    xor x562, x537, x612
    xor x562, x562, x536
    xor x563, x538, x613
    xor x563, x563, x537
    xor x564, x539, x614
    xor x564, x564, x538
    xor x565, x540, x615
    xor x565, x565, x539
    xor x566, x541, x616
    xor x566, x566, x540
    xor x567, x542, x617
    xor x567, x567, x541
    xor x568, x543, x618
    xor x568, x568, x542
    xor x569, x544, x619
    xor x569, x569, x543
    xor x570, x545, x620
    xor x570, x570, x544
    xor x571, x546, x621
    xor x571, x571, x545
    xor x572, x547, x622
    xor x572, x572, x546
    xor x573, x548, x623
    xor x573, x573, x547
    xor x574, x549, x624
    xor x574, x574, x548
    xori x650, x558, -1
    and x651, x650, x559
    xor x575, x557, x651
    xori x650, x559, -1
    and x651, x650, x560
    xor x576, x558, x651
    xori x650, x560, -1
    and x651, x650, x561
    xor x577, x559, x651
    xori x650, x561, -1
    and x651, x650, x562
    xor x578, x560, x651
    xori x650, x562, -1
    and x651, x650, x563
    xor x579, x561, x651
    xori x650, x563, -1
    and x651, x650, x564
    xor x580, x562, x651
    xori x650, x564, -1
    and x651, x650, x565
    xor x581, x563, x651
    xori x650, x565, -1
    and x651, x650, x566
    xor x582, x564, x651
    xori x650, x566, -1
    and x651, x650, x567
    xor x583, x565, x651
    xori x650, x567, -1
    and x651, x650, x568
    xor x584, x566, x651
    xori x650, x568, -1
    and x651, x650, x569
    xor x585, x567, x651
    xori x650, x569, -1
    and x651, x650, x570
    xor x586, x568, x651
    xori x650, x570, -1
    and x651, x650, x571
    xor x587, x569, x651
    xori x650, x571, -1
    and x651, x650, x572
    xor x588, x570, x651
    xori x650, x572, -1
    and x651, x650, x573
    xor x589, x571, x651
    xori x650, x573, -1
    and x651, x650, x574
    xor x590, x572, x651
    xori x650, x574, -1
    and x651, x650, x550
    xor x591, x573, x651
    xori x650, x550, -1
    and x651, x650, x551
    xor x592, x574, x651
    xori x650, x551, -1
    and x651, x650, x552
    xor x593, x550, x651
    xori x650, x552, -1
    and x651, x650, x553
    xor x594, x551, x651
    xori x650, x553, -1
    and x651, x650, x554
    xor x595, x552, x651
    xori x650, x554, -1
    and x651, x650, x555
    xor x596, x553, x651
    xori x650, x555, -1
    and x651, x650, x556
    xor x597, x554, x651
    xori x650, x556, -1
    and x651, x650, x557
    xor x598, x555, x651
    xori x650, x557, -1
    and x651, x650, x558
    xor x599, x556, x651
    li   x700, 0x08080808
    xor  x575, x575, x700

    # ==================================================================
    # FINAL: 25 SWs to write the lanes back to memory.
    # ==================================================================
    sw    x575, 0(x1)
    sw    x576, 4(x1)
    sw    x577, 8(x1)
    sw    x578, 12(x1)
    sw    x579, 16(x1)
    sw    x580, 20(x1)
    sw    x581, 24(x1)
    sw    x582, 28(x1)
    sw    x583, 32(x1)
    sw    x584, 36(x1)
    sw    x585, 40(x1)
    sw    x586, 44(x1)
    sw    x587, 48(x1)
    sw    x588, 52(x1)
    sw    x589, 56(x1)
    sw    x590, 60(x1)
    sw    x591, 64(x1)
    sw    x592, 68(x1)
    sw    x593, 72(x1)
    sw    x594, 76(x1)
    sw    x595, 80(x1)
    sw    x596, 84(x1)
    sw    x597, 88(x1)
    sw    x598, 92(x1)
    sw    x599, 96(x1)

    ebreak
