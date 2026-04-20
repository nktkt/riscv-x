# USES: stdlib/print.s
# ----------------------------------------------------------------------
# bubblesort.s — bubble-sort an 8-element int32 array in memory and
# print the sorted result on a single space-separated line.
#
# Demonstrates:
#   * .data .word (8 hardcoded u32 values)
#   * la to load a data label address
#   * lw / sw with a base+offset cursor
#   * pure in-place bubble sort (no MUL/DIV needed)
#   * mixed printing: print_int with explicit space separators
#
# Input (hardcoded in .data, read left to right):
#   [29, 10, 14, 37, 13, 28, 5, 41]
#
# Expected stdout (one line):
#   5 10 13 14 28 29 37 41
#
# Exit code: 0
#
# Memory layout:
#   array : 8 contiguous u32 little-endian values, total 32 bytes.
# ----------------------------------------------------------------------

.image_addr 0
.entry main

.text
main:
    la    x200, array           # base pointer to array[0]
    addi  x201, x0, 8           # n = 8
    addi  x202, x0, 7           # outer limit = n - 1 = 7

    # Outer pass counter i in x203, runs 0..n-2 inclusive.
    addi  x203, x0, 0

outer_loop:
    # inner_limit = (n - 1) - i, but rather than recomputing each pass
    # we just always scan the full prefix — bubble sort is O(n^2)
    # anyway and 8 elements is trivial. We use a fresh j in x204.
    addi  x204, x0, 0           # j = 0

inner_loop:
    # cursor_a = base + j*4, cursor_b = base + (j+1)*4
    slli  x205, x204, 2
    add   x206, x200, x205      # &array[j]
    addi  x207, x206, 4         # &array[j+1]
    lw    x208, 0(x206)         # a = array[j]
    lw    x209, 0(x207)         # b = array[j+1]
    # Ascending sort: swap when a > b, i.e. when b < a (signed).
    bge   x209, x208, after_swap
    # b < a -> swap
    sw    x209, 0(x206)         # array[j]   = b
    sw    x208, 0(x207)         # array[j+1] = a
after_swap:
    addi  x204, x204, 1
    bne   x204, x202, inner_loop

    addi  x203, x203, 1
    bne   x203, x202, outer_loop

    # ---- Print the sorted array, space-separated, with newline ----
    addi  x210, x0, 0           # k = 0

print_loop:
    slli  x211, x210, 2
    add   x212, x200, x211
    lw    x10, 0(x212)
    call  print_int
    addi  x213, x210, 1
    beq   x213, x201, print_done   # if next index == n, no separator
    addi  x10, x0, 32              # ' '
    call  print_char
print_done:
    addi  x210, x210, 1
    bne   x210, x201, print_loop

    call  print_newline

    addi  x10, x0, 0
    call  exit

.data
array:
    .word 29, 10, 14, 37, 13, 28, 5, 41
