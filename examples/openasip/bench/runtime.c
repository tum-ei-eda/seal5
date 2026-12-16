#include <stddef.h>
void *memcpy(void *restrict dst, const void *restrict src, size_t n) {
  for(size_t i=0;i<n;++i) ((char*)dst)[i]=((const char*)src)[i];
  return dst;
}
void *memset(void *dst, int val, size_t n) {
  for(size_t i=0;i<n;++i) ((char*)dst)[i]=val;
  return dst;
}
int printf(const char *fmt,...) {return 0;}
int puts(const char *s) {return 0;}
int putchar(int c) {return c;}
