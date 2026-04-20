# keccak_round_baseline.s
# ----------------------------------------------------------------------
# Simplified Keccak-f-style round, RV32I-style. Operates on 25 lanes of
# 32-bit data living in memory. Behaves AS IF only x1..x31 are usable
# for working values (i.e. no x32+ touched), so each round body has to
# spill and reload almost every lane.
#
# Round body (applied N=8 times):
#   theta : lane[i] ^= rotl(old[(i+1) % 25], 1) ^ old[(i+24) % 25]
#   pi    : new[i]  = old[(i+7) % 25]   (cyclic shuffle, gcd(7,25)=1)
#   chi   : lane[i] ^= (~old[(i+1) % 25]) & old[(i+2) % 25]
#   iota  : lane[0] ^= RC[r]            with RC[r] = (r+1) * 0x01010101
#
# Initial state: lane[i] = (i+1) * 0x01010101  for i = 0..24.
# Final memory at LANES_BASE matches the riscv-x version exactly.
#
# Memory layout (base 0x00010000):
#   0x10000 .. 0x10063 : lane[0..24]   (100 bytes, the 25 working lanes)
#   0x10100 .. 0x10163 : shadow[0..24] (scratch shadow used by theta/chi/pi)
#
# Per-round mem ops (steady state):
#   theta   : 25 LW + 25 SW (shadow copy) + 75 LW + 25 SW (compute) = 150
#   pi      : 25 LW + 25 SW (in-place cyclic permutation)            =  50
#   chi     : 25 LW + 25 SW (shadow copy) + 75 LW + 25 SW (compute) = 150
#   iota    : 1 LW + 1 SW                                            =   2
#   ----------------------------------------------------------------------
#   total   : ~352 mem ops per round  (well above the ~150-300 target;
#             stays in the "spill-bound RV32I" regime by design)
# Across N=8 rounds: ~2.8k mem ops, plus 25 init SWs and 25 final LWs
# (we keep the lanes living in memory so the final store-back is a no-op).
#
# Exit: ebreak after the last round.
# ----------------------------------------------------------------------

# Load code at low addresses so the benchmark's hard-coded data area at
# 0x00010000 doesn't collide with the instruction image (v2 default would).
.image_addr 0
.entry start

start:
    # ---- Base pointers (held in low regs throughout) ----
    lui   x1, 0x10               # x1 = 0x00010000  (LANES_BASE)
    addi  x2, x1, 0x100          # x2 = 0x00010100  (SHADOW_BASE)

    # ---- Initialise lanes: lane[i] = (i+1) * 0x01010101 ----
    # We build each value as (i+1) * 0x01010101 by 4 byte-broadcasts.
    # Since (i+1) fits in a byte (max 25 = 0x19), the constant is
    # simply rep_byte(i+1). We compute it as ((i+1) << 24) | ((i+1) << 16)
    # | ((i+1) << 8) | (i+1).
    addi  x3, x0, 0              # i = 0
    addi  x4, x0, 25
init_loop:
    addi  x5, x3, 1              # b = i+1
    slli  x6, x5, 8              # b << 8
    or    x6, x6, x5             # 2-byte
    slli  x7, x6, 16             # 2-byte << 16
    or    x6, x6, x7             # 4-byte broadcast = (i+1)*0x01010101
    slli  x8, x3, 2              # offset = i*4
    add   x9, x1, x8             # &lane[i]
    sw    x6, 0(x9)              # init store lane[i]
    addi  x3, x3, 1
    bne   x3, x4, init_loop

    # ---- Round counter ----
    addi  x10, x0, 0             # r = 0
    addi  x11, x0, 8             # N = 8

round_loop:
    # ==================================================================
    # THETA: lane[i] ^= rotl(old[(i+1)%25], 1) ^ old[(i+24)%25]
    # We need 'old' to be a snapshot of all 25 lanes, since each output
    # lane depends on neighbours that may already have been overwritten.
    # Step 1: copy lanes -> shadow.
    # ==================================================================
    addi  x12, x0, 0             # j = 0
theta_copy_loop:
    slli  x13, x12, 2            # j*4
    add   x14, x1, x13           # &lane[j]
    add   x15, x2, x13           # &shadow[j]
    lw    x16, 0(x14)            # spill: load lane[j]
    sw    x16, 0(x15)            # spill: store into shadow[j]
    addi  x12, x12, 1
    addi  x17, x0, 25
    bne   x12, x17, theta_copy_loop

    # Step 2: for each i, compute new lane[i] = lane[i] ^ rotl(shadow[(i+1)%25], 1)
    #                                                  ^ shadow[(i+24)%25]
    addi  x12, x0, 0             # i = 0
theta_compute_loop:
    # offsets we need:
    #   off_i     = i*4
    #   off_ip1   = ((i+1) % 25) * 4
    #   off_im1   = ((i+24) % 25) * 4
    addi  x13, x12, 1
    addi  x14, x0, 25
    bne   x13, x14, theta_no_wrap_p1
    addi  x13, x0, 0             # wrap (i+1)==25 -> 0
theta_no_wrap_p1:

    addi  x15, x12, 24
    blt   x15, x14, theta_no_wrap_m1
    sub   x15, x15, x14          # wrap (i+24)>=25 -> -25
