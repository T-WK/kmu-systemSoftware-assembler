# kmu-systemSoftware-assembler

국민대 시스템소프트웨어 어셈블러 만들기 과제입니다. RV32I + M 확장 + Zicsr + `mret`/`wfi`를 지원하는 어셈블러를 Python으로 구현했습니다. 단일 `.s` 파일을 읽어 CPUlator `rv32-de10-lite`의 `0x00010000`에 적재할 리틀엔디안 raw binary를 만듭니다.

- Python 3.10 이상에서 동작하도록 작성했고, 실제 실행 확인은 Python 3.13에서 했습니다.
- 표준 라이브러리만 사용하므로 추가로 설치할 패키지가 없습니다.
- 외부 어셈블러를 호출하지 않고 소스 분석, 심볼 처리, 주소 배치, 의사 명령어 확장, 인코딩을 모두 직접 구현했습니다.

## 실행 방법

```bash
python assembler.py prog.s                                # prog.bin 생성 (입력과 같은 폴더)
python assembler.py prog.s -o output.bin                  # 출력 경로 지정
python assembler.py prog.s --listing                      # prog.bin + prog.lst
python assembler.py prog.s -o output.bin --listing output.lst
```

- `.bin`은 `.text 바이트 || _data_start까지 0 패딩 || .data 바이트`입니다. 파일 오프셋은 `주소 - 0x00010000`이고 `.bss`는 포함하지 않습니다.
- `.lst`에는 주소, 8자리 기계어(데이터는 바이트), 행 번호, 원본 소스가 나옵니다. 의사 명령어는 확장된 실제 명령을 `=> lui sp, 0x4000`처럼 모두 표시합니다. 끝에는 심볼 표(이름, 값, 종류 T/D/B/상수/내장, 전역 G)가 있습니다.
- 성공하면 종료 코드 0을 반환합니다. 소스 오류나 파일 오류가 있으면 `파일:행: error: 원인`을 stderr에 출력하고 1을 반환합니다. 이때는 출력 파일을 만들지 않으며, 기존 정상 출력도 덮어쓰지 않습니다(임시 파일에 쓴 뒤 교체).
- 옵션은 입력 파일 뒤에 둡니다. `--listing`은 경로를 선택적으로 받기 때문입니다.

## 폴더 구조

```
assembler.py                 어셈블러 본체 (단일 파일)
README.md                    이 문서
docs/implementation.md       어셈블러 동작 상세 (코드 구조, 처리 규칙, 메모리 배치)
docs/verification-process.md 검증 방법, CPUlator 확인 절차, 발견해 수정한 문제
docs/verification-results.md 검증 결과 (unittest, LLVM 비교, CPUlator 실행)
docs/prompts.md              AI 사용 기록 (초기 생성·검증 prompt)
examples/asm_example1~4.s    과제 예제 4개 (제공된 원본 그대로)
tests/test_assembler.py      자체 검증 unittest
tests/compare_llvm.py        선택 검증: LLVM 결과와 바이트 비교
tests/lecture/*.s            수업 예제 A·B·C (동작 버그 보존)
```

## 지원 범위

- **실제 명령어 56개**: R형 18개(`add`~`remu`, M 확장 포함), I형 15개(즉시값 연산 6, 시프트 3, 로드 5, `jalr`), S형 3개, B형 6개, `lui`/`auipc`/`jal`, `ecall`/`ebreak`/`fence`, CSR 6개, `mret`/`wfi`.
- **의사 명령어**: `mv nop not neg j jr jal(축약) call ret beqz bnez bgt ble bgtu bleu csrr csrw csrsi csrci li la`, 그리고 과제 예제에 필요한 `csrs bgtz bltz`.
- **지시어**: `.text .data .bss .globl/.global .equ .byte .half .word .ascii .asciz .space .align`.
- **레지스터**: `x0`~`x31`과 ABI 이름 전체(`fp` 포함). **CSR**: `mstatus mie mtvec mscratch mepc mcause mtval mip mhartid` 또는 숫자 `0..4095`.

## 문서

| 문서 | 내용 |
|---|---|
| [docs/implementation.md](docs/implementation.md) | 코드 구조, 처리 규칙, 메모리 배치와 내장 심볼, 상수식·문자열, 원본 보존 원칙, 알려진 한계 |
| [docs/verification-process.md](docs/verification-process.md) | 검증 방법, CPUlator 확인 절차, 구현·검증 중 발견해 수정한 문제 |
| [docs/verification-results.md](docs/verification-results.md) | unittest·LLVM 비교 결과, CPUlator 실행 결과, 수행하지 못한 검증 |
| [docs/prompts.md](docs/prompts.md) | AI로 구현했기 때문에 제출하는 초기 생성·검증 prompt |
