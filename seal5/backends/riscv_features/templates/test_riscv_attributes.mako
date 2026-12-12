% for i, (xlen, attr, expected) in enumerate(cases):
; RUN: llc -mtriple=riscv${xlen} -mattr=+${attr} %s -o - | FileCheck --check-prefix=ATTR-${i} %s
% endfor

% for i, (xlen, attr, expected) in enumerate(cases):
; ATTR-${i}: .attribute 5, "${expected}"
% endfor

define void @test() {
  ret void
}
