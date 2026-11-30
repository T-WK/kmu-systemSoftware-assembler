# 검증 결과

[verification-process.md](verification-process.md)의 방법으로 검증한 결과입니다.

## 자체 unittest

`python -m unittest discover -s tests -v` 실행 결과 35개 모두 통과했습니다.

## 어셈블 및 LLVM 기계어 비교

과제 예제 4개와 수업 예제 3개가 모두 오류 없이 어셈블되고, LLVM으로 만든 raw 이미지와 바이트 단위로 일치했습니다.

| 파일 | 크기 | 결과 |
|---|---|---|
| asm_example1.s (스톱워치) | 716 B | 일치 |
| asm_example2.s (반응 속도) | 796 B | 일치 |
| asm_example3.s (공 튀기기) | 884 B | 일치 |
| asm_example4.s (명령 해석기) | 2380 B | 일치 |
| lecture_a_jtag_uart.s | 154 B | 일치 |
| lecture_b_timer_polling.s | 80 B | 일치 |
| lecture_c_sw_ledr_rotate.s | 96 B | 일치 |

## CPUlator 실행 결과

[verification-process.md](verification-process.md)의 CPUlator 확인 절차대로 `.bin`을 `0x00010000`에 Raw로 적재해 실행했습니다. 과제 요구에 따라 예제 4개 중 2개의 실행 과정을 동영상으로 남겼습니다.

| 예제 | 동영상 |
|---|---|
| asm_example1.s (스톱워치) | https://youtu.be/H2jSvbR3ZxM |
| asm_example2.s (반응 속도) | https://youtu.be/ekT9EQbMjMM |
| asm_example3.s (공 튀기기) | 동영상 없음 |
| asm_example4.s (명령 해석기) | 동영상 없음 |

## 수행하지 못한 검증

- 예제 3·4는 CPUlator 실행 동영상을 남기지 않았습니다. 두 예제의 기계어는 위 LLVM 비교로 확인했습니다.
- Python 3.10에서의 실행은 확인하지 않았습니다(3.13에서만 실행).
