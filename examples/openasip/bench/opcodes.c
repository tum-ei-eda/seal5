#include <stdint.h>
static inline uint32_t reflect8(uint32_t x) {
  __asm__ volatile ("seal5.oa.reflect8 %0, %0" : "+r" (x));
  return x;
}
static inline uint32_t reflect32(uint32_t x) {
  __asm__ volatile ("seal5.oa.reflect32 %0, %0" : "+r" (x));
  return x;
}
static inline uint32_t aes(uint32_t x) {
  __asm__ volatile ("seal5.oa.aes283xor %0, %0" : "+r" (x));
  return x;
}
int main(void) {
  uint32_t seed=0xa393b3e1;
  for (uint32_t i=0;i<2048;++i) {
    seed = seed*1664525u+1013904223u;
    uint32_t x = i<256 ? i : i<288 ? 1u<<(i-256) : (seed&~255u)|(i&255u);
    uint32_t rev=0, input=x;
    for (unsigned j=0;j<32;++j) {
      rev = (rev<<1) | (input & 1);
      input >>= 1;
    }
    if (reflect8(x) != (rev>>24)) return 1;
    if (reflect32(x) != rev) return 2;
    if (aes(x) != (x<<1)) {
      if(x<128 || x>=256 || aes(x)!=((x<<1)^283)) return 3;
    } else if (x>=128 && x<256) return 4;
  }
  return 0;
}
