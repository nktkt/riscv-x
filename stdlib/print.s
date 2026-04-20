# stdlib/print.s
# ----------------------------------------------------------------------
# RISCV-X standard library: tiny print / memory helpers.
#
# Calling convention (informal, per docs/ISA-SPEC.md §6):
#   * Arguments in x10, x11, x12, ...
#   * Return value in x10.
#   * Return address in x1 (set by `call label`).
#   * Return via `ret` (= jalr x0, x1, 0).
#   * All registers are caller-saved. Callees trash x100+ freely
#     without saving/restoring. Callers must assume x1, x10..x17,
#     and x100..x127 are clobbered across any call.
#
# This file is designed to be **concatenated** with a user program
# by scripts/rvx-run. Mark programs that need it with the line:
#   # USES: stdlib/print.s
# as the first source line. The runner will prepend this file to the
# user source before invoking the assembler.
#
# Labels exported:
#   print_char, print_newline, print_int, print_uint, print_hex,
#   print_str, strlen, memcpy, memset, exit
#
# This file assumes the caller sets .image_addr / .entry / .data.
# It emits only .text code, so it can live at the top of the image
# with the user's `.entry main` pointing past it.
# ----------------------------------------------------------------------

.text

# ----------------------------------------------------------------------
# print_char(byte in x10)
#   Writes the low byte of x10 to stdout via syscall 11.
# ----------------------------------------------------------------------
print_char:
    addi  x17, x0, 11
    ecall
    ret

# ----------------------------------------------------------------------
# print_newline()
#   Writes '\n' to stdout.
# ----------------------------------------------------------------------
print_newline:
    addi  x10, x0, 10           # '\n'
    addi  x17, x0, 11
    ecall
    ret

# ----------------------------------------------------------------------
# print_int(int32 in x10)
#   Writes signed decimal of x10 (no newline) via syscall 1.
# ----------------------------------------------------------------------
print_int:
    addi  x17, x0, 1
    ecall
    ret

# ----------------------------------------------------------------------
# print_uint(uint32 in x10)
#   Writes unsigned decimal of x10 (no newline) via syscall 2.
# ----------------------------------------------------------------------
print_uint:
    addi  x17, x0, 2
    ecall
    ret

# ----------------------------------------------------------------------
# print_hex(uint32 in x10)
#   Writes x10 as 8 hex digits (no 0x prefix, no newline).
#   Iterates from the most-significant nibble to the least-significant.
#   Scratch: x100 (value), x101 (shift), x102 (nibble), x103 (temp),
#            x104 (i). Does not call any other function, so x1 is
#            preserved naturally and needs no save/restore.
# ----------------------------------------------------------------------
print_hex:
    addi  x100, x10, 0          # value
    addi  x104, x0, 7           # i = 7 (nibble index, high first)
print_hex_loop:
    slli  x101, x104, 2         # shift = i * 4
    srl   x102, x100, x101      # nibble = (value >> shift)
    andi  x102, x102, 0xF       # nibble &= 0xF
    # Convert nibble to ASCII: 0..9 -> '0'+n, 10..15 -> 'a'+n-10
    addi  x103, x0, 10
    blt   x102, x103, print_hex_digit
    addi  x102, x102, 39        # 'a' - '0' - 10 = 97 - 48 - 10 = 39
print_hex_digit:
    addi  x102, x102, 48        # + '0'
    addi  x10, x102, 0
    addi  x17, x0, 11
    ecall
    addi  x104, x104, -1
    bgez  x104, print_hex_loop
    ret

# ----------------------------------------------------------------------
# strlen(char* in x10) -> length in x10
#   Walks memory until the NUL byte. Uses x11 as scratch.
# ----------------------------------------------------------------------
strlen:
    addi  x11, x10, 0           # cursor = start
strlen_loop:
    lbu   x12, 0(x11)
    beq   x12, x0, strlen_done
    addi  x11, x11, 1
    jal   x0, strlen_loop
strlen_done:
    sub   x10, x11, x10         # length = cursor - start
    ret

# ----------------------------------------------------------------------
# print_str(char* in x10)
#   Prints a NUL-terminated string to stdout.
#   Computes length by walking memory, then issues a single write(1,...)
#   syscall for the payload.
#   Scratch: x100 (addr), x101 (cursor), x102 (byte), x103 (saved ra).
# ----------------------------------------------------------------------
print_str:
    addi  x100, x10, 0          # save addr
    addi  x101, x100, 0         # cursor = addr
print_str_scan:
    lbu   x102, 0(x101)
    beq   x102, x0, print_str_emit
    addi  x101, x101, 1
    jal   x0, print_str_scan
print_str_emit:
    # Issue one write(fd=1, addr=x100, len=cursor-addr) syscall.
    addi  x10, x0, 1            # fd = stdout
    addi  x11, x100, 0          # addr
    sub   x12, x101, x100       # length
    addi  x17, x0, 64           # syscall = write
    ecall
    addi  x10, x100, 0          # return original addr (idempotent)
    ret

# ----------------------------------------------------------------------
# memcpy(dst in x10, src in x11, n in x12) -> dst in x10
#   Byte copy, forward. Safe for non-overlapping buffers.
#   Scratch: x100..x103.
# ----------------------------------------------------------------------
memcpy:
    addi  x100, x10, 0          # dst cursor
    addi  x101, x11, 0          # src cursor
    addi  x102, x12, 0          # remaining
memcpy_loop:
    beq   x102, x0, memcpy_done
    lbu   x103, 0(x101)
    sb    x103, 0(x100)
    addi  x100, x100, 1
    addi  x101, x101, 1
    addi  x102, x102, -1
    jal   x0, memcpy_loop
memcpy_done:
    ret

# ----------------------------------------------------------------------
# memset(dst in x10, value in x11, n in x12) -> dst in x10
#   Fill n bytes starting at dst with the low byte of value.
#   Scratch: x100..x102.
# ----------------------------------------------------------------------
memset:
    addi  x100, x10, 0          # dst cursor
    andi  x101, x11, 0xFF       # clamp value to a byte
    addi  x102, x12, 0          # remaining
memset_loop:
    beq   x102, x0, memset_done
    sb    x101, 0(x100)
    addi  x100, x100, 1
    addi  x102, x102, -1
    jal   x0, memset_loop
memset_done:
    ret

# ----------------------------------------------------------------------
# exit(code in x10)
#   Halts the simulator with the given exit code via syscall 93.
#   Does not return.
# ----------------------------------------------------------------------
exit:
    addi  x17, x0, 93
    ecall
    # unreachable
    ebreak
