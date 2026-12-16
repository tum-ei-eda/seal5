# RUN: llvm-mc -triple=riscv32 -mattr=+xopenasipdiss -show-encoding %s | FileCheck %s
# RUN: llvm-mc -triple=riscv32 -mattr=+xopenasipdiss -filetype=obj %s -o %t
# RUN: llvm-objdump -d --mattr=+xopenasipdiss %t | FileCheck %s --check-prefix=DIS

seal5.oa.rotr32 t0, t1, t2
# CHECK: seal5.oa.rotr32 t0, t1, t2
# CHECK-SAME: encoding: [0xab,0x02,0x73,0x22]
# DIS: seal5.oa.rotr32 t0, t1, t2

seal5.oa.rotr32 a0, a1, a2
# CHECK: seal5.oa.rotr32 a0, a1, a2
# CHECK-SAME: encoding: [0x2b,0x85,0xc5,0x22]
# DIS: seal5.oa.rotr32 a0, a1, a2
