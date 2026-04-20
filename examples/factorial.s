# USES: stdlib/print.s
# ----------------------------------------------------------------------
# factorial.s — compute N! and print "N! = R" for hardcoded N=10.
#
# Demonstrates:
#   * RV32M MUL instruction (the actual hardware multiplier).
#   * Iterative loop multiplying x200 *= i for i = 2..N.
#   * Constant strings in .data + print_str.
#
# Expected stdout (one line):
#   10! = 3628800
#
# Exit code: 0
#
# Memory layout:
#   greet     : ASCII "10! = "    (no NUL; printed via print_str using
#                                  a separate NUL-terminated copy below)
#   greet_str : NUL-terminated   "10! = "
# ----------------------------------------------------------------------

.image_addr 0
.entry main

.text
main:
    # Print the "10! = " prefix.
    la    x10, prefix_str
    call  print_str

    # Compute 10! iteratively. Hold the running product in x200
    # (chosen >= x128 so it never aliases stdlib scratch x100..x105).
    addi  x200, x0, 1           # acc = 1
    addi  x201, x0, 2           # i = 2
    addi  x202, x0, 11          # limit = N+1 = 11

fact_loop:
    mul   x200, x200, x201      # acc *= i  (RV32M MUL)
    addi  x201, x201, 1         # i += 1
    bne   x201, x202, fact_loop

    # Print the result and a newline.
    addi  x10, x200, 0
    call  print_int
    call  print_newline

    addi  x10, x0, 0
    call  exit

.data
prefix_str:
    .string "10! = "
