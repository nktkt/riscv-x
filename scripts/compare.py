#!/usr/bin/env python3
"""Run benchmark pairs through the RISCV-X assembler + simulator and compare.

Default behaviour: assemble and run two pairs --
    keccak_round_baseline.s vs keccak_round_riscvx.s
    dot_product_baseline.s  vs dot_product_riscvx.s
-- parse the simulator stats block, and print one comparison table per pair
plus a summary of mem_ops reduction. Exits non-zero on any failure or if a
RISCV-X variant fails to reduce mem_ops vs. its baseline.

Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Iterable

# ---------------------------------------------------------------------------
# Layout: this file lives at <repo>/scripts/compare.py.
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
ASSEMBLER = os.path.join(REPO_ROOT, "assembler", "rvxas.py")
SIMULATOR = os.path.join(REPO_ROOT, "simulator", "rvxsim.py")
BENCH_DIR = os.path.join(REPO_ROOT, "benchmarks")

# Required keys in the simulator's stats block. Parsing is case-insensitive
# but every one of these MUST be present or we treat the run as malformed.
REQUIRED_KEYS = (
    "cycles",
    "loads",
    "stores",
    "mem_ops",
    "branches",
    "taken",
    "jumps",
    "exit_code",
    "halt",
)

# Metric rows to display in each per-pair table, in order.
DISPLAY_METRICS = ("cycles", "mem_ops", "loads", "stores", "branches", "taken", "jumps")

STATS_HEADER_RE = re.compile(r"^===\s*RISCV-X simulation result\s*===\s*$", re.IGNORECASE)
KV_LINE_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+?)\s*$")


# Default benchmark pairs: (display name, baseline .s, riscvx .s).
DEFAULT_PAIRS = (
    ("keccak_round", "keccak_round_baseline.s", "keccak_round_riscvx.s"),
    ("dot_product",  "dot_product_baseline.s",  "dot_product_riscvx.s"),
)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class RunResult:
    name: str           # display label, e.g. "keccak_round/baseline"
    src: str            # path to .s
    obj: str            # path to .rvxb
    stats: dict         # parsed stats block (str -> str)
    stdout: str         # full simulator stdout (for error reporting)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def die(msg: str, code: int = 1) -> None:
    print(f"compare.py: error: {msg}", file=sys.stderr)
    sys.exit(code)


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run a subprocess, capturing stdout/stderr as text."""
    return subprocess.run(cmd, capture_output=True, text=True)


def assemble(src: str, out_dir: str) -> str:
    """Assemble src -> out_dir/<basename>.rvxb, return the .rvxb path."""
    base = os.path.splitext(os.path.basename(src))[0]
    obj = os.path.join(out_dir, base + ".rvxb")
    cp = run_cmd(["python3", ASSEMBLER, src, "-o", obj])
    if cp.returncode != 0:
        sys.stderr.write(cp.stdout)
        sys.stderr.write(cp.stderr)
        die(f"assembling {src} failed (exit {cp.returncode})")
    if not os.path.isfile(obj):
        die(f"assembler reported success but {obj} does not exist")
    return obj


def simulate(obj: str) -> tuple[dict, str]:
    """Run obj under rvxsim.py, return (parsed stats dict, full stdout)."""
    cp = run_cmd(["python3", SIMULATOR, obj])
    if cp.returncode != 0:
        sys.stderr.write(cp.stdout)
        sys.stderr.write(cp.stderr)
        die(f"simulator exited non-zero ({cp.returncode}) on {obj}")
    stats = parse_stats(cp.stdout)
    return stats, cp.stdout


def parse_stats(text: str) -> dict:
    """Find the '=== RISCV-X simulation result ===' block and parse key:value
    lines into a dict. Keys are lowercased. Tolerant of extra whitespace."""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if STATS_HEADER_RE.match(line):
            start = i + 1
            break
    if start is None:
        die("simulator output is missing the '=== RISCV-X simulation result ===' header\n"
            f"--- captured stdout ---\n{text}")
    stats: dict = {}
    for line in lines[start:]:
        if not line.strip():
            continue
        if line.startswith("==="):  # next section
            break
        m = KV_LINE_RE.match(line)
        if m:
            stats[m.group(1).lower()] = m.group(2).strip()
    missing = [k for k in REQUIRED_KEYS if k not in stats]
    if missing:
        die(f"simulator stats block missing required keys: {missing}\n"
            f"--- captured stdout ---\n{text}")
    return stats


def to_int(stats: dict, key: str) -> int:
    """Parse an integer metric, allowing decimal or 0x-prefixed hex."""
    raw = stats[key].strip()
    try:
        if raw.lower().startswith("0x"):
            return int(raw, 16)
        return int(raw)
    except ValueError:
        die(f"could not parse '{key}' as integer (got {raw!r})")


