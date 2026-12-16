// SPDX-License-Identifier: Apache-2.0
// Exercise constant rotates outside a fused SHA-256 expression.
static volatile unsigned seed[2] = {0x12345678u, 0xdeadbeefu};

int main(void) {
    unsigned a = seed[0], b = seed[1];
    for (unsigned i = 0; i < 1024; ++i) {
        a += b;
        b ^= a;
        b = (b << 7) | (b >> 25);
        a = ((a >> 13) | (a << 19)) ^ b;
    }
    return a != 0x840b7180u || b != 0xa63377a0u;
}
