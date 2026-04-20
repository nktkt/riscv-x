# RISCV-X examples

Five small self-contained programs that exercise the v2 toolchain.

Run any of them with:

```
scripts/rvx-run examples/<name>.s            # clean stdout, stats to stderr
scripts/rvx-run examples/<name>.s --stats    # stats appended to stdout
```

Each example begins with `# USES: stdlib/print.s`, so `rvx-run`
prepends the stdlib module before assembling. See `stdlib/README.md`.

## hello.s

Demonstrates `.data .string`, `la`, `print_str`, `print_newline`, `exit`.

Expected stdout:
```
Hello, RISCV-X!
```

## fibonacci.s

Iterative Fibonacci recurrence (just ADD, no MUL). Demonstrates loops
and per-iteration calls into the stdlib.

Expected stdout (21 lines, F(0) through F(20)):
```
0
1
1
2
3
5
8
13
21
34
55
89
144
233
377
610
987
1597
2584
4181
6765
```

## factorial.s

Computes 10! = 3628800 with the RV32M `mul` instruction and prints a
labelled result. Demonstrates `mul`, `.string`, and mixed printing.

Expected stdout:
```
10! = 3628800
```

## bubblesort.s

Bubble-sorts an 8-element int32 array hardcoded in `.data`, then prints
the sorted values space-separated. Demonstrates `lw`/`sw` against a
data-label base pointer and signed compare-and-branch.

Input: `[29, 10, 14, 37, 13, 28, 5, 41]`

Expected stdout:
```
5 10 13 14 28 29 37 41
```

## primes.s

Trial-division sieve printing all primes <= 100. Demonstrates RV32M
`rem` for divisibility tests and nested loops with early exit.

Expected stdout:
```
2 3 5 7 11 13 17 19 23 29 31 37 41 43 47 53 59 61 67 71 73 79 83 89 97
```