theta_no_wrap_m1:

    slli  x16, x12, 2            # off_i
    slli  x17, x13, 2            # off_ip1
    slli  x18, x15, 2            # off_im1

    add   x19, x1, x16           # &lane[i]
    add   x20, x2, x17           # &shadow[(i+1)%25]
    add   x21, x2, x18           # &shadow[(i+24)%25]

    lw    x22, 0(x19)            # reload lane[i]
    lw    x23, 0(x20)            # reload shadow[(i+1)%25]
    lw    x24, 0(x21)            # reload shadow[(i+24)%25]

    # rotl(x23, 1) = (x23 << 1) | (x23 >> 31)
    slli  x25, x23, 1
    srli  x26, x23, 31
    or    x25, x25, x26          # x25 = rotl(shadow[(i+1)%25], 1)

    xor   x22, x22, x25
    xor   x22, x22, x24

    sw    x22, 0(x19)            # store new lane[i]      (spill)
    addi  x12, x12, 1
    bne   x12, x14, theta_compute_loop

    # ==================================================================
    # PI: cyclic shuffle, new[i] = old[(i+7) % 25]. gcd(7,25)=1 so one
    # cycle of length 25. We do it in-place using a 1-register hold.
    # ==================================================================
    # Algorithm: walk one cycle of length 25 (gcd(7,25)=1) starting at 0.
    #   t = lane[0]; p = 0
    #   for step = 1..24:                # 24 inner writes
    #       q = (p + 7) % 25
    #       lane[p] = lane[q]
    #       p = q
    #   lane[p] = t                      # close cycle (the 25th write)
    # After the inner loop, p has advanced 24*7 mod 25 = 18, and the slot
    # whose original source was 0 is exactly lane[18]. We store t there.
    addi  x12, x0, 0             # p = 0
    slli  x13, x12, 2
    add   x14, x1, x13
    lw    x15, 0(x14)            # t = lane[0]      (cycle hold)
    addi  x16, x0, 1             # step counter = 1
    addi  x17, x0, 25            # wrap modulus / loop bound
pi_loop:
    # If step has reached 25, all 24 inner writes are done; close cycle.
    beq   x16, x17, pi_close
    # q = (p + 7) % 25
    addi  x18, x12, 7
    blt   x18, x17, pi_no_wrap
    sub   x18, x18, x17
pi_no_wrap:
    slli  x20, x18, 2
    add   x21, x1, x20
    lw    x22, 0(x21)            # reload source lane[q]
    slli  x23, x12, 2
    add   x24, x1, x23
    sw    x22, 0(x24)            # store into lane[p]    (spill)
    addi  x12, x18, 0            # p = q
    addi  x16, x16, 1
    jal   x0, pi_loop            # always loop back; top check ends it
pi_close:
    slli  x20, x12, 2
    add   x21, x1, x20
    sw    x15, 0(x21)            # close cycle: lane[p] = t  (spill)

    # ==================================================================
    # CHI: lane[i] ^= (~old[(i+1)%25]) & old[(i+2)%25]
    # Snapshot copy lanes -> shadow first so dependencies stay clean.
    # ==================================================================
    addi  x12, x0, 0
    addi  x17, x0, 25
chi_copy_loop:
    slli  x13, x12, 2
    add   x14, x1, x13
    add   x15, x2, x13
    lw    x16, 0(x14)            # spill: load lane[j]
    sw    x16, 0(x15)            # spill: store shadow[j]
    addi  x12, x12, 1
    bne   x12, x17, chi_copy_loop

    addi  x12, x0, 0             # i = 0
chi_compute_loop:
    addi  x13, x12, 1
    bne   x13, x17, chi_no_wrap_p1
    addi  x13, x0, 0
chi_no_wrap_p1:
    addi  x14, x12, 2
    blt   x14, x17, chi_no_wrap_p2
    sub   x14, x14, x17
chi_no_wrap_p2:

    slli  x15, x12, 2            # off_i
    slli  x16, x13, 2            # off_ip1
    slli  x18, x14, 2            # off_ip2

    add   x19, x1, x15           # &lane[i]
    add   x20, x2, x16           # &shadow[(i+1)%25]
    add   x21, x2, x18           # &shadow[(i+2)%25]

    lw    x22, 0(x19)            # reload lane[i]
    lw    x23, 0(x20)            # reload shadow[(i+1)%25]
    lw    x24, 0(x21)            # reload shadow[(i+2)%25]

    xori  x23, x23, -1           # ~shadow[(i+1)%25]
    and   x25, x23, x24          # & shadow[(i+2)%25]
    xor   x22, x22, x25

    sw    x22, 0(x19)            # store new lane[i]    (spill)
    addi  x12, x12, 1
    bne   x12, x17, chi_compute_loop

    # ==================================================================
    # IOTA: lane[0] ^= RC[r], where RC[r] = (r+1) * 0x01010101.
    # ==================================================================
    addi  x26, x10, 1            # b = r+1
    slli  x27, x26, 8
    or    x26, x26, x27
    slli  x27, x26, 16
    or    x26, x26, x27          # rc = (r+1) * 0x01010101
    lw    x28, 0(x1)             # reload lane[0]
    xor   x28, x28, x26
    sw    x28, 0(x1)             # store lane[0] back

    # ---- Round tail ----
    addi  x10, x10, 1
    bne   x10, x11, round_loop

    ebreak
