# RUN: llvm-mc -triple=riscv32 -mattr=+xcorevmac -show-encoding %s | FileCheck %s --check-prefixes=ENC,PRINT
# RUN: sed 's/seal5\.//g' %s | llvm-mc -triple=riscv32 -mattr=+xcvmac -show-encoding | FileCheck %s --check-prefix=ENC
# RUN: not llvm-mc -triple=riscv32 -show-encoding %s 2>&1 | FileCheck %s --check-prefix=DISABLED

seal5.cv.mulu x5, x6, x7
# PRINT: seal5.cv.mulun
# ENC: encoding: [0xdb,0x52,0x73,0x00]
seal5.cv.mulun x5, x6, x7, 0
# PRINT: seal5.cv.mulun
# ENC: encoding: [0xdb,0x52,0x73,0x00]

seal5.cv.mulhhu x5, x6, x7
# PRINT: seal5.cv.mulhhun
# ENC: encoding: [0xdb,0x52,0x73,0x40]
seal5.cv.mulhhun x5, x6, x7, 0
# PRINT: seal5.cv.mulhhun
# ENC: encoding: [0xdb,0x52,0x73,0x40]

seal5.cv.muls x5, x6, x7
# PRINT: seal5.cv.mulsn
# ENC: encoding: [0xdb,0x42,0x73,0x00]
seal5.cv.mulsn x5, x6, x7, 0
# PRINT: seal5.cv.mulsn
# ENC: encoding: [0xdb,0x42,0x73,0x00]

seal5.cv.mulhhs x5, x6, x7
# PRINT: seal5.cv.mulhhsn
# ENC: encoding: [0xdb,0x42,0x73,0x40]
seal5.cv.mulhhsn x5, x6, x7, 0
# PRINT: seal5.cv.mulhhsn
# ENC: encoding: [0xdb,0x42,0x73,0x40]

seal5.cv.mulun x5, x6, x7, 1
# PRINT: seal5.cv.mulun
# ENC: encoding: [0xdb,0x52,0x73,0x02]

# DISABLED-COUNT-9: error: instruction requires the following:
