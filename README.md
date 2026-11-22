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
examples/asm_example1~4.s    과제 예제 4개 (제공된 원본 그대로)
tests/test_assembler.py      자체 검증 unittest
tests/compare_llvm.py        선택 검증: LLVM 결과와 바이트 비교
tests/lecture/*.s            수업 예제 A·B·C (동작 버그 보존)
```

## 코드 구조

`assembler.py`는 위에서부터 다음 순서로 구성되어 있습니다.

| 단계 | 주요 함수/클래스 | 역할 |
|---|---|---|
| 상수 | `TEXT_START`, `REGISTERS`, `CSR_NAMES`, `INSTRUCTIONS`, 범위 상수 | 메모리 배치, 레지스터·CSR, 명령어 56개의 opcode/funct, 즉시값 범위를 한곳에 모음 |
| 소스 분석 | `parse_source`, `parse_line`, `strip_comment`, `split_operands` | 줄마다 라벨·명령·피연산자를 나누고 행 번호와 영역을 보관. 문자열·문자 리터럴 안의 `#`, `,`, `:`는 구분자로 보지 않음 |
| 상수식 | `ExprParser`, `tokenize_expr` | 직접 만든 재귀 하강 파서. `eval()`을 쓰지 않음 |
| 심볼 | `collect_symbols`, `Symbols` | 라벨 이름 수집, `.equ` 의존 관계 해석(순환 검출), 중복·충돌 진단 |
| Pass 1 배치 | `layout`, `statement_size`, `directive_size` | text → data → bss 순서로 절대 주소를 배치하고 라벨 주소와 내장 심볼을 확정 |
| 확장 | `expand`, `parse_real`, `expand_pseudo`, `expand_li`, `expand_la` | 실제/의사 명령을 `Insn` 목록으로 변환. Pass 1(크기 계산)과 Pass 2(생성)가 같은 함수를 사용 |
| 인코딩 | `encode` | R/I/S/B/U/J/CSR 형식별 범위 검사 후 비트 배치 |
| Pass 2 생성 | `generate`, `data_bytes` | 참조를 해결해 기계어와 데이터를 이미지에 기록. Pass 1 크기와 생성 바이트 수가 다르면 내부 오류로 처리 |
| 출력 | `render_listing`, `atomic_write`, `main` | `.lst` 작성, 오류가 없을 때만 파일 저장 |

## 지원 범위

- **실제 명령어 56개**: R형 18개(`add`~`remu`, M 확장 포함), I형 15개(즉시값 연산 6, 시프트 3, 로드 5, `jalr`), S형 3개, B형 6개, `lui`/`auipc`/`jal`, `ecall`/`ebreak`/`fence`, CSR 6개, `mret`/`wfi`.
- **의사 명령어**: `mv nop not neg j jr jal(축약) call ret beqz bnez bgt ble bgtu bleu csrr csrw csrsi csrci li la`, 그리고 과제 예제에 필요한 `csrs bgtz bltz`.
- **지시어**: `.text .data .bss .globl/.global .equ .byte .half .word .ascii .asciz .space .align`.
- **레지스터**: `x0`~`x31`과 ABI 이름 전체(`fp` 포함). **CSR**: `mstatus mie mtvec mscratch mepc mcause mtval mip mhartid` 또는 숫자 `0..4095`.

## 중요한 처리 규칙

- `jal label`은 `jal ra, label`입니다. `call L`은 항상 `jal ra, L` 한 명령이며 범위를 넘으면 오류를 냅니다(장거리 확장 없음).
- `li`는 값이 `-2048..2047`이면 `addi` 하나(4바이트), 아니면 `lui`+`addi` 두 명령(8바이트)입니다. 하위 12비트가 0이어도 두 명령을 유지합니다. `hi = (v + 0x800) >> 12`, `lo = v - (hi << 12)`이고, `0xFFFFFFFF`처럼 hi가 20비트를 넘는 경우 lui 필드에는 하위 20비트만 기록합니다.
- `la`는 항상 `auipc`+`addi` 8바이트이며 hi/lo 모두 `auipc`의 PC를 기준으로 계산합니다. 피연산자가 라벨이 아닌 숫자 상수여도 같은 PC 상대 규칙을 적용합니다.
- B/J형 대상이 라벨이나 내장 심볼이면 `offset = 대상 주소 - 현재 명령어 주소`이고, 숫자나 `.equ` 상수이면 바이트 단위 상대 변위입니다(`beq a0, a1, +8`).
- `jalr`은 `jalr rd, imm(rs1)` 형식을 지원합니다. 메모리 피연산자 `(rs1)`은 `0(rs1)`과 같습니다.
- 범위 검사는 마스킹 전에 합니다. 즉시값 `-2048..2047`, shamt `0..31`, CSR 즉시값 `0..31`, `lui`/`auipc` `-524288..1048575`, B `-4096..4094`(짝수), J `-1048576..1048574`(짝수)입니다.

## 메모리 배치와 내장 심볼

```
TEXT_START  = 0x00010000                  (시작 PC = 첫 명령어)
_data_start = align_up(text_end, 16)
_bss_start  = align_up(data_end, 16)
_bss_end    = bss_end
_stack_top  = 0x00040000
```

- 소스 순서와 무관하게 영역별로 모아 배치하므로 `.data` 뒤에 `.text`가 다시 나와도 각 영역 뒤에 이어 붙습니다.
- `.align k`는 최종 절대 주소를 `2^k` 경계로 올리고 0으로 채웁니다(text에서도 nop이 아니라 0입니다). 라벨은 정렬 전 위치를 가리킵니다.
- `.bss`의 크기와 정렬은 심볼 주소에만 반영되고 파일에는 쓰지 않습니다. `.bss`에서 초기값 데이터나 명령어를 쓰면 오류입니다.
- 내장 심볼은 `li`, `la`, `.word`, 분기 대상 자리에 단독으로 쓸 수 있고 재정의하면 오류입니다. 예제의 `.equ STACK_TOP, 0x04000000`은 `_stack_top`과 별개의 상수입니다.
- 출력은 리틀엔디안입니다. `addi x1, x0, 5`(0x00500093)는 `93 00 50 00`으로 기록됩니다.

## 상수식, 문자열, 정렬 경고

- 상수식은 정수(10진, `0x`, `0b`), 문자 상수(`'A'`, `'\r'`), `.equ` 이름, 괄호, 단항 `+ -`, 이항 `* / + - << |`를 지원합니다. 우선순위는 높은 것부터 `* /`, `+ -`, `<<`, `|`입니다. `/`는 0 방향으로 절삭하는 정수 나눗셈이고 0으로 나누면 오류입니다.
- 명세의 기본 연산자는 `+ - * /`이지만, 과제 예제 1과 4가 `(1 << IRQ_TIMER) | (1 << IRQ_KEY)`, `0x80000000 | IRQ_TIMER`를 사용하므로 `<<`와 `|`를 추가로 지원합니다. `<<`의 시프트 양은 `0..31`입니다.
- 라벨 주소를 포함한 산술식과 `%hi()`/`%lo()`는 지원하지 않습니다.
- 문자열은 UTF-8 바이트로 기록하고 주소 계산에도 실제 바이트 길이를 씁니다. 이스케이프는 `\n \t \r \b \0 \\ \" \'`이며 그 밖의 이스케이프는 오류입니다.
- `.half`가 2바이트 경계가 아니거나 `.word`가 4바이트 경계가 아니면 경고만 출력하고 지정한 위치에 그대로 기록합니다. 실제 명령어가 4바이트 경계가 아니면 오류입니다.
- `.globl`로 선언한 이름이 정의되지 않으면 경고합니다.

## 원본 보존과 동작 버그 보존 원칙

- `examples/`의 과제 예제 4개는 제공된 파일을 수정 없이 넣었습니다. 예제에 필요한 기능(`csrs`, `bgtz`, `bltz`, 상수식, `.space LINE_MAX`, `\b`, `'\r'`, `<<`, `|`)은 어셈블러 쪽에 구현했습니다.
- 수업 예제의 동작 버그(s0 증가 누락, WSPACE 시프트 값, 0 마스크 AND, 타이머 설정값 0x5, `sw zero, 1(s1)`의 비정렬 오프셋)는 그대로 인코딩합니다. 어셈블러는 프로그램 의미를 분석해 명령을 고치지 않습니다.

과제 예제 원본의 SHA-256입니다(작업 후에도 동일함을 확인했습니다).

```
01d0f8ff3c94c27b523cd382dc9c2af6c2decc25e134d067eff6a1ffbab166f1  asm_example1.s
12488278bb804eac096dceb341c30ca7a678f633f402bc7f0b10d8f7a9d74deb  asm_example2.s
a04d8541aa1057c91f84e105365cfa98592b9a6191cf1ad843624c59edc40b17  asm_example3.s
96ab6ebbeb331d8eb24d291b9ad79226b4a10505e2a5ef0850adb0997c621992  asm_example4.s
```

## 검증 결과

### 실제 수행한 검증

1. **자체 unittest 35개 통과** (`python -m unittest discover -s tests -v`). 기대값은 인코더로 만들지 않았습니다. 실제 명령어 56개와 의사 명령어의 기대 워드는 `llvm-mc` 18의 `-show-encoding` 출력에서 옮겼고, 명세 기준값·`li`/`la`·배치 테스트는 명세 공식으로 손으로 계산했습니다. 다루는 항목은 다음과 같습니다.
   - 명세 기준값 5개와 리틀엔디안 바이트, 명세의 배치 예제(심볼 주소와 20바이트 `.bin`).
   - 56개 명령어 전체, 모든 레지스터 표기, CSR 이름과 숫자.
   - 즉시값·shamt·B/J 경계값과 범위 초과, 홀수 offset.
   - `li`의 -2048/-2049/2047/2048, 음수, `0xFFFFFFFF`, lo=0, lo가 음수인 값. `la`의 양수/음수 delta, hi 보정, 전방 참조.
   - 영역 재진입, 16바이트 배치, `.align 6`, bss 제외, `.word label`, 문자열 내부의 `, : #`, 각 이스케이프, 상수식과 우선순위, `.space NAME`.
   - 오류 40가지가 진단되고 결과가 만들어지지 않는지, 오류 메시지에 파일·행 번호가 있는지.
   - CLI: 기본 출력 경로, CRLF·BOM 입력, `--listing` 기본/지정 경로, 오류 시 기존 `.bin` 보존과 새 파일 미생성, traceback 미출력.
2. **어셈블 성공**: 과제 예제 4개와 수업 예제 3개가 모두 오류 없이 어셈블됩니다.
3. **기계어 비교**: `tests/compare_llvm.py`로 같은 소스를 clang 18 + ld.lld + llvm-objcopy로 만든 raw 이미지와 비교했습니다. 비교 조건은 `-mno-relax`, text `0x00010000`, data/bss 16바이트 정렬이고, 이 과제의 큰 `li` 두 명령 규칙에 맞추기 위해 임시 복사본에서 8바이트 `li` 줄만 `lui %hi`/`addi %lo`로 바꿨습니다(원본은 그대로). 결과는 다음과 같이 7개 모두 바이트 단위로 일치했습니다.

   | 파일 | 크기 | 결과 |
   |---|---|---|
   | asm_example1.s (스톱워치) | 716 B | 일치 |
   | asm_example2.s (반응 속도) | 796 B | 일치 |
   | asm_example3.s (공 튀기기) | 884 B | 일치 |
   | asm_example4.s (명령 해석기) | 2380 B | 일치 |
   | lecture_a_jtag_uart.s | 154 B | 일치 |
   | lecture_b_timer_polling.s | 80 B | 일치 |
   | lecture_c_sw_ledr_rotate.s | 96 B | 일치 |

### 수행하지 못한 검증

- **CPUlator 실행 검증은 하지 않았습니다.** 작업 환경에서 CPUlator 사이트 접속이 차단되었습니다. 따라서 예제 4개의 장치 동작(스톱워치 표시, 반응 속도 측정, VGA 공 이동, UART 명령 처리)은 확인하지 않았습니다.
- Python 3.10에서의 실행은 확인하지 않았습니다(3.13에서만 실행).

### CPUlator에서 확인하는 절차 (직접 수행 필요)

1. `python assembler.py examples/asm_example1.s --listing`으로 `.bin`과 `.lst`를 만듭니다.
2. https://cpulator.01xz.net/?sys=rv32-de10-lite 를 엽니다.
3. raw 이미지를 `0x00010000`에 적재하고 PC를 `0x00010000`으로 맞춥니다. CPUlator에서 raw 바이너리를 적재하는 메뉴는 이 작업에서 확인하지 못했으므로 직접 확인해야 합니다. ELF 로더에 `.bin`을 그대로 열 수 있다고 가정하면 안 됩니다.
4. 대안으로 원본 `.s`를 CPUlator 편집기에 붙여 넣고 Compile and Load 한 뒤, 메모리 창의 바이트를 `.lst`와 비교할 수 있습니다. 다만 CPUlator 내장 어셈블러는 하위 12비트가 0인 큰 `li`를 한 명령으로 줄일 수 있어 그 뒤 주소가 달라질 수 있습니다.

## 알려진 한계

- 명세의 지원 제외 항목(F/D/A/C 확장, `.section`·`.macro` 등 다른 지시어, `%hi()` 등 재배치 연산자, 숫자 지역 라벨, 세미콜론 다중 명령, 링킹·ELF 출력)은 구현하지 않았습니다.
- `fence`는 피연산자 없는 형태만, `jalr`은 `jalr rd, imm(rs1)` 형태만 지원합니다.
- 상수식에서 `<<`, `|` 이외의 비트 연산자(`>>`, `&`, `^`, `~`)는 지원하지 않습니다.

## 구현·검증 중 발견해 수정한 문제

- 과제 예제 1·4가 상수식에 `<<`와 `|`를 사용해 첫 어셈블에서 `invalid expression` 오류가 났습니다. 두 연산자를 상수식 파서에 추가했습니다.
- `li a0, 2048`의 테스트 기대값을 손으로 계산할 때 lo를 0으로 잘못 적었습니다(올바른 값은 hi=1, lo=-2048). `llvm-mc`로 `lui a0, 1` / `addi a0, a0, -2048` 인코딩을 확인한 뒤 테스트 기대값을 고쳤습니다. 어셈블러 코드는 바뀌지 않았습니다.
- 테스트 헬퍼가 `_data_start`까지의 0 패딩까지 명령어로 읽어 일부 테스트가 실패했습니다. 헬퍼가 끝 패딩을 제외하도록 테스트를 고쳤습니다.
- 출력 파일이 임시 파일 생성 방식 때문에 권한 0600으로 만들어졌습니다. 저장 전에 일반 파일 권한(umask 적용)으로 바꾸도록 수정했습니다.
