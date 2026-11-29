#!/usr/bin/env python3
"""RV32IM(+Zicsr, mret/wfi) 과제용 어셈블러.

단일 .s 파일을 읽어 0x00010000에 적재되는 리틀엔디안 raw binary(.bin)와
선택적으로 리스팅(.lst)을 생성한다. 표준 라이브러리만 사용한다.

처리 순서:
    parse_source()      소스 → Statement 목록 (라벨·명령·피연산자, 행 번호 보존)
    collect_symbols()   .equ 상수 해석, 라벨 이름 수집, 이름 충돌 진단
    layout()            Pass 1: text → data → bss 순서로 절대 주소 배치
    generate()          Pass 2: 참조 해결, 의사 명령어 확장, 기계어·데이터 생성
    main()              오류가 없을 때만 .bin / .lst 저장 (임시 파일 후 교체)
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# 상수: 메모리 배치
# ---------------------------------------------------------------------------

TEXT_START = 0x00010000
STACK_TOP = 0x00040000
SECTION_ALIGN = 16
ADDRESS_LIMIT = 1 << 32
SECTIONS = ("text", "data", "bss")
SECTION_KIND = {"text": "T", "data": "D", "bss": "B"}

# 내장 심볼 이름 (값은 배치 후 결정)
BUILTIN_NAMES = ("TEXT_START", "_data_start", "_bss_start", "_bss_end", "_stack_top")

# ---------------------------------------------------------------------------
# 상수: 레지스터와 CSR
# ---------------------------------------------------------------------------

ABI_NAMES = [
    "zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2",
    "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5",
    "a6", "a7", "s2", "s3", "s4", "s5", "s6", "s7",
    "s8", "s9", "s10", "s11", "t3", "t4", "t5", "t6",
]
REGISTERS = {f"x{i}": i for i in range(32)}
REGISTERS.update({name: i for i, name in enumerate(ABI_NAMES)})
REGISTERS["fp"] = 8

CSR_NAMES = {
    "mstatus": 0x300,
    "mie": 0x304,
    "mtvec": 0x305,
    "mscratch": 0x340,
    "mepc": 0x341,
    "mcause": 0x342,
    "mtval": 0x343,
    "mip": 0x344,
    "mhartid": 0xF14,
}
CSR_NUMBER_NAMES = {v: k for k, v in CSR_NAMES.items()}

# ---------------------------------------------------------------------------
# 상수: 실제 명령어 56개 (형식, opcode, funct3, funct7/상위비트/고정워드)
# ---------------------------------------------------------------------------

OP_R, OP_IMM, OP_LOAD, OP_STORE = 0x33, 0x13, 0x03, 0x23
OP_BRANCH, OP_JALR, OP_JAL = 0x63, 0x67, 0x6F
OP_LUI, OP_AUIPC, OP_SYSTEM = 0x37, 0x17, 0x73

INSTRUCTIONS: dict[str, tuple] = {}


def _define(fmt: str, opcode: int, table: dict[str, tuple]) -> None:
    for name, fields in table.items():
        INSTRUCTIONS[name] = (fmt, opcode) + fields


_define("R", OP_R, {
    "add": (0, 0x00), "sub": (0, 0x20), "sll": (1, 0x00), "slt": (2, 0x00),
    "sltu": (3, 0x00), "xor": (4, 0x00), "srl": (5, 0x00), "sra": (5, 0x20),
    "or": (6, 0x00), "and": (7, 0x00),
    "mul": (0, 0x01), "mulh": (1, 0x01), "mulhsu": (2, 0x01), "mulhu": (3, 0x01),
    "div": (4, 0x01), "divu": (5, 0x01), "rem": (6, 0x01), "remu": (7, 0x01),
})
_define("I", OP_IMM, {
    "addi": (0,), "slti": (2,), "sltiu": (3,), "xori": (4,), "ori": (6,), "andi": (7,),
})
_define("SHIFT", OP_IMM, {"slli": (1, 0x00), "srli": (5, 0x00), "srai": (5, 0x20)})
_define("LOAD", OP_LOAD, {"lb": (0,), "lh": (1,), "lw": (2,), "lbu": (4,), "lhu": (5,)})
_define("LOAD", OP_JALR, {"jalr": (0,)})
_define("S", OP_STORE, {"sb": (0,), "sh": (1,), "sw": (2,)})
_define("B", OP_BRANCH, {
    "beq": (0,), "bne": (1,), "blt": (4,), "bge": (5,), "bltu": (6,), "bgeu": (7,),
})
_define("U", OP_LUI, {"lui": ()})
_define("U", OP_AUIPC, {"auipc": ()})
_define("J", OP_JAL, {"jal": ()})
_define("CSR", OP_SYSTEM, {"csrrw": (1,), "csrrs": (2,), "csrrc": (3,)})
_define("CSRI", OP_SYSTEM, {"csrrwi": (5,), "csrrsi": (6,), "csrrci": (7,)})
_define("FIXED", OP_SYSTEM, {
    "ecall": (0x00000073,), "ebreak": (0x00100073,),
    "mret": (0x30200073,), "wfi": (0x10500073,),
})
_define("FIXED", 0x0F, {"fence": (0x0FF0000F,)})

# 의사 명령어 이름 (확장 규칙은 expand_pseudo()에 있음)
PSEUDO_NAMES = {
    "mv", "nop", "not", "neg", "j", "jr", "call", "ret",
    "beqz", "bnez", "bgt", "ble", "bgtu", "bleu", "bgtz", "bltz",
    "csrr", "csrw", "csrs", "csrsi", "csrci", "li", "la",
}

DIRECTIVES = {
    ".text", ".data", ".bss", ".globl", ".global", ".equ",
    ".byte", ".half", ".word", ".ascii", ".asciz", ".space", ".align",
}

# 데이터 지시어: (바이트 폭, 최소값, 최대값)
DATA_WIDTHS = {
    ".byte": (1, -128, 255),
    ".half": (2, -32768, 65535),
    ".word": (4, -(1 << 31), (1 << 32) - 1),
}

# 즉시값 범위
IMM12 = (-2048, 2047)
SHAMT = (0, 31)
UIMM5 = (0, 31)
CSR_RANGE = (0, 4095)
IMM20 = (-524288, 1048575)
B_RANGE = (-4096, 4094)
J_RANGE = (-1048576, 1048574)
LI_RANGE = (-(1 << 31), (1 << 32) - 1)
LA_DELTA_RANGE = (-(1 << 31), (1 << 31) - 1)
MAX_ALIGN_POWER = 31
SHIFT_COUNT_RANGE = (0, 31)     # 상수식 << 의 시프트 양

LABEL_RE = re.compile(r"[A-Za-z_.][A-Za-z0-9_.]*")
LEADING_LABEL_RE = re.compile(r"\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*:")
MEM_RE = re.compile(r"^(.*)\(\s*([A-Za-z0-9]+)\s*\)\s*$", re.S)

ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "b": "\b", "0": "\0",
    "\\": "\\", '"': '"', "'": "'",
}


# ---------------------------------------------------------------------------
# 오류
# ---------------------------------------------------------------------------

class AsmError(Exception):
    """소스 오류. 행 번호는 Statement 처리 중에 채운다."""

    def __init__(self, message: str, line_no: int | None = None):
        super().__init__(message)
        self.message = message
        self.line_no = line_no


class Diagnostics:
    def __init__(self, filename: str, lines: list[str]):
        self.filename = filename
        self.lines = lines
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def _format(self, kind: str, message: str, line_no: int | None) -> str:
        if line_no is None:
            return f"{self.filename}: {kind}: {message}"
        text = self.lines[line_no - 1].strip() if 0 < line_no <= len(self.lines) else ""
        return f"{self.filename}:{line_no}: {kind}: {message}\n    {text}"

    def error(self, message: str, line_no: int | None = None) -> None:
        self.errors.append(self._format("error", message, line_no))

    def warning(self, message: str, line_no: int | None = None) -> None:
        self.warnings.append(self._format("warning", message, line_no))


# ---------------------------------------------------------------------------
# 1단계: 소스 분석
# ---------------------------------------------------------------------------

@dataclass
class Statement:
    line_no: int
    text: str
    labels: list[str]
    op: str | None          # 소문자 명령어/지시어, 라벨만 있는 줄은 None
    args: list[str]
    section: str = "text"


def _scan_literal(text: str, i: int, quote: str) -> int:
    """text[i]가 여는 따옴표일 때 닫는 따옴표 다음 위치를 반환한다."""
    j = i + 1
    while j < len(text):
        ch = text[j]
        if ch == "\\":
            j += 2
            continue
        if ch == quote:
            return j + 1
        j += 1
    kind = "string" if quote == '"' else "character literal"
    raise AsmError(f"unterminated {kind}")


def strip_comment(line: str) -> str:
    i = 0
    while i < len(line):
        ch = line[i]
        if ch in "\"'":
            i = _scan_literal(line, i, ch)
            continue
        if ch == "#":
            return line[:i]
        i += 1
    return line


def split_operands(text: str) -> list[str]:
    """쉼표로 피연산자를 나눈다. 문자열·문자 리터럴 내부의 쉼표는 무시한다."""
    if not text.strip():
        return []
    parts, start, i = [], 0, 0
    while i < len(text):
        ch = text[i]
        if ch in "\"'":
            i = _scan_literal(text, i, ch)
            continue
        if ch == ",":
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    result = [p.strip() for p in parts]
    if any(not p for p in result):
        raise AsmError("empty operand")
    return result


def parse_line(line_no: int, raw: str) -> Statement:
    code = strip_comment(raw)
    labels = []
    while True:
        m = LEADING_LABEL_RE.match(code)
        if not m:
            break
        labels.append(m.group(1))
        code = code[m.end():]
    code = code.strip()
    if not code:
        return Statement(line_no, raw, labels, None, [])
    m = re.match(r"(\S+)\s*(.*)$", code, re.S)
    op = m.group(1).lower()
    return Statement(line_no, raw, labels, op, split_operands(m.group(2)))


def parse_source(lines: list[str], diag: Diagnostics) -> list[Statement]:
    statements = []
    section = "text"
    for no, raw in enumerate(lines, start=1):
        try:
            st = parse_line(no, raw)
        except AsmError as e:
            diag.error(e.message, no)
            continue
        st.section = section
        if st.op in (".text", ".data", ".bss"):
            if st.args:
                diag.error(f"{st.op} takes no operands", no)
            section = st.op[1:]
        statements.append(st)
    return statements


# ---------------------------------------------------------------------------
# 리터럴과 상수식
# ---------------------------------------------------------------------------

def decode_escapes(body: str) -> str:
    out, i = [], 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            if i + 1 >= len(body):
                raise AsmError("incomplete escape sequence")
            esc = body[i + 1]
            if esc not in ESCAPES:
                raise AsmError(f"unknown escape sequence '\\{esc}'")
            out.append(ESCAPES[esc])
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def parse_string(text: str) -> bytes:
    text = text.strip()
    if len(text) < 2 or text[0] != '"':
        raise AsmError(f"expected string literal, got '{text}'")
    if _scan_literal(text, 0, '"') != len(text):
        raise AsmError(f"invalid string literal '{text}'")
    return decode_escapes(text[1:-1]).encode("utf-8")


def parse_char(text: str) -> int:
    if _scan_literal(text, 0, "'") != len(text):
        raise AsmError(f"invalid character literal '{text}'")
    value = decode_escapes(text[1:-1])
    if len(value) != 1:
        raise AsmError(f"character literal must contain exactly one character: {text}")
    return ord(value)


TOKEN_RE = re.compile(r"""
    \s*(?:
      (?P<num>0[xX][0-9A-Fa-f]+|0[bB][01]+|[0-9]+)(?![A-Za-z0-9_.])
    | (?P<char>'(?:\\.|[^'\\])*')
    | (?P<name>[A-Za-z_.][A-Za-z0-9_.]*)
    | (?P<op><<|[-+*/()|])
    )""", re.X)


def tokenize_expr(text: str) -> list[tuple[str, object]]:
    tokens, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            raise AsmError(f"invalid expression '{text.strip()}'")
        pos = m.end()
        if m.group("num") is not None:
            s = m.group("num")
            base = 16 if s[:2] in ("0x", "0X") else 2 if s[:2] in ("0b", "0B") else 10
            tokens.append(("num", int(s[2:] if base != 10 else s, base)))
        elif m.group("char") is not None:
            tokens.append(("num", parse_char(m.group("char"))))
        elif m.group("name") is not None:
            tokens.append(("name", m.group("name")))
        else:
            tokens.append(("op", m.group("op")))
    if not tokens:
        raise AsmError("empty expression")
    return tokens


class ExprParser:
    """정수 상수식.

    우선순위(높음→낮음): 괄호·단항 + -  >  * /  >  + -  >  <<  >  |
    /는 0 방향 절삭 정수 나눗셈이다. <<와 |는 과제 예제 1·4가 사용하므로 지원한다.
    """

    def __init__(self, text: str, lookup):
        self.text = text.strip()
        self.tokens = tokenize_expr(text)
        self.pos = 0
        self.lookup = lookup

    def parse(self) -> int:
        value = self._or()
        if self.pos != len(self.tokens):
            raise AsmError(f"invalid expression '{self.text}'")
        return value

    def _peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def _or(self) -> int:
        value = self._shift()
        while self._peek() == ("op", "|"):
            self.pos += 1
            value |= self._shift()
        return value

    def _shift(self) -> int:
        value = self._sum()
        while self._peek() == ("op", "<<"):
            self.pos += 1
            count = self._sum()
            check_range(count, SHIFT_COUNT_RANGE, "shift count")
            value <<= count
        return value

    def _sum(self) -> int:
        value = self._product()
        while self._peek() in (("op", "+"), ("op", "-")):
            op = self.tokens[self.pos][1]
            self.pos += 1
            rhs = self._product()
            value = value + rhs if op == "+" else value - rhs
        return value

    def _product(self) -> int:
        value = self._unary()
        while self._peek() in (("op", "*"), ("op", "/")):
            op = self.tokens[self.pos][1]
            self.pos += 1
            rhs = self._unary()
            if op == "*":
                value *= rhs
            else:
                if rhs == 0:
                    raise AsmError(f"division by zero in '{self.text}'")
                q = abs(value) // abs(rhs)
                value = q if (value >= 0) == (rhs >= 0) else -q
        return value

    def _unary(self) -> int:
        kind, val = self._peek()
        if kind == "op" and val in ("+", "-"):
            self.pos += 1
            operand = self._unary()
            return operand if val == "+" else -operand
        return self._atom()

    def _atom(self) -> int:
        kind, val = self._peek()
        self.pos += 1
        if kind == "num":
            return val
        if kind == "name":
            return self.lookup(val)
        if kind == "op" and val == "(":
            value = self._or()
            if self._peek() != ("op", ")"):
                raise AsmError(f"missing ')' in '{self.text}'")
            self.pos += 1
            return value
        raise AsmError(f"invalid expression '{self.text}'")


# ---------------------------------------------------------------------------
# 심볼
# ---------------------------------------------------------------------------

@dataclass
class Symbols:
    equ_exprs: dict[str, tuple[str, int]] = field(default_factory=dict)  # name -> (expr, line)
    constants: dict[str, int] = field(default_factory=dict)
    label_lines: dict[str, int] = field(default_factory=dict)
    globals: dict[str, int] = field(default_factory=dict)
    addresses: dict[str, int] = field(default_factory=dict)      # 라벨 최종 주소
    label_section: dict[str, str] = field(default_factory=dict)
    builtins: dict[str, int] = field(default_factory=dict)

    def is_address_name(self, name: str) -> bool:
        return name in self.label_lines or name in BUILTIN_NAMES


def collect_symbols(statements: list[Statement], diag: Diagnostics) -> Symbols:
    syms = Symbols()
    for st in statements:
        for name in st.labels:
            if name in BUILTIN_NAMES:
                diag.error(f"cannot redefine built-in symbol '{name}'", st.line_no)
            elif name in syms.label_lines:
                diag.error(f"duplicate label '{name}' (first defined at line "
                           f"{syms.label_lines[name]})", st.line_no)
            else:
                syms.label_lines[name] = st.line_no
        if st.op == ".equ":
            if len(st.args) != 2 or not LABEL_RE.fullmatch(st.args[0]):
                diag.error(".equ expects: .equ NAME, value", st.line_no)
                continue
            name = st.args[0]
            if name in BUILTIN_NAMES:
                diag.error(f"cannot redefine built-in symbol '{name}'", st.line_no)
            elif name in syms.equ_exprs:
                diag.error(f"constant '{name}' already defined at line "
                           f"{syms.equ_exprs[name][1]}", st.line_no)
            else:
                syms.equ_exprs[name] = (st.args[1], st.line_no)
        elif st.op in (".globl", ".global"):
            if not st.args or any(not LABEL_RE.fullmatch(a) for a in st.args):
                diag.error(f"{st.op} expects symbol names", st.line_no)
            for a in st.args:
                syms.globals.setdefault(a, st.line_no)

    for name, (_, line) in syms.equ_exprs.items():
        if name in syms.label_lines:
            diag.error(f"'{name}' is defined both as a label (line "
                       f"{syms.label_lines[name]}) and a constant", line)

    # .equ 의존 관계 해석 (순환 검출)
    resolving: list[str] = []

    def resolve(name: str) -> int:
        if name in syms.constants:
            return syms.constants[name]
        if name in resolving:
            cycle = " -> ".join(resolving[resolving.index(name):] + [name])
            raise AsmError(f"circular constant definition: {cycle}")
        if name not in syms.equ_exprs:
            if syms.is_address_name(name):
                raise AsmError(f"address symbol '{name}' cannot be used in a constant expression")
            raise AsmError(f"undefined symbol '{name}'")
        resolving.append(name)
        try:
            value = ExprParser(syms.equ_exprs[name][0], resolve).parse()
        finally:
            resolving.pop()
        syms.constants[name] = value
        return value

    for name, (_, line) in syms.equ_exprs.items():
        try:
            resolve(name)
        except AsmError as e:
            diag.error(e.message, line)
    return syms


# ---------------------------------------------------------------------------
# 피연산자 해석 컨텍스트
# ---------------------------------------------------------------------------

class Context:
    """피연산자 해석. sizing=True(Pass 1)이면 주소 심볼을 자리표시 값으로 대체한다.

    배치에서 모든 주소는 TEXT_START 이상이므로 자리표시 값 TEXT_START는
    실제 주소와 같은 크기 판정(li 8바이트)을 낸다.
    """

    def __init__(self, syms: Symbols, sizing: bool):
        self.syms = syms
        self.sizing = sizing

    def constant(self, name: str) -> int:
        if name in self.syms.constants:
            return self.syms.constants[name]
        if name in self.syms.equ_exprs:
            raise AsmError(f"constant '{name}' has an invalid definition")
        if self.syms.is_address_name(name):
            raise AsmError(f"address symbol '{name}' cannot be used in an arithmetic expression")
        raise AsmError(f"undefined symbol '{name}'")

    def const_expr(self, text: str) -> int:
        return ExprParser(text, self.constant).parse()

    def address(self, name: str) -> int:
        if self.sizing:
            return TEXT_START
        if name in self.syms.addresses:
            return self.syms.addresses[name]
        return self.syms.builtins[name]

    def value(self, text: str) -> tuple[int, bool]:
        """(값, 주소 여부). 단독 라벨/내장 심볼이면 주소, 아니면 상수식."""
        t = text.strip()
        if LABEL_RE.fullmatch(t) and self.syms.is_address_name(t):
            return self.address(t), True
        return self.const_expr(t), False


def reg(text: str) -> int:
    r = REGISTERS.get(text.strip().lower())
    if r is None:
        raise AsmError(f"invalid register '{text}'")
    return r


def csr_number(ctx: Context, text: str) -> int:
    t = text.strip()
    if t.lower() in CSR_NAMES:
        return CSR_NAMES[t.lower()]
    try:
        value = ctx.const_expr(t)
    except AsmError:
        raise AsmError(f"invalid CSR '{text}'") from None
    check_range(value, CSR_RANGE, "CSR number")
    return value


def mem_operand(ctx: Context, text: str) -> tuple[int, int]:
    m = MEM_RE.match(text.strip())
    if not m:
        raise AsmError(f"expected memory operand imm(rs1), got '{text}'")
    offset = m.group(1).strip()
    imm = ctx.const_expr(offset) if offset else 0
    return imm, reg(m.group(2))


def check_range(value: int, bounds: tuple[int, int], what: str) -> None:
    lo, hi = bounds
    if not lo <= value <= hi:
        raise AsmError(f"{what} {value} out of range [{lo}, {hi}]")


def need(st_args: list[str], n: int, syntax: str) -> None:
    if len(st_args) != n:
        raise AsmError(f"expected {n} operand(s): {syntax}")


# ---------------------------------------------------------------------------
# 명령어 확장 (Pass 1 크기 계산과 Pass 2 생성이 공유)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Insn:
    """실제 명령어 하나. ops는 형식별로 해석이 끝난 정수 값이다.

    R: (rd, rs1, rs2)   I/SHIFT: (rd, rs1, imm)   LOAD: (rd, imm, rs1)
    S: (rs2, imm, rs1)  B: (rs1, rs2, offset)     U: (rd, imm20)  J: (rd, offset)
    CSR: (rd, csr, rs1) CSRI: (rd, csr, uimm)     FIXED: ()
    internal=True는 li/la가 만든 U형으로, 하위 20비트만 기록한다.
    """
    name: str
    ops: tuple
    internal: bool = False


def branch_offset(ctx: Context, text: str, pc: int) -> int:
    value, is_addr = ctx.value(text)
    return value - pc if is_addr else value


def parse_real(name: str, args: list[str], ctx: Context, pc: int) -> Insn:
    fmt = INSTRUCTIONS[name][0]
    if fmt == "R":
        need(args, 3, f"{name} rd, rs1, rs2")
        return Insn(name, (reg(args[0]), reg(args[1]), reg(args[2])))
    if fmt in ("I", "SHIFT"):
        need(args, 3, f"{name} rd, rs1, imm")
        return Insn(name, (reg(args[0]), reg(args[1]), ctx.const_expr(args[2])))
    if fmt == "LOAD":
        need(args, 2, f"{name} rd, imm(rs1)")
        imm, rs1 = mem_operand(ctx, args[1])
        return Insn(name, (reg(args[0]), imm, rs1))
    if fmt == "S":
        need(args, 2, f"{name} rs2, imm(rs1)")
        imm, rs1 = mem_operand(ctx, args[1])
        return Insn(name, (reg(args[0]), imm, rs1))
    if fmt == "B":
        need(args, 3, f"{name} rs1, rs2, target")
        return Insn(name, (reg(args[0]), reg(args[1]), branch_offset(ctx, args[2], pc)))
    if fmt == "U":
        need(args, 2, f"{name} rd, imm20")
        return Insn(name, (reg(args[0]), ctx.const_expr(args[1])))
    if fmt == "J":
        if len(args) == 1:              # jal target == jal ra, target
            return Insn(name, (1, branch_offset(ctx, args[0], pc)))
        need(args, 2, f"{name} rd, target")
        return Insn(name, (reg(args[0]), branch_offset(ctx, args[1], pc)))
    if fmt == "CSR":
        need(args, 3, f"{name} rd, csr, rs1")
        return Insn(name, (reg(args[0]), csr_number(ctx, args[1]), reg(args[2])))
    if fmt == "CSRI":
        need(args, 3, f"{name} rd, csr, uimm5")
        return Insn(name, (reg(args[0]), csr_number(ctx, args[1]), ctx.const_expr(args[2])))
    need(args, 0, name)                 # FIXED
    return Insn(name, ())


def expand_li(rd: int, value: int) -> list[Insn]:
    check_range(value, LI_RANGE, "li value")
    if IMM12[0] <= value <= IMM12[1]:
        return [Insn("addi", (rd, 0, value))]
    hi = (value + 0x800) >> 12
    lo = value - (hi << 12)
    return [Insn("lui", (rd, hi), internal=True), Insn("addi", (rd, rd, lo))]


def expand_la(rd: int, target: int, pc: int) -> list[Insn]:
    delta = target - pc
    check_range(delta, LA_DELTA_RANGE, "la PC-relative distance")
    hi = (delta + 0x800) >> 12
    lo = delta - (hi << 12)
    return [Insn("auipc", (rd, hi), internal=True), Insn("addi", (rd, rd, lo))]


def expand_pseudo(name: str, a: list[str], ctx: Context, pc: int) -> list[Insn]:
    def br(real: str, rs1: int, rs2: int, target: str) -> list[Insn]:
        return [Insn(real, (rs1, rs2, branch_offset(ctx, target, pc)))]

    if name == "nop":
        need(a, 0, "nop")
        return [Insn("addi", (0, 0, 0))]
    if name == "ret":
        need(a, 0, "ret")
        return [Insn("jalr", (0, 0, 1))]
    if name == "mv":
        need(a, 2, "mv rd, rs")
        return [Insn("addi", (reg(a[0]), reg(a[1]), 0))]
    if name == "not":
        need(a, 2, "not rd, rs")
        return [Insn("xori", (reg(a[0]), reg(a[1]), -1))]
    if name == "neg":
        need(a, 2, "neg rd, rs")
        return [Insn("sub", (reg(a[0]), 0, reg(a[1])))]
    if name == "j":
        need(a, 1, "j target")
        return [Insn("jal", (0, branch_offset(ctx, a[0], pc)))]
    if name == "call":
        need(a, 1, "call target")
        return [Insn("jal", (1, branch_offset(ctx, a[0], pc)))]
    if name == "jr":
        need(a, 1, "jr rs")
        return [Insn("jalr", (0, 0, reg(a[0])))]
    if name in ("beqz", "bnez"):
        need(a, 2, f"{name} rs, target")
        return br(name[:3], reg(a[0]), 0, a[1])
    if name == "bgtz":
        need(a, 2, "bgtz rs, target")
        return br("blt", 0, reg(a[0]), a[1])
    if name == "bltz":
        need(a, 2, "bltz rs, target")
        return br("blt", reg(a[0]), 0, a[1])
    if name in ("bgt", "ble", "bgtu", "bleu"):
        need(a, 3, f"{name} rs1, rs2, target")
        real = {"bgt": "blt", "ble": "bge", "bgtu": "bltu", "bleu": "bgeu"}[name]
        return br(real, reg(a[1]), reg(a[0]), a[2])
    if name == "csrr":
        need(a, 2, "csrr rd, csr")
        return [Insn("csrrs", (reg(a[0]), csr_number(ctx, a[1]), 0))]
    if name in ("csrw", "csrs"):
        need(a, 2, f"{name} csr, rs")
        real = "csrrw" if name == "csrw" else "csrrs"
        return [Insn(real, (0, csr_number(ctx, a[0]), reg(a[1])))]
    if name in ("csrsi", "csrci"):
        need(a, 2, f"{name} csr, uimm5")
        real = "csrrsi" if name == "csrsi" else "csrrci"
        return [Insn(real, (0, csr_number(ctx, a[0]), ctx.const_expr(a[1])))]
    if name == "li":
        need(a, 2, "li rd, value")
        return expand_li(reg(a[0]), ctx.value(a[1])[0])
    if name == "la":
        need(a, 2, "la rd, symbol")
        return expand_la(reg(a[0]), ctx.value(a[1])[0], pc)
    raise AsmError(f"unknown instruction '{name}'")


def expand(st: Statement, ctx: Context, pc: int) -> list[Insn]:
    if st.op in INSTRUCTIONS:
        return [parse_real(st.op, st.args, ctx, pc)]
    if st.op in PSEUDO_NAMES:
        return expand_pseudo(st.op, st.args, ctx, pc)
    raise AsmError(f"unknown instruction '{st.op}'")


# ---------------------------------------------------------------------------
# 인코딩
# ---------------------------------------------------------------------------

def _mask(value: int, bits: int) -> int:
    return value & ((1 << bits) - 1)


def encode(insn: Insn) -> int:
    fmt, opcode, *f = INSTRUCTIONS[insn.name]
    o = insn.ops
    if fmt == "R":
        rd, rs1, rs2 = o
        return (f[1] << 25) | (rs2 << 20) | (rs1 << 15) | (f[0] << 12) | (rd << 7) | opcode
    if fmt == "I":
        rd, rs1, imm = o
        check_range(imm, IMM12, "immediate")
        return (_mask(imm, 12) << 20) | (rs1 << 15) | (f[0] << 12) | (rd << 7) | opcode
    if fmt == "SHIFT":
        rd, rs1, shamt = o
        check_range(shamt, SHAMT, "shift amount")
        return (f[1] << 25) | (shamt << 20) | (rs1 << 15) | (f[0] << 12) | (rd << 7) | opcode
    if fmt == "LOAD":
        rd, imm, rs1 = o
        check_range(imm, IMM12, "offset")
        return (_mask(imm, 12) << 20) | (rs1 << 15) | (f[0] << 12) | (rd << 7) | opcode
    if fmt == "S":
        rs2, imm, rs1 = o
        check_range(imm, IMM12, "offset")
        imm = _mask(imm, 12)
        return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f[0] << 12) \
            | ((imm & 0x1F) << 7) | opcode
    if fmt == "B":
        rs1, rs2, off = o
        check_range(off, B_RANGE, "branch offset")
        if off % 2:
            raise AsmError(f"branch offset {off} is not a multiple of 2")
        v = _mask(off, 13)
        return (((v >> 12) & 1) << 31) | (((v >> 5) & 0x3F) << 25) | (rs2 << 20) \
            | (rs1 << 15) | (f[0] << 12) | (((v >> 1) & 0xF) << 8) \
            | (((v >> 11) & 1) << 7) | opcode
    if fmt == "U":
        rd, imm = o
        if not insn.internal:
            check_range(imm, IMM20, "upper immediate")
        return (_mask(imm, 20) << 12) | (rd << 7) | opcode
    if fmt == "J":
        rd, off = o
        check_range(off, J_RANGE, "jump offset")
        if off % 2:
            raise AsmError(f"jump offset {off} is not a multiple of 2")
        v = _mask(off, 21)
        return (((v >> 20) & 1) << 31) | (((v >> 1) & 0x3FF) << 21) \
            | (((v >> 11) & 1) << 20) | (((v >> 12) & 0xFF) << 12) | (rd << 7) | opcode
    if fmt in ("CSR", "CSRI"):
        rd, csr, src = o
        if fmt == "CSRI":
            check_range(src, UIMM5, "CSR immediate")
        return (csr << 20) | (src << 15) | (f[0] << 12) | (rd << 7) | opcode
    return f[0]                                              # FIXED


def format_insn(insn: Insn) -> str:
    """리스팅용 확장 명령 표기."""
    fmt = INSTRUCTIONS[insn.name][0]
    r = ABI_NAMES
    o = insn.ops
    if fmt == "R":
        return f"{insn.name} {r[o[0]]}, {r[o[1]]}, {r[o[2]]}"
    if fmt in ("I", "SHIFT"):
        return f"{insn.name} {r[o[0]]}, {r[o[1]]}, {o[2]}"
    if fmt in ("LOAD", "S"):
        return f"{insn.name} {r[o[0]]}, {o[1]}({r[o[2]]})"
    if fmt == "B":
        return f"{insn.name} {r[o[0]]}, {r[o[1]]}, {o[2]:+d}"
    if fmt == "U":
        return f"{insn.name} {r[o[0]]}, 0x{_mask(o[1], 20):x}"
    if fmt == "J":
        return f"{insn.name} {r[o[0]]}, {o[1]:+d}"
    if fmt in ("CSR", "CSRI"):
        csr = CSR_NUMBER_NAMES.get(o[1], f"0x{o[1]:x}")
        src = r[o[2]] if fmt == "CSR" else str(o[2])
        return f"{insn.name} {r[o[0]]}, {csr}, {src}"
    return insn.name


# ---------------------------------------------------------------------------
# 2단계: 배치 (Pass 1)
# ---------------------------------------------------------------------------

@dataclass
class Item:
    st: Statement
    addr: int
    size: int


def align_up(x: int, a: int) -> int:
    return ((x + a - 1) // a) * a


def directive_size(st: Statement, ctx: Context, addr: int, diag: Diagnostics) -> int:
    op, args, section = st.op, st.args, st.section
    if op in DATA_WIDTHS or op in (".ascii", ".asciz"):
        if section == "bss":
            raise AsmError(f"{op} writes initialized data and is not allowed in .bss")
        if not args:
            raise AsmError(f"{op} needs at least one operand")
    if op in DATA_WIDTHS:
        width = DATA_WIDTHS[op][0]
        if op == ".half" and addr % 2:
            diag.warning(f".half at unaligned address 0x{addr:08x} (emitted as written)",
                         st.line_no)
        if op == ".word" and addr % 4:
            diag.warning(f".word at unaligned address 0x{addr:08x} (emitted as written)",
                         st.line_no)
        return width * len(args)
    if op in (".ascii", ".asciz"):
        size = sum(len(parse_string(a)) for a in args)
        return size + (len(args) if op == ".asciz" else 0)
    if op == ".space":
        need(args, 1, ".space n")
        n = ctx.const_expr(args[0])
        if n < 0:
            raise AsmError(f".space size must be >= 0, got {n}")
        return n
    if op == ".align":
        need(args, 1, ".align k")
        k = ctx.const_expr(args[0])
        if not 0 <= k <= MAX_ALIGN_POWER:
            raise AsmError(f".align power must be in [0, {MAX_ALIGN_POWER}], got {k}")
        return align_up(addr, 1 << k) - addr
    return 0                    # .text/.data/.bss/.equ/.globl: 배치에 영향 없음


def statement_size(st: Statement, ctx: Context, addr: int, diag: Diagnostics) -> int:
    if st.op is None:
        return 0
    if st.op.startswith("."):
        if st.op not in DIRECTIVES:
            raise AsmError(f"unknown directive '{st.op}'")
        return directive_size(st, ctx, addr, diag)
    if st.op not in INSTRUCTIONS and st.op not in PSEUDO_NAMES:
        raise AsmError(f"unknown instruction '{st.op}'")
    if st.section == "bss":
        raise AsmError("instructions are not allowed in .bss")
    if addr % 4:
        raise AsmError(f"instruction at unaligned address 0x{addr:08x}")
    return 4 * len(expand(st, ctx, addr))


@dataclass
class Layout:
    items: dict[str, list[Item]]
    starts: dict[str, int]
    ends: dict[str, int]


def layout(statements: list[Statement], syms: Symbols, diag: Diagnostics) -> Layout:
    ctx = Context(syms, sizing=True)
    items = {s: [] for s in SECTIONS}
    starts, ends = {}, {}
    addr = TEXT_START
    for section in SECTIONS:
        if section != "text":
            addr = align_up(addr, SECTION_ALIGN)
        starts[section] = addr
        for st in statements:
            if st.section != section:
                continue
            for name in st.labels:
                if syms.label_lines.get(name) == st.line_no and name not in syms.addresses:
                    syms.addresses[name] = addr
                    syms.label_section[name] = section
            try:
                size = statement_size(st, ctx, addr, diag)
            except AsmError as e:
                diag.error(e.message, st.line_no)
                size = 0
            items[section].append(Item(st, addr, size))
            addr += size
            if addr > ADDRESS_LIMIT:
                diag.error("program exceeds the 32-bit address space", st.line_no)
                return Layout(items, starts, ends)
        ends[section] = addr
    syms.builtins = {
        "TEXT_START": TEXT_START,
        "_data_start": starts["data"],
        "_bss_start": starts["bss"],
        "_bss_end": ends["bss"],
        "_stack_top": STACK_TOP,
    }
    return Layout(items, starts, ends)


# ---------------------------------------------------------------------------
# 3단계: 생성 (Pass 2)
# ---------------------------------------------------------------------------

@dataclass
class ListingRow:
    addr: int
    data: str          # 16진 표기
    line_no: int | None
    text: str


def data_bytes(st: Statement, ctx: Context) -> bytes:
    op = st.op
    if op in DATA_WIDTHS:
        width, lo, hi = DATA_WIDTHS[op]
        out = bytearray()
        for a in st.args:
            if op == ".word":
                value = ctx.value(a)[0]
            else:
                value = ctx.const_expr(a)
            check_range(value, (lo, hi), f"{op} value")
            out += _mask(value, width * 8).to_bytes(width, "little")
        return bytes(out)
    if op in (".ascii", ".asciz"):
        out = bytearray()
        for a in st.args:
            out += parse_string(a)
            if op == ".asciz":
                out += b"\0"
        return bytes(out)
    return b""


def _hex_chunks(addr: int, data: bytes, line_no: int | None, text: str,
                rows: list[ListingRow]) -> None:
    for i in range(0, len(data), 8):
        chunk = data[i:i + 8]
        rows.append(ListingRow(addr + i, " ".join(f"{b:02x}" for b in chunk),
                               line_no if i == 0 else None, text if i == 0 else ""))


def generate(lay: Layout, syms: Symbols, diag: Diagnostics) -> tuple[bytearray, list[ListingRow]]:
    ctx = Context(syms, sizing=False)
    file_end = lay.ends["data"]
    image = bytearray(file_end - TEXT_START)
    rows: list[ListingRow] = []
    for section in SECTIONS:
        if section == "data" and lay.starts["data"] > lay.ends["text"]:
            pad = lay.starts["data"] - lay.ends["text"]
            rows.append(ListingRow(lay.ends["text"], f"00 x {pad}", None,
                                   "(padding to _data_start)"))
        if section == "bss" and lay.ends["bss"] > lay.starts["bss"]:
            rows.append(ListingRow(lay.starts["bss"], "", None,
                                   "---- .bss (reserved, not written to .bin) ----"))
        for item in lay.items[section]:
            st = item.st
            src = st.text.strip()
            try:
                if st.op is None or (st.op.startswith(".") and item.size == 0
                                     and st.op not in (".space", ".align")):
                    rows.append(ListingRow(item.addr, "", st.line_no, src))
                    continue
                if section == "bss":
                    rows.append(ListingRow(item.addr, f"[bss {item.size} bytes]",
                                           st.line_no, src))
                    continue
                if st.op.startswith("."):
                    if st.op in (".space", ".align"):
                        data = bytes(item.size)
                        rows.append(ListingRow(item.addr, f"00 x {item.size}",
                                               st.line_no, src))
                    else:
                        data = data_bytes(st, ctx)
                        _hex_chunks(item.addr, data, st.line_no, src, rows)
                else:
                    insns = expand(st, ctx, item.addr)
                    pseudo = st.op not in INSTRUCTIONS
                    data = bytearray()
                    for i, insn in enumerate(insns):
                        word = encode(insn)
                        data += word.to_bytes(4, "little")
                        # 의사 명령어는 확장된 실제 명령을 모두 보여준다
                        text = f"=> {format_insn(insn):<26} " if pseudo else ""
                        text += src if i == 0 else ""
                        rows.append(ListingRow(item.addr + 4 * i, f"{word:08x}",
                                               st.line_no if i == 0 else None, text))
                if len(data) != item.size:
                    raise AsmError(f"internal error: size mismatch between pass 1 "
                                   f"({item.size}) and pass 2 ({len(data)})")
                off = item.addr - TEXT_START
                image[off:off + len(data)] = data
            except AsmError as e:
                diag.error(e.message, st.line_no)
    return image, rows


# ---------------------------------------------------------------------------
# 출력
# ---------------------------------------------------------------------------

def symbol_table(syms: Symbols) -> list[str]:
    rows = []
    for name, addr in syms.addresses.items():
        rows.append((name, addr, SECTION_KIND[syms.label_section[name]]))
    for name, value in syms.constants.items():
        rows.append((name, value, "상수"))
    for name, value in syms.builtins.items():
        rows.append((name, value, "내장"))
    lines = ["", "Symbol table", f"{'name':<24} {'value':>10}  kind  global"]
    for name, value, kind in sorted(rows, key=lambda r: (r[1], r[0])):
        g = "G" if name in syms.globals else ""
        val = f"0x{_mask(value, 32):08x}" if value >= 0 or kind != "상수" else str(value)
        lines.append(f"{name:<24} {val:>10}  {kind:<4}  {g}")
    return lines


def render_listing(rows: list[ListingRow], lay: Layout, syms: Symbols) -> str:
    out = [
        f"text  0x{lay.starts['text']:08x} - 0x{lay.ends['text']:08x}",
        f"data  0x{lay.starts['data']:08x} - 0x{lay.ends['data']:08x}",
        f"bss   0x{lay.starts['bss']:08x} - 0x{lay.ends['bss']:08x} (not in .bin)",
        "",
        f"{'address':<10}  {'code/bytes':<24} {'line':>5}  source",
    ]
    for r in rows:
        line = f"{r.line_no:>5}" if r.line_no is not None else " " * 5
        out.append(f"{r.addr:08x}    {r.data:<24} {line}  {r.text}".rstrip())
    out += symbol_table(syms)
    return "\n".join(out) + "\n"


def atomic_write(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".asm-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)       # mkstemp의 0600 대신 일반 파일 권한
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


@dataclass
class Result:
    image: bytes
    listing: str
    diag: Diagnostics
    syms: Symbols | None = None

    @property
    def ok(self) -> bool:
        return not self.diag.errors


def assemble(source: str, filename: str = "<input>") -> Result:
    """소스 문자열을 어셈블한다. 오류는 result.diag.errors에 담긴다."""
    lines = source.splitlines()
    diag = Diagnostics(filename, lines)
    statements = parse_source(lines, diag)
    syms = collect_symbols(statements, diag)
    if diag.errors:
        return Result(b"", "", diag, syms)
    lay = layout(statements, syms, diag)
    if diag.errors:
        return Result(b"", "", diag, syms)
    for name, line in syms.globals.items():
        if name not in syms.addresses and name not in syms.constants \
                and name not in BUILTIN_NAMES:
            diag.warning(f"global symbol '{name}' is never defined", line)
    image, rows = generate(lay, syms, diag)
    if diag.errors:
        return Result(b"", "", diag, syms)
    return Result(bytes(image), render_listing(rows, lay, syms), diag, syms)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RV32IM assembler (raw binary @ 0x00010000)")
    parser.add_argument("source", help="input assembly file (.s)")
    parser.add_argument("-o", "--output", help="output binary (default: <source>.bin)")
    parser.add_argument("--listing", nargs="?", const="", default=None, metavar="FILE",
                        help="write a listing (default path: output with .lst extension)")
    args = parser.parse_args(argv)

    out_path = args.output or os.path.splitext(args.source)[0] + ".bin"
    try:
        with open(args.source, "r", encoding="utf-8-sig") as f:
            source = f.read()
    except OSError as e:
        print(f"{args.source}: error: cannot read file: {e.strerror}", file=sys.stderr)
        return 1
    except UnicodeDecodeError as e:
        print(f"{args.source}: error: file is not valid UTF-8 ({e.reason})", file=sys.stderr)
        return 1

    result = assemble(source, args.source)
    for w in result.diag.warnings:
        print(w, file=sys.stderr)
    if not result.ok:
        for e in result.diag.errors:
            print(e, file=sys.stderr)
        print(f"{args.source}: {len(result.diag.errors)} error(s); no output written",
              file=sys.stderr)
        return 1

    try:
        atomic_write(out_path, result.image)
        if args.listing is not None:
            lst_path = args.listing or os.path.splitext(out_path)[0] + ".lst"
            atomic_write(lst_path, result.listing.encode("utf-8"))
    except OSError as e:
        print(f"{e.filename or out_path}: error: cannot write file: {e.strerror}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
