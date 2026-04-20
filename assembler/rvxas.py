#!/usr/bin/env python3
"""rvxas - RISCV-X assembler (ISA v2).

Assembles RISCV-X (RV32I + RV32M extended to 1024 registers / 64-bit
instructions) assembly into the .rvxb v2 binary object format described in
docs/ISA-SPEC.md.

Features over the v1 PoC:
  * RV32M (MUL/MULH/MULHSU/MULHU/DIV/DIVU/REM/REMU)
  * `.text` / `.data` section switching + data directives
    (.word .half .byte .string .ascii .zero .align .image_addr)
  * Absolute-address labels from `.data` usable as immediates / `la` targets
  * Expanded pseudo-instruction set (la, call, tail, neg, not, seqz, snez,
    beqz, bnez, bltz, bgez, bgtz, blez)
  * v2 binary header with entry_pc, image_addr, and a trailing data section

Usage:
    python3 rvxas.py input.s -o output.rvxb
    python3 rvxas.py --selftest
"""

from __future__ import annotations

import argparse
import io
import os
import re
import struct
import sys
import tempfile
from typing import Callable, Dict, List, Optional, Tuple


# -----------------------------------------------------------------------------
# Errors
# -----------------------------------------------------------------------------


class AsmError(Exception):
    """Raised on any assembly error. Carries a file:line: error: ... message."""

    def __init__(self, filename: str, lineno: int, msg: str) -> None:
        super().__init__(f"{filename}:{lineno}: error: {msg}")
        self.filename = filename
        self.lineno = lineno
        self.msg = msg


# -----------------------------------------------------------------------------
# Encoder
# -----------------------------------------------------------------------------


def _check_unsigned(name: str, val: int, width: int) -> int:
    if not (0 <= val < (1 << width)):
        raise ValueError(f"{name}={val} does not fit in {width}-bit unsigned")
    return val


def _check_signed(name: str, val: int, width: int) -> int:
    lo = -(1 << (width - 1))
    hi = (1 << (width - 1)) - 1
    if not (lo <= val <= hi):
        raise ValueError(f"{name}={val} does not fit in {width}-bit signed")
    return val & ((1 << width) - 1)


def _check_reg(name: str, val: int) -> int:
    if not (0 <= val <= 1023):
        raise ValueError(f"{name}={val} out of register range 0..1023")
    return val


class Encoder:
    """Pack RISCV-X 64-bit instructions per ISA-SPEC.md §2."""

    @staticmethod
    def _base(opcode: int, rd: int, funct3: int) -> int:
        _check_unsigned("opcode", opcode, 7)
        _check_reg("rd", rd)
        _check_unsigned("funct3", funct3, 3)
        return opcode | (rd << 7) | (funct3 << 17)

    @staticmethod
    def r(*, opcode: int, rd: int, funct3: int, rs1: int, rs2: int, funct7: int) -> int:
        _check_reg("rs1", rs1)
        _check_reg("rs2", rs2)
        _check_unsigned("funct7", funct7, 7)
        word = Encoder._base(opcode, rd, funct3)
        word |= rs1 << 20
        word |= rs2 << 30
        word |= funct7 << 40
        return word

    @staticmethod
    def i(*, opcode: int, rd: int, funct3: int, rs1: int, imm: int) -> int:
        _check_reg("rs1", rs1)
        imm12 = _check_signed("imm12", imm, 12)
        word = Encoder._base(opcode, rd, funct3)
        word |= rs1 << 20
        word |= imm12 << 30
        return word

    @staticmethod
    def i_unsigned(*, opcode: int, rd: int, funct3: int, rs1: int, imm: int) -> int:
        # For SLLI/SRLI/SRAI shamt + shtype field. imm is treated as 12-bit unsigned.
        _check_reg("rs1", rs1)
        imm12 = _check_unsigned("imm12", imm, 12)
        word = Encoder._base(opcode, rd, funct3)
        word |= rs1 << 20
        word |= imm12 << 30
        return word

    @staticmethod
    def s(*, opcode: int, funct3: int, rs1: int, rs2: int, imm: int) -> int:
        _check_reg("rs1", rs1)
        _check_reg("rs2", rs2)
        imm12 = _check_signed("imm12", imm, 12)
        _check_unsigned("opcode", opcode, 7)
        _check_unsigned("funct3", funct3, 3)
        word = opcode | (funct3 << 17)
        word |= rs1 << 20
        word |= rs2 << 30
        word |= imm12 << 40
        return word

    @staticmethod
    def b(*, opcode: int, funct3: int, rs1: int, rs2: int, imm: int) -> int:
        _check_reg("rs1", rs1)
        _check_reg("rs2", rs2)
        if imm & 1:
            raise ValueError(f"B-type imm={imm} must be even (bit 0 implicit zero)")
        imm13 = _check_signed("imm13", imm, 13)
        _check_unsigned("opcode", opcode, 7)
        _check_unsigned("funct3", funct3, 3)
        word = opcode | (funct3 << 17)
        word |= rs1 << 20
        word |= rs2 << 30
        word |= imm13 << 40
        return word

    @staticmethod
    def u(*, opcode: int, rd: int, imm20: int) -> int:
        if -(1 << 19) <= imm20 < 0:
            imm20 &= 0xFFFFF
        _check_unsigned("imm20", imm20, 20)
        _check_unsigned("opcode", opcode, 7)
        _check_reg("rd", rd)
        word = opcode | (rd << 7)
        word |= imm20 << 17
        return word

    @staticmethod
    def j(*, opcode: int, rd: int, imm: int) -> int:
        if imm & 1:
            raise ValueError(f"J-type imm={imm} must be even (bit 0 implicit zero)")
        imm21 = _check_signed("imm21", imm, 21)
        _check_unsigned("opcode", opcode, 7)
        _check_reg("rd", rd)
        word = opcode | (rd << 7)
        word |= imm21 << 17
        return word


# -----------------------------------------------------------------------------
# Decoder (used by selftest only, but lives next to the encoder for clarity)
# -----------------------------------------------------------------------------


def _sext(val: int, width: int) -> int:
    sign = 1 << (width - 1)
    return (val & ((1 << width) - 1)) | (-(val & sign))


def _bits(word: int, hi: int, lo: int) -> int:
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


def decode(word: int) -> dict:
    """Pull the named fields back out of a 64-bit instruction. Used by tests."""
    opcode = _bits(word, 6, 0)
    rd = _bits(word, 16, 7)
    funct3 = _bits(word, 19, 17)
    rs1 = _bits(word, 29, 20)
    rs2 = _bits(word, 39, 30)
    funct7 = _bits(word, 46, 40)
    return {
        "opcode": opcode,
        "rd": rd,
        "funct3": funct3,
        "rs1": rs1,
        "rs2": rs2,
        "funct7": funct7,
        "imm_i": _sext(_bits(word, 41, 30), 12),
        "imm_i_u": _bits(word, 41, 30),
        "imm_s": _sext(_bits(word, 51, 40), 12),
        "imm_b": _sext(_bits(word, 52, 40), 13),
        "imm_u": _bits(word, 36, 17),
        "imm_j": _sext(_bits(word, 37, 17), 21),
    }


# -----------------------------------------------------------------------------
# Instruction table
# -----------------------------------------------------------------------------


# R-type: opcode=0x33, funct7=0x00 (RV32I) or 0x20 (SUB/SRA)
R_INSTRS: Dict[str, Tuple[int, int]] = {
    "add":  (0x0, 0x00),
    "sub":  (0x0, 0x20),
    "sll":  (0x1, 0x00),
    "slt":  (0x2, 0x00),
    "sltu": (0x3, 0x00),
    "xor":  (0x4, 0x00),
    "srl":  (0x5, 0x00),
    "sra":  (0x5, 0x20),
    "or":   (0x6, 0x00),
    "and":  (0x7, 0x00),
}

# RV32M: opcode=0x33, funct7=0x01
M_INSTRS: Dict[str, Tuple[int, int]] = {
    "mul":    (0x0, 0x01),
    "mulh":   (0x1, 0x01),
    "mulhsu": (0x2, 0x01),
    "mulhu":  (0x3, 0x01),
    "div":    (0x4, 0x01),
    "divu":   (0x5, 0x01),
    "rem":    (0x6, 0x01),
    "remu":   (0x7, 0x01),
}

# I-type ALU: opcode=0x13
I_ALU_INSTRS: Dict[str, int] = {
    "addi":  0x0,
    "slti":  0x2,
    "sltiu": 0x3,
    "xori":  0x4,
    "ori":   0x6,
    "andi":  0x7,
}

