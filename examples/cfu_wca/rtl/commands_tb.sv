// SPDX-License-Identifier: Apache-2.0
// Issue the compiled CFU commands over the ready/valid interface.
`timescale 1ns/1ps
module commands_tb;
  reg clk = 0, reset = 1, cmd_valid = 0, rsp_ready = 0;
  reg [31:0] insn, a, b, expected;
  wire cmd_ready, rsp_valid;
  wire [31:0] result;
  string path;
  integer fd, count, i;

  Cfu dut (
    .clk(clk), .reset(reset),
    .cmd_valid(cmd_valid), .cmd_ready(cmd_ready),
    .cmd_payload_function_id({insn[31:25], insn[14:12]}),
    .cmd_payload_inputs_0(a), .cmd_payload_inputs_1(b),
    .rsp_ready(rsp_ready), .rsp_valid(rsp_valid), .rsp_payload_outputs_0(result)
  );

  always #5 clk = ~clk;
  initial begin
    if (!$value$plusargs("vectors=%s", path) || !$value$plusargs("count=%d", count))
      $fatal(1, "Missing vectors or count");
    fd = $fopen(path, "r");
    if (!fd || count < 1) $fatal(1, "Cannot read vectors");
    repeat (3) @(negedge clk);
    reset = 0;
    for (i = 0; i < count; i = i + 1) begin
      if ($fscanf(fd, "%h %h %h %h", insn, a, b, expected) != 4)
        $fatal(1, "Malformed input %0d", i);
      cmd_valid = 1;
      do @(posedge clk); while (cmd_ready !== 1);
      @(negedge clk);
      cmd_valid = 0;
      // The accelerator must retain inputs across multicycle MACs.
      a = 'x;
      b = 'x;
      while (rsp_valid !== 1) @(negedge clk);
      // Occasionally hold off acknowledgement and check the response stays valid.
      repeat (1 + i % 3) begin
        if (rsp_valid !== 1 || result !== expected)
          $fatal(1, "Vector %0d, instruction %h: got %h, expected %h", i, insn, result, expected);
        @(negedge clk);
      end
      rsp_ready = 1;
      @(negedge clk);
      rsp_ready = 0;
    end
    $display("PASS: %0d RTL responses checked", count);
    $finish;
  end

  initial begin
    repeat (1000000) @(posedge clk);
    $fatal(1, "Timed out at vector %0d", i);
  end
endmodule
