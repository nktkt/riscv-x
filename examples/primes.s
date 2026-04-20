# USES: stdlib/print.s
# ----------------------------------------------------------------------
# primes.s — print all primes <= 100, space-separated, with newline.
#
# Demonstrates:
#   * RV32M REM (signed remainder) for trial division.
#   * Nested loops with early exit.
#   * Mixing print_int with print_char(' ') and print_newline.
#
# Algorithm: for each n in 2..100, trial-divide n by d = 2..n-1; if
# any remainder is 0 it is composite. (Square-root pruning would be
# faster but the goal is to exercise REM, not optimise.)
#
# Expected stdout (one line):
#   2 3 5 7 11 13 17 19 23 29 31 37 41 43 47 53 59 61 67 71 73 79 83 89 97
#
# Exit code: 0
# ----------------------------------------------------------------------

.image_addr 0
.entry main

.text
main:
    addi  x200, x0, 2           # n = 2 (current candidate)
    addi  x201, x0, 101         # limit = 101 (exclusive upper bound)
    addi  x202, x0, 0           # printed_any = 0 (controls space prefix)

n_loop:
    # Test n: try divisors d = 2..n-1; if any divides, composite.
    addi  x203, x0, 2           # d = 2
trial_loop:
    bge   x203, x200, is_prime  # d >= n -> we ran out of divisors -> prime
    rem   x204, x200, x203      # r = n % d  (signed; n,d > 0 so safe)
    beq   x204, x0, not_prime   # r == 0 -> composite
    addi  x203, x203, 1
    jal   x0, trial_loop

is_prime:
    # Print separator if needed.
    beq   x202, x0, skip_space
    addi  x10, x0, 32           # ' '
    call  print_char
skip_space:
    addi  x10, x200, 0
    call  print_int
    addi  x202, x0, 1           # printed_any = 1

not_prime:
    addi  x200, x200, 1
    bne   x200, x201, n_loop

    call  print_newline
    addi  x10, x0, 0
    call  exit