# I-type shifts (encoded as I-type with funct7 in upper bits of imm)
I_SHIFT_INSTRS: Dict[str, Tuple[int, int]] = {
    "slli": (0x1, 0x00),
    "srli": (0x5, 0x00),
    "srai": (0x5, 0x20),
}

# Loads (I-type, opcode=0x03)
LOAD_INSTRS: Dict[str, int] = {
    "lb":  0x0,
    "lh":  0x1,
    "lw":  0x2,
    "lbu": 0x4,
    "lhu": 0x5,
}

# Stores (S-type, opcode=0x23)
STORE_INSTRS: Dict[str, int] = {
    "sb": 0x0,
    "sh": 0x1,
    "sw": 0x2,
}

# Branches (B-type, opcode=0x63)
BRANCH_INSTRS: Dict[str, int] = {
    "beq":  0x0,
    "bne":  0x1,
    "blt":  0x4,
    "bge":  0x5,
    "bltu": 0x6,
    "bgeu": 0x7,
}


PSEUDO_MNEMONICS = {
    "nop", "mv", "li", "j", "ret",
    "la", "call", "tail", "neg", "not",
    "seqz", "snez", "beqz", "bnez",
    "bltz", "bgez", "bgtz", "blez",
}

ALL_MNEMONICS = (
    set(R_INSTRS)
    | set(M_INSTRS)
    | set(I_ALU_INSTRS)
    | set(I_SHIFT_INSTRS)
    | set(LOAD_INSTRS)
    | set(STORE_INSTRS)
    | set(BRANCH_INSTRS)
    | {"jal", "jalr", "lui", "auipc", "ecall", "ebreak"}
    | PSEUDO_MNEMONICS
)


DATA_DIRECTIVES = {".word", ".half", ".byte", ".string", ".ascii", ".zero", ".align"}


# -----------------------------------------------------------------------------
# Tokenisation
# -----------------------------------------------------------------------------


_COMMENT_RE = re.compile(r"[#;].*$")
_LABEL_RE = re.compile(r"^([A-Za-z_.][A-Za-z0-9_.$]*)\s*:\s*(.*)$")
_MEM_RE = re.compile(r"^(-?(?:0x[0-9a-fA-F]+|0b[01]+|\d+))\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)$")
_IDENT_RE = re.compile(r"^[A-Za-z_.][A-Za-z0-9_.$]*$")


def parse_register(tok: str) -> Optional[int]:
    if tok == "zero":
        return 0
    m = re.fullmatch(r"x(\d+)", tok)
    if not m:
        return None
    n = int(m.group(1))
    if not (0 <= n <= 1023):
        raise ValueError(f"register {tok} out of range 0..1023")
    return n


def parse_immediate(tok: str) -> Optional[int]:
    """Decimal, 0x hex, 0b binary, with optional leading '-' or '+'.
    Returns None if the token does not look like a numeric literal."""
    s = tok
    neg = False
    if s.startswith("+"):
        s = s[1:]
    elif s.startswith("-"):
        neg = True
        s = s[1:]
    if not s:
        return None
    try:
        if s.startswith(("0x", "0X")):
            v = int(s, 16)
        elif s.startswith(("0b", "0B")):
            v = int(s, 2)
        elif s.isdigit():
            v = int(s, 10)
        else:
            return None
    except ValueError:
        return None
    return -v if neg else v


