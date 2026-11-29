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

> 작성 필요: CPUlator에서 직접 실행한 뒤 결과와 동영상 링크를 채웁니다.

| 예제 | 실행 여부 | 확인한 동작 | 동영상 |
|---|---|---|---|
| asm_example1.s (스톱워치) | | | |
| asm_example2.s (반응 속도) | | | |
| asm_example3.s (공 튀기기) | | | |
| asm_example4.s (명령 해석기) | | | |

## 수행하지 못한 검증

- **CPUlator 실행 검증은 하지 않았습니다.** 작업 환경에서 CPUlator 사이트 접속이 차단되었습니다. 따라서 예제 4개의 장치 동작(스톱워치 표시, 반응 속도 측정, VGA 공 이동, UART 명령 처리)은 확인하지 않았습니다.
- Python 3.10에서의 실행은 확인하지 않았습니다(3.13에서만 실행).
