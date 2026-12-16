# SPDX-License-Identifier: Apache-2.0
"""Create controlled variants in the new run directory. Leave the input tree unchanged."""

import re
import shutil
import sys
import zlib
from pathlib import Path

software = Path(sys.argv[1])
for variant in ("aes_direct", "aes_shared"):
    shutil.copytree(software / "aes_word", variant)
    source = Path(variant) / "aes_func.c"
    code = source.read_text()
    if variant == "aes_shared":
        # For AES bytes 3*x equals x XOR xtime(x) in GF(2^8).
        # Expose the common doubling in each row to both compilers.
        code, sites = re.subn(
            r"x \^= \(x << 1\);\s+if \(\(x >> 8\) == 1\)\s+" r"(ret\[.*?\]) \^= \(x \^ 283\);\s+else\s+\1 \^= x;",
            r"\1 ^= x ^ xtime(x);",
            code,
        )
        if sites != 4:
            raise ValueError(f"Expected 4 multiply-by-three sites, found {sites}")
    original = """  unsigned doubled = x << 1;
  return (x >> 7) == 1 ? doubled ^ 283 : doubled;"""
    if code.count(original) != 1:
        raise ValueError("Expected the plain C xtime helper")
    explicit = (
        """#ifdef EXPLICIT_AES
  unsigned result;
  __asm__("seal5.oa.aes283xor %0, %1" : "=r"(result) : "r"(x));
  return result;
#else
"""
        + original
        + """
#endif"""
    )
    source.write_text(code.replace(original, explicit))

# Keep the driver's calls identical to the nine-byte run. Use a compile-time
# buffer with an independent check value to avoid counting data generation.
payload = bytes(range(256)) * 16
Path("long.c").write_text(
    '#include "crc.h"\n'
    "static const unsigned char message[] = {" + ",".join(map(str, payload)) + "};\n"
    f"static const crc expected = 0x{zlib.crc32(payload):08x}u;\n"
    "int main(void) {\n"
    "  if (crcSlow(message, sizeof(message)) != expected) return 1;\n"
    "  crcInit();\n"
    "  return crcFast(message, sizeof(message)) != expected;\n"
    "}\n"
)
