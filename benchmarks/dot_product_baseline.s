# dot_product_baseline.s
# ----------------------------------------------------------------------
# 64-element dot product, RV32I-style (only x1..x31 used as working
# registers). Computes sum = K * sum_{i=0..63} a[i] * b[i] by running
# the dot product K=8 times and accumulating into a grand total.
#
# Input data is initialised inline at start:
#   a[i] = i + 1      (1, 2, ..., 64)
#   b[i] = 3          (constant)
# Per-pass result: 3 * (1+2+...+64) = 3 * 2080 = 6240 = 0x1860
# Final grand total (8 passes): 8 * 6240 = 49920 = 0xC300
#
# RV32I has no MUL, so a*b is computed by a 32-iteration shift-and-add
# inner loop. Because only x1..x31 are available, the 128 input values
# cannot stay register-resident across outer passes — each of the K=8
# passes re-LWs all 128 inputs.
#
# Kernel mem ops: 128 LW * 8 passes = 1024 LW + 1 final SW.
# Including init: 1024 LW + 129 SW.
#
# Memory layout (base 0x00010000):
#   0x10000 .. 0x100FF : a[0..63]    (256 bytes)
#   0x10100 .. 0x101FF : b[0..63]    (256 bytes)
#   0x10200            : grand total (4 bytes)
#
# Exit: ebreak after grand total is stored.
# ----------------------------------------------------------------------

# Load code at low addresses so the benchmark's hard-coded data area at
# 0x00010000 doesn't collide with the instruction image (v2 default would).
.image_addr 0
.entry start

start:
    # ---- Set up base pointers ----
    lui   x1, 0x10               # x1 = 0x00010000  (a[] base)
    addi  x2, x1, 0x100          # x2 = 0x00010100  (b[] base; +256)
    addi  x3, x1, 0x200          # x3 = 0x00010200  (sum address)

    # ---- Initialise a[i] = i+1 for i=0..63 ----
    addi  x4, x0, 0              # i = 0
    addi  x5, x0, 64             # n = 64
init_a_loop:
    addi  x6, x4, 1              # value = i+1
    slli  x7, x4, 2              # offset = i*4
    add   x8, x1, x7             # &a[i]
    sw    x6, 0(x8)              # a[i] = i+1     (init store)
    addi  x4, x4, 1
    bne   x4, x5, init_a_loop

    # ---- Initialise b[i] = 3 for i=0..63 ----
    addi  x4, x0, 0
    addi  x9, x0, 3              # constant 3
init_b_loop:
    slli  x7, x4, 2
    add   x8, x2, x7             # &b[i]
    sw    x9, 0(x8)              # b[i] = 3       (init store)
    addi  x4, x4, 1
    bne   x4, x5, init_b_loop

    # ---- Outer pass loop setup ----
    # x24 = pass counter k
    # x25 = K = 8
    # x26 = grand total (accumulated across passes)
    addi  x24, x0, 0
    addi  x25, x0, 8
    addi  x26, x0, 0

pass_loop:
    # ---- Dot product main loop (per pass) ----
    # x10 = sum (per-pass accumulator, reset each pass)
    # x11 = i
    # x12 = n = 64
    addi  x10, x0, 0
    addi  x11, x0, 0
    addi  x12, x0, 64

dot_loop:
    slli  x13, x11, 2            # offset = i*4
    add   x14, x1, x13           # &a[i]
    add   x15, x2, x13           # &b[i]
    lw    x16, 0(x14)            # reload a[i] from memory
    lw    x17, 0(x15)            # reload b[i] from memory

    # ---- Inline shift-and-add multiply: x18 = x16 * x17 ----
    # Standard 32-bit unsigned multiply. Operands fit in registers; no
    # spills needed inside the inner loop.
    addi  x18, x0, 0             # product = 0
    addi  x19, x0, 0             # bit index k = 0
    addi  x20, x0, 32            # max bits
    # Use x21 as a working copy of multiplier (x17), shifted right each step.
    addi  x21, x17, 0            # x21 = b[i]
mul_loop:
    andi  x22, x21, 1            # low bit of multiplier
    beq   x22, x0, mul_skip      # if 0, no add this iteration
    sll   x23, x16, x19          # x23 = a[i] << k
    add   x18, x18, x23          # product += a[i] << k
mul_skip:
    srli  x21, x21, 1            # multiplier >>= 1
    addi  x19, x19, 1            # k++
    bne   x19, x20, mul_loop

    # ---- Accumulate ----
    add   x10, x10, x18          # sum += product

    # ---- Loop tail ----
    addi  x11, x11, 1
    bne   x11, x12, dot_loop

    # ---- Add this pass's sum to the grand total ----
    add   x26, x26, x10
    addi  x24, x24, 1
    bne   x24, x25, pass_loop

    # ---- Store final grand total (single SW for the result) ----
    sw    x26, 0(x3)             # mem[0x10200] = grand total

    ebreak
