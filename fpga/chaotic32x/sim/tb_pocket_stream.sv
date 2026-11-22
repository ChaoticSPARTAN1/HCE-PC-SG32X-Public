// tb_pocket_stream: pocket_stream_bridge + pocket_stream_host against the real (patched) sdram.sv,
// a behavioral SDRAM chip, a mock APF host (data slot table, target command 0x0180 and the bridge
// writes it causes) and competing 32X/cart traffic on SDRAM ports 0 and 1.
// Run: python sim/pocket_stream/run.py   (Icarus Verilog 12+)
`timescale 1ns/1ps
`default_nettype none

module tb_pocket_stream;

    localparam [31:0] SLOT_SIZE = 32'd23863808;      // SD-MAP-PROBE.DAT
    localparam integer TIMEOUT_BIT = 18;

    // ------------------------------------------------------------------------------------------
    // Clocks: clk_ram = 2 x clk_sys from one PLL; clk_74a asynchronous
    reg clk_74a = 0, clk_ram = 0, clk_sys = 0;
    always #6.734 clk_74a = ~clk_74a;
    always #4.656 clk_ram = ~clk_ram;
    always @(posedge clk_ram) clk_sys <= ~clk_sys;

    reg sys_tog = 0;
    always @(posedge clk_sys) sys_tog <= ~sys_tog;
    reg ram_tog_n = 0, ram_tog_p = 0, ram_mid = 0;
    always @(negedge clk_ram) ram_tog_n <= sys_tog;
    always @(posedge clk_ram) ram_tog_p <= ram_tog_n;
    always @(posedge clk_ram) ram_mid <= ~(ram_tog_n ^ ram_tog_p);

    // ------------------------------------------------------------------------------------------
    // DUT
    reg         reset = 1;
    reg  [23:1] va = 0;
    reg  [15:0] vdo = 0;
    reg         time_n = 1, lwr_n = 1, uwr_n = 1;
    wire        sel;
    wire [15:0] rd_data;

    reg         bridge_wr = 0;
    reg  [31:0] bridge_addr = 0, bridge_wr_data = 0;
    wire        t_read;
    reg         t_ack = 0, t_done = 0;
    reg   [2:0] t_err = 0;
    wire [15:0] t_id;
    wire [31:0] t_off, t_baddr, t_len;
    wire  [9:0] dt_addr;
    wire        dt_wren;
    wire [31:0] dt_data;
    reg  [31:0] dt_q = 0;

    wire        req_tog, req_len_big, resp_tog, resp_final, slot_found;
    wire [31:0] req_src, slot_size;
    wire [24:0] req_len;
    wire [23:0] req_dst, req_floor;
    wire  [7:0] resp_code;
    wire        fifo_rdreq, fifo_empty;
    wire [53:0] fifo_q;
    wire [23:0] sdr_addr3;
    wire [15:0] sdr_din3;
    wire        sdr_wr3, ext;
    wire [24:0] ext_end;
    wire  [3:0] busy;

    pocket_stream_bridge #(.SLOT_ID(16'd30), .SAVE_SIZE(32'd65536), .TIMEOUT_BIT(TIMEOUT_BIT)) bridge (
        .clk_74a(clk_74a), .bridge_wr(bridge_wr), .bridge_addr(bridge_addr), .bridge_wr_data(bridge_wr_data),
        .target_dataslot_read(t_read), .target_dataslot_ack(t_ack), .target_dataslot_done(t_done),
        .target_dataslot_err(t_err), .target_dataslot_id(t_id), .target_dataslot_slotoffset(t_off),
        .target_dataslot_bridgeaddr(t_baddr), .target_dataslot_length(t_len),
        .datatable_addr(dt_addr), .datatable_wren(dt_wren), .datatable_data(dt_data), .datatable_q(dt_q),
        .req_tog(req_tog), .req_src(req_src), .req_len(req_len), .req_len_big(req_len_big),
        .req_dst(req_dst), .req_floor(req_floor), .resp_tog(resp_tog), .resp_code(resp_code),
        .resp_final(resp_final), .slot_size(slot_size), .slot_found(slot_found),
        .clk_sys(clk_sys), .fifo_rdreq(fifo_rdreq), .fifo_q(fifo_q), .fifo_empty(fifo_empty));

    pocket_stream_host host (
        .clk(clk_sys), .reset(reset), .va(va), .vdo(vdo), .time_n(time_n), .lwr_n(lwr_n), .uwr_n(uwr_n),
        .sel(sel), .rd_data(rd_data),
        .req_tog(req_tog), .req_src(req_src), .req_len(req_len), .req_len_big(req_len_big),
        .req_dst(req_dst), .req_floor(req_floor), .resp_tog(resp_tog), .resp_code(resp_code),
        .resp_final(resp_final), .slot_size(slot_size), .slot_found(slot_found),
        .fifo_rdreq(fifo_rdreq), .fifo_q(fifo_q), .fifo_empty(fifo_empty),
        .sdr_addr(sdr_addr3), .sdr_din(sdr_din3), .sdr_wr(sdr_wr3), .sdr_busy(busy[3]),
        .ext(ext), .ext_end(ext_end));

    // ------------------------------------------------------------------------------------------
    // SDRAM controller (the build's patched sdram.sv) and chip
    wire [15:0] SDRAM_DQ;
    wire [12:0] SDRAM_A;
    wire  [1:0] SDRAM_BA;
    wire        SDRAM_DQML, SDRAM_DQMH, SDRAM_nWE, SDRAM_nRAS, SDRAM_nCAS, SDRAM_CLK, SDRAM_CKE, SDRAM_nCS;
    reg         sdr_init = 1;

    reg  [24:1] a0 = 0, a1 = 0;
    reg         rd0 = 0, rd1 = 0;
    wire [15:0] dout0, dout1, dout2, dout3;
    wire [127:0] dout0_line;

    sdram sdram (
        .SDRAM_DQ(SDRAM_DQ), .SDRAM_A(SDRAM_A), .SDRAM_DQML(SDRAM_DQML), .SDRAM_DQMH(SDRAM_DQMH),
        .SDRAM_BA(SDRAM_BA), .SDRAM_nCS(SDRAM_nCS), .SDRAM_nWE(SDRAM_nWE), .SDRAM_nRAS(SDRAM_nRAS),
        .SDRAM_nCAS(SDRAM_nCAS), .SDRAM_CLK(SDRAM_CLK), .SDRAM_CKE(SDRAM_CKE),
        .init(sdr_init), .clk(clk_ram), .mid(ram_mid),
        .addr0(a0), .rd0(rd0), .wr0(2'b00), .din0(16'd0), .dout0(dout0), .line0(1'b1),
        .dout0_line(dout0_line), .busy0(busy[0]),
        .addr1(a1), .rd1(rd1), .wr1(2'b00), .din1(16'd0), .dout1(dout1), .busy1(busy[1]),
        .addr2(24'd0), .rd2(1'b0), .wr2(2'b00), .din2(16'd0), .dout2(dout2), .busy2(busy[2]),
        .addr3(sdr_addr3), .rd3(1'b0), .wr3({2{sdr_wr3}}), .din3(sdr_din3), .dout3(dout3), .busy3(busy[3]));

    sdram_chip chip (.clk(SDRAM_CLK), .dq(SDRAM_DQ), .a(SDRAM_A), .ba(SDRAM_BA), .dqml(SDRAM_DQML),
        .dqmh(SDRAM_DQMH), .nras(SDRAM_nRAS), .ncas(SDRAM_nCAS), .nwe(SDRAM_nWE));

    // Competing traffic: SH-2 line reads (port 0, 32X SDRAM area) and cart ROM reads (port 1),
    // re-requested as soon as the previous one finishes when enabled.
    reg traffic = 0;
    integer seed = 1;
    always @(posedge clk_sys) begin
        if (traffic && !rd0 && !busy[0] && ($random(seed) & 1)) begin
            rd0 <= 1; a0 <= {8'h80, 12'd0, $random(seed)} & 24'hFFFFF8 | 24'h800000;
        end else if (rd0 && busy[0]) rd0 <= 0;
        if (traffic && !rd1 && !busy[1]) begin
            rd1 <= 1; a1 <= $random(seed) & 24'h7FFFFF;
        end else if (rd1 && busy[1]) rd1 <= 0;
    end

    // ------------------------------------------------------------------------------------------
    // Mock APF: data slot table (2 clocks: address + output registered) ...
    reg  [31:0] dt [0:1023];
    reg   [9:0] dt_addr_r = 0;
    always @(posedge clk_74a) begin
        dt_addr_r <= dt_addr;
        dt_q <= dt[dt_addr_r];
        if (dt_wren) dt[dt_addr] <= dt_data;
    end

    // ... and the target command: data for slot 30 at file offset X is payload(X).
    function [7:0] payload(input [31:0] f);
        reg [31:0] h;
        begin
            h = (f + 32'h1234567) * 32'h9E3779B1;
            payload = h[31:24] ^ h[15:8];
        end
    endfunction

    integer apf_spacing = 75;           // clk_74a cycles between bridge words (APF: ~75)
    integer apf_mode = 0;               // 0 normal, 1 short by 2 words, 2 hang, 3 stray words, 4 err 2
    reg     apf_release = 0;
    integer apf_cmds = 0;
    reg     t_read_d = 0;
    initial begin : apf
        integer i, n, k;
        reg [31:0] off, ba, len, w;
        reg        range_err;
        forever begin
            @(posedge clk_74a);
            t_read_d <= t_read;
            if (t_read && !t_read_d) begin
                apf_cmds = apf_cmds + 1;
                off = t_off; ba = t_baddr; len = t_len;
                if (t_id != 16'd30) begin $display("FAIL: target id %0d", t_id); $finish(1); end
                repeat (3) @(posedge clk_74a);
                t_done <= 0;
                repeat (5) @(posedge clk_74a);
                t_ack <= 1;
                n = (len + 3) / 4;
                range_err = {1'b0, off} + len > {1'b0, SLOT_SIZE};   // the Pocket's own check
                if (apf_mode == 1) n = n - 2;
                if (apf_mode == 4 || range_err) n = 0;
                if (apf_mode == 3) begin                      // a word just below the window
                    repeat (apf_spacing) @(posedge clk_74a);
                    bridge_addr <= ba - 4; bridge_wr_data <= 32'hBADBAD00; bridge_wr <= 1;
                    @(posedge clk_74a); bridge_wr <= 0;
                end
                for (i = 0; i < n; i = i + 1) begin
                    repeat (apf_spacing) @(posedge clk_74a);
                    for (k = 0; k < 4; k = k + 1)
                        w[31 - 8*k -: 8] = (4*i + k < len) ? payload(off + 4*i + k) : 8'hEE;
                    bridge_addr <= ba + 4*i; bridge_wr_data <= w; bridge_wr <= 1;
                    @(posedge clk_74a); bridge_wr <= 0;
                end
                if (apf_mode == 3) begin                      // and words past its end
                    for (i = 0; i < 2; i = i + 1) begin
                        repeat (apf_spacing) @(posedge clk_74a);
                        bridge_addr <= ba + 4*n + 4*i; bridge_wr_data <= 32'hBADBAD11; bridge_wr <= 1;
                        @(posedge clk_74a); bridge_wr <= 0;
                    end
                end
                if (apf_mode == 2) wait (apf_release);
                repeat (10) @(posedge clk_74a);
                t_ack <= 0;
                t_err <= (apf_mode == 4 || range_err) ? 3'd2 : 3'd0;
                t_done <= 1;
            end
        end
    end

    // ------------------------------------------------------------------------------------------
    // 68000 accesses to $A130A0-$A130BF
    localparam [23:0] BASE = 24'hA130A0;
    task wr16(input [23:0] a, input [15:0] d);
        begin
            @(posedge clk_sys); va <= a[23:1]; vdo <= d; time_n <= 0;
            @(posedge clk_sys); lwr_n <= 0; uwr_n <= 0;
            repeat (4) @(posedge clk_sys);
            lwr_n <= 1; uwr_n <= 1;
            @(posedge clk_sys); time_n <= 1;
        end
    endtask
    task wr8(input [23:0] a, input [7:0] d);
        begin
            @(posedge clk_sys); va <= a[23:1]; vdo <= {d, d}; time_n <= 0;
            @(posedge clk_sys); if (a[0]) lwr_n <= 0; else uwr_n <= 0;
            repeat (4) @(posedge clk_sys);
            lwr_n <= 1; uwr_n <= 1;
            @(posedge clk_sys); time_n <= 1;
        end
    endtask
    task rd16(input [23:0] a, output [15:0] d);
        begin
            @(posedge clk_sys); va <= a[23:1]; time_n <= 0;
            repeat (2) @(posedge clk_sys);
            if (!sel) begin $display("FAIL: sel low at %h", a); $finish(1); end
            d = rd_data;
            @(posedge clk_sys); time_n <= 1;
        end
    endtask
    task wr32(input [23:0] a, input [31:0] d);
        begin wr16(a, d[31:16]); wr16(a + 2, d[15:0]); end
    endtask
    task rd32(input [23:0] a, output [31:0] d);
        reg [15:0] h, l;
        begin rd16(a, h); rd16(a + 2, l); d = {h, l}; end
    endtask

    // Trace (+trace)
    reg trace = 0;
    initial trace = $test$plusargs("trace");
    reg [2:0] tr_bst = 0, tr_wst = 0;
    always @(posedge clk_74a) if (trace) begin
        tr_bst <= bridge.st;
        if (bridge.st != tr_bst) $display("%t bridge st %0d done %b", $time, bridge.st, t_done);
        if (t_read) $display("%t target read off %h baddr %h len %h", $time, t_off, t_baddr, t_len);
        if (bridge.push) $display("%t push %h", $time, {bridge_addr[23:2], bridge_wr_data});
    end
    always @(posedge clk_ram) if (trace && sdram.state == 1 && sdram.active) $display("%t sdram START active %b we %b mode %b ch_n %0d", $time, sdram.active, sdram.we, sdram.mode, sdram.ch_n);
    always @(negedge clk_ram) if (trace && {SDRAM_nRAS, SDRAM_nCAS, SDRAM_nWE} != 3'b111) $display("%t pins %b clk %b", $time, {SDRAM_nRAS, SDRAM_nCAS, SDRAM_nWE}, SDRAM_CLK);
    always @(posedge clk_sys) if (trace) begin
        tr_wst <= host.w_st;
        if (host.w_st != tr_wst) $display("%t writer st %0d wr %b busy3 %b sdram st %0d mode %0d", $time, host.w_st, sdr_wr3, busy[3], sdram.state, sdram.mode);
    end

    integer fails = 0;
    task check(input cond, input [8*64-1:0] what);
        begin
            if (!cond) begin $display("FAIL: %0s", what); fails = fails + 1; end
        end
    endtask

    reg [15:0] status;
    task wait_idle(output [15:0] st, input integer max_us);
        integer t;
        begin
            t = 0;
            rd16(BASE + 4, st);
            while (st[0] && t < max_us * 20) begin
                repeat (50) @(posedge clk_sys);
                rd16(BASE + 4, st);
                t = t + 1;
            end
        end
    endtask

    task start(input [31:0] src, input [31:0] len, input [23:0] dst);
        begin
            wr32(BASE + 8, src);
            wr32(BASE + 12, len);
            wr32(BASE + 16, {8'd0, dst});
            wr16(BASE + 0, 16'h5354);
        end
    endtask

    // Expect a good transfer: data in [dst, dst+len), guards untouched
    task verify(input [31:0] src, input [31:0] len, input [23:0] dst, input [8*64-1:0] name);
        integer k, bad;
        reg [31:0] bytes;
        begin
            bad = 0;
            for (k = 0; k < len; k = k + 1)
                if (chip.byte_at(dst + k) !== payload(src + k)) begin
                    if (bad < 4) $display("  mismatch %0s at %h: %h != %h", name, dst + k,
                                          chip.byte_at(dst + k), payload(src + k));
                    bad = bad + 1;
                end
            for (k = 1; k <= 8; k = k + 1) begin
                if (chip.byte_at(dst - k) !== ((dst - k) & 1 ? 8'hAD : 8'hDE)) bad = bad + 1;
                if (chip.byte_at(dst + len - 1 + k) !== ((dst + len - 1 + k) & 1 ? 8'hAD : 8'hDE)) bad = bad + 1;
            end
            rd32(BASE + 20, bytes);
            if (bad || bytes != len) begin
                $display("FAIL: %0s: %0d bad bytes, committed %0d of %0d", name, bad, bytes, len);
                fails = fails + 1;
            end else $display("ok   %0s (%0d bytes at %h)", name, len, dst);
        end
    endtask

    task expect_status(input [15:0] st, input done, input err, input [7:0] code, input [8*64-1:0] name);
        begin
            if (st[0] || st[1] !== done || st[2] !== err || st[15:8] !== code) begin
                $display("FAIL: %0s: status %h (want done %0d err %0d code %h)", name, st, done, err, code);
                fails = fails + 1;
            end else $display("ok   %0s (status %h)", name, st);
        end
    endtask

    reg [15:0] d16, seq0, seq1;
    reg [31:0] d32;
    integer i, ext_seen = 0;
    reg [24:0] ext_last = 0;
    always @(posedge clk_sys) if (ext) begin ext_seen = ext_seen + 1; ext_last = ext_end; end

    initial begin
        for (i = 0; i < 1024; i = i + 1) dt[i] = 0;
        dt[0] = 32'd0;  dt[1] = 32'd14680064;     // cartridge
        dt[2] = 32'd10; dt[3] = 32'd0;            // save (the bridge writes 65536 here)
        dt[4] = 32'd20; dt[5] = 32'd256;
        dt[6] = 32'd21; dt[7] = 32'd2048;
        dt[8] = 32'd22; dt[9] = 32'd1024;
        dt[10] = 32'd30; dt[11] = SLOT_SIZE;
        repeat (20) @(posedge clk_sys);
        sdr_init = 0;
        repeat (600) @(posedge clk_sys);
        reset = 0;
        repeat (400) @(posedge clk_sys);        // two passes of the slot table scan

        rd16(BASE + 0, d16);  check(d16 == 16'h5053, "ID");
        rd16(BASE + 2, d16);  check(d16 == 16'h0100, "VERSION");
        rd16(BASE + 4, d16);  check(d16 == 16'h0008, "idle status with slot found");
        rd32(BASE + 24, d32); check(d32 == SLOT_SIZE, "slot size");
        rd32(BASE + 8, d32);  check(d32 == 0, "parameters are write-only");
        check(dt[3] == 32'd65536, "save size kept in the data table");
        $display("ok   registers, slot table (size %0d)", SLOT_SIZE);

        // 1. First read: 512 bytes from offset 512 to $01F000
        rd16(BASE + 6, seq0);
        start(512, 512, 24'h01F000);
        wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "512-byte first read");
        verify(512, 512, 24'h01F000, "first read");
        rd16(BASE + 6, seq1); check(seq1 == seq0 + 1, "sequence advanced");
        check(ext_seen == 1 && ext_last == 25'h01F200, "rom size extension pulse");

        // 2. With heavy competing traffic: cross a 512 KiB page, unaligned file offset
        traffic = 1;
        start(32'h00123457, 32'h1000, 24'h07F800);
        wait_idle(status, 4000);
        expect_status(status, 1, 0, 0, "page-crossing read under traffic");
        verify(32'h00123457, 32'h1000, 24'h07F800, "page crossing");

        // 3. Bank 30 scratch region near the top, length % 4 == 2
        start(32'd16650752, 32'd1022, 24'hF7FC00);
        wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "bank 30 tail read");
        verify(32'd16650752, 32'd1022, 24'hF7FC00, "bank 30 / 2-byte tail");

        // 4. Repeat into the same window with new data: fresh bytes observed
        start(32'd900000, 512, 24'h01F000);
        wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "repeat read");
        verify(32'd900000, 512, 24'h01F000, "fresh data in reused window");

        // 5. Fast bridge (a word every 30 clocks, 2.5x APF's rate): keeps up without CPU traffic;
        //    with both CPU ports saturated it may overflow, which must be reported, never "done"
        traffic = 0;
        apf_spacing = 30;
        start(32'd4096, 32'h2000, 24'h300000);
        wait_idle(status, 4000);
        expect_status(status, 1, 0, 0, "fast bridge, idle CPUs");
        verify(32'd4096, 32'h2000, 24'h300000, "fast bridge");
        traffic = 1;
        start(32'd40960, 32'h2000, 24'h310000);
        wait_idle(status, 4000);
        if (status[1]) begin
            expect_status(status, 1, 0, 0, "fast bridge, saturated CPUs");
            verify(32'd40960, 32'h2000, 24'h310000, "fast bridge, saturated CPUs");
        end else expect_status(status, 0, 1, 8'h08, "fast bridge, saturated CPUs: overflow reported");
        wr16(BASE + 0, 16'h434C);
        apf_spacing = 75;

        // 6. Validation failures (no APF command issued), each followed by a good transfer
        i = apf_cmds;
        start(0, 512, 24'h100002);       wait_idle(status, 100); expect_status(status, 0, 1, 8'h01, "misaligned dest");
        start(0, 511, 24'h100000);       wait_idle(status, 100); expect_status(status, 0, 1, 8'h01, "odd length");
        start(0, 0, 24'h100000);         wait_idle(status, 100); expect_status(status, 0, 1, 8'h01, "zero length");
        start(0, 512, 24'h000100);       wait_idle(status, 100); expect_status(status, 0, 1, 8'h02, "below floor");
        start(0, 32'h200, 24'hFFFF00);   wait_idle(status, 100); expect_status(status, 0, 1, 8'h02, "past 16 MiB");
        start(0, 32'hFFFFFFFE, 24'h000200); wait_idle(status, 100); expect_status(status, 0, 1, 8'h02, "overflowing length");
        check(apf_cmds == i, "no APF command for rejected requests");
        // Past the end of the file: refused by the Pocket (result 2), nothing written
        start(SLOT_SIZE - 256, 512, 24'h108000); wait_idle(status, 2000); expect_status(status, 0, 1, 8'h12, "past end of file");
        start(32'hFFFFFF00, 512, 24'h108000);    wait_idle(status, 2000); expect_status(status, 0, 1, 8'h12, "file offset wrap");
        check(chip.byte_at(24'h108000) == 8'hDE, "nothing written for a refused read");
        start(SLOT_SIZE - 512, 512, 24'h100000); wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "last 512 bytes of file");
        verify(SLOT_SIZE - 512, 512, 24'h100000, "end of file");

        // 7. APF errors, short data, stray bridge words
        apf_mode = 4; start(1024, 512, 24'h110000); wait_idle(status, 2000);
        expect_status(status, 0, 1, 8'h12, "APF result 2");
        apf_mode = 1; start(1024, 512, 24'h110000); wait_idle(status, 2000);
        expect_status(status, 0, 1, 8'h09, "short transfer");
        apf_mode = 3; start(2048, 512, 24'h120000); wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "stray words around window");
        verify(2048, 512, 24'h120000, "stray words dropped");
        apf_mode = 0;

        // 8. Timeout: error reported while the host still owns the request; window stays busy
        apf_mode = 2; apf_release = 0;
        start(4096, 512, 24'h130000);
        repeat (300000) @(posedge clk_sys);
        rd16(BASE + 4, status);
        check(status[0] && status[2] && status[15:8] == 8'h07, "timeout: busy + error 07");
        wr16(BASE + 0, 16'h5354);
        rd16(BASE + 4, status);
        check(status[5], "start while busy is rejected");
        apf_release = 1;
        wait_idle(status, 2000);
        expect_status(status, 0, 1, 8'h07, "timeout after late completion");
        apf_mode = 0; apf_release = 0;
        wr16(BASE + 0, 16'h434C);
        rd16(BASE + 4, status); check(status[7:0] == 8'h08, "clear");
        start(8192, 512, 24'h140000); wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "recovery after timeout");
        verify(8192, 512, 24'h140000, "recovery");

        // 9. Console reset during a transfer: data dropped, busy until the host finishes, then OK
        start(12288, 4096, 24'h150000);
        repeat (20000) @(posedge clk_sys);
        reset = 1; repeat (10) @(posedge clk_sys); reset = 0;
        rd16(BASE + 4, status); check(status[0], "busy across reset");
        wait_idle(status, 4000);
        check(status[2:1] == 2'b00, "no done/error for an abandoned request");
        check(chip.byte_at(24'h150000 + 4095) == 8'hAD, "abandoned data after reset not written");
        start(12288, 512, 24'h160000); wait_idle(status, 2000);
        expect_status(status, 1, 0, 0, "transfer after reset");
        verify(12288, 512, 24'h160000, "after reset");

        // 10. Default floor, then floor lock
        start(0, 512, 24'h000100); wait_idle(status, 100); expect_status(status, 0, 1, 8'h02, "below default floor");
        start(0, 512, 24'h000200); wait_idle(status, 2000); expect_status(status, 1, 0, 0, "at default floor");
        verify(0, 512, 24'h000200, "at default floor");
        wr32(BASE + 28, 32'h00100000);
        wr16(BASE + 0, 16'h4C4B);
        rd16(BASE + 4, status); check(status[4], "floor locked bit");
        wr32(BASE + 28, 32'h00000200);               // ignored once locked
        start(0, 512, 24'h0F0000); wait_idle(status, 100); expect_status(status, 0, 1, 8'h02, "below locked floor");
        start(0, 512, 24'h100000); wait_idle(status, 2000); expect_status(status, 1, 0, 0, "at locked floor");
        start(512, 512, 24'h0FFE00); wait_idle(status, 100); expect_status(status, 0, 1, 8'h02, "just below locked floor");

        // 11. Missing slot: table entry removed
        dt[10] = 0; dt[11] = 0;
        repeat (600) @(posedge clk_sys);
        rd16(BASE + 4, status); check(!status[3], "slot gone");
        start(0, 512, 24'h170000); wait_idle(status, 100); expect_status(status, 0, 1, 8'h03, "missing slot");

        traffic = 0;
        if (fails == 0) $display("PASS tb_pocket_stream");
        else $display("FAIL tb_pocket_stream: %0d failure(s)", fails);
        $finish(fails != 0);
    end

    initial begin
        #400ms;
        $display("FAIL: global timeout");
        $finish(1);
    end
endmodule

`default_nettype wire
