#include "crc.h"
int main(void) {
  const unsigned char message[]="123456789";
  if (crcSlow(message,9) != CHECK_VALUE) return 1;
  crcInit();
  return crcFast(message,9) == CHECK_VALUE ? 0 : 2;
}