def _split_respect_strings(rest: str) -> List[str]:
    """Split an operand string on commas/whitespace, but keep `imm(rs1)` intact
    AND keep double-quoted string literals intact (with backslash escapes)."""
    out: List[str] = []
    i = 0
    n = len(rest)
    while i < n:
        c = rest[i]
        if c.isspace() or c == ",":
            i += 1
            continue
        # Quoted string literal.
        if c == '"':
            start = i
            i += 1
            while i < n:
                if rest[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if rest[i] == '"':
                    i += 1
                    break
                i += 1
            out.append(rest[start:i])
            continue
        start = i
        while i < n and not (rest[i].isspace() or rest[i] == ","):
            if rest[i] == "(":
                depth = 1
                i += 1
                while i < n and depth:
                    if rest[i] == "(":
                        depth += 1
                    elif rest[i] == ")":
                        depth -= 1
                    i += 1
                break
            i += 1
        out.append(rest[start:i])
    return out


def split_tokens(rest: str) -> List[str]:
    return _split_respect_strings(rest)


# -----------------------------------------------------------------------------
# String literal decoding (for .string / .ascii)
# -----------------------------------------------------------------------------


_ESCAPES = {
    "n": b"\n", "t": b"\t", "r": b"\r",
    "0": b"\x00", "\\": b"\\", "\"": b"\"",
}


def decode_string_literal(tok: str, filename: str, lineno: int) -> bytes:
    if len(tok) < 2 or tok[0] != '"' or tok[-1] != '"':
        raise AsmError(filename, lineno, f"bad string literal: {tok!r}")
    s = tok[1:-1]
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            if i + 1 >= len(s):
                raise AsmError(filename, lineno, f"trailing backslash in string literal")
            e = s[i + 1]
            if e not in _ESCAPES:
                raise AsmError(filename, lineno, f"unknown escape '\\{e}'")
            out += _ESCAPES[e]
            i += 2
            continue
        out.append(ord(c) & 0xFF)
        i += 1
    return bytes(out)


# -----------------------------------------------------------------------------
# Pass 1 structures
# -----------------------------------------------------------------------------


class SourceLine:
    __slots__ = ("filename", "lineno", "mnemonic", "operands", "pc")

    def __init__(self, filename: str, lineno: int, mnemonic: str, operands: List[str]) -> None:
        self.filename = filename
        self.lineno = lineno
        self.mnemonic = mnemonic
        self.operands = operands
        self.pc: int = 0


class DataChunk:
    """A chunk of data produced by a directive. Either raw bytes or a
    reference to a label whose absolute address we emit as u32 LE."""
    __slots__ = ("filename", "lineno", "offset", "kind", "value")

    def __init__(self, filename: str, lineno: int, offset: int, kind: str, value):
        self.filename = filename
        self.lineno = lineno
        self.offset = offset   # byte offset within the data section
        self.kind = kind       # "raw" or "label_word"
        self.value = value     # bytes if raw; label name if label_word


# -----------------------------------------------------------------------------
# Pass 1: parse, split sections, sizes & label offsets
# -----------------------------------------------------------------------------


def _parse_imm_or_fail(tok: str, filename: str, lineno: int) -> int:
    v = parse_immediate(tok)
    if v is None:
        raise AsmError(filename, lineno, f"expected immediate, got '{tok}'")
    return v


def _parse_reg_or_fail(tok: str, filename: str, lineno: int) -> int:
    try:
        v = parse_register(tok)
    except ValueError as e:
        raise AsmError(filename, lineno, str(e))
    if v is None:
        raise AsmError(filename, lineno, f"expected register, got '{tok}'")
    return v


def _parse_mem_or_fail(tok: str, filename: str, lineno: int) -> Tuple[int, int]:
    m = _MEM_RE.match(tok)
    if not m:
        raise AsmError(filename, lineno, f"expected imm(rs1), got '{tok}'")
    imm = parse_immediate(m.group(1))
    if imm is None:
        raise AsmError(filename, lineno, f"bad immediate in '{tok}'")
    reg_tok = m.group(2)
    try:
        rs1 = parse_register(reg_tok)
    except ValueError as e:
        raise AsmError(filename, lineno, str(e))
    if rs1 is None:
        raise AsmError(filename, lineno, f"expected register in '{tok}', got '{reg_tok}'")
    return imm, rs1


def _li_size_words(imm: int) -> int:
    # Normalise to signed 32-bit view for the fits-in-12 check.
    if imm >= (1 << 31):
        imm32 = imm - (1 << 32)
    else:
        imm32 = imm
    if -(1 << 11) <= imm32 <= (1 << 11) - 1:
        return 1
    return 2


def _align_up(n: int, boundary: int) -> int:
    return (n + boundary - 1) & ~(boundary - 1)


class ParsedProgram:
    __slots__ = (
        "instr_lines", "data_chunks", "data_size",
        "code_labels", "data_labels", "entry_label",
        "image_addr", "text_words",
    )

    def __init__(self) -> None:
        self.instr_lines: List[SourceLine] = []
        self.data_chunks: List[DataChunk] = []
        self.data_size: int = 0
        self.code_labels: Dict[str, int] = {}   # name -> PC
        self.data_labels: Dict[str, int] = {}   # name -> byte offset in data section
        self.entry_label: Optional[str] = None
        self.image_addr: Optional[int] = None   # optional override
        self.text_words: int = 0                # filled during pass 1


DEFAULT_IMAGE_ADDR = 0x00010000


def parse_source(text: str, filename: str) -> ParsedProgram:
    """Tokenise, collect labels, track sections.

    Instructions get their PC filled in. Data chunks get offsets within the
    data section. Labels are split into code_labels / data_labels.
    """
    prog = ParsedProgram()
    lines = text.splitlines()
    section = "text"
    pc = 0
    data_off = 0
    all_label_names: Dict[str, Tuple[str, int]] = {}   # name -> (section, value)

    for idx, raw in enumerate(lines, start=1):
        line = _COMMENT_RE.sub("", raw).strip()
        if not line:
            continue

        # Strip any leading labels.
        while True:
            m = _LABEL_RE.match(line)
            if not m:
                break
            label = m.group(1)
            if not _IDENT_RE.match(label):
                raise AsmError(filename, idx, f"invalid label '{label}'")
            if label in all_label_names:
                raise AsmError(filename, idx, f"duplicate label '{label}'")
            if section == "text":
                prog.code_labels[label] = pc
                all_label_names[label] = ("text", pc)
            else:
                prog.data_labels[label] = data_off
                all_label_names[label] = ("data", data_off)
            line = m.group(2).strip()
            if not line:
                break
        if not line:
            continue

        parts = line.split(None, 1)
        first = parts[0]
        rest = parts[1] if len(parts) > 1 else ""
        mnemonic = first.lower()

        # --- Directives -------------------------------------------------
        if mnemonic.startswith("."):
            if mnemonic == ".entry":
                ops = split_tokens(rest)
                if len(ops) != 1 or not _IDENT_RE.match(ops[0]):
                    raise AsmError(filename, idx, ".entry requires a single label")
                if prog.entry_label is not None:
                    raise AsmError(filename, idx, ".entry already set")
                prog.entry_label = ops[0]
                continue

            if mnemonic == ".image_addr":
                ops = split_tokens(rest)
                if len(ops) != 1:
                    raise AsmError(filename, idx, ".image_addr requires one immediate")
                v = parse_immediate(ops[0])
                if v is None or v < 0 or v >= (1 << 32):
                    raise AsmError(filename, idx, f".image_addr must be a u32")
                prog.image_addr = v
                continue

            if mnemonic == ".text":
                section = "text"
                continue

            if mnemonic == ".data":
                section = "data"
                continue

            # Data-only directives.
            if mnemonic in DATA_DIRECTIVES:
                if section != "data":
                    raise AsmError(filename, idx,
                                   f"{mnemonic} only allowed inside .data section")
                ops = split_tokens(rest)

                if mnemonic == ".word":
                    if not ops:
                        raise AsmError(filename, idx, ".word requires values")
                    for t in ops:
                        imm = parse_immediate(t)
                        if imm is not None:
                            if not (-(1 << 31) <= imm <= (1 << 32) - 1):
                                raise AsmError(filename, idx,
                                               f".word value {imm} out of 32-bit range")
                            prog.data_chunks.append(
                                DataChunk(filename, idx, data_off, "raw",
                                          struct.pack("<I", imm & 0xFFFFFFFF))
                            )
                        else:
                            if not _IDENT_RE.match(t):
                                raise AsmError(filename, idx,
                                               f".word: expected integer or label, got {t!r}")
                            prog.data_chunks.append(
                                DataChunk(filename, idx, data_off, "label_word", t)
                            )
                        data_off += 4
                    continue

                if mnemonic == ".half":
                    if not ops:
                        raise AsmError(filename, idx, ".half requires values")
                    for t in ops:
                        imm = parse_immediate(t)
                        if imm is None:
                            raise AsmError(filename, idx, f".half: expected integer, got {t!r}")
                        if not (-(1 << 15) <= imm <= (1 << 16) - 1):
                            raise AsmError(filename, idx,
                                           f".half value {imm} out of 16-bit range")
                        prog.data_chunks.append(
                            DataChunk(filename, idx, data_off, "raw",
                                      struct.pack("<H", imm & 0xFFFF))
                        )
                        data_off += 2
                    continue

                if mnemonic == ".byte":
                    if not ops:
                        raise AsmError(filename, idx, ".byte requires values")
                    for t in ops:
                        imm = parse_immediate(t)
                        if imm is None:
                            raise AsmError(filename, idx, f".byte: expected integer, got {t!r}")
                        if not (-128 <= imm <= 255):
                            raise AsmError(filename, idx,
                                           f".byte value {imm} out of range -128..255")
                        prog.data_chunks.append(
                            DataChunk(filename, idx, data_off, "raw",
                                      bytes([imm & 0xFF]))
                        )
                        data_off += 1
                    continue

                if mnemonic == ".string":
                    if len(ops) != 1:
                        raise AsmError(filename, idx, ".string expects a single quoted string")
                    b = decode_string_literal(ops[0], filename, idx) + b"\x00"
                    prog.data_chunks.append(
                        DataChunk(filename, idx, data_off, "raw", b)
                    )
                    data_off += len(b)
                    continue

                if mnemonic == ".ascii":
                    if len(ops) != 1:
                        raise AsmError(filename, idx, ".ascii expects a single quoted string")
                    b = decode_string_literal(ops[0], filename, idx)
                    prog.data_chunks.append(
                        DataChunk(filename, idx, data_off, "raw", b)
                    )
                    data_off += len(b)
                    continue

                if mnemonic == ".zero":
                    if len(ops) != 1:
                        raise AsmError(filename, idx, ".zero expects a single integer")
                    n = parse_immediate(ops[0])
                    if n is None or n < 0:
                        raise AsmError(filename, idx, f".zero expects non-negative integer")
                    prog.data_chunks.append(
                        DataChunk(filename, idx, data_off, "raw", b"\x00" * n)
                    )
                    data_off += n
                    continue

                if mnemonic == ".align":
                    if len(ops) != 1:
                        raise AsmError(filename, idx, ".align expects a single integer")
                    k = parse_immediate(ops[0])
                    if k is None or not (0 <= k <= 12):
                        raise AsmError(filename, idx, ".align exponent must be 0..12")
                    boundary = 1 << k
                    target = _align_up(data_off, boundary)
                    pad = target - data_off
                    if pad:
                        prog.data_chunks.append(
                            DataChunk(filename, idx, data_off, "raw", b"\x00" * pad)
                        )
                    data_off = target
                    continue

            raise AsmError(filename, idx, f"unknown directive '{mnemonic}'")

        # --- Instructions (must be in .text) ---------------------------
        if section != "text":
            raise AsmError(filename, idx,
                           f"instruction '{mnemonic}' outside .text section")

        if mnemonic not in ALL_MNEMONICS:
            raise AsmError(filename, idx, f"unknown mnemonic '{mnemonic}'")

        operands = split_tokens(rest)
        sl = SourceLine(filename, idx, mnemonic, operands)
        sl.pc = pc
        prog.instr_lines.append(sl)

        # How many 64-bit words does this source line occupy?
        size_words = 1
        if mnemonic == "li":
            if len(operands) != 2:
                raise AsmError(filename, idx, "li expects 2 operands")
            imm = _parse_imm_or_fail(operands[1], filename, idx)
            size_words = _li_size_words(imm)
        elif mnemonic == "la":
            # Always 2 instructions (lui + addi), even if the final address
            # would fit in 12 bits — keeps addressing predictable.
            if len(operands) != 2:
                raise AsmError(filename, idx, "la expects 2 operands")
            size_words = 2
        pc += 8 * size_words

    prog.text_words = pc // 8
    prog.data_size = data_off
    return prog


# -----------------------------------------------------------------------------
# Pass 2: encode
# -----------------------------------------------------------------------------


def _expect_n(sl: SourceLine, n: int) -> None:
    if len(sl.operands) != n:
        raise AsmError(sl.filename, sl.lineno,
                       f"{sl.mnemonic} expects {n} operand(s), got {len(sl.operands)}")


def _label_abs_addr(prog: ParsedProgram, name: str, filename: str, lineno: int,
                    image_addr: int) -> int:
    """Return the absolute address of a label (text labels: image_addr + pc;
    data labels: image_addr + text_size + offset)."""
    if name in prog.code_labels:
        return (image_addr + prog.code_labels[name]) & 0xFFFFFFFF
    if name in prog.data_labels:
        return (image_addr + prog.text_words * 8 + prog.data_labels[name]) & 0xFFFFFFFF
    raise AsmError(filename, lineno, f"undefined label '{name}'")


def _lui_addi_pair(value32: int, rd: int) -> List[int]:
    """Emit the standard lui+addi pair that leaves `value32` (u32) in rd,
    applying the lo12-sign-extension correction."""
    lo12 = value32 & 0xFFF
    if lo12 & 0x800:
        lo12_signed = lo12 - 0x1000
    else:
        lo12_signed = lo12
    hi20 = ((value32 - lo12_signed) >> 12) & 0xFFFFF
    words = [Encoder.u(opcode=0x37, rd=rd, imm20=hi20)]
    words.append(Encoder.i(opcode=0x13, rd=rd, funct3=0, rs1=rd, imm=lo12_signed))
    return words


def encode_line(sl: SourceLine, prog: ParsedProgram, image_addr: int) -> List[int]:
    m = sl.mnemonic
    # Label resolution helpers closed over `prog` + current PC.
    def resolve_branch_target(tgt_tok: str) -> int:
        imm = parse_immediate(tgt_tok)
        if imm is not None:
            return imm
        if tgt_tok not in prog.code_labels:
            raise AsmError(sl.filename, sl.lineno,
                           f"undefined branch label '{tgt_tok}' (data labels cannot be branch targets)")
        return prog.code_labels[tgt_tok] - sl.pc

    try:
        if m in R_INSTRS:
            _expect_n(sl, 3)
            funct3, funct7 = R_INSTRS[m]
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs1 = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            rs2 = _parse_reg_or_fail(sl.operands[2], sl.filename, sl.lineno)
            return [Encoder.r(opcode=0x33, rd=rd, funct3=funct3,
                              rs1=rs1, rs2=rs2, funct7=funct7)]

        if m in M_INSTRS:
            _expect_n(sl, 3)
            funct3, funct7 = M_INSTRS[m]
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs1 = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            rs2 = _parse_reg_or_fail(sl.operands[2], sl.filename, sl.lineno)
            return [Encoder.r(opcode=0x33, rd=rd, funct3=funct3,
                              rs1=rs1, rs2=rs2, funct7=funct7)]

        if m in I_ALU_INSTRS:
            _expect_n(sl, 3)
            funct3 = I_ALU_INSTRS[m]
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs1 = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            imm = _parse_imm_or_fail(sl.operands[2], sl.filename, sl.lineno)
            return [Encoder.i(opcode=0x13, rd=rd, funct3=funct3, rs1=rs1, imm=imm)]

        if m in I_SHIFT_INSTRS:
            _expect_n(sl, 3)
            funct3, funct7_top = I_SHIFT_INSTRS[m]
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs1 = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            shamt = _parse_imm_or_fail(sl.operands[2], sl.filename, sl.lineno)
            if not (0 <= shamt <= 31):
                raise AsmError(sl.filename, sl.lineno,
                               f"shift amount {shamt} out of range 0..31")
            imm12 = (funct7_top << 5) | shamt
            return [Encoder.i_unsigned(opcode=0x13, rd=rd, funct3=funct3,
                                       rs1=rs1, imm=imm12)]

        if m in LOAD_INSTRS:
            _expect_n(sl, 2)
            funct3 = LOAD_INSTRS[m]
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm, rs1 = _parse_mem_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.i(opcode=0x03, rd=rd, funct3=funct3, rs1=rs1, imm=imm)]

        if m in STORE_INSTRS:
            _expect_n(sl, 2)
            funct3 = STORE_INSTRS[m]
            rs2 = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm, rs1 = _parse_mem_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.s(opcode=0x23, funct3=funct3, rs1=rs1, rs2=rs2, imm=imm)]

        if m in BRANCH_INSTRS:
            _expect_n(sl, 3)
            funct3 = BRANCH_INSTRS[m]
            rs1 = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs2 = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            imm = resolve_branch_target(sl.operands[2])
            if not (-(1 << 12) <= imm <= (1 << 12) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"branch offset {imm} out of range -4096..4095")
            return [Encoder.b(opcode=0x63, funct3=funct3, rs1=rs1, rs2=rs2, imm=imm)]

        if m == "jal":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm = resolve_branch_target(sl.operands[1])
            if not (-(1 << 20) <= imm <= (1 << 20) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"jal offset {imm} out of range -1048576..1048575")
            return [Encoder.j(opcode=0x6F, rd=rd, imm=imm)]

        if m == "jalr":
            if len(sl.operands) == 3:
                rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
                rs1 = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
                imm = _parse_imm_or_fail(sl.operands[2], sl.filename, sl.lineno)
            elif len(sl.operands) == 2:
                rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
                imm, rs1 = _parse_mem_or_fail(sl.operands[1], sl.filename, sl.lineno)
            else:
                raise AsmError(sl.filename, sl.lineno,
                               f"jalr expects 'rd, rs1, imm' or 'rd, imm(rs1)'")
            return [Encoder.i(opcode=0x67, rd=rd, funct3=0, rs1=rs1, imm=imm)]

        if m == "lui":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm = _parse_imm_or_fail(sl.operands[1], sl.filename, sl.lineno)
            if not (0 <= imm <= 0xFFFFF) and not (-(1 << 19) <= imm <= -1):
                raise AsmError(sl.filename, sl.lineno,
                               f"lui imm {imm} out of range")
            return [Encoder.u(opcode=0x37, rd=rd, imm20=imm & 0xFFFFF)]

        if m == "auipc":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm = _parse_imm_or_fail(sl.operands[1], sl.filename, sl.lineno)
            if not (0 <= imm <= 0xFFFFF) and not (-(1 << 19) <= imm <= -1):
                raise AsmError(sl.filename, sl.lineno,
                               f"auipc imm {imm} out of range")
            return [Encoder.u(opcode=0x17, rd=rd, imm20=imm & 0xFFFFF)]

        if m == "ecall":
            _expect_n(sl, 0)
            return [Encoder.i(opcode=0x73, rd=0, funct3=0, rs1=0, imm=0x000)]
        if m == "ebreak":
            _expect_n(sl, 0)
            return [Encoder.i(opcode=0x73, rd=0, funct3=0, rs1=0, imm=0x001)]

        # ----- pseudo-instructions -----
        if m == "nop":
            _expect_n(sl, 0)
            return [Encoder.i(opcode=0x13, rd=0, funct3=0, rs1=0, imm=0)]

        if m == "mv":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.i(opcode=0x13, rd=rd, funct3=0, rs1=rs, imm=0)]

        if m == "j":
            _expect_n(sl, 1)
            imm = resolve_branch_target(sl.operands[0])
            if not (-(1 << 20) <= imm <= (1 << 20) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"j offset {imm} out of range")
            return [Encoder.j(opcode=0x6F, rd=0, imm=imm)]

        if m == "ret":
            _expect_n(sl, 0)
            return [Encoder.i(opcode=0x67, rd=0, funct3=0, rs1=1, imm=0)]

        if m == "call":
            _expect_n(sl, 1)
            imm = resolve_branch_target(sl.operands[0])
            if not (-(1 << 20) <= imm <= (1 << 20) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"call offset {imm} out of range")
            return [Encoder.j(opcode=0x6F, rd=1, imm=imm)]

        if m == "tail":
            _expect_n(sl, 1)
            imm = resolve_branch_target(sl.operands[0])
            if not (-(1 << 20) <= imm <= (1 << 20) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"tail offset {imm} out of range")
            return [Encoder.j(opcode=0x6F, rd=0, imm=imm)]

        if m == "neg":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.r(opcode=0x33, rd=rd, funct3=0, rs1=0, rs2=rs, funct7=0x20)]

        if m == "not":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.i(opcode=0x13, rd=rd, funct3=4, rs1=rs, imm=-1)]

        if m == "seqz":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.i(opcode=0x13, rd=rd, funct3=3, rs1=rs, imm=1)]

        if m == "snez":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            rs = _parse_reg_or_fail(sl.operands[1], sl.filename, sl.lineno)
            return [Encoder.r(opcode=0x33, rd=rd, funct3=3, rs1=0, rs2=rs, funct7=0x00)]

        if m in ("beqz", "bnez", "bltz", "bgez", "bgtz", "blez"):
            _expect_n(sl, 2)
            rs = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm = resolve_branch_target(sl.operands[1])
            if not (-(1 << 12) <= imm <= (1 << 12) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"branch offset {imm} out of range -4096..4095")
            if m == "beqz":
                return [Encoder.b(opcode=0x63, funct3=0, rs1=rs, rs2=0, imm=imm)]
            if m == "bnez":
                return [Encoder.b(opcode=0x63, funct3=1, rs1=rs, rs2=0, imm=imm)]
            if m == "bltz":
                return [Encoder.b(opcode=0x63, funct3=4, rs1=rs, rs2=0, imm=imm)]
            if m == "bgez":
                return [Encoder.b(opcode=0x63, funct3=5, rs1=rs, rs2=0, imm=imm)]
            if m == "bgtz":
                # blt x0, rs  -> taken iff rs > 0
                return [Encoder.b(opcode=0x63, funct3=4, rs1=0, rs2=rs, imm=imm)]
            if m == "blez":
                # bge x0, rs  -> taken iff 0 >= rs iff rs <= 0
                return [Encoder.b(opcode=0x63, funct3=5, rs1=0, rs2=rs, imm=imm)]

        if m == "la":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            label = sl.operands[1]
            if not _IDENT_RE.match(label):
                raise AsmError(sl.filename, sl.lineno, f"la target must be a label")
            addr = _label_abs_addr(prog, label, sl.filename, sl.lineno, image_addr)
            return _lui_addi_pair(addr & 0xFFFFFFFF, rd)

        if m == "li":
            _expect_n(sl, 2)
            rd = _parse_reg_or_fail(sl.operands[0], sl.filename, sl.lineno)
            imm = _parse_imm_or_fail(sl.operands[1], sl.filename, sl.lineno)
            if not (-(1 << 31) <= imm <= (1 << 32) - 1):
                raise AsmError(sl.filename, sl.lineno,
                               f"li immediate {imm} out of 32-bit range")
            if imm >= (1 << 31):
                imm32 = imm - (1 << 32)
            else:
                imm32 = imm
            if -(1 << 11) <= imm32 <= (1 << 11) - 1:
                return [Encoder.i(opcode=0x13, rd=rd, funct3=0, rs1=0, imm=imm32)]
            return _lui_addi_pair(imm & 0xFFFFFFFF if imm >= 0 else (imm + (1 << 32)) & 0xFFFFFFFF, rd)

        raise AsmError(sl.filename, sl.lineno, f"unknown mnemonic '{m}'")

    except ValueError as e:
        raise AsmError(sl.filename, sl.lineno, str(e))


