"""assembler.py 자체 검증.

기대값 출처 (인코더로 기대값을 만들지 않는다):
  - REAL_INSNS, PSEUDO_INSNS: llvm-mc 18 (-triple=riscv32 -mattr=+m,+zicsr -show-encoding)
    출력에서 옮겨 적은 값. call은 과제 규칙(jal ra)에 따라 jal 8과 같은 값.
  - 명세 기준값, li/la, 배치 테스트: 명세의 공식과 비트 배치로 손으로 계산한 값.
실행: python -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import assembler as asm  # noqa: E402

ASSEMBLER = os.path.join(ROOT, "assembler.py")

REAL_INSNS = [
    ("add x1, x2, x3", 0x003100b3),
    ("sub t0, t1, t2", 0x407302b3),
    ("sll s0, s1, a0", 0x00a49433),
    ("slt a1, a2, a3", 0x00d625b3),
    ("sltu a4, a5, a6", 0x0107b733),
    ("xor a7, s2, s3", 0x013948b3),
    ("srl s4, s5, s6", 0x016ada33),
    ("sra s7, s8, s9", 0x419c5bb3),
    ("or s10, s11, t3", 0x01cded33),
    ("and t4, t5, t6", 0x01ff7eb3),
    ("mul zero, ra, sp", 0x02208033),
    ("mulh gp, tp, fp", 0x028211b3),
    ("mulhsu x5, x6, x7", 0x027322b3),
    ("mulhu x8, x9, x10", 0x02a4b433),
    ("div x11, x12, x13", 0x02d645b3),
    ("divu x14, x15, x16", 0x0307d733),
    ("rem x17, x18, x19", 0x033968b3),
    ("remu x20, x21, x22", 0x036afa33),
    ("addi a0, a1, -2048", 0x80058513),
    ("slti a0, a1, 2047", 0x7ff5a513),
    ("sltiu a0, a1, -1", 0xfff5b513),
    ("xori a0, a1, 0x7ff", 0x7ff5c513),
    ("ori a0, a1, -1", 0xfff5e513),
    ("andi a0, a1, 255", 0x0ff5f513),
    ("slli a0, a1, 0", 0x00059513),
    ("srli a0, a1, 31", 0x01f5d513),
    ("srai a0, a1, 31", 0x41f5d513),
    ("lb a0, -2048(sp)", 0x80010503),
    ("lh a0, 2047(sp)", 0x7ff11503),
    ("lw a0, 0(sp)", 0x00012503),
    ("lbu a0, 1(s1)", 0x0014c503),
    ("lhu a0, -1(s1)", 0xfff4d503),
    ("jalr ra, 12(t0)", 0x00c280e7),
    ("sb a0, -2048(sp)", 0x80a10023),
    ("sh a0, 2047(sp)", 0x7ea11fa3),
    ("sw zero, 1(s1)", 0x0004a0a3),
    ("beq a0, a1, -4096", 0x80b50063),
    ("bne a0, a1, 4094", 0x7eb51fe3),
    ("blt a0, a1, -2", 0xfeb54fe3),
    ("bge a0, a1, 2", 0x00b55163),
    ("bltu a0, a1, 0", 0x00b56063),
    ("bgeu a0, a1, 100", 0x06b57263),
    ("lui t0, 0xFF200", 0xff2002b7),
    ("auipc t0, 0xfffff", 0xfffff297),
    ("jal ra, 1048574", 0x7ffff0ef),
    ("jal x0, -1048576", 0x8000006f),
    ("ecall", 0x00000073),
    ("ebreak", 0x00100073),
    ("fence", 0x0ff0000f),
    ("csrrw a0, mstatus, a1", 0x30059573),
    ("csrrs a0, mie, a1", 0x3045a573),
    ("csrrc a0, mtvec, a1", 0x3055b573),
    ("csrrwi a0, mscratch, 31", 0x340fd573),
    ("csrrsi a0, mepc, 0", 0x34106573),
    ("csrrci a0, mcause, 5", 0x3422f573),
    ("csrrs a0, mtval, x0", 0x34302573),
    ("csrrs a0, mip, x0", 0x34402573),
    ("csrrs a0, mhartid, x0", 0xf1402573),
    ("csrrw a0, 0x7c0, a1", 0x7c059573),
    ("mret", 0x30200073),
    ("wfi", 0x10500073),
]

PSEUDO_INSNS = [
    ("mv a0, a1", 0x00058513),
    ("nop", 0x00000013),
    ("not a0, a1", 0xfff5c513),
    ("neg a0, a1", 0x40b00533),
    ("jr t0", 0x00028067),
    ("ret", 0x00008067),
    ("csrr a0, mstatus", 0x30002573),
    ("csrw mtvec, t0", 0x30529073),
    ("csrsi mstatus, 8", 0x30046073),
    ("csrci mie, 31", 0x304ff073),
    ("csrs mie, t0", 0x3042a073),
    ("j 8", 0x0080006f),
    ("jal 8", 0x008000ef),
    ("call 8", 0x008000ef),
    ("beqz a0, 8", 0x00050463),
    ("bnez a0, -8", 0xfe051ce3),
    ("bgt a0, a1, 8", 0x00a5c463),
    ("ble a0, a1, 8", 0x00a5d463),
    ("bgtu a0, a1, 8", 0x00a5e463),
    ("bleu a0, a1, 8", 0x00a5f463),
    ("bgtz a0, 8", 0x00a04463),
    ("bltz a0, 8", 0x00054463),
]


def words(result):
    """.text 영역의 32비트 워드 목록. data_start까지의 끝 0 패딩은 제외한다."""
    img = result.image[:result.syms.builtins["_data_start"] - asm.TEXT_START]
    w = [int.from_bytes(img[i:i + 4], "little") for i in range(0, len(img), 4)]
    while w and w[-1] == 0:
        w.pop()
    return w


def build(source):
    r = asm.assemble(source, "test.s")
    if not r.ok:
        raise AssertionError("\n".join(r.diag.errors))
    return r


def first_word(line):
    return words(build(line + "\n"))[0]


class SpecReferenceValues(unittest.TestCase):
    def test_reference_words(self):
        cases = {
            "addi x1, x0, 5": 0x00500093,
            "nop": 0x00000013,
            "sw t0, 8(sp)": 0x00512423,
            "beq a0, a1, +8": 0x00B50463,
            "ret": 0x00008067,
        }
        for src, word in cases.items():
            with self.subTest(src=src):
                self.assertEqual(first_word(src), word)

    def test_little_endian_bytes(self):
        self.assertEqual(build("addi x1, x0, 5\n").image[:4], bytes([0x93, 0x00, 0x50, 0x00]))

    def test_layout_example(self):
        r = build(".text\n_start: addi x1, x0, 5\n.data\nvalue: .word _start\n"
                  ".bss\nbuffer: .space 3\n")
        s = r.syms
        self.assertEqual(s.addresses["_start"], 0x00010000)
        self.assertEqual(s.builtins["_data_start"], 0x00010010)
        self.assertEqual(s.addresses["value"], 0x00010010)
        self.assertEqual(s.builtins["_bss_start"], 0x00010020)
        self.assertEqual(s.addresses["buffer"], 0x00010020)
        self.assertEqual(s.builtins["_bss_end"], 0x00010023)
        self.assertEqual(r.image, bytes([0x93, 0, 0x50, 0]) + bytes(12) + bytes([0, 0, 1, 0]))


class AllInstructions(unittest.TestCase):
    def test_56_real_instructions(self):
        names = {line.split()[0] for line, _ in REAL_INSNS}
        self.assertEqual(names, set(asm.INSTRUCTIONS))
        self.assertEqual(len(asm.INSTRUCTIONS), 56)
        for src, word in REAL_INSNS:
            with self.subTest(src=src):
                self.assertEqual(first_word(src), word)

    def test_pseudo_instructions(self):
        for src, word in PSEUDO_INSNS:
            with self.subTest(src=src):
                self.assertEqual(first_word(src), word)

    def test_all_register_names(self):
        for i, abi in enumerate(asm.ABI_NAMES):
            expected = 0x00000013 | (i << 7)          # addi rd, x0, 0
            self.assertEqual(first_word(f"addi {abi}, x0, 0"), expected)
            self.assertEqual(first_word(f"addi x{i}, x0, 0"), expected)
        self.assertEqual(first_word("addi fp, x0, 0"), first_word("addi s0, x0, 0"))


class LiLa(unittest.TestCase):
    def check(self, src, expected):
        self.assertEqual(words(build(src + "\n")), expected)

    def test_li(self):
        self.check("li a0, 2047", [0x7FF00513])
        self.check("li a0, -2048", [0x80000513])
        self.check("li a0, 2048", [0x00001537, 0x80050513])   # hi=1, lo=-2048
        self.check("li a0, -2049", [0xFFFFF537, 0x7FF50513])
        self.check("li a0, 0xFFFFFFFF", [0x00000537, 0xFFF50513])
        self.check("li t0, 0x12345FFF", [0x123462B7, 0xFFF28293])
        self.check("li a0, -2147483648", [0x80000537, 0x00050513])
        self.check("li sp, 0x04000000", [0x04000137, 0x00010113])   # lo=0 도 두 명령

    def test_li_builtin_symbol_is_8_bytes(self):
        r = build("li sp, _stack_top\nnop\n")
        self.assertEqual(words(r), [0x00040137, 0x00010113, 0x00000013])

    def test_la_forward(self):
        r = build("la a0, target\n.data\ntarget: .word 0\n")
        self.assertEqual(words(r)[:2], [0x00000517, 0x01050513])

    def test_la_positive_hi_correction(self):
        r = build("la a0, fwd\n.space 0x7f8\nfwd: nop\n")
        self.assertEqual(r.syms.addresses["fwd"], 0x00010800)
        self.assertEqual(words(r)[:2], [0x00001517, 0x80050513])

    def test_la_negative_delta(self):
        r = build("back: .space 0x900\nla a0, back\n")
        w = words(r)
        self.assertEqual(w[0x900 // 4:0x900 // 4 + 2], [0xFFFFF517, 0x70050513])

    def test_branch_and_jal_to_labels(self):
        r = build("top: nop\nbeq a0, a1, top\njal fwd\nnop\nfwd: ret\n")
        w = words(r)
        self.assertEqual(w[1], 0xFEB50EE3)        # beq offset -4
        self.assertEqual(w[2], 0x008000EF)        # jal ra, +8


class Directives(unittest.TestCase):
    def test_section_reentry(self):
        r = build(".text\naddi x1, x0, 5\n.data\na: .byte 1\n.text\n"
                  "b: addi x1, x0, 6\n.data\nc: .byte 2\n")
        self.assertEqual(r.syms.addresses["b"], 0x10004)
        self.assertEqual(r.syms.addresses["a"], 0x10010)
        self.assertEqual(r.syms.addresses["c"], 0x10011)
        self.assertEqual(len(r.image), 18)
        self.assertEqual(r.image[16:], bytes([1, 2]))

    def test_large_align_uses_absolute_address(self):
        r = build("nop\n.data\n.byte 1\n.align 6\nx: .byte 2\n")
        self.assertEqual(r.syms.addresses["x"], 0x10040)

    def test_label_before_align_is_not_moved(self):
        r = build(".data\n.byte 1\nlab: .align 2\nafter: .word 7\n")
        self.assertEqual(r.syms.addresses["lab"], 0x10001)
        self.assertEqual(r.syms.addresses["after"], 0x10004)

    def test_bss_not_in_file_and_align_in_bss(self):
        r = build("nop\n.bss\n.space 1\n.align 3\nb: .space 8\n")
        self.assertEqual(len(r.image), 16)            # text 4 + padding to data_start
        self.assertEqual(r.syms.addresses["b"], 0x10018)
        self.assertEqual(r.syms.builtins["_bss_end"], 0x10020)

    def test_data_values(self):
        r = build(".data\n.byte -1, 255\n.half -2, 0x1234\n.word -1, 0x89ABCDEF\n")
        self.assertEqual(r.image, bytes([0xFF, 0xFF, 0xFE, 0xFF, 0x34, 0x12,
                                                0xFF, 0xFF, 0xFF, 0xFF,
                                                0xEF, 0xCD, 0xAB, 0x89]))

    def test_strings_and_escapes(self):
        r = build('.data\n.ascii "a,b:c#d"\n.asciz "\\n\\t\\r\\b\\0\\\\\\"\\\'"\n')
        self.assertEqual(r.image, b"a,b:c#d" + bytes([10, 9, 13, 8, 0, 0x5C, 0x22, 0x27, 0]))

    def test_utf8_string_length(self):
        r = build('.data\ns: .asciz "가"\nafter: .byte 1\n')
        self.assertEqual(r.syms.addresses["after"], 0x10004)   # 3바이트 + NUL

    def test_space_with_constant(self):
        r = build(".equ N, 5\n.data\nbuf: .space N\nend: .byte 0\n")
        self.assertEqual(r.syms.addresses["end"], 0x10005)

    def test_unaligned_half_and_word_warn_but_emit(self):
        r = build(".data\n.byte 1\n.half 2\n.word 3\n")
        self.assertEqual(len(r.diag.warnings), 2)
        self.assertEqual(r.image, bytes([1, 2, 0, 3, 0, 0, 0]))

    def test_globl_and_global(self):
        r = build(".globl a\n.global b\na: nop\nb: nop\n")
        self.assertEqual(set(r.syms.globals), {"a", "b"})

    def test_word_label(self):
        r = build("nop\n.data\n.word later\nlater: .word 0\n")
        self.assertEqual(r.image[0x10:0x14], (0x10014).to_bytes(4, "little"))


class Expressions(unittest.TestCase):
    def value(self, expr, equ=""):
        w = words(build(f"{equ}li a0, {expr}\n"))
        if len(w) == 1:
            imm = w[0] >> 20
            return imm - 4096 if imm & 0x800 else imm
        hi, lo = w[0] >> 12, w[1] >> 20
        lo = lo - 4096 if lo & 0x800 else lo
        return ((hi << 12) + lo) & 0xFFFFFFFF

    def test_precedence_and_ops(self):
        self.assertEqual(self.value("1 + 2 * 3"), 7)
        self.assertEqual(self.value("(1 + 2) * 3"), 9)
        self.assertEqual(self.value("-7 / 2"), -3)
        self.assertEqual(self.value("7 / -2"), -3)
        self.assertEqual(self.value("1 << 2 | 1"), 5)
        self.assertEqual(self.value("1 + 1 << 2"), 8)
        self.assertEqual(self.value("0b101 + 0X10"), 21)
        self.assertEqual(self.value("'\\r'"), 13)
        self.assertEqual(self.value("'A'"), 65)
        self.assertEqual(self.value("-'a' + 10"), -87)
        self.assertEqual(self.value("H * 512 / 4", ".equ H, 240\n"), 30720)

    def test_equ_dependency_any_order(self):
        self.assertEqual(self.value("B", ".equ B, A + 1\n.equ A, 2\n"), 3)


class Errors(unittest.TestCase):
    def assertError(self, src, fragment=""):
        r = asm.assemble(src + "\n", "bad.s")
        self.assertFalse(r.ok, f"expected error for: {src!r}")
        self.assertEqual(r.image, b"")
        if fragment:
            self.assertIn(fragment, "\n".join(r.diag.errors))

    def test_errors(self):
        cases = [
            ("j nowhere", "undefined symbol"),
            ("a: nop\na: nop", "duplicate label"),
            (".equ X, 1\n.equ X, 2", "already defined"),
            ("_stack_top: nop", "built-in"),
            (".equ _bss_end, 1", "built-in"),
            ("X: nop\n.equ X, 1", "both"),
            (".equ A, B\n.equ B, A", "circular"),
            ("addi a0, q9, 1", "invalid register"),
            ("csrrw a0, foo, a1", "invalid CSR"),
            ("csrrw a0, 4096, a1", "CSR number"),
            ("csrrwi a0, mstatus, 32", "CSR immediate"),
            ("add a0, a1", "expected 3 operand"),
            ("addi a0, a0, 2048", "out of range"),
            ("addi a0, a0, -2049", "out of range"),
            ("lw a0, 2048(sp)", "out of range"),
            ("slli a0, a0, 32", "shift amount"),
            ("srai a0, a0, -1", "shift amount"),
            ("beq a0, a1, 3", "multiple of 2"),
            ("beq a0, a1, 4096", "out of range"),
            ("beq a0, a1, -4098", "out of range"),
            ("jal ra, 1048576", "out of range"),
            ("jal ra, 3", "multiple of 2"),
            ("lui a0, 1048576", "out of range"),
            ("lui a0, -524289", "out of range"),
            ("li a0, 0x100000000", "out of range"),
            (".byte 1\naddi a0, a0, 1", "unaligned"),
            (".bss\n.byte 1", "not allowed in .bss"),
            (".bss\nnop", "not allowed in .bss"),
            (".space -1", ">= 0"),
            (".align -1", ".align"),
            ("li a0, 1 / 0", "division by zero"),
            ("li a0, 1 +", "invalid expression"),
            ('.ascii "abc', "unterminated string"),
            ("li a0, 'ab'", "exactly one character"),
            ('.ascii "\\q"', "unknown escape"),
            ("frob a0", "unknown instruction"),
            (".dword 1", "unknown directive"),
            (".byte 256", "out of range"),
            (".word 0x100000000", "out of range"),
            ("li a0, lab + 4\nlab: nop", "address symbol"),
        ]
        for src, fragment in cases:
            with self.subTest(src=src):
                self.assertError(src, fragment)

    def test_error_message_has_file_and_line(self):
        r = asm.assemble("nop\naddi a0, a0, 5000\n", "prog.s")
        self.assertTrue(r.diag.errors[0].startswith("prog.s:2: error:"))


class BugPreservation(unittest.TestCase):
    """수업 예제의 동작 버그는 그대로 인코딩되어야 한다."""

    def test_unaligned_store_offset_kept(self):
        self.assertEqual(first_word("sw zero, 1(s1)"), 0x0004A0A3)

    def test_wrong_constants_and_zero_mask_kept(self):
        self.assertEqual(first_word("li t0, 0x5"), 0x00500293)
        self.assertEqual(first_word("and t1, a0, t1"), 0x00657333)
        self.assertEqual(first_word("srli t1, t1, 8"), 0x00835313)

    def test_lecture_files_assemble(self):
        d = os.path.join(ROOT, "tests", "lecture")
        for name in sorted(os.listdir(d)):
            with self.subTest(name=name):
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    build(f.read())


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, ASSEMBLER, *args],
                              capture_output=True, text=True)

    def test_default_output_and_listing(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "prog.s")
            with open(src, "w", encoding="utf-8-sig", newline="\r\n") as f:
                f.write("_start: addi x1, x0, 5\n")
            p = self.run_cli(src, "--listing")
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(os.path.join(d, "prog.bin"), "rb") as f:
                self.assertEqual(f.read(), bytes([0x93, 0, 0x50, 0]) + bytes(12))
            self.assertTrue(os.path.exists(os.path.join(d, "prog.lst")))

    def test_explicit_paths(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "prog.s")
            with open(src, "w") as f:
                f.write("nop\n")
            out, lst = os.path.join(d, "o.bin"), os.path.join(d, "o.txt")
            p = self.run_cli(src, "-o", out, "--listing", lst)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(os.path.exists(out) and os.path.exists(lst))

    def test_error_keeps_previous_output(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "prog.s")
            out = os.path.join(d, "prog.bin")
            with open(out, "wb") as f:
                f.write(b"OLD")
            with open(src, "w") as f:
                f.write("nop\naddi a0, a0, 99999\n")
            p = self.run_cli(src)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("prog.s:2: error:", p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"OLD")

    def test_error_creates_no_output(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "prog.s")
            with open(src, "w") as f:
                f.write("frob\n")
            self.assertNotEqual(self.run_cli(src).returncode, 0)
            self.assertEqual(os.listdir(d), ["prog.s"])

    def test_missing_input(self):
        p = self.run_cli("/nonexistent/x.s")
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
