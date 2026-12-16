# RUN: not llvm-mc -triple=riscv32 -mattr=+xopenasipdiss %s 2>&1 | FileCheck %s

seal5.oa.sha256sum1b 1, t1
# CHECK: invalid operand for instruction

seal5.oa.sha256sum1b t0, 1
# CHECK: invalid operand for instruction

seal5.oa.sha256sum1b t0
# CHECK: too few operands for instruction

seal5.oa.sha256sum1b t0, t1, t3
# CHECK: {{(invalid operand|unexpected extra operand)}} for instruction