def check_clean_halt(label: str, stats: dict, stdout: str) -> None:
    """Enforce: halt is EBREAK, legacy ECALL with exit_code 0, or EXIT."""
    halt_raw = stats["halt"].strip()
    halt = halt_raw.upper()
    exit_code = to_int(stats, "exit_code")
    # Acceptable halt strings:
    #   "EBREAK"
    #   "ECALL with exit code N"
    #   "EXIT code N"
    halt_kind = halt.split()[0] if halt else ""
    if halt_kind not in ("EBREAK", "ECALL", "EXIT"):
        die(f"{label}: unexpected halt cause {halt_raw!r}\n--- captured stdout ---\n{stdout}")
    if exit_code != 0:
        die(f"{label}: non-zero exit_code={exit_code} (halt={halt_raw})\n"
            f"--- captured stdout ---\n{stdout}")


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def fmt_delta(base: int, rvx: int) -> tuple[str, str]:
    delta = rvx - base
    if base == 0:
        pct = "n/a" if delta == 0 else "+inf%"
    else:
        pct = f"{(delta / base) * 100:+.2f}%"
    return f"{delta:+d}", pct


def print_pair_table(name: str, base: RunResult, rvx: RunResult) -> None:
    print(f"=== {name} (baseline vs riscvx) ===")
    header = f"{'metric':<12} {'baseline':>10} {'riscvx':>10} {'delta':>8} {'pct':>10}"
    print(header)
    for metric in DISPLAY_METRICS:
        b = to_int(base.stats, metric)
        r = to_int(rvx.stats, metric)
        d_str, p_str = fmt_delta(b, r)
        print(f"{metric:<12} {b:>10d} {r:>10d} {d_str:>8} {p_str:>10}")
    print()


def print_summary(rows: list[tuple[str, int, int]]) -> None:
    """rows = [(name, baseline_mem_ops, riscvx_mem_ops), ...]"""
    print("=== summary: mem_ops reduction ===")
    print(f"{'benchmark':<20} {'baseline':>10} {'riscvx':>10} {'delta':>8} {'pct':>10}")
    for name, b, r in rows:
        d_str, p_str = fmt_delta(b, r)
        print(f"{name:<20} {b:>10d} {r:>10d} {d_str:>8} {p_str:>10}")
    print()


# ---------------------------------------------------------------------------
# Pair execution
# ---------------------------------------------------------------------------
def run_pair(name: str, baseline_src: str, riscvx_src: str, out_dir: str) -> tuple[RunResult, RunResult]:
    for src in (baseline_src, riscvx_src):
        if not os.path.isfile(src):
            die(f"benchmark source not found: {src}")

    base_obj = assemble(baseline_src, out_dir)
    rvx_obj = assemble(riscvx_src, out_dir)

    base_stats, base_out = simulate(base_obj)
    rvx_stats,  rvx_out  = simulate(rvx_obj)

    base = RunResult(f"{name}/baseline", baseline_src, base_obj, base_stats, base_out)
    rvx  = RunResult(f"{name}/riscvx",   riscvx_src,   rvx_obj,  rvx_stats,  rvx_out)

    check_clean_halt(base.name, base.stats, base.stdout)
    check_clean_halt(rvx.name,  rvx.stats,  rvx.stdout)
    return base, rvx


def select_pairs(filter_name: str | None) -> Iterable[tuple[str, str, str]]:
    if filter_name is None:
        return DEFAULT_PAIRS
    matched = [p for p in DEFAULT_PAIRS if filter_name in p[0]]
    if not matched:
        die(f"--bench {filter_name!r} matched no benchmark pair "
            f"(known: {[p[0] for p in DEFAULT_PAIRS]})")
    return matched


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Compare RISCV-X benchmark pairs.")
    ap.add_argument("--bench", default=None,
                    help="run only the pair whose name contains this substring "
                         "(e.g. 'keccak' or 'dot')")
    ap.add_argument("--keep-tmp", action="store_true",
                    help="preserve assembled .rvxb files (printed at end)")
    args = ap.parse_args(argv)

    for tool in (ASSEMBLER, SIMULATOR):
        if not os.path.isfile(tool):
            die(f"required tool not found: {tool}")

    pairs = list(select_pairs(args.bench))
    pair_paths = [
        (name,
         os.path.join(BENCH_DIR, base_name),
         os.path.join(BENCH_DIR, rvx_name))
        for (name, base_name, rvx_name) in pairs
    ]

    if args.keep_tmp:
        out_dir = tempfile.mkdtemp(prefix="rvx-compare-")
        cleanup = False
    else:
        tmp = tempfile.TemporaryDirectory(prefix="rvx-compare-")
        out_dir = tmp.name
        cleanup = True  # tmp.cleanup() runs when tmp goes out of scope

    summary_rows: list[tuple[str, int, int]] = []
    regressions: list[str] = []
    try:
        for name, base_src, rvx_src in pair_paths:
            base, rvx = run_pair(name, base_src, rvx_src, out_dir)
            print_pair_table(name, base, rvx)
            b_mem = to_int(base.stats, "mem_ops")
            r_mem = to_int(rvx.stats,  "mem_ops")
            summary_rows.append((name, b_mem, r_mem))
            if r_mem >= b_mem:
                regressions.append(
                    f"{name}: riscvx mem_ops ({r_mem}) did not improve on baseline ({b_mem})")
        print_summary(summary_rows)

        if args.keep_tmp:
            print(f"(kept assembled objects in {out_dir})")

        if regressions:
            for r in regressions:
                print(f"REGRESSION: {r}", file=sys.stderr)
            return 2
        return 0
    finally:
        if cleanup:
            tmp.cleanup()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
