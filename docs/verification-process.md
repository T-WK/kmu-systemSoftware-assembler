# 검증 과정

어셈블러를 어떤 방법으로 검증했는지, 그 과정에서 어떤 오류가 났고 어떻게 고쳤는지 정리한 문서입니다. 결과는 [verification-results.md](verification-results.md)에 있습니다.

## 검증 방법

1. **자체 unittest 35개 통과** (`python -m unittest discover -s tests -v`). 기대값은 인코더로 만들지 않았습니다. 실제 명령어 56개와 의사 명령어의 기대 워드는 `llvm-mc` 18의 `-show-encoding` 출력에서 옮겼고, 명세 기준값·`li`/`la`·배치 테스트는 명세 공식으로 손으로 계산했습니다. 다루는 항목은 다음과 같습니다.
   - 명세 기준값 5개와 리틀엔디안 바이트, 명세의 배치 예제(심볼 주소와 20바이트 `.bin`).
   - 56개 명령어 전체, 모든 레지스터 표기, CSR 이름과 숫자.
   - 즉시값·shamt·B/J 경계값과 범위 초과, 홀수 offset.
   - `li`의 -2048/-2049/2047/2048, 음수, `0xFFFFFFFF`, lo=0, lo가 음수인 값. `la`의 양수/음수 delta, hi 보정, 전방 참조.
   - 영역 재진입, 16바이트 배치, `.align 6`, bss 제외, `.word label`, 문자열 내부의 `, : #`, 각 이스케이프, 상수식과 우선순위, `.space NAME`.
   - 오류 40가지가 진단되고 결과가 만들어지지 않는지, 오류 메시지에 파일·행 번호가 있는지.
   - CLI: 기본 출력 경로, CRLF·BOM 입력, `--listing` 기본/지정 경로, 오류 시 기존 `.bin` 보존과 새 파일 미생성, traceback 미출력.
2. **어셈블 성공**: 과제 예제 4개와 수업 예제 3개가 모두 오류 없이 어셈블됩니다.
3. **기계어 비교**: `tests/compare_llvm.py`로 같은 소스를 clang 18 + ld.lld + llvm-objcopy로 만든 raw 이미지와 비교했습니다. 비교 조건은 `-mno-relax`, text `0x00010000`, data/bss 16바이트 정렬이고, 이 과제의 큰 `li` 두 명령 규칙에 맞추기 위해 임시 복사본에서 8바이트 `li` 줄만 `lui %hi`/`addi %lo`로 바꿨습니다(원본은 그대로). 결과는 [verification-results.md](verification-results.md)에 있습니다.

## CPUlator에서 확인하는 절차 (직접 수행 필요)

1. `python assembler.py examples/asm_example1.s --listing`으로 `.bin`과 `.lst`를 만듭니다.
2. https://cpulator.01xz.net/?sys=rv32-de10-lite 를 엽니다.
3. Settings 창의 **Debugging Checks**에서 **Instruction fetch: Outside a code section** 체크를 해제합니다. CPUlator는 ELF나 편집기로 로드한 프로그램의 `.text` 영역만 코드 영역으로 알고 있어서, Raw로 적재한 메모리에서 명령을 가져오면 첫 명령 실행 직후 `Instruction fetched from a location outside of a code section`을 띄우고 멈춥니다. 이것은 시뮬레이터의 디버깅 검사이며 CPU 예외가 아닙니다. 다른 디버깅 검사 메시지가 같은 이유로 뜨면 해당 항목도 해제합니다.
4. File → Load/Save Memory... 를 열고 Format을 **Raw**, Load의 Start address를 `10000`(16진수)으로 둔 뒤 Load from file ... 로 `.bin`을 고릅니다.
5. Registers 창에서 `pc`를 `00010000`으로 바꾸고 Continue(F3)로 실행합니다. 장치(LEDR, HEX, KEY, JTAG UART, VGA)가 예제 요구대로 동작하는지 확인합니다.
6. 기계어 대조: Disassembly 창의 `0x00010000`부터의 기계어를 `.lst`와 비교합니다. 대안으로 원본 `.s`를 CPUlator 편집기에 붙여 넣고 Compile and Load 한 뒤, 메모리 창의 바이트를 `.lst`와 비교할 수 있습니다. 다만 CPUlator 내장 어셈블러는 하위 12비트가 0인 큰 `li`를 한 명령으로 줄일 수 있어 그 뒤 주소가 달라질 수 있습니다.

## 구현·검증 중 발견해 수정한 문제

- 과제 예제 1·4가 상수식에 `<<`와 `|`를 사용해 첫 어셈블에서 `invalid expression` 오류가 났습니다. 두 연산자를 상수식 파서에 추가했습니다.
- `li a0, 2048`의 테스트 기대값을 손으로 계산할 때 lo를 0으로 잘못 적었습니다(올바른 값은 hi=1, lo=-2048). `llvm-mc`로 `lui a0, 1` / `addi a0, a0, -2048` 인코딩을 확인한 뒤 테스트 기대값을 고쳤습니다. 어셈블러 코드는 바뀌지 않았습니다.
- 테스트 헬퍼가 `_data_start`까지의 0 패딩까지 명령어로 읽어 일부 테스트가 실패했습니다. 헬퍼가 끝 패딩을 제외하도록 테스트를 고쳤습니다.
- 출력 파일이 임시 파일 생성 방식 때문에 권한 0600으로 만들어졌습니다. 저장 전에 일반 파일 권한(umask 적용)으로 바꾸도록 수정했습니다.
