#!/usr/bin/env python3
"""
RISCV-X simulator (ISA v2).

Implements the ISA defined in ../docs/ISA-SPEC.md: RV32I + RV32M subset with
1024 registers and 64-bit instruction encoding. Loads a flat .rvxb v2 binary
(code + data section) at the image_addr specified in the header, executes
until EBREAK / legacy ECALL / syscall EXIT / TIMEOUT / illegal instruction,
and prints a stats block.

Stdlib only. Single file. Use --selftest to run built-in tests.
"""

from __future__ import annotations

import argparse
import struct
import sys
from typing import Callable, Dict, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAGIC = b"RVXBIN\0\0"
VERSION = 2
HEADER_SIZE = 40
INSTR_SIZE = 8
NUM_REGS = 1024
MASK32 = 0xFFFFFFFF

# Opcodes
OP_R     = 0x33
OP_IALU  = 0x13
OP_LOAD  = 0x03
OP_STORE = 0x23
OP_BR    = 0x63
OP_JAL   = 0x6F
OP_JALR  = 0x67
OP_LUI   = 0x37
OP_AUIPC = 0x17
OP_SYS   = 0x73

# Syscall numbers (x17)
SYS_LEGACY_EXIT = 0
SYS_PRINT_INT   = 1
SYS_PRINT_UINT  = 2
SYS_PRINT_CHAR  = 11
SYS_WRITE       = 64
SYS_EXIT        = 93


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def sext(value: int, width: int) -> int:
    value &= (1 << width) - 1
    sign = 1 << (width - 1)
    if value & sign:
        return value - (1 << width)
    return value


def to_u32(x: int) -> int:
    return x & MASK32


def to_s32(x: int) -> int:
    return sext(x, 32)


def trunc_div_s(a: int, b: int) -> int:
    """Truncate-toward-zero signed division (RISC-V semantics)."""
    # Python // rounds toward negative infinity; simulate C/RISC-V truncation.
    q = abs(a) // abs(b)
    if (a < 0) ^ (b < 0):
        q = -q
    return q


def trunc_rem_s(a: int, b: int) -> int:
    """Truncate-toward-zero signed remainder. sign of result == sign of dividend."""
    q = trunc_div_s(a, b)
    return a - q * b


# ---------------------------------------------------------------------------
# Decoder
# ---------------------------------------------------------------------------

class DecodeError(Exception):
    pass


def _bits(word: int, hi: int, lo: int) -> int:
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


def decode(word: int) -> Dict[str, int]:
    if word < 0 or word >> 64:
        raise DecodeError(f"instruction word out of range: {word:#018x}")

    opcode = _bits(word, 6, 0)
    rd     = _bits(word, 16, 7)
    funct3 = _bits(word, 19, 17)

    fields: Dict[str, int] = {
        "opcode": opcode,
        "rd": rd,
        "funct3": funct3,
        "raw": word,
    }

    if opcode == OP_R:
        if _bits(word, 63, 47) != 0:
            raise DecodeError(f"R-type rsvd[63:47] nonzero in {word:#018x}")
        fields["funct7"] = _bits(word, 46, 40)
        fields["rs2"]    = _bits(word, 39, 30)
        fields["rs1"]    = _bits(word, 29, 20)
        fields["fmt"]    = "R"

    elif opcode in (OP_IALU, OP_LOAD, OP_JALR, OP_SYS):
        if _bits(word, 63, 42) != 0:
            raise DecodeError(f"I-type rsvd[63:42] nonzero in {word:#018x}")
        imm12 = _bits(word, 41, 30)
        fields["imm12"] = imm12
        fields["imm"]   = sext(imm12, 12)
        fields["rs1"]   = _bits(word, 29, 20)
        fields["fmt"]   = "I"

    elif opcode == OP_STORE:
        if _bits(word, 63, 52) != 0:
            raise DecodeError(f"S-type rsvd[63:52] nonzero in {word:#018x}")
        if _bits(word, 16, 10) != 0:
            raise DecodeError(f"S-type rsvd[16:10] nonzero in {word:#018x}")
        imm12 = _bits(word, 51, 40)
        fields["imm12"] = imm12
        fields["imm"]   = sext(imm12, 12)
        fields["rs2"]   = _bits(word, 39, 30)
        fields["rs1"]   = _bits(word, 29, 20)
        fields["fmt"]   = "S"

    elif opcode == OP_BR:
        if _bits(word, 63, 53) != 0:
            raise DecodeError(f"B-type rsvd[63:53] nonzero in {word:#018x}")
        if _bits(word, 16, 10) != 0:
            raise DecodeError(f"B-type rsvd[16:10] nonzero in {word:#018x}")
        imm13 = _bits(word, 52, 40)
        fields["imm13"] = imm13
        fields["imm"]   = sext(imm13, 13)
        fields["rs2"]   = _bits(word, 39, 30)
        fields["rs1"]   = _bits(word, 29, 20)
        fields["fmt"]   = "B"

    elif opcode in (OP_LUI, OP_AUIPC):
        if _bits(word, 63, 37) != 0:
            raise DecodeError(f"U-type rsvd[63:37] nonzero in {word:#018x}")
        imm20 = _bits(word, 36, 17)
        fields["imm20"] = imm20
        fields["imm"]   = (imm20 << 12) & MASK32
        fields["fmt"]   = "U"

    elif opcode == OP_JAL:
        if _bits(word, 63, 38) != 0:
            raise DecodeError(f"J-type rsvd[63:38] nonzero in {word:#018x}")
        imm21 = _bits(word, 37, 17)
        fields["imm21"] = imm21
        fields["imm"]   = sext(imm21, 21)
        fields["fmt"]   = "J"

    else:
        raise DecodeError(f"illegal opcode {opcode:#04x} in {word:#018x}")

    return fields


# ---------------------------------------------------------------------------
# Machine state
# ---------------------------------------------------------------------------

