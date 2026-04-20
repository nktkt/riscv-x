# RISCV-X stdlib (v2)

A small set of reusable assembly helpers — printing, string length,
memcpy/memset, and a clean `exit`. Implemented in `print.s`.

## Linkage model

There is no linker yet. `stdlib/print.s` is intended to be **textually
prepended** to a user `.s` file before invoking the assembler. This is
what `scripts/rvx-run` does automatically: when an example's first
non-empty source line is

```
# USES: stdlib/print.s
```

`rvx-run` concatenates `stdlib/print.s` onto the front of the user
file in a temp file, and assembles the result.

If you want to assemble manually:

```
cat stdlib/print.s examples/hello.s > /tmp/combined.s
python3 assembler/rvxas.py /tmp/combined.s -o /tmp/hello.rvxb
python3 simulator/rvxsim.py /tmp/hello.rvxb
```

The stdlib emits only `.text` instructions. Each user program supplies
its own `.image_addr`, `.entry main`, and any `.data` it needs. Because
the user sets `.entry main`, the stdlib code lives at the start of the
image but is never entered as a fall-through — only via `call`.

## Calling convention

* Arguments in `x10`, `x11`, `x12`, …
* Return value in `x10`.
* Return address in `x1` (set by `call`).
* Return via `ret` (= `jalr x0, x1, 0`).
* All registers are caller-saved. Stdlib functions trash `x100..x127`
  freely. Callers must spill anything they want preserved across a call
  to registers outside that range (e.g. `x200+`) before calling.

## Exported labels

| Symbol         | Inputs                              | Output / Effect                                  |
|----------------|-------------------------------------|--------------------------------------------------|
| `print_char`   | `x10` = byte                        | writes low byte to stdout                        |
| `print_newline`| —                                   | writes `'\n'`                                    |
| `print_int`    | `x10` = int32                       | writes signed decimal, no newline                |
| `print_uint`   | `x10` = uint32                      | writes unsigned decimal, no newline              |
| `print_hex`    | `x10` = uint32                      | writes 8 hex digits (no `0x`), no newline        |
| `print_str`    | `x10` = ptr to NUL-terminated str   | writes the string via one `write(1, …)` syscall  |
| `strlen`       | `x10` = ptr                         | returns length (excl. NUL) in `x10`              |
| `memcpy`       | `x10`=dst, `x11`=src, `x12`=n       | byte copy forward; returns dst                   |
| `memset`       | `x10`=dst, `x11`=val, `x12`=n       | fills with low byte of val; returns dst          |
| `exit`         | `x10` = code                        | halts simulator via syscall 93; never returns    |
