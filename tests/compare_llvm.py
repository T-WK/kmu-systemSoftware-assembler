#!/usr/bin/env python3
"""선택 검증: assembler.py 결과를 LLVM(clang + ld.lld + llvm-objcopy) 결과와 비교한다.

본체 구현과 무관한 비교 전용 스크립트다. 원본 .s 파일은 수정하지 않고, 임시 디렉터리에
복사본을 만들어 다음 정책 차이만 맞춘다.
  - 이 과제의 큰 li는 항상 lui+addi 두 명령이다. LLVM은 lo=0이면 lui 하나만 내므로,
    assembler.py가 8바이트로 배치한 li 줄만 `lui rd, %hi(v)` / `addi rd, rd, %lo(v)`로 바꾼다.
  - relaxation을 끈다(-mno-relax). 링커 스크립트로 text=0x00010000, data/bss를 16바이트
    정렬해 배치하고 내장 심볼을 정의한다.

사용법: python tests/compare_llvm.py file1.s [file2.s ...]
"""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import assembler as asm  # noqa: E402

LINKER_SCRIPT = """
SECTIONS {
  . = 0x00010000;
  TEXT_START = .;
  .text : { *(.text) }
  . = ALIGN(16);
  _data_start = .;
  .data : { *(.data) }
  . = ALIGN(16);
  _bss_start = .;
  .bss : { *(.bss) }
  _bss_end = .;
  _stack_top = 0x00040000;
}
"""


def llvm_source(lines):
    """assembler.py가 8바이트로 배치한 li만 lui/addi 쌍으로 바꾼 복사본 텍스트."""
    diag = asm.Diagnostics("<cmp>", lines)
    statements = asm.parse_source(lines, diag)
    syms = asm.collect_symbols(statements, diag)
    lay = asm.layout(statements, syms, diag)
    if diag.errors:
        raise SystemExit("\n".join(diag.errors))
    big_li = {it.st.line_no: it.st for sec in lay.items.values() for it in sec
              if it.st.op == "li" and it.size == 8}
    out = []
    for no, line in enumerate(lines, start=1):
        st = big_li.get(no)
        if st is None:
            out.append(line)
            continue
        labels = "".join(f"{name}: " for name in st.labels)
        rd, value = st.args
        out.append(f"{labels}lui {rd}, %hi({value})")
        out.append(f"addi {rd}, {rd}, %lo({value})")
    return "\n".join(out) + "\n"


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def compare(path):
    with open(path, encoding="utf-8-sig") as f:
        source = f.read()
    mine = asm.assemble(source, path)
    if not mine.ok:
        return f"FAIL {path}: assembler.py reported errors\n" + "\n".join(mine.diag.errors)
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.s")
        with open(src, "w", encoding="utf-8") as f:
            f.write(llvm_source(source.splitlines()))
        with open(os.path.join(tmp, "link.ld"), "w") as f:
            f.write(LINKER_SCRIPT)
        obj, elf, binf = (os.path.join(tmp, n) for n in ("in.o", "out.elf", "out.bin"))
        try:
            run(["clang", "--target=riscv32", "-march=rv32im_zicsr", "-mno-relax",
                 "-c", src, "-o", obj])
            run(["ld.lld", "-T", os.path.join(tmp, "link.ld"), obj, "-o", elf])
            run(["llvm-objcopy", "-O", "binary", "--only-section=.text",
                 "--only-section=.data", elf, binf])
        except subprocess.CalledProcessError as e:
            return f"SKIP {path}: LLVM toolchain failed\n{e.stderr}"
        with open(binf, "rb") as f:
            ref = f.read()
    # objcopy는 .data가 비면 text 끝에서 멈추므로 16바이트 정렬 패딩까지 0으로 맞춘다
    if len(ref) < len(mine.image) and not any(mine.image[len(ref):]):
        ref += bytes(len(mine.image) - len(ref))
    if ref == mine.image:
        return f"PASS {path}: {len(ref)} bytes identical"
    diffs = [i for i in range(min(len(ref), len(mine.image))) if ref[i] != mine.image[i]]
    first = diffs[0] if diffs else min(len(ref), len(mine.image))
    return (f"DIFF {path}: mine={len(mine.image)} bytes, llvm={len(ref)} bytes, "
            f"first difference at 0x{asm.TEXT_START + first:08x}")


def main():
    results = [compare(p) for p in sys.argv[1:]]
    print("\n".join(results))
    return 0 if all(r.startswith("PASS") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
