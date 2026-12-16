.section .text.init,"ax"
.globl _start
_start:
  li sp,0xfffc0
  call main
  la a1,fail
  bnez a0,report
  la a1,pass
report:
  li a0,4
  call semihost
  li a0,24
  li a1,0
  call semihost
1: j 1b
.balign 16
semihost:
  slli x0,x0,31
  ebreak
  srai x0,x0,7
  ret
.section .rodata
pass: .asciz "DISS-CHECK-PASS\n"
fail: .asciz "DISS-CHECK-FAIL\n"
