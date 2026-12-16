# RUN: not llvm-mc -triple=riscv32 -mattr=+xopenasipdiss %s 2>&1 | FileCheck %s

seal5.oa.rotr32 1, t1, t2
# CHECK: invalid operand for instruction

seal5.oa.rotr32 t0, 1, t2
# CHECK: invalid operand for instruction

seal5.oa.rotr32 t0, t1, 1
# CHECK: invalid operand for instruction

seal5.oa.rotr32 t0, t1
# CHECK: too few operands for instruction

seal5.oa.rotr32 t0, t1, t2, t3
# CHECK: {{(invalid operand|unexpected extra operand)}} for instruction
