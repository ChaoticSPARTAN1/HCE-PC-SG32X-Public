// Simulation-only models for tb_pocket_stream (Icarus Verilog). Not part of the build.
`timescale 1ns/1ps

// Behavioral dcfifo: show-ahead, registered pointer crossing (a few clocks of latency each way,
// like the real one), wrfull conservative.
module dcfifo #(
    parameter intended_device_family = "Cyclone V",
    parameter lpm_numwords = 256,
    parameter lpm_showahead = "ON",
    parameter lpm_type = "dcfifo",
    parameter lpm_width = 8,
    parameter lpm_widthu = 8,
    parameter overflow_checking = "ON",
    parameter underflow_checking = "ON",
    parameter rdsync_delaypipe = 4,
    parameter wrsync_delaypipe = 4,
    parameter use_eab = "ON",
    parameter clocks_are_synchronized = "FALSE"
) (
    input  wire                 wrclk, wrreq, rdclk, rdreq, aclr,
    input  wire [lpm_width-1:0] data,
    output wire [lpm_width-1:0] q,
    output wire                 wrfull, rdempty,
    output wire                 eccstatus, rdfull, wrempty,
    output wire [lpm_widthu-1:0] rdusedw, wrusedw
);
    reg [lpm_width-1:0] mem [0:lpm_numwords-1];
    reg [lpm_widthu:0] wp = 0, rp = 0;
    reg [lpm_widthu:0] wp_r1 = 0, wp_r2 = 0, wp_r3 = 0;   // write pointer seen by the read side
    reg [lpm_widthu:0] rp_w1 = 0, rp_w2 = 0, rp_w3 = 0;   // read pointer seen by the write side
    always @(posedge wrclk) begin
        rp_w1 <= rp; rp_w2 <= rp_w1; rp_w3 <= rp_w2;
        if (wrreq && !wrfull) begin
            mem[wp[lpm_widthu-1:0]] <= data;
            wp <= wp + 1'd1;
        end
        if (wrreq && wrfull) begin
            $display("%t dcfifo model: write while full", $time);
        end
    end
    always @(posedge rdclk) begin
        wp_r1 <= wp; wp_r2 <= wp_r1; wp_r3 <= wp_r2;
        if (rdreq) begin
            if (rdempty) begin $display("%t dcfifo model: read while empty", $time); $finish(1); end
            rp <= rp + 1'd1;
        end
    end
    assign rdempty = wp_r3 == rp;
    assign wrfull  = (wp - rp_w3) >= lpm_numwords - 2;
    assign q = mem[rp[lpm_widthu-1:0]];
    assign eccstatus = 0; assign rdfull = 0; assign wrempty = 0; assign rdusedw = 0; assign wrusedw = 0;
endmodule

module altddio_out #(
    parameter extend_oe_disable = "OFF", parameter intended_device_family = "Cyclone V",
    parameter invert_output = "OFF", parameter lpm_hint = "UNUSED", parameter lpm_type = "altddio_out",
    parameter oe_reg = "UNREGISTERED", parameter power_up_high = "OFF", parameter width = 1
) (
    input wire [width-1:0] datain_h, datain_l,
    input wire outclock, aclr, aset, oe, outclocken, sclr, sset,
    output wire [width-1:0] dataout
);
    assign dataout = outclock ? datain_h : datain_l;
endmodule

// Behavioral SDR SDRAM (writes exact; reads return stored data CL3). Commands are sampled on the
// SDRAM clock's rising edge (= falling edge of the controller clock, sdram.sv drives it inverted).
module sdram_chip (
    input  wire        clk,         // SDRAM_CLK
    inout  wire [15:0] dq,
    input  wire [12:0] a,
    input  wire  [1:0] ba,
    input  wire        dqml, dqmh, nras, ncas, nwe
);
    reg [15:0] mem [0:(1<<24)-1];   // 32 MB as 16M words: {ba, row 13, col 9}
    reg [12:0] row [0:3];
    reg [15:0] rdq [0:3];
    reg  [3:0] rv = 0;
    reg [15:0] dq_out;
    reg        dq_oe = 0;
    assign dq = dq_oe ? dq_out : 16'hzzzz;
    wire [2:0] cmd = {nras, ncas, nwe};
    integer i;
    initial for (i = 0; i < (1<<24); i = i + 1) mem[i] = 16'hDEAD;
    always @(posedge clk) begin
        // CL3 pipeline
        dq_oe <= rv[2];
        dq_out <= rdq[2];
        rv <= {rv[2:0], 1'b0};
        rdq[3] <= rdq[2]; rdq[2] <= rdq[1]; rdq[1] <= rdq[0];
        if ($test$plusargs("trace") && cmd != 3'b111 && cmd != 3'b001) $display("%t chip cmd %b ba %0d a %h", $time, cmd, ba, a);
        case (cmd)
        3'b011: row[ba] <= a;                                             // ACTIVE
        3'b100: begin                                                     // WRITE
            if ($test$plusargs("trace")) $display("%t chip WRITE ba %0d row %h col %h dq %h dqm %b%b", $time, ba, row[ba], a[8:0], dq, dqmh, dqml);
            if (!dqmh) mem[{ba, row[ba][12:0], a[8:0]}][15:8] <= dq[15:8];
            if (!dqml) mem[{ba, row[ba][12:0], a[8:0]}][7:0]  <= dq[7:0];
        end
        3'b101: begin rdq[0] <= mem[{ba, row[ba][12:0], a[8:0]}]; rv[0] <= 1; end   // READ
        default: ;
        endcase
    end
    // Backdoor: byte at SDRAM byte address (sdram.sv maps {ba, a[22:1]} = addr[24:1]: row = a[13:1],
    // col = a[22:14], ba = addr[24:23])
    function [7:0] byte_at(input [24:0] baddr);
        reg [24:1] w; reg [15:0] d;
        begin
            w = baddr[24:1];
            d = mem[{w[24:23], w[13:1], w[22:14]}];
            byte_at = baddr[0] ? d[7:0] : d[15:8];
        end
    endfunction
endmodule