class Halt(Exception):
    def __init__(self, kind: str, exit_code: int = 0, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind
        self.exit_code = exit_code
        self.message = message


class State:
    __slots__ = (
        "regs", "pc", "mem", "mem_size",
        "cycles", "loads", "stores", "branches", "taken", "jumps",
        "trace", "stdout", "stderr",
    )

    def __init__(self, mem_size: int, trace: bool = False,
                 stdout=None, stderr=None):
        self.regs = [0] * NUM_REGS
        self.pc = 0
        self.mem = bytearray(mem_size)
        self.mem_size = mem_size
        self.cycles = 0
        self.loads = 0
        self.stores = 0
        self.branches = 0
        self.taken = 0
        self.jumps = 0
        self.trace = trace
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr

    def read_reg(self, idx: int) -> int:
        if idx == 0:
            return 0
        return self.regs[idx]

    def write_reg(self, idx: int, value: int) -> None:
        if idx == 0:
            return
        self.regs[idx] = value & MASK32

    def _check_bounds(self, addr: int, n: int) -> None:
        if addr < 0 or addr + n > self.mem_size:
            raise Halt("ILLEGAL", 4,
                       f"memory access out of bounds: addr={addr:#x} len={n}")

    def load_bytes(self, addr: int, n: int) -> int:
        self._check_bounds(addr, n)
        v = 0
        for i in range(n):
            v |= self.mem[addr + i] << (8 * i)
        return v

    def store_bytes(self, addr: int, n: int, value: int) -> None:
        self._check_bounds(addr, n)
        for i in range(n):
            self.mem[addr + i] = (value >> (8 * i)) & 0xFF


# ---------------------------------------------------------------------------
# Loader (v2)
# ---------------------------------------------------------------------------

def load_rvxb(state: State, blob: bytes) -> int:
    """Parse a .rvxb v2 blob into memory. Returns entry_pc.

    v1 binaries are NO LONGER supported.
    """
    if len(blob) < HEADER_SIZE:
        raise Halt("ILLEGAL", 4, f"binary too short ({len(blob)} bytes)")
    magic = blob[0:8]
    if magic != MAGIC:
        raise Halt("ILLEGAL", 4, f"bad magic: {magic!r}")
    version = struct.unpack_from("<I", blob, 8)[0]
    if version != VERSION:
        raise Halt("ILLEGAL", 4,
                   f"unsupported version {version} (this simulator requires v{VERSION}); "
                   f"v1 binaries must be re-assembled")
    n_instr    = struct.unpack_from("<I", blob, 12)[0]
    entry_pc   = struct.unpack_from("<Q", blob, 16)[0]
    image_addr = struct.unpack_from("<Q", blob, 24)[0]
    data_len   = struct.unpack_from("<I", blob, 32)[0]
    reserved   = struct.unpack_from("<I", blob, 36)[0]
    if reserved != 0:
        raise Halt("ILLEGAL", 4, f"reserved field is nonzero: {reserved:#x}")

    expected = HEADER_SIZE + INSTR_SIZE * n_instr + data_len
    if len(blob) != expected:
        raise Halt("ILLEGAL", 4,
                   f"binary size mismatch: have {len(blob)} expected {expected}")

    code_bytes = INSTR_SIZE * n_instr
    end = image_addr + code_bytes + data_len
    if image_addr < 0 or end > state.mem_size:
        raise Halt("ILLEGAL", 4,
                   f"image doesn't fit in memory: image_addr={image_addr:#x} "
                   f"code={code_bytes} data={data_len} mem_size={state.mem_size}")
    if entry_pc < image_addr or entry_pc >= image_addr + code_bytes:
        raise Halt("ILLEGAL", 4,
                   f"entry_pc {entry_pc:#x} outside code range "
                   f"[{image_addr:#x}..{image_addr + code_bytes:#x})")

    state.mem[image_addr:image_addr + code_bytes] = blob[HEADER_SIZE:HEADER_SIZE + code_bytes]
    state.mem[image_addr + code_bytes:image_addr + code_bytes + data_len] = \
        blob[HEADER_SIZE + code_bytes:HEADER_SIZE + code_bytes + data_len]
    return entry_pc


# ---------------------------------------------------------------------------
# Execute — table-driven by opcode
# ---------------------------------------------------------------------------

ExecFn = Callable[[State, Dict[str, int]], None]


def _exec_r(state: State, f: Dict[str, int]) -> None:
    rd  = f["rd"]
    a   = state.read_reg(f["rs1"])
    b   = state.read_reg(f["rs2"])
    f3  = f["funct3"]
    f7  = f["funct7"]
    raw = f["raw"]

    if f7 == 0x01:
        # RV32M
        if f3 == 0:                                       # MUL
            r = (to_s32(a) * to_s32(b)) & MASK32
        elif f3 == 1:                                     # MULH (ss)
            r = ((to_s32(a) * to_s32(b)) >> 32) & MASK32
        elif f3 == 2:                                     # MULHSU (s*u)
            prod = to_s32(a) * (b & MASK32)
            # Python arithmetic right-shift on a negative int is well-defined.
            r = (prod >> 32) & MASK32
        elif f3 == 3:                                     # MULHU (uu)
            r = ((a & MASK32) * (b & MASK32) >> 32) & MASK32
        elif f3 == 4:                                     # DIV
            sa, sb = to_s32(a), to_s32(b)
            if sb == 0:
                r = MASK32                                 # -1
            elif sa == -(1 << 31) and sb == -1:
                r = (-(1 << 31)) & MASK32                  # overflow → INT_MIN
            else:
                r = trunc_div_s(sa, sb) & MASK32
        elif f3 == 5:                                     # DIVU
            if b == 0:
                r = MASK32
            else:
                r = ((a & MASK32) // (b & MASK32)) & MASK32
        elif f3 == 6:                                     # REM
            sa, sb = to_s32(a), to_s32(b)
            if sb == 0:
                r = sa & MASK32                            # rem-by-0 → dividend
            elif sa == -(1 << 31) and sb == -1:
                r = 0
            else:
                r = trunc_rem_s(sa, sb) & MASK32
        elif f3 == 7:                                     # REMU
            if b == 0:
                r = a & MASK32
            else:
                r = ((a & MASK32) % (b & MASK32)) & MASK32
        else:
            raise DecodeError(f"illegal M-type funct3={f3} in {raw:#018x}")
    else:
        if   f3 == 0 and f7 == 0x00: r = (a + b) & MASK32                            # ADD
        elif f3 == 0 and f7 == 0x20: r = (a - b) & MASK32                            # SUB
        elif f3 == 1 and f7 == 0x00: r = (a << (b & 31)) & MASK32                    # SLL
        elif f3 == 2 and f7 == 0x00: r = 1 if to_s32(a) < to_s32(b) else 0           # SLT
        elif f3 == 3 and f7 == 0x00: r = 1 if a < b else 0                           # SLTU
        elif f3 == 4 and f7 == 0x00: r = (a ^ b) & MASK32                            # XOR
        elif f3 == 5 and f7 == 0x00: r = (a >> (b & 31)) & MASK32                    # SRL
        elif f3 == 5 and f7 == 0x20: r = (to_s32(a) >> (b & 31)) & MASK32            # SRA
        elif f3 == 6 and f7 == 0x00: r = (a | b) & MASK32                            # OR
        elif f3 == 7 and f7 == 0x00: r = (a & b) & MASK32                            # AND
        else:
            raise DecodeError(f"illegal R-type funct3={f3} funct7={f7:#04x} "
                              f"in {raw:#018x}")
    state.write_reg(rd, r)
    state.pc = (state.pc + INSTR_SIZE) & MASK32


def _exec_ialu(state: State, f: Dict[str, int]) -> None:
    rd  = f["rd"]
    a   = state.read_reg(f["rs1"])
    imm = f["imm"]
    f3  = f["funct3"]
    raw = f["raw"]
    imm12 = f["imm12"]
    shamt    = imm12 & 0x1F
    shift_f7 = (imm12 >> 5) & 0x7F

    if   f3 == 0: r = (a + (imm & MASK32)) & MASK32
    elif f3 == 2: r = 1 if to_s32(a) < imm else 0
    elif f3 == 3: r = 1 if a < (imm & MASK32) else 0
    elif f3 == 4: r = (a ^ (imm & MASK32)) & MASK32
    elif f3 == 6: r = (a | (imm & MASK32)) & MASK32
    elif f3 == 7: r = (a & (imm & MASK32)) & MASK32
    elif f3 == 1:
        if shift_f7 != 0x00:
            raise DecodeError(f"illegal SLLI funct7={shift_f7:#04x} in {raw:#018x}")
        r = (a << shamt) & MASK32
    elif f3 == 5:
        if shift_f7 == 0x00:   r = (a >> shamt) & MASK32
        elif shift_f7 == 0x20: r = (to_s32(a) >> shamt) & MASK32
        else:
            raise DecodeError(f"illegal shift funct7={shift_f7:#04x} in {raw:#018x}")
    else:
        raise DecodeError(f"illegal I-ALU funct3={f3} in {raw:#018x}")
    state.write_reg(rd, r)
    state.pc = (state.pc + INSTR_SIZE) & MASK32


def _exec_load(state: State, f: Dict[str, int]) -> None:
    rd   = f["rd"]
    base = state.read_reg(f["rs1"])
    addr = (base + (f["imm"] & MASK32)) & MASK32
    f3   = f["funct3"]
    raw  = f["raw"]

    if   f3 == 0: r = sext(state.load_bytes(addr, 1), 8)  & MASK32
    elif f3 == 1: r = sext(state.load_bytes(addr, 2), 16) & MASK32
    elif f3 == 2: r = state.load_bytes(addr, 4)
    elif f3 == 4: r = state.load_bytes(addr, 1)
    elif f3 == 5: r = state.load_bytes(addr, 2)
    else:
        raise DecodeError(f"illegal LOAD funct3={f3} in {raw:#018x}")
    state.write_reg(rd, r)
    state.loads += 1
    state.pc = (state.pc + INSTR_SIZE) & MASK32


def _exec_store(state: State, f: Dict[str, int]) -> None:
    base = state.read_reg(f["rs1"])
    addr = (base + (f["imm"] & MASK32)) & MASK32
    val  = state.read_reg(f["rs2"])
    f3   = f["funct3"]
    raw  = f["raw"]

    if   f3 == 0: state.store_bytes(addr, 1, val & 0xFF)
    elif f3 == 1: state.store_bytes(addr, 2, val & 0xFFFF)
    elif f3 == 2: state.store_bytes(addr, 4, val & MASK32)
    else:
        raise DecodeError(f"illegal STORE funct3={f3} in {raw:#018x}")
    state.stores += 1
    state.pc = (state.pc + INSTR_SIZE) & MASK32


def _exec_branch(state: State, f: Dict[str, int]) -> None:
    a   = state.read_reg(f["rs1"])
    b   = state.read_reg(f["rs2"])
    f3  = f["funct3"]
    raw = f["raw"]

    if   f3 == 0: take = (a == b)
    elif f3 == 1: take = (a != b)
    elif f3 == 4: take = (to_s32(a) <  to_s32(b))
    elif f3 == 5: take = (to_s32(a) >= to_s32(b))
    elif f3 == 6: take = (a <  b)
    elif f3 == 7: take = (a >= b)
    else:
        raise DecodeError(f"illegal BRANCH funct3={f3} in {raw:#018x}")
    state.branches += 1
    if take:
        state.taken += 1
        state.pc = (state.pc + (f["imm"] & MASK32)) & MASK32
    else:
        state.pc = (state.pc + INSTR_SIZE) & MASK32


def _exec_jal(state: State, f: Dict[str, int]) -> None:
    state.write_reg(f["rd"], (state.pc + INSTR_SIZE) & MASK32)
    state.pc = (state.pc + (f["imm"] & MASK32)) & MASK32
    state.jumps += 1


def _exec_jalr(state: State, f: Dict[str, int]) -> None:
    target = (state.read_reg(f["rs1"]) + (f["imm"] & MASK32)) & MASK32
    target &= ~1 & MASK32
    link = (state.pc + INSTR_SIZE) & MASK32
    state.write_reg(f["rd"], link)
    state.pc = target
    state.jumps += 1


def _exec_lui(state: State, f: Dict[str, int]) -> None:
    state.write_reg(f["rd"], f["imm"] & MASK32)
    state.pc = (state.pc + INSTR_SIZE) & MASK32


def _exec_auipc(state: State, f: Dict[str, int]) -> None:
    state.write_reg(f["rd"], (state.pc + f["imm"]) & MASK32)
    state.pc = (state.pc + INSTR_SIZE) & MASK32


def _syscall_dispatch(state: State) -> None:
    """x17 holds the syscall number. For non-halting syscalls, this
    performs I/O and returns; caller advances PC."""
    num = state.read_reg(17)
    if num == SYS_LEGACY_EXIT or num == SYS_EXIT:
        exit_code = to_s32(state.read_reg(10))
        kind = "EXIT" if num == SYS_EXIT else "ECALL"
        raise Halt(kind, exit_code)
    if num == SYS_PRINT_INT:
        state.stdout.write(str(to_s32(state.read_reg(10))))
        try:
            state.stdout.flush()
        except Exception:
            pass
        return
    if num == SYS_PRINT_UINT:
        state.stdout.write(str(state.read_reg(10) & MASK32))
        try:
            state.stdout.flush()
        except Exception:
            pass
        return
    if num == SYS_PRINT_CHAR:
        byte = state.read_reg(10) & 0xFF
        buf = state.stdout.buffer if hasattr(state.stdout, "buffer") else None
        if buf is not None:
            buf.write(bytes([byte]))
            try:
                state.stdout.flush()
            except Exception:
                pass
        else:
            # StringIO etc. — write as latin-1.
            state.stdout.write(chr(byte))
        return
    if num == SYS_WRITE:
        fd = state.read_reg(10)
        addr = state.read_reg(11) & MASK32
        length = state.read_reg(12) & MASK32
        if fd not in (1, 2):
            raise Halt("ILLEGAL", 4,
                       f"write syscall: unsupported fd={fd}")
        state._check_bounds(addr, length)
        data = bytes(state.mem[addr:addr + length])
        target = state.stdout if fd == 1 else state.stderr
        buf = target.buffer if hasattr(target, "buffer") else None
        if buf is not None:
            buf.write(data)
            try:
                target.flush()
            except Exception:
                pass
        else:
            target.write(data.decode("latin-1"))
        return
    raise Halt("ILLEGAL", 4, f"unknown syscall number x17={num}")


def _exec_sys(state: State, f: Dict[str, int]) -> None:
    raw = f["raw"]
    if f["rd"] != 0 or f["rs1"] != 0 or f["funct3"] != 0:
        raise DecodeError(f"illegal SYSTEM fields in {raw:#018x}")
    imm = f["imm12"]
    if imm == 0x000:    # ECALL
        _syscall_dispatch(state)
        # If we returned (non-halting syscall), advance PC.
        state.pc = (state.pc + INSTR_SIZE) & MASK32
        return
    if imm == 0x001:    # EBREAK
        raise Halt("EBREAK", 0)
    raise DecodeError(f"illegal SYSTEM imm12={imm:#05x} in {raw:#018x}")


EXEC_TABLE: Dict[int, ExecFn] = {
    OP_R:     _exec_r,
    OP_IALU:  _exec_ialu,
    OP_LOAD:  _exec_load,
    OP_STORE: _exec_store,
    OP_BR:    _exec_branch,
    OP_JAL:   _exec_jal,
    OP_JALR:  _exec_jalr,
    OP_LUI:   _exec_lui,
    OP_AUIPC: _exec_auipc,
    OP_SYS:   _exec_sys,
}


# ---------------------------------------------------------------------------
# Step / run
# ---------------------------------------------------------------------------

def step(state: State) -> None:
    pc = state.pc
    if pc < 0 or pc + INSTR_SIZE > state.mem_size:
        raise Halt("ILLEGAL", 4, f"PC out of memory bounds: pc={pc:#x}")
    word = struct.unpack_from("<Q", state.mem, pc)[0]
    try:
        f = decode(word)
    except DecodeError as e:
        raise Halt("ILLEGAL", 4,
                   f"decode error at pc={pc:#x} instr={word:#018x}: {e}")
    op = f["opcode"]
    fn = EXEC_TABLE.get(op)
    if fn is None:
        raise Halt("ILLEGAL", 4,
                   f"unknown opcode {op:#04x} at pc={pc:#x} instr={word:#018x}")

    rd = f.get("rd", 0)
    try:
        fn(state, f)
    except DecodeError as e:
        raise Halt("ILLEGAL", 4,
                   f"decode error at pc={pc:#x} instr={word:#018x}: {e}")
    state.cycles += 1
    if state.trace:
        val = state.read_reg(rd) if rd != 0 else 0
        sys.stderr.write(
            f"pc={pc:#010x} instr={word:#018x} rd=x{rd} <- {val:#010x}\n"
        )


def run(state: State, max_cycles: int) -> Halt:
    try:
        while state.cycles < max_cycles:
            step(state)
        return Halt("TIMEOUT", 124, f"exceeded max_cycles={max_cycles}")
    except Halt as h:
        return h


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

def print_stats(state: State, halt: Halt, out=sys.stdout) -> None:
    if halt.kind == "ECALL":
        halt_line = f"ECALL with exit code {halt.exit_code}"
    elif halt.kind == "EXIT":
        halt_line = f"EXIT code {halt.exit_code}"
    elif halt.kind == "EBREAK":
        halt_line = "EBREAK"
    elif halt.kind == "TIMEOUT":
        halt_line = "TIMEOUT"
    else:
        halt_line = halt.kind

    if halt.kind == "EBREAK":
        exit_code = 0
    elif halt.kind in ("ECALL", "EXIT"):
        exit_code = halt.exit_code
    else:
        exit_code = halt.exit_code

    out.write("=== RISCV-X simulation result ===\n")
    out.write(f"halt:        {halt_line}\n")
    out.write(f"cycles:      {state.cycles}\n")
    out.write(f"loads:       {state.loads}\n")
    out.write(f"stores:      {state.stores}\n")
    out.write(f"mem_ops:     {state.loads + state.stores}\n")
    out.write(f"branches:    {state.branches}\n")
    out.write(f"taken:       {state.taken}\n")
    out.write(f"jumps:       {state.jumps}\n")
    out.write(f"exit_code:   {exit_code}\n")


# ---------------------------------------------------------------------------
# Encoder helpers (for selftest only)
# ---------------------------------------------------------------------------

def _enc_r(opcode: int, rd: int, funct3: int, rs1: int, rs2: int, funct7: int) -> int:
    return (opcode | (rd << 7) | (funct3 << 17) | (rs1 << 20)
            | (rs2 << 30) | (funct7 << 40))


def _enc_i(opcode: int, rd: int, funct3: int, rs1: int, imm: int) -> int:
    imm12 = imm & 0xFFF
    return opcode | (rd << 7) | (funct3 << 17) | (rs1 << 20) | (imm12 << 30)


def _enc_s(opcode: int, funct3: int, rs1: int, rs2: int, imm: int) -> int:
    imm12 = imm & 0xFFF
    return opcode | (funct3 << 17) | (rs1 << 20) | (rs2 << 30) | (imm12 << 40)


def _enc_b(opcode: int, funct3: int, rs1: int, rs2: int, imm: int) -> int:
    if imm & 1:
        raise ValueError("B-type imm must be even")
    imm13 = imm & 0x1FFF
    return opcode | (funct3 << 17) | (rs1 << 20) | (rs2 << 30) | (imm13 << 40)


def _enc_u(opcode: int, rd: int, imm20: int) -> int:
    return opcode | (rd << 7) | ((imm20 & 0xFFFFF) << 17)


def _enc_j(opcode: int, rd: int, imm: int) -> int:
    if imm & 1:
        raise ValueError("J-type imm must be even")
    imm21 = imm & 0x1FFFFF
    return opcode | (rd << 7) | (imm21 << 17)


# Convenience constructors.
def addi(rd, rs1, imm):           return _enc_i(OP_IALU,  rd, 0, rs1, imm)
def slti(rd, rs1, imm):           return _enc_i(OP_IALU,  rd, 2, rs1, imm)
def xori(rd, rs1, imm):           return _enc_i(OP_IALU,  rd, 4, rs1, imm)
def ori(rd, rs1, imm):            return _enc_i(OP_IALU,  rd, 6, rs1, imm)
def andi(rd, rs1, imm):           return _enc_i(OP_IALU,  rd, 7, rs1, imm)
def slli(rd, rs1, sh):            return _enc_i(OP_IALU,  rd, 1, rs1, sh & 0x1F)
def srli(rd, rs1, sh):            return _enc_i(OP_IALU,  rd, 5, rs1, sh & 0x1F)
def srai(rd, rs1, sh):            return _enc_i(OP_IALU,  rd, 5, rs1, (sh & 0x1F) | (0x20 << 5))
def add(rd, rs1, rs2):            return _enc_r(OP_R, rd, 0, rs1, rs2, 0x00)
def sub(rd, rs1, rs2):            return _enc_r(OP_R, rd, 0, rs1, rs2, 0x20)
def sll(rd, rs1, rs2):            return _enc_r(OP_R, rd, 1, rs1, rs2, 0x00)
def srl(rd, rs1, rs2):            return _enc_r(OP_R, rd, 5, rs1, rs2, 0x00)
def sra(rd, rs1, rs2):            return _enc_r(OP_R, rd, 5, rs1, rs2, 0x20)
def xor_(rd, rs1, rs2):           return _enc_r(OP_R, rd, 4, rs1, rs2, 0x00)
def or_(rd, rs1, rs2):            return _enc_r(OP_R, rd, 6, rs1, rs2, 0x00)
def and_(rd, rs1, rs2):           return _enc_r(OP_R, rd, 7, rs1, rs2, 0x00)
def mul(rd, rs1, rs2):            return _enc_r(OP_R, rd, 0, rs1, rs2, 0x01)
def mulh(rd, rs1, rs2):           return _enc_r(OP_R, rd, 1, rs1, rs2, 0x01)
def mulhsu(rd, rs1, rs2):         return _enc_r(OP_R, rd, 2, rs1, rs2, 0x01)
def mulhu(rd, rs1, rs2):          return _enc_r(OP_R, rd, 3, rs1, rs2, 0x01)
def div(rd, rs1, rs2):            return _enc_r(OP_R, rd, 4, rs1, rs2, 0x01)
def divu(rd, rs1, rs2):           return _enc_r(OP_R, rd, 5, rs1, rs2, 0x01)
def rem(rd, rs1, rs2):            return _enc_r(OP_R, rd, 6, rs1, rs2, 0x01)
def remu(rd, rs1, rs2):           return _enc_r(OP_R, rd, 7, rs1, rs2, 0x01)
def lw(rd, rs1, imm):             return _enc_i(OP_LOAD, rd, 2, rs1, imm)
def lb(rd, rs1, imm):             return _enc_i(OP_LOAD, rd, 0, rs1, imm)
def lbu(rd, rs1, imm):            return _enc_i(OP_LOAD, rd, 4, rs1, imm)
def sw(rs2, rs1, imm):            return _enc_s(OP_STORE, 2, rs1, rs2, imm)
def sb(rs2, rs1, imm):            return _enc_s(OP_STORE, 0, rs1, rs2, imm)
def beq(rs1, rs2, imm):           return _enc_b(OP_BR, 0, rs1, rs2, imm)
def bne(rs1, rs2, imm):           return _enc_b(OP_BR, 1, rs1, rs2, imm)
def blt(rs1, rs2, imm):           return _enc_b(OP_BR, 4, rs1, rs2, imm)
def bge(rs1, rs2, imm):           return _enc_b(OP_BR, 5, rs1, rs2, imm)
def jal(rd, imm):                 return _enc_j(OP_JAL, rd, imm)
def jalr(rd, rs1, imm):           return _enc_i(OP_JALR, rd, 0, rs1, imm)
def lui(rd, imm20):               return _enc_u(OP_LUI, rd, imm20)
def auipc(rd, imm20):             return _enc_u(OP_AUIPC, rd, imm20)
def ecall():                      return _enc_i(OP_SYS, 0, 0, 0, 0x000)
def ebreak():                     return _enc_i(OP_SYS, 0, 0, 0, 0x001)


def make_blob(instrs, entry_pc=None, image_addr: int = 0x1000,
              data: bytes = b"") -> bytes:
    if entry_pc is None:
        entry_pc = image_addr
    body = b"".join(struct.pack("<Q", w) for w in instrs)
    header = MAGIC
    header += struct.pack("<II", VERSION, len(instrs))
    header += struct.pack("<Q", entry_pc)
    header += struct.pack("<Q", image_addr)
    header += struct.pack("<II", len(data), 0)
    return header + body + data


def run_blob(blob: bytes, mem_size: int = 1 << 20, max_cycles: int = 100000,
             trace: bool = False, stdout=None, stderr=None) -> Tuple[State, Halt]:
    state = State(mem_size, trace=trace, stdout=stdout, stderr=stderr)
    entry = load_rvxb(state, blob)
    state.pc = entry
    halt = run(state, max_cycles)
    return state, halt


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

class SelfTestFailure(AssertionError):
    pass


def _assert_eq(label: str, got, want):
    if got != want:
        raise SelfTestFailure(f"{label}: got {got!r} want {want!r}")


def selftest() -> int:
    import io as _io

    tests_run = 0

    def case(name, prog, checks, *, mem_size=1 << 20, image_addr=0x1000):
        nonlocal tests_run
        blob = make_blob(prog, image_addr=image_addr)
        state, halt = run_blob(blob, mem_size=mem_size)
        if halt.kind not in ("EBREAK", "ECALL", "EXIT"):
            raise SelfTestFailure(f"{name}: unexpected halt {halt.kind}: {halt.message}")
        checks(state, halt)
        tests_run += 1

    # --- addi + add basic arithmetic --------------------------------------
    case("addi_add",
         [addi(5, 0, 7),
          addi(6, 0, 35),
          add(7, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("x5", s.regs[5], 7),
             _assert_eq("x6", s.regs[6], 35),
             _assert_eq("x7", s.regs[7], 42),
             _assert_eq("halt", h.kind, "EBREAK"),
         ))

    # --- negative immediates ---------------------------------------------
    case("neg_imm",
         [addi(5, 0, -1),
          addi(6, 5, -1),
          add(7, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("x5", s.regs[5], MASK32),
             _assert_eq("x6", s.regs[6], MASK32 - 1),
             _assert_eq("x7", s.regs[7], (MASK32 + MASK32 - 1) & MASK32),
         ))

    # --- logical ops + shifts (incl. SRA sign-extension) ------------------
    case("logical_shifts",
         [addi(5, 0, 0x55),
          addi(6, 0, 0x33),
          and_(7, 5, 6),
          or_(8, 5, 6),
          xor_(9, 5, 6),
          slli(10, 5, 4),
          srli(11, 5, 1),
          addi(12, 0, -8),
          srai(13, 12, 2),
          srli(14, 12, 2),
          addi(15, 0, 1),
          sll(16, 5, 15),
          sra(17, 12, 15),
          ebreak()],
         lambda s, h: (
             _assert_eq("AND", s.regs[7],  0x11),
             _assert_eq("OR",  s.regs[8],  0x77),
             _assert_eq("XOR", s.regs[9],  0x66),
             _assert_eq("SLLI",s.regs[10], 0x550),
             _assert_eq("SRLI",s.regs[11], 0x2A),
             _assert_eq("SRAI",s.regs[13], 0xFFFFFFFE),
             _assert_eq("SRLI_neg", s.regs[14], 0x3FFFFFFE),
             _assert_eq("SLL", s.regs[16], 0xAA),
             _assert_eq("SRA", s.regs[17], 0xFFFFFFFC),
         ))

    # --- LW/SW round-trip -------------------------------------------------
    case("lwsw_roundtrip",
         [addi(5, 0, 0x123),
          addi(6, 0, 0x40),
          slli(6, 6, 4),
          sw(5, 6, 0),
          lw(7, 6, 0),
          addi(8, 0, 0xAB),
          sb(8, 6, 8),
          lbu(9, 6, 8),
          lb(10, 6, 8),
          ebreak()],
         lambda s, h: (
             _assert_eq("LW",  s.regs[7],  0x123),
             _assert_eq("LBU", s.regs[9],  0xAB),
             _assert_eq("LB(sign)", s.regs[10], 0xFFFFFFAB),
         ))

    # --- BEQ / BNE / BLT --------------------------------------------------
    case("branches",
         [addi(5, 0, 1),
          addi(6, 0, 1),
          beq(5, 6, 16),
          addi(7, 0, 999),
          addi(7, 0, 7),
          bne(5, 6, 16),
          addi(8, 0, 8),
          addi(9, 0, -1),
          addi(10, 0, 0),
          blt(9, 10, 16),
          addi(11, 0, 999),
          addi(11, 0, 11),
          ebreak()],
         lambda s, h: (
             _assert_eq("BEQ taken (x7)", s.regs[7],  7),
             _assert_eq("BNE !taken (x8)", s.regs[8], 8),
             _assert_eq("BLT signed (x11)", s.regs[11], 11),
             _assert_eq("branches counted", s.branches, 3),
             _assert_eq("taken counted",   s.taken,    2),
         ))

    # --- JAL / JALR -------------------------------------------------------
    nonlocal_entry = 0x100
    blob = make_blob([
        jal(1, 16),
        addi(5, 0, 999),
        addi(6, 0, 6),
        addi(8, 0, 0),
        addi(8, 0, 0x141),
        jalr(2, 8, 0),
        addi(9, 0, 999),
        addi(9, 0, 999),
        addi(9, 0, 9),
        ebreak(),
    ], image_addr=nonlocal_entry)
    state, halt = run_blob(blob, mem_size=1 << 20)
    _assert_eq("jumps halt", halt.kind, "EBREAK")
    _assert_eq("JAL link",      state.regs[1], 0x108)
    _assert_eq("JAL skipped x5", state.regs[5], 0)
    _assert_eq("post-JAL x6",   state.regs[6], 6)
    _assert_eq("JALR link",     state.regs[2], 0x130)
    _assert_eq("post-JALR x9",  state.regs[9], 9)
    _assert_eq("jumps counted", state.jumps, 2)
    tests_run += 1

    # --- LUI + ADDI to materialise 0xDEADBEEF -----------------------------
    case("lui_addi_const",
         [lui(5, 0xDEADC),
          addi(5, 5, sext(0xEEF, 12)),
          ebreak()],
         lambda s, h: (
             _assert_eq("DEADBEEF", s.regs[5], 0xDEADBEEF),
         ))

    # --- writes to x0 dropped --------------------------------------------
    case("x0_writes_dropped",
         [addi(0, 0, 999),
          add(0, 0, 0),
          lui(0, 0x12345),
          ebreak()],
         lambda s, h: (
             _assert_eq("x0", s.regs[0], 0),
         ))

    # --- high registers ---------------------------------------------------
    case("high_regs",
         [addi(1000, 0, 100),
          addi(1023, 0, 23),
          add(1001, 1000, 1023),
          ebreak()],
         lambda s, h: (
             _assert_eq("x1000", s.regs[1000], 100),
             _assert_eq("x1023", s.regs[1023], 23),
             _assert_eq("x1001", s.regs[1001], 123),
         ))

    # --- Legacy ECALL (x17 implicitly 0) halts with x10 --------------------
    case("ecall_legacy_exit",
         [addi(10, 0, 42),
          ecall()],
         lambda s, h: (
             _assert_eq("halt kind", h.kind, "ECALL"),
             _assert_eq("ecall exit", h.exit_code, 42),
         ))
    case("ecall_negative",
         [addi(10, 0, -7),
          ecall()],
         lambda s, h: (
             _assert_eq("halt kind", h.kind, "ECALL"),
             _assert_eq("ecall neg exit", h.exit_code, -7),
         ))
    case("ebreak_zero",
         [addi(10, 0, 99),
          ebreak()],
         lambda s, h: (
             _assert_eq("halt kind", h.kind, "EBREAK"),
             _assert_eq("ebreak exit", h.exit_code, 0),
         ))

    # --- stats counters ---------------------------------------------------
    case("stats_counters",
         [addi(5, 0, 0x40), slli(5, 5, 4),
          addi(6, 0, 11),
          sw(6, 5, 0),
          sw(6, 5, 4),
          sw(6, 5, 8),
          lw(7, 5, 0),
          lw(8, 5, 4),
          addi(9, 0, 1),
          addi(10, 0, 1),
          beq(9, 10, 8),
          bne(9, 10, 8),
          addi(11, 0, 0),
          beq(11, 9, 8),
          bne(11, 9, 8),
          ebreak()],
         lambda s, h: (
             _assert_eq("loads",    s.loads,    2),
             _assert_eq("stores",   s.stores,   3),
             _assert_eq("branches", s.branches, 4),
             _assert_eq("taken",    s.taken,    2),
             _assert_eq("mem_ops",  s.loads + s.stores, 5),
         ))

    # --- decoder rejects nonzero rsvd bits --------------------------------
    bad = addi(5, 0, 1) | (1 << 63)
    blob = make_blob([bad, ebreak()])
    state = State(1 << 20)
    entry = load_rvxb(state, blob)
    state.pc = entry
    halt = run(state, 1000)
    if halt.kind != "ILLEGAL":
        raise SelfTestFailure(f"rsvd-bit detection: expected ILLEGAL got {halt.kind}")
    tests_run += 1

    # --- RV32M: MUL positive ---------------------------------------------
    case("mul_pos",
         [addi(5, 0, 6),
          addi(6, 0, 7),
          mul(7, 5, 6),
          ebreak()],
         lambda s, h: _assert_eq("MUL 6*7", s.regs[7], 42))

    # --- RV32M: MUL negative (low 32 bits) -------------------------------
    case("mul_neg",
         [addi(5, 0, -3),
          addi(6, 0, 4),
          mul(7, 5, 6),
          ebreak()],
         lambda s, h: _assert_eq("MUL -3*4", s.regs[7], (-12) & MASK32))

    # --- MUL overflow: 0x10000 * 0x10000 = 0x1_00000000 → low=0 ----------
    case("mul_overflow",
         [lui(5, 0x10),
          lui(6, 0x10),
          mul(7, 5, 6),
          mulhu(8, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("MUL low=0", s.regs[7], 0),
             _assert_eq("MULHU high=1", s.regs[8], 1),
         ))

    # --- MULH (signed high): 0xFFFFFFFF * 0xFFFFFFFF = 1 → high=0 --------
    # sext both operands to -1; (-1)*(-1) = 1, high = 0
    case("mulh_signed",
         [addi(5, 0, -1),
          addi(6, 0, -1),
          mulh(7, 5, 6),
          mul(8, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("MULH -1*-1 high", s.regs[7], 0),
             _assert_eq("MULH low", s.regs[8], 1),
         ))

    # --- MULHSU high word ------------------------------------------------
    # a = -1 (signed), b = 2 unsigned. Product = -2 as 64-bit signed =
    # 0xFFFFFFFF_FFFFFFFE. High 32 bits = 0xFFFFFFFF.
    case("mulhsu_high",
         [addi(5, 0, -1),
          addi(6, 0, 2),
          mulhsu(7, 5, 6),
          ebreak()],
         lambda s, h: _assert_eq("MULHSU high", s.regs[7], 0xFFFFFFFF))

    # --- DIV normal and edges --------------------------------------------
    case("div_normal",
         [addi(5, 0, 20),
          addi(6, 0, 3),
          div(7, 5, 6),
          rem(8, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("DIV 20/3", s.regs[7], 6),
             _assert_eq("REM 20%3", s.regs[8], 2),
         ))

    # DIV by 0 → -1; REM by 0 → dividend
    case("div_by_zero",
         [addi(5, 0, 17),
          addi(6, 0, 0),
          div(7, 5, 6),
          rem(8, 5, 6),
          divu(9, 5, 6),
          remu(10, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("DIV/0 -> -1", s.regs[7], MASK32),
             _assert_eq("REM/0 -> dividend", s.regs[8], 17),
             _assert_eq("DIVU/0", s.regs[9], MASK32),
             _assert_eq("REMU/0", s.regs[10], 17),
         ))

    # DIV INT_MIN / -1: overflow → INT_MIN; REM INT_MIN % -1 → 0
    # INT_MIN = 0x80000000. We need to construct it: lui x5, 0x80000
    case("div_overflow",
         [lui(5, 0x80000),
          addi(6, 0, -1),
          div(7, 5, 6),
          rem(8, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("DIV INT_MIN/-1", s.regs[7], 0x80000000),
             _assert_eq("REM INT_MIN%-1", s.regs[8], 0),
         ))

    # Signed truncation: -7 / 2 = -3 (truncated toward zero, NOT -4)
    case("div_trunc_toward_zero",
         [addi(5, 0, -7),
          addi(6, 0, 2),
          div(7, 5, 6),
          rem(8, 5, 6),
          ebreak()],
         lambda s, h: (
             _assert_eq("DIV -7/2 truncated", s.regs[7], (-3) & MASK32),
             _assert_eq("REM -7%2", s.regs[8], (-1) & MASK32),
         ))

    # --- DIVU / REMU normal ----------------------------------------------
    case("divu_normal",
         [addi(5, 0, -1),            # 0xFFFFFFFF
          addi(6, 0, 2),
          divu(7, 5, 6),              # 0xFFFFFFFF / 2 = 0x7FFFFFFF
          remu(8, 5, 6),              # 1
          ebreak()],
         lambda s, h: (
             _assert_eq("DIVU big", s.regs[7], 0x7FFFFFFF),
             _assert_eq("REMU big", s.regs[8], 1),
         ))

    # --- Syscall: print_int writes text -----------------------------------
    buf = _io.StringIO()
    blob = make_blob(
        [addi(17, 0, 1),       # x17 = 1 (print_int)
         addi(10, 0, -42),     # x10 = -42
         ecall(),
         addi(17, 0, 93),      # x17 = 93 (exit)
         addi(10, 0, 0),
         ecall()],
        image_addr=0x1000)
    state = State(1 << 20, stdout=buf)
    entry = load_rvxb(state, blob)
    state.pc = entry
    halt = run(state, 100)
    _assert_eq("print_int halt", halt.kind, "EXIT")
    _assert_eq("print_int exit", halt.exit_code, 0)
    _assert_eq("print_int output", buf.getvalue(), "-42")
    tests_run += 1

    # --- Syscall: print_uint ----------------------------------------------
    buf = _io.StringIO()
    blob = make_blob(
        [addi(17, 0, 2),
         addi(10, 0, -1),     # unsigned 0xFFFFFFFF
         ecall(),
         addi(17, 0, 93),
         addi(10, 0, 7),
         ecall()],
        image_addr=0x1000)
    state = State(1 << 20, stdout=buf)
    entry = load_rvxb(state, blob); state.pc = entry
    halt = run(state, 100)
    _assert_eq("print_uint halt", halt.kind, "EXIT")
    _assert_eq("print_uint exit", halt.exit_code, 7)
    _assert_eq("print_uint output", buf.getvalue(), "4294967295")
    tests_run += 1

    # --- Syscall: print_char ----------------------------------------------
    buf = _io.StringIO()
    blob = make_blob(
        [addi(17, 0, 11),
         addi(10, 0, 0x48),   # 'H'
         ecall(),
         addi(10, 0, 0x69),   # 'i'
         ecall(),
         addi(17, 0, 93),
         addi(10, 0, 0),
         ecall()],
        image_addr=0x1000)
    state = State(1 << 20, stdout=buf)
    entry = load_rvxb(state, blob); state.pc = entry
    halt = run(state, 100)
    _assert_eq("print_char halt", halt.kind, "EXIT")
    _assert_eq("print_char output", buf.getvalue(), "Hi")
    tests_run += 1

    # --- Syscall: write (fd=1, stdout) ------------------------------------
    buf = _io.StringIO()
    data = b"Hello!"
    # Instruction layout: we'll place bytes at offset 0x2000 relative to a
    # low base. Construct a program that builds the address 0x2000 and
    # writes bytes into memory first, then invokes write(1, buf, len).
    # Simpler: put the bytes in via the .data section — but this is the
    # simulator selftest, which doesn't use the assembler. So we'll
    # manually poke the memory after loading.
    prog = [
         addi(17, 0, 64),      # x17 = 64 (write)
         addi(10, 0, 1),       # fd = stdout
         lui(11, 0x2),         # base = 0x2000
         addi(12, 0, len(data)),
         ecall(),
         addi(17, 0, 93),
         addi(10, 0, 0),
         ecall(),
    ]
    blob = make_blob(prog, image_addr=0x1000)
    state = State(1 << 20, stdout=buf)
    entry = load_rvxb(state, blob); state.pc = entry
    state.mem[0x2000:0x2000 + len(data)] = data
    halt = run(state, 100)
    _assert_eq("write halt", halt.kind, "EXIT")
    _assert_eq("write output", buf.getvalue(), data.decode("latin-1"))
    tests_run += 1

    # --- Syscall: unknown number is ILLEGAL -------------------------------
    prog = [addi(17, 0, 999), ecall()]
    blob = make_blob(prog, image_addr=0x1000)
    state = State(1 << 20)
    entry = load_rvxb(state, blob); state.pc = entry
    halt = run(state, 100)
    _assert_eq("unknown syscall", halt.kind, "ILLEGAL")
    tests_run += 1

    # --- Data section loaded and readable via LW --------------------------
    # Construct a v2 binary with a data section containing 0xDEADBEEF at
    # data_addr = image_addr + n_instr*8. Then LW from that address.
    image_addr = 0x10000
    data_bytes = struct.pack("<I", 0xDEADBEEF)
    prog_instrs = [
        lui(5, 0x10),        # build 0x10010 (assuming 2 instrs before LW)
        # After lui + addi, we still need LW. But data is at image_addr + 3*8 = 0x10018.
        # Compute: lui x5, 0x10 → x5 = 0x10000. Then LW x6, 0x18(x5).
        lw(6, 5, 0x18),
        ebreak(),
    ]
    blob = make_blob(prog_instrs, image_addr=image_addr, data=data_bytes)
    state = State(1 << 20)
    entry = load_rvxb(state, blob); state.pc = entry
    halt = run(state, 100)
    _assert_eq("data halt", halt.kind, "EBREAK")
    _assert_eq("data LW", state.regs[6], 0xDEADBEEF)
    tests_run += 1

    print(f"selftest: {tests_run} tests passed", file=sys.stdout)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="rvxsim",
                                description="RISCV-X simulator")
    p.add_argument("program", nargs="?", help="path to .rvxb program")
    p.add_argument("--max-cycles", type=int, default=10_000_000)
    p.add_argument("--trace", action="store_true")
    p.add_argument("--mem-size", type=int, default=1_048_576)
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--stats-fd", choices=("stdout", "stderr", "none"),
                   default="stdout",
                   help="where to write the stats block (default: stdout)")
    args = p.parse_args(argv)

    if args.selftest:
        try:
            return selftest()
        except SelfTestFailure as e:
            print(f"selftest FAILED: {e}", file=sys.stderr)
            return 1

    if not args.program:
        p.error("program is required (or use --selftest)")

    with open(args.program, "rb") as f:
        blob = f.read()

    state = State(args.mem_size, trace=args.trace)
    try:
        entry = load_rvxb(state, blob)
    except Halt as h:
        print(f"load error: {h.message}", file=sys.stderr)
        if args.stats_fd != "none":
            out_stream = sys.stdout if args.stats_fd == "stdout" else sys.stderr
            print_stats(state, h, out=out_stream)
        return h.exit_code
    state.pc = entry

    halt = run(state, args.max_cycles)
    if halt.kind == "ILLEGAL":
        print(f"illegal: {halt.message}", file=sys.stderr)
    if args.stats_fd != "none":
        out_stream = sys.stdout if args.stats_fd == "stdout" else sys.stderr
        print_stats(state, halt, out=out_stream)
    if halt.kind in ("ECALL", "EXIT"):
        return halt.exit_code & 0xFF
    if halt.kind == "EBREAK":
        return 0
    if halt.kind == "TIMEOUT":
        return 124
    if halt.kind == "ILLEGAL":
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
