# 예제 (어셈블리): 인터벌 타이머 폴링으로 LEDR0 을 1초마다 토글 – 버그 있음 !!!
.equ LEDR_BASE, 0xFF200000
.equ TIMER_BASE, 0xFF202000
.text
.global _start
_start: li s0, LEDR_BASE
li s1, TIMER_BASE
li t0, 50000000 # 50 MHz x 1 s
sw t0, 8(s1) # 시작값 하위 16비트 (상위 비트는 무시됨)
srli t0, t0, 16
sw t0, 12(s1) # 시작값 상위 16비트
li t0, 0x5 # START | CONT
sw t0, 4(s1) # control 레지스터
li s2, 1 # LED 값
LOOP: sw s2, 0(s0) # LEDR 출력
WAIT: lw t1, 0(s1) # status 레지스터
andi t1, t1, 1 # TO 비트
beqz t1, WAIT
sw zero, 1(s1) # TO 비트 지우기
xori s2, s2, 1 # 토글
j LOOP
