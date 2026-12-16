# RUN: llvm-mc -triple=riscv32 -mattr=+xopenasipdiss -show-encoding %s | FileCheck %s
# RUN: llvm-mc -triple=riscv32 -mattr=+xopenasipdiss -filetype=obj %s -o %t
# RUN: llvm-objdump -d --mattr=+xopenasipdiss %t | FileCheck %s --check-prefix=DIS

seal5.oa.sha256sig1b t0, t1
# CHECK: seal5.oa.sha256sig1b t0, t1
# CHECK-SAME: encoding: [0xab,0x02,0x03,0x12]
# DIS: seal5.oa.sha256sig1b t0, t1

seal5.oa.sha256sig1b a0, a1
# CHECK: seal5.oa.sha256sig1b a0, a1
# CHECK-SAME: encoding: [0x2b,0x85,0x05,0x12]
# DIS: seal5.oa.sha256sig1b a0, a1
