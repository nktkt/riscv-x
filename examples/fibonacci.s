# USES: stdlib/print.s
# ----------------------------------------------------------------------
# fibonacci.s — print F(0) through F(20), one per line.
#
# Demonstrates:
#   * Loops + per-iteration function calls (print_int, print_newline).
#   * Simple iterative recurrence: a, b = b, a+b.
#   * No .data or RV32M needed — just ADD and the stdlib.
#
# Expected stdout (21 lines):
#   0
#   1
#   1
#   2
#   ...
#   F(20) = 6765
#
# Exit code: 0
# ----------------------------------------------------------------------

.image_addr 0
.entry main

.text
main:
    # Use x200..x203 for loop state so they do not alias stdlib scratch
    # (x100..x105) that each call trashes.
    addi  x200, x0, 0           # a = F(0) = 0
    addi  x201, x0, 1           # b = F(1) = 1
    addi  x202, x0, 0           # i = 0
    addi  x203, x0, 21          # count = 21 (print F(0)..F(20) inclusive)

fib_loop:
    addi  x10, x200, 0          # arg = a (current Fibonacci number)
    call  print_int
    call  print_newline

    add   x204, x200, x201      # next = a + b
    addi  x200, x201, 0         # a = b
    addi  x201, x204, 0         # b = next
    addi  x202, x202, 1         # i += 1
    bne   x202, x203, fib_loop

    addi  x10, x0, 0
    call  exit
