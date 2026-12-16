// SPDX-License-Identifier: Apache-2.0
#include "Vrunner.h"
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>

static uint8_t mem[1 << 20];
static constexpr uint32_t boot = 0x1000;

static uint32_t access_word(uint32_t addr, uint32_t data = 0, unsigned be = 0) {
    addr &= ~3u;
    if (addr >= sizeof(mem)) throw std::runtime_error("Memory access out of range");
    uint32_t word = 0;
    for (unsigned i = 0; i < 4; ++i) {
        if (be & (1u << i)) mem[addr+i] = data >> (8*i);
        word |= uint32_t(mem[addr+i]) << (8*i);
    }
    return word;
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    input.read(reinterpret_cast<char *>(mem + boot), sizeof(mem) - boot);
    if (!input.eof() || !input.gcount()) return 2;
    uint32_t main_pc = std::stoul(argv[2], nullptr, 16);
    Vrunner core;
    core.i_valid = core.d_valid = core.i_data = core.d_data = 0;
    uint64_t start = 0, elapsed = 0, issued = 0, custom = 0;
    for (uint64_t cycle = 0; cycle < 30000000; ++cycle) {
        core.reset_n = cycle >= 5;
        core.clk = 0;
        core.eval();
        if (core.reset_n && core.issued) {
            if (core.illegal || core.pc < boot) {
                std::cerr << "Trap at PC 0x" << std::hex << core.pc << "\n";
                return 1;
            }
            if (core.pc == main_pc && !start) start = cycle;
            // The benchmark startup code calls main, then prints its verdict.
            if (start && !elapsed && core.pc == boot + 12) elapsed = cycle - start;
            if (start && !elapsed) {
                ++issued;
                auto opcode = core.insn & 0x7f;
                custom += (opcode == 0x0b || opcode == 0x2b);
            }
            // Stop at the first semihost SYS_WRITE0. Check the actual message.
            if (core.insn == 0x00100073) {
                constexpr char pass[] = "DISS-CHECK-PASS\n";
                if (!elapsed || core.a0 != 4 || core.a1 > sizeof(mem) - sizeof(pass) ||
                    std::memcmp(&mem[core.a1], pass, sizeof(pass))) {
                    std::cerr << "Unexpected semihost result, a0=" << core.a0
                              << " a1=" << core.a1 << "\n";
                    return 1;
                }
                std::cout << elapsed << " " << issued << " " << custom << "\n";
                core.final();
                return 0;
            }
        }
        // Both OBI ports grant immediately and return one cycle later.
        bool ir = core.reset_n && core.i_req, dr = core.reset_n && core.d_req;
        uint32_t idata = ir ? access_word(core.i_addr) : 0;
        uint32_t ddata = dr ? access_word(core.d_addr, core.d_wdata, core.d_we ? core.d_be : 0) : 0;
        core.clk = 1;
        core.eval();
        core.i_valid = ir;
        core.i_data = idata;
        core.d_valid = dr;
        core.d_data = ddata;
    }
    std::cerr << "Timeout at PC 0x" << std::hex << core.pc << "\n";
    return 1;
}
