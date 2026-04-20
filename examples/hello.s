# USES: stdlib/print.s
# ----------------------------------------------------------------------
# hello.s — the traditional "Hello, World" for RISCV-X.
#
# Demonstrates:
#   * .data .string + la (load address of a data label)
#   * print_str (NUL-terminated string -> single write syscall)
#   * print_newline + exit stdlib helpers
#
# Expected stdout:
#   Hello, RISCV-X!
#
# Exit code: 0
# Memory layout:
#   The .data section contains exactly one NUL-terminated string.
#   Its absolute address is resolved by `la` at assembly time.
# ----------------------------------------------------------------------

.image_addr 0
.entry main

.text
main:
    la    x10, greeting
    call  print_str
    call  print_newline
    addi  x10, x0, 0            # exit code 0
    call  exit

.data
greeting:
    .string "Hello, RISCV-X!"
