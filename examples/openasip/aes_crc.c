// SPDX-License-Identifier: Apache-2.0
// Plain C examples for the OpenASIP 2.0 operations in Fig. 6.
#include <stdint.h>

// Each word holds one AES state byte, as in the word-sized AES283XOR operation.
static uint32_t xtime(uint32_t x) {
  uint32_t doubled = x << 1;
  return (x >> 7) == 1 ? doubled ^ 0x11b : doubled;
}

// Keep the self-test calls visible even when the inputs are compile-time constants.
__attribute__((noinline)) void aes_mix_column(uint32_t column[4]) {
  uint32_t a = column[0], b = column[1], c = column[2], d = column[3];
  uint32_t parity = a ^ b ^ c ^ d;
  column[0] = a ^ parity ^ xtime(a ^ b);
  column[1] = b ^ parity ^ xtime(b ^ c);
  column[2] = c ^ parity ^ xtime(c ^ d);
  column[3] = d ^ parity ^ xtime(d ^ a);
}

static uint32_t reflect(uint32_t x, unsigned width) {
  uint32_t result = 0;
  for (unsigned i = 0; i < width; ++i) {
    result = (result << 1) | (x & 1);
    x >>= 1;
  }
  return result;
}

// CRC-32/ISO-HDLC with the normal polynomial and explicit input/output reflection.
__attribute__((noinline)) uint32_t crc32(const uint8_t *data, unsigned length) {
  uint32_t remainder = UINT32_MAX;
  for (unsigned i = 0; i < length; ++i) {
    remainder ^= reflect(data[i], 8) << 24;
    for (unsigned bit = 0; bit < 8; ++bit) {
      uint32_t top = remainder >> 31;
      remainder = (remainder << 1) ^ (top ? 0x04c11db7u : 0);
    }
  }
  return ~reflect(remainder, 32);
}

int main(void) {
  uint32_t column[] = {0xdb, 0x13, 0x53, 0x45};
  aes_mix_column(column);
  if (column[0] != 0x8e || column[1] != 0x4d ||
      column[2] != 0xa1 || column[3] != 0xbc)
    return 1;
  const uint8_t message[] = "123456789";
  return crc32(message, sizeof(message) - 1) == 0xcbf43926u ? 0 : 2;
}