# -----------------------------------------------------------------------------
# Top-level assemble (v2 binary)
# -----------------------------------------------------------------------------


MAGIC = b"RVXBIN\0\0"
VERSION = 2


def assemble(text: str, filename: str = "<input>") -> bytes:
    prog = parse_source(text, filename)
    image_addr = prog.image_addr if prog.image_addr is not None else DEFAULT_IMAGE_ADDR

    # Emit instructions.
    words: List[int] = []
    for sl in prog.instr_lines:
        encoded = encode_line(sl, prog, image_addr)
        expected = (sl.pc // 8 + len(encoded)) * 8
        if sl.mnemonic == "li":
            pass   # size matches what pass 1 reserved (same rule)
        elif sl.mnemonic == "la":
            assert len(encoded) == 2
        else:
            assert len(encoded) == 1
        words.extend(encoded)

    if len(words) != prog.text_words:
        raise AsmError(filename, 0,
                       f"internal: text_words={prog.text_words} but encoded {len(words)}")

    # Emit data.
    data_buf = bytearray(prog.data_size)
    for chunk in prog.data_chunks:
        if chunk.kind == "raw":
            data_buf[chunk.offset:chunk.offset + len(chunk.value)] = chunk.value
        elif chunk.kind == "label_word":
            addr = _label_abs_addr(prog, chunk.value, chunk.filename, chunk.lineno,
                                   image_addr)
            data_buf[chunk.offset:chunk.offset + 4] = struct.pack("<I", addr & 0xFFFFFFFF)
        else:
            raise AsmError(chunk.filename, chunk.lineno, f"unknown chunk kind: {chunk.kind}")

    # Entry PC defaults to first instruction (absolute, = image_addr).
    if prog.entry_label is not None:
        if prog.entry_label not in prog.code_labels:
            if prog.entry_label in prog.data_labels:
                raise AsmError(filename, 0,
                               f".entry label '{prog.entry_label}' is in .data section")
            raise AsmError(filename, 0, f"undefined .entry label '{prog.entry_label}'")
        entry_pc = (image_addr + prog.code_labels[prog.entry_label]) & 0xFFFFFFFFFFFFFFFF
    else:
        entry_pc = image_addr

    n_instr = len(words)
    data_len = len(data_buf)

    buf = bytearray()
    buf += MAGIC                                     # 0..8
    buf += struct.pack("<II", VERSION, n_instr)      # 8..16
    buf += struct.pack("<Q", entry_pc)               # 16..24
    buf += struct.pack("<Q", image_addr)             # 24..32
    buf += struct.pack("<II", data_len, 0)           # 32..40  (data_len, reserved)
    for w in words:
        buf += struct.pack("<Q", w & 0xFFFFFFFFFFFFFFFF)
    buf += bytes(data_buf)
    return bytes(buf)


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------


def _cli_assemble(input_path: str, output_path: str) -> int:
    try:
        with open(input_path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"rvxas: cannot read {input_path}: {e}", file=sys.stderr)
        return 1

    try:
        blob = assemble(text, filename=input_path)
    except AsmError as e:
        print(str(e), file=sys.stderr)
        return 1

    try:
        with open(output_path, "wb") as f:
            f.write(blob)
    except OSError as e:
        print(f"rvxas: cannot write {output_path}: {e}", file=sys.stderr)
        return 1

    n_instr = struct.unpack_from("<I", blob, 12)[0]
    data_len = struct.unpack_from("<I", blob, 32)[0]
    print(f"wrote {n_instr} instructions + {data_len} data bytes to {output_path}",
          file=sys.stderr)
    return 0


# -----------------------------------------------------------------------------
# Self-test
# -----------------------------------------------------------------------------


def _selftest() -> int:
    failures: List[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)

    # ---------- format-by-format bit-for-bit checks ----------

    w = Encoder.r(opcode=0x33, rd=5, funct3=0, rs1=6, rs2=7, funct7=0)
    expected = 0x33 | (5 << 7) | (0 << 17) | (6 << 20) | (7 << 30) | (0 << 40)
    check(w == expected, f"R-type expected {expected:016x} got {w:016x}")

    w = Encoder.i(opcode=0x13, rd=5, funct3=0, rs1=6, imm=-1)
    expected = 0x13 | (5 << 7) | (0 << 17) | (6 << 20) | (0xFFF << 30)
    check(w == expected, f"I-type expected {expected:016x} got {w:016x}")

    w = Encoder.s(opcode=0x23, funct3=2, rs1=6, rs2=7, imm=4)
    expected = 0x23 | (2 << 17) | (6 << 20) | (7 << 30) | (4 << 40)
    check(w == expected, f"S-type expected {expected:016x} got {w:016x}")

    w = Encoder.b(opcode=0x63, funct3=0, rs1=6, rs2=7, imm=-8)
    imm13 = (-8) & ((1 << 13) - 1)
    expected = 0x63 | (0 << 17) | (6 << 20) | (7 << 30) | (imm13 << 40)
    check(w == expected, f"B-type expected {expected:016x} got {w:016x}")

    w = Encoder.u(opcode=0x37, rd=5, imm20=0xABCDE)
    expected = 0x37 | (5 << 7) | (0xABCDE << 17)
    check(w == expected, f"U-type expected {expected:016x} got {w:016x}")

    w = Encoder.j(opcode=0x6F, rd=5, imm=-16)
    imm21 = (-16) & ((1 << 21) - 1)
    expected = 0x6F | (5 << 7) | (imm21 << 17)
    check(w == expected, f"J-type expected {expected:016x} got {w:016x}")

    # ---------- helpers for header-aware tests ----------

    def _hdr(blob: bytes) -> dict:
        return {
            "magic": blob[:8],
            "version": struct.unpack_from("<I", blob, 8)[0],
            "n_instr": struct.unpack_from("<I", blob, 12)[0],
            "entry_pc": struct.unpack_from("<Q", blob, 16)[0],
            "image_addr": struct.unpack_from("<Q", blob, 24)[0],
            "data_len": struct.unpack_from("<I", blob, 32)[0],
            "reserved": struct.unpack_from("<I", blob, 36)[0],
        }

    HEADER = 40

    def assemble_one(src: str) -> int:
        blob = assemble(src, filename="<test>")
        h = _hdr(blob)
        check(h["magic"] == MAGIC, f"magic mismatch: {h['magic']!r}")
        check(h["version"] == 2, f"version mismatch: {h['version']}")
        check(h["n_instr"] >= 1, "no instructions emitted")
        return struct.unpack("<Q", blob[HEADER:HEADER + 8])[0]

    # ---------- round-trip every supported real mnemonic ----------
    rt_cases = [
        # R-type
        ("add x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 0, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("sub x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 0, "rs1": 2, "rs2": 3, "funct7": 0x20}),
        ("sll x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 1, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("slt x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 2, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("sltu x1, x2, x3", {"opcode": 0x33, "rd": 1, "funct3": 3, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("xor x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 4, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("srl x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 5, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("sra x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 5, "rs1": 2, "rs2": 3, "funct7": 0x20}),
        ("or x1, x2, x3",   {"opcode": 0x33, "rd": 1, "funct3": 6, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        ("and x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 7, "rs1": 2, "rs2": 3, "funct7": 0x00}),
        # M-type
        ("mul x1, x2, x3",    {"opcode": 0x33, "rd": 1, "funct3": 0, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("mulh x1, x2, x3",   {"opcode": 0x33, "rd": 1, "funct3": 1, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("mulhsu x1, x2, x3", {"opcode": 0x33, "rd": 1, "funct3": 2, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("mulhu x1, x2, x3",  {"opcode": 0x33, "rd": 1, "funct3": 3, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("div x1, x2, x3",    {"opcode": 0x33, "rd": 1, "funct3": 4, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("divu x1, x2, x3",   {"opcode": 0x33, "rd": 1, "funct3": 5, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("rem x1, x2, x3",    {"opcode": 0x33, "rd": 1, "funct3": 6, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        ("remu x1, x2, x3",   {"opcode": 0x33, "rd": 1, "funct3": 7, "rs1": 2, "rs2": 3, "funct7": 0x01}),
        # I-type ALU
        ("addi x1, x2, 5",  {"opcode": 0x13, "rd": 1, "funct3": 0, "rs1": 2, "imm_i": 5}),
        ("slti x1, x2, -3", {"opcode": 0x13, "rd": 1, "funct3": 2, "rs1": 2, "imm_i": -3}),
        ("sltiu x1, x2, 7", {"opcode": 0x13, "rd": 1, "funct3": 3, "rs1": 2, "imm_i": 7}),
        ("xori x1, x2, 0xf",{"opcode": 0x13, "rd": 1, "funct3": 4, "rs1": 2, "imm_i": 15}),
        ("ori x1, x2, 0xf", {"opcode": 0x13, "rd": 1, "funct3": 6, "rs1": 2, "imm_i": 15}),
        ("andi x1, x2, 0xf",{"opcode": 0x13, "rd": 1, "funct3": 7, "rs1": 2, "imm_i": 15}),
        # I-type shifts
        ("slli x1, x2, 5",  {"opcode": 0x13, "rd": 1, "funct3": 1, "rs1": 2, "imm_i_u": 5}),
        ("srli x1, x2, 5",  {"opcode": 0x13, "rd": 1, "funct3": 5, "rs1": 2, "imm_i_u": 5}),
        ("srai x1, x2, 5",  {"opcode": 0x13, "rd": 1, "funct3": 5, "rs1": 2, "imm_i_u": (0x20 << 5) | 5}),
        # Loads
        ("lb x1, 4(x2)",    {"opcode": 0x03, "rd": 1, "funct3": 0, "rs1": 2, "imm_i": 4}),
        ("lh x1, -4(x2)",   {"opcode": 0x03, "rd": 1, "funct3": 1, "rs1": 2, "imm_i": -4}),
        ("lw x1, 8(x2)",    {"opcode": 0x03, "rd": 1, "funct3": 2, "rs1": 2, "imm_i": 8}),
        ("lbu x1, 4(x2)",   {"opcode": 0x03, "rd": 1, "funct3": 4, "rs1": 2, "imm_i": 4}),
        ("lhu x1, 4(x2)",   {"opcode": 0x03, "rd": 1, "funct3": 5, "rs1": 2, "imm_i": 4}),
        # Stores
        ("sb x1, 4(x2)",    {"opcode": 0x23, "funct3": 0, "rs1": 2, "rs2": 1, "imm_s": 4}),
        ("sh x1, -8(x2)",   {"opcode": 0x23, "funct3": 1, "rs1": 2, "rs2": 1, "imm_s": -8}),
        ("sw x1, 0(x2)",    {"opcode": 0x23, "funct3": 2, "rs1": 2, "rs2": 1, "imm_s": 0}),
        # JALR
        ("jalr x1, x2, 8",  {"opcode": 0x67, "rd": 1, "funct3": 0, "rs1": 2, "imm_i": 8}),
        ("jalr x1, 8(x2)",  {"opcode": 0x67, "rd": 1, "funct3": 0, "rs1": 2, "imm_i": 8}),
        # Upper imm
        ("lui x1, 0x12345", {"opcode": 0x37, "rd": 1, "imm_u": 0x12345}),
        ("auipc x1, 0x12345", {"opcode": 0x17, "rd": 1, "imm_u": 0x12345}),
        # System
        ("ecall",           {"opcode": 0x73, "rd": 0, "funct3": 0, "rs1": 0, "imm_i": 0}),
        ("ebreak",          {"opcode": 0x73, "rd": 0, "funct3": 0, "rs1": 0, "imm_i": 1}),
    ]
    for src, want in rt_cases:
        try:
            w = assemble_one(src)
        except AsmError as e:
            failures.append(f"round-trip assemble of '{src}' raised: {e}")
            continue
        d = decode(w)
        for k, v in want.items():
            if d[k] != v:
                failures.append(
                    f"round-trip '{src}': field {k} expected {v}, got {d[k]} (word=0x{w:016x})")

    # Branch round-trip via labels.
    src = "loop: beq x1, x2, loop"
    w = assemble_one(src)
    d = decode(w)
    check(d["opcode"] == 0x63 and d["funct3"] == 0 and d["rs1"] == 1 and d["rs2"] == 2 and d["imm_b"] == 0,
          f"branch round-trip failed: {d}")

    # Jal round-trip via label.
    src = "tgt: jal x1, tgt"
    w = assemble_one(src)
    d = decode(w)
    check(d["opcode"] == 0x6F and d["rd"] == 1 and d["imm_j"] == 0,
          f"jal round-trip failed: {d}")

    # ---------- high-register encoding ----------
    src = "add x1000, x999, x1023"
    w = assemble_one(src)
    d = decode(w)
    check(
        d["opcode"] == 0x33 and d["rd"] == 1000 and d["rs1"] == 999 and d["rs2"] == 1023
        and d["funct3"] == 0 and d["funct7"] == 0,
        f"high-reg add failed: rd={d['rd']} rs1={d['rs1']} rs2={d['rs2']}",
    )

    # ---------- pseudo-instruction expansions ----------

    # nop -> addi x0, x0, 0
    w = assemble_one("nop")
    d = decode(w)
    check(d["opcode"] == 0x13 and d["rd"] == 0 and d["rs1"] == 0 and d["funct3"] == 0 and d["imm_i"] == 0,
          f"nop expansion: {d}")

    # mv x5, x6 -> addi x5, x6, 0
    w = assemble_one("mv x5, x6")
    d = decode(w)
    check(d["opcode"] == 0x13 and d["rd"] == 5 and d["rs1"] == 6 and d["funct3"] == 0 and d["imm_i"] == 0,
          f"mv expansion: {d}")

    # j label (forward)
    blob = assemble("j fwd\nfwd: nop\n", filename="<test>")
    n = struct.unpack_from("<I", blob, 12)[0]
    check(n == 2, f"j fwd: expected 2 instr, got {n}")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x6F and d0["rd"] == 0 and d0["imm_j"] == 8,
          f"j label: expected jal x0,+8 got {d0}")

    # ret -> jalr x0, x1, 0
    w = assemble_one("ret")
    d = decode(w)
    check(d["opcode"] == 0x67 and d["rd"] == 0 and d["rs1"] == 1 and d["imm_i"] == 0,
          f"ret expansion: {d}")

    # call label -> jal x1, label
    blob = assemble("call fwd\nfwd: nop\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x6F and d0["rd"] == 1 and d0["imm_j"] == 8,
          f"call expansion: {d0}")

    # tail label -> jal x0, label
    blob = assemble("tail fwd\nfwd: nop\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x6F and d0["rd"] == 0 and d0["imm_j"] == 8,
          f"tail expansion: {d0}")

    # neg rd, rs -> sub rd, x0, rs
    w = assemble_one("neg x5, x6")
    d = decode(w)
    check(d["opcode"] == 0x33 and d["rd"] == 5 and d["funct3"] == 0 and d["rs1"] == 0
          and d["rs2"] == 6 and d["funct7"] == 0x20,
          f"neg expansion: {d}")

    # not rd, rs -> xori rd, rs, -1
    w = assemble_one("not x5, x6")
    d = decode(w)
    check(d["opcode"] == 0x13 and d["rd"] == 5 and d["funct3"] == 4 and d["rs1"] == 6
          and d["imm_i"] == -1, f"not expansion: {d}")

    # seqz rd, rs -> sltiu rd, rs, 1
    w = assemble_one("seqz x5, x6")
    d = decode(w)
    check(d["opcode"] == 0x13 and d["rd"] == 5 and d["funct3"] == 3 and d["rs1"] == 6
          and d["imm_i"] == 1, f"seqz expansion: {d}")

    # snez rd, rs -> sltu rd, x0, rs
    w = assemble_one("snez x5, x6")
    d = decode(w)
    check(d["opcode"] == 0x33 and d["rd"] == 5 and d["funct3"] == 3 and d["rs1"] == 0
          and d["rs2"] == 6 and d["funct7"] == 0x00, f"snez expansion: {d}")

    # beqz rs, label  -> beq rs, x0, label
    blob = assemble("beqz x5, fwd\nfwd: nop\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x63 and d0["funct3"] == 0 and d0["rs1"] == 5
          and d0["rs2"] == 0 and d0["imm_b"] == 8, f"beqz expansion: {d0}")

    # bnez
    blob = assemble("bnez x5, fwd\nfwd: nop\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x63 and d0["funct3"] == 1 and d0["rs1"] == 5
          and d0["rs2"] == 0 and d0["imm_b"] == 8, f"bnez expansion: {d0}")

    # bgtz rs, label  -> blt x0, rs, label
    blob = assemble("bgtz x5, fwd\nfwd: nop\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x63 and d0["funct3"] == 4 and d0["rs1"] == 0
          and d0["rs2"] == 5 and d0["imm_b"] == 8, f"bgtz expansion: {d0}")

    # blez rs, label  -> bge x0, rs, label
    blob = assemble("blez x5, fwd\nfwd: nop\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    d0 = decode(w0)
    check(d0["opcode"] == 0x63 and d0["funct3"] == 5 and d0["rs1"] == 0
          and d0["rs2"] == 5 and d0["imm_b"] == 8, f"blez expansion: {d0}")

    # ---------- li ----------

    # li small (single addi)
    blob = assemble("li x5, 5\n", filename="<test>")
    n = struct.unpack_from("<I", blob, 12)[0]
    check(n == 1, f"li small: expected 1 instr, got {n}")
    d = decode(struct.unpack_from("<Q", blob, HEADER)[0])
    check(d["opcode"] == 0x13 and d["rd"] == 5 and d["rs1"] == 0 and d["imm_i"] == 5,
          f"li small: {d}")

    # li large positive
    blob = assemble("li x5, 0x12345\n", filename="<test>")
    n = struct.unpack_from("<I", blob, 12)[0]
    check(n == 2, f"li big: expected 2 instr, got {n}")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    w1 = struct.unpack_from("<Q", blob, HEADER + 8)[0]
    d0 = decode(w0); d1 = decode(w1)
    check(d0["opcode"] == 0x37 and d0["rd"] == 5 and d0["imm_u"] == 0x12,
          f"li big lui: {d0}")
    check(d1["opcode"] == 0x13 and d1["rd"] == 5 and d1["rs1"] == 5 and d1["imm_i"] == 0x345,
          f"li big addi: {d1}")

    # li with lo12 sign-extension correction: 0x800
    blob = assemble("li x5, 0x800\n", filename="<test>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    w1 = struct.unpack_from("<Q", blob, HEADER + 8)[0]
    d0 = decode(w0); d1 = decode(w1)
    val = (d0["imm_u"] << 12) + d1["imm_i"]
    if val < 0:
        val += (1 << 32)
    check(val == 0x800, f"li 0x800 reconstructs to {val:#x}")
    check(d0["imm_u"] == 1, f"li 0x800 hi20 expected 1, got {d0['imm_u']}")
    check(d1["imm_i"] == -2048, f"li 0x800 lo12 expected -2048, got {d1['imm_i']}")

    # li negative
    blob = assemble("li x5, -1\n", filename="<test>")
    n = struct.unpack_from("<I", blob, 12)[0]
    check(n == 1, f"li -1: expected 1 instr, got {n}")
    d = decode(struct.unpack_from("<Q", blob, HEADER)[0])
    check(d["imm_i"] == -1, f"li -1: imm={d['imm_i']}")

    # li negative big: -0x12345
    blob = assemble("li x5, -0x12345\n", filename="<test>")
    n = struct.unpack_from("<I", blob, 12)[0]
    check(n == 2, f"li -0x12345: expected 2 instr, got {n}")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    w1 = struct.unpack_from("<Q", blob, HEADER + 8)[0]
    d0 = decode(w0); d1 = decode(w1)
    val = (d0["imm_u"] << 12) + d1["imm_i"]
    val &= 0xFFFFFFFF
    if val >= (1 << 31):
        val -= (1 << 32)
    check(val == -0x12345, f"li -0x12345 reconstructs to {val}")

    # ---------- negative immediate sign-extension ----------
    w = assemble_one("addi x1, x0, -1")
    d = decode(w)
    check(d["imm_i"] == -1 and d["imm_i_u"] == 0xFFF,
          f"addi -1: imm_i={d['imm_i']} raw={d['imm_i_u']:#x}")

    # ---------- forward + backward branches in a small program ----------
    program = """
        .entry start
        start:
            addi x1, x0, 0
            addi x2, x0, 10
        loop:
            addi x1, x1, 1
            blt x1, x2, loop
            beq x0, x0, end
            addi x1, x1, 99
        end:
            ebreak
    """
    blob = assemble(program, filename="<prog>")
    n = struct.unpack_from("<I", blob, 12)[0]
    check(n == 7, f"program: expected 7 instructions, got {n}")
    entry_pc = struct.unpack_from("<Q", blob, 16)[0]
    image_addr = struct.unpack_from("<Q", blob, 24)[0]
    check(image_addr == DEFAULT_IMAGE_ADDR,
          f"default image_addr expected {DEFAULT_IMAGE_ADDR:#x}, got {image_addr:#x}")
    check(entry_pc == image_addr, f"entry_pc expected {image_addr:#x}, got {entry_pc:#x}")
    insns = [struct.unpack_from("<Q", blob, HEADER + 8 * i)[0] for i in range(n)]
    d_blt = decode(insns[3])
    check(d_blt["opcode"] == 0x63 and d_blt["funct3"] == 4 and d_blt["imm_b"] == -8,
          f"blt branch offset: {d_blt}")
    d_beq = decode(insns[4])
    check(d_beq["opcode"] == 0x63 and d_beq["funct3"] == 0 and d_beq["imm_b"] == 16,
          f"beq forward offset: {d_beq}")

    # ---------- .entry directive ----------
    blob = assemble(".entry main\nfoo: nop\nmain: nop\n", filename="<e>")
    entry_pc = struct.unpack_from("<Q", blob, 16)[0]
    image_addr = struct.unpack_from("<Q", blob, 24)[0]
    check(entry_pc == image_addr + 8,
          f".entry main: expected pc={image_addr+8}, got {entry_pc}")

    # ---------- v2 header bytes ----------
    blob = assemble("nop\nnop\n", filename="<hdr>")
    check(blob[:8] == b"RVXBIN\0\0", f"magic mismatch: {blob[:8]!r}")
    check(struct.unpack_from("<I", blob, 8)[0] == 2, "version field")
    check(struct.unpack_from("<I", blob, 12)[0] == 2, "n_instr field")
    check(struct.unpack_from("<Q", blob, 16)[0] == DEFAULT_IMAGE_ADDR,
          "entry_pc field")
    check(struct.unpack_from("<Q", blob, 24)[0] == DEFAULT_IMAGE_ADDR,
          "image_addr field")
    check(struct.unpack_from("<I", blob, 32)[0] == 0, "data_len field")
    check(struct.unpack_from("<I", blob, 36)[0] == 0, "reserved field")
    check(len(blob) == HEADER + 2 * 8, f"blob size expected {HEADER+16}, got {len(blob)}")

    # ---------- .image_addr override ----------
    blob = assemble(".image_addr 0x20000\nnop\n", filename="<ia>")
    check(struct.unpack_from("<Q", blob, 24)[0] == 0x20000,
          ".image_addr override failed")

    # ---------- .data section with every directive ----------
    src = """
        .entry start
        .text
        start:
            la   x5, buf
            lw   x6, 0(x5)
            ebreak
        .data
        buf:
            .word 0xAABBCCDD, 0x11223344
            .byte 1, 2, 3, 250
            .half 0x1234
            .string "hi"
            .ascii "ab"
            .zero 3
            .align 2
        tail:
            .word buf
    """
    blob = assemble(src, filename="<data>")
    h = _hdr(blob)
    check(h["version"] == 2, f"data bin version: {h['version']}")
    check(h["n_instr"] == 4, f"data bin n_instr: {h['n_instr']}")
    check(h["image_addr"] == DEFAULT_IMAGE_ADDR, f"data bin image_addr: {h['image_addr']:#x}")
    # data_len should be 4+4 + 4 + 2 + 3 ("hi\0") + 2 ("ab") + 3 + align_pad + 4
    # Let's compute explicitly: base offset after directives
    expected_data = []
    expected_data += [0xDD, 0xCC, 0xBB, 0xAA, 0x44, 0x33, 0x22, 0x11]    # words (8)
    expected_data += [1, 2, 3, 250]                                       # bytes (4)
    expected_data += [0x34, 0x12]                                         # half (2)
    expected_data += list(b"hi\x00")                                      # string (3)
    expected_data += list(b"ab")                                          # ascii (2)
    expected_data += [0, 0, 0]                                            # zero (3)
    # offset now = 8+4+2+3+2+3 = 22. align-4 pads to 24, 2 pad bytes.
    expected_data += [0, 0]
    # tail: .word buf (pointer to start of data section = image_addr + n_instr*8)
    tail_value = DEFAULT_IMAGE_ADDR + 4 * 8    # buf is at offset 0 of data
    expected_data += list(struct.pack("<I", tail_value))

    check(h["data_len"] == len(expected_data),
          f"data_len expected {len(expected_data)}, got {h['data_len']}")
    data_start = HEADER + h["n_instr"] * 8
    actual_data = list(blob[data_start:data_start + h["data_len"]])
    check(actual_data == expected_data,
          f"data bytes mismatch:\n  expected {expected_data}\n  got      {actual_data}")

    # ---------- la expansion ----------
    # buf address = image_addr + 4*8 = 0x10020. lo12=0x020. hi20 = 0x10.
    # Since lo12=0x020 (positive, <0x800), no correction needed.
    la_src = """
        .text
        la   x5, buf
        ebreak
        .data
        buf:
            .zero 8
    """
    blob = assemble(la_src, filename="<la>")
    w0 = struct.unpack_from("<Q", blob, HEADER)[0]
    w1 = struct.unpack_from("<Q", blob, HEADER + 8)[0]
    d0 = decode(w0); d1 = decode(w1)
    expected_addr = DEFAULT_IMAGE_ADDR + 3 * 8   # la(2) + ebreak(1) = 3 insns
    lo12 = expected_addr & 0xFFF
    if lo12 & 0x800:
        lo12_signed = lo12 - 0x1000
    else:
        lo12_signed = lo12
    hi20 = ((expected_addr - lo12_signed) >> 12) & 0xFFFFF
    check(d0["opcode"] == 0x37 and d0["rd"] == 5 and d0["imm_u"] == hi20,
          f"la lui: expected hi20={hi20:#x}, got {d0['imm_u']:#x}")
    check(d1["opcode"] == 0x13 and d1["rd"] == 5 and d1["rs1"] == 5
          and d1["imm_i"] == lo12_signed,
          f"la addi: expected lo12={lo12_signed}, got {d1['imm_i']}")

    # la to an address with lo12>=0x800 (sign correction applies).
    # Use image_addr=0x10000 and force buf to land at 0x10800.
    la_src2 = """
        .image_addr 0x10000
        .text
    """
    # 0x800/8 = 0x100 = 256 instructions so buf hits 0x10800.
    la_src2 += "\n".join(["nop"] * 256) + "\n"
    la_src2 += "la x5, buf\n.data\nbuf:\n.zero 8\n"
    blob = assemble(la_src2, filename="<la2>")
    # instruction index of la = 256 (after 256 nops).
    w0 = struct.unpack_from("<Q", blob, HEADER + 256 * 8)[0]
    w1 = struct.unpack_from("<Q", blob, HEADER + 256 * 8 + 8)[0]
    d0 = decode(w0); d1 = decode(w1)
    # buf is at image_addr + (256 + 2) * 8 = 0x10000 + 258*8 = 0x10810 ... let's compute
    buf_addr = 0x10000 + (256 + 2) * 8
    lo12 = buf_addr & 0xFFF
    if lo12 & 0x800:
        lo12_signed = lo12 - 0x1000
        hi20 = ((buf_addr - lo12_signed) >> 12) & 0xFFFFF
    else:
        lo12_signed = lo12
        hi20 = (buf_addr >> 12) & 0xFFFFF
    check(d0["imm_u"] == hi20,
          f"la signcorrect: hi20 expected {hi20:#x}, got {d0['imm_u']:#x}")
    check(d1["imm_i"] == lo12_signed,
          f"la signcorrect: lo12 expected {lo12_signed}, got {d1['imm_i']}")
    # Verify reconstructed value equals buf_addr.
    recon = ((d0["imm_u"] << 12) + d1["imm_i"]) & 0xFFFFFFFF
    check(recon == buf_addr,
          f"la reconstruction expected {buf_addr:#x}, got {recon:#x}")

    # ---------- labels across sections ----------
    src_cross = """
        .text
        start:
            la x5, label_in_data
            la x6, label_in_text
            ebreak
        label_in_text:
            nop
        .data
        label_in_data:
            .word 0xDEADBEEF
    """
    blob = assemble(src_cross, filename="<cross>")
    h = _hdr(blob)
    # la uses 2 insns each, plus ebreak + nop = 2+2+1+1 = 6 instructions.
    check(h["n_instr"] == 6, f"cross n_instr expected 6, got {h['n_instr']}")

    # ---------- error paths via the CLI (capture stderr) ----------

    def run_cli(src: str) -> Tuple[int, str]:
        with tempfile.TemporaryDirectory() as td:
            inp = os.path.join(td, "in.s")
            outp = os.path.join(td, "out.rvxb")
            with open(inp, "w") as f:
                f.write(src)
            old = sys.stderr
            sys.stderr = io.StringIO()
            try:
                rc = _cli_assemble(inp, outp)
                err = sys.stderr.getvalue()
            finally:
                sys.stderr = old
            return rc, err.replace(inp, "TMP")

    error_cases = [
        ("addi x1024, x0, 0\n",   "out of range 0..1023"),
        ("addi x1, x0, 4096\n",   "12-bit signed"),
        ("addi x1, x0, -4097\n",  "12-bit signed"),
        ("foo x1, x2, x3\n",      "unknown mnemonic"),
        ("beq x1, x2, missing\n", "undefined"),
        ("addi x1\n",             "expects 3 operand"),
        ("slli x1, x2, 32\n",     "out of range"),
        ("beq x1, x2, 4096\n",    "branch offset"),
    ]
    for src, want_substr in error_cases:
        rc, err = run_cli(src)
        check(rc != 0, f"error case '{src.strip()}' should have failed but rc=0; err={err!r}")
        check(":1: error:" in err or ":2: error:" in err,
              f"error case '{src.strip()}' missing 'file:line: error:' format; err={err!r}")
        check(want_substr in err,
              f"error case '{src.strip()}' should mention {want_substr!r}; err={err!r}")

    rc, err = run_cli("foo: nop\nfoo: nop\n")
    check(rc != 0 and "duplicate label" in err, f"duplicate label not detected: {err!r}")

    rc, err = run_cli(".entry nowhere\nnop\n")
    check(rc != 0 and ("undefined" in err and "nowhere" in err),
          f"undefined .entry label not detected: {err!r}")

    # ---------- success-path CLI smoke test ----------
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "ok.s")
        outp = os.path.join(td, "ok.rvxb")
        with open(inp, "w") as f:
            f.write("nop\nnop\n")
        old = sys.stderr
        sys.stderr = io.StringIO()
        try:
            rc = _cli_assemble(inp, outp)
            err = sys.stderr.getvalue()
        finally:
            sys.stderr = old
        check(rc == 0, f"cli success: rc={rc}")
        check("wrote 2 instructions" in err, f"cli success message missing: {err!r}")
        with open(outp, "rb") as f:
            data = f.read()
        check(data[:8] == MAGIC, f"output magic mismatch: {data[:8]!r}")
        check(struct.unpack("<I", data[8:12])[0] == 2, "version field")
        check(struct.unpack("<I", data[12:16])[0] == 2, "n_instr field")

    # ---------- Report ----------
    if failures:
        print(f"selftest: {len(failures)} failure(s)", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1
    print("selftest: OK")
    return 0


# -----------------------------------------------------------------------------
# Entry point
# -----------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="rvxas", description="RISCV-X assembler")
    p.add_argument("input", nargs="?", help="input .s file")
    p.add_argument("-o", "--output", help="output .rvxb file")
    p.add_argument("--selftest", action="store_true", help="run in-process unit tests and exit")
    args = p.parse_args(argv)

    if args.selftest:
        return _selftest()

    if not args.input or not args.output:
        p.error("input and -o output are both required (or pass --selftest)")
    return _cli_assemble(args.input, args.output)


if __name__ == "__main__":
    sys.exit(main())
