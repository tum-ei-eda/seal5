# RUN: llvm-mc -triple=riscv32 -mattr=+xcorevalu -show-encoding %s | FileCheck %s --check-prefixes=ENC,PRINT
# RUN: sed 's/seal5\.//g' %s | llvm-mc -triple=riscv32 -mattr=+xcvalu -show-encoding | FileCheck %s --check-prefix=ENC
# RUN: not llvm-mc -triple=riscv32 -show-encoding %s 2>&1 | FileCheck %s --check-prefix=DISABLED

seal5.cv.slet x5, x6, x7
# PRINT: seal5.cv.sle
# ENC: encoding: [0xab,0x32,0x73,0x52]
seal5.cv.sle x5, x6, x7
# PRINT: seal5.cv.sle
# ENC: encoding: [0xab,0x32,0x73,0x52]

seal5.cv.sletu x5, x6, x7
# PRINT: seal5.cv.sleu
# ENC: encoding: [0xab,0x32,0x73,0x54]
seal5.cv.sleu x5, x6, x7
# PRINT: seal5.cv.sleu
# ENC: encoding: [0xab,0x32,0x73,0x54]

# DISABLED-COUNT-4: error:
