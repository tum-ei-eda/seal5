// SPDX-License-Identifier: Apache-2.0
// Observe the ID stage without changing the CPU's external interface.
module runner (
  input logic clk, reset_n,
  output logic i_req, d_req, d_we,
  output logic [3:0] d_be,
  output logic [31:0] i_addr, d_addr, d_wdata,
  input logic i_valid, d_valid,
  input logic [31:0] i_data, d_data,
  output logic issued, illegal,
  output logic [31:0] pc, insn, a0, a1
);
  cv32e40p_top #(.COREV_PULP(0), .COREV_CLUSTER(0), .FPU(0)) dut (
    .clk_i(clk), .rst_ni(reset_n), .pulp_clock_en_i(1'b1), .scan_cg_en_i(1'b0),
    .boot_addr_i(32'h1000), .mtvec_addr_i('0), .dm_halt_addr_i('0),
    .hart_id_i('0), .dm_exception_addr_i('0),
    .instr_req_o(i_req), .instr_gnt_i(i_req), .instr_rvalid_i(i_valid),
    .instr_addr_o(i_addr), .instr_rdata_i(i_data),
    .data_req_o(d_req), .data_gnt_i(d_req), .data_rvalid_i(d_valid),
    .data_we_o(d_we), .data_be_o(d_be), .data_addr_o(d_addr),
    .data_wdata_o(d_wdata), .data_rdata_i(d_data),
    .irq_i('0), .irq_ack_o(), .irq_id_o(), .debug_req_i(1'b0),
    .debug_havereset_o(), .debug_running_o(), .debug_halted_o(),
    .fetch_enable_i(1'b1), .core_sleep_o()
  );
  assign issued = dut.core_i.id_valid && dut.core_i.is_decoding;
  assign illegal = dut.core_i.id_stage_i.illegal_insn_dec;
  assign pc = dut.core_i.pc_id;
  assign insn = dut.core_i.instr_rdata_id;
  assign a0 = dut.core_i.id_stage_i.register_file_i.mem[10];
  assign a1 = dut.core_i.id_stage_i.register_file_i.mem[11];
endmodule
