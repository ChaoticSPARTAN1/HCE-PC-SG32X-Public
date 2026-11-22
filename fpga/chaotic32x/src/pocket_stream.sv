//
// Pocket SD streaming for 32X homebrew (Chaotics 32X core).
//
// A guest program asks for <length> bytes at <file offset> of a read-only, deferred-load APF data
// slot (data.json id 30) to be copied into cartridge ROM space at <dest>. The 68000 drives the
// transfer through a small register block at $A130A0-$A130BF (see docs/STREAMING-INTERFACE.md);
// once the transfer reports DONE, both the 68000 and the SH-2s read the new bytes through the
// normal cartridge mapping.
//
// Two halves:
//   pocket_stream_bridge  clk_74a  validates a request, issues APF target command 0x0180, captures
//                                  the bridge writes it causes (0x2xxxxxxx) into an async FIFO,
//                                  finds the stream slot's size in the data slot table.
//   pocket_stream_host    clk_sys  68000 registers, request/response handshake, and the SDRAM
//                                  writer: drains the FIFO into sdram.sv port 3 (the ROM loader's
//                                  port, idle while a game runs), honoring busy, and only inside
//                                  [dest, dest + length).
//
// Clock crossings (clk_74a and the core PLL clocks are asynchronous clock groups):
//   - req_tog (sys -> 74a) and resp_tog (74a -> sys): toggles, each through 3 flops. The values
//     they announce (request parameters / response code) are held stable from before the toggle
//     changes until the other side has answered, so they are read directly as quasi-static buses.
//   - slot size/found (74a -> sys): changes only while the Pocket loads files (console in reset);
//     2-flop bus synchronizer, read by the guest long after it settles.
//   - data: dcfifo (Quartus applies its own CDC constraints).
//

`default_nettype none

module pocket_stream_bridge #(
    parameter [15:0] SLOT_ID   = 16'd30,
    parameter [8:0]  SLOT_INDEX = 9'd5,          // its position in data.json's data_slots
    parameter [31:0] SAVE_SIZE = 32'd65536,     // upstream's save slot size (datatable entry 1)
    parameter        TIMEOUT_BIT = 31            // 2^31 cycles of clk_74a = 28.9 s
) (
    input  wire         clk_74a,

    // APF bridge (writes only: data the host delivers for our dataslot reads)
    input  wire         bridge_wr,
    input  wire  [31:0] bridge_addr,
    input  wire  [31:0] bridge_wr_data,

    // core_bridge_cmd target command interface
    output reg          target_dataslot_read = 0,
    input  wire         target_dataslot_ack,
    input  wire         target_dataslot_done,
    input  wire   [2:0] target_dataslot_err,
    output wire  [15:0] target_dataslot_id,
    output wire  [31:0] target_dataslot_slotoffset,
    output wire  [31:0] target_dataslot_bridgeaddr,
    output wire  [31:0] target_dataslot_length,

    // core_bridge_cmd data slot table port (replaces upstream's constant save-size write)
    output reg    [9:0] datatable_addr = 10'd3,
    output reg          datatable_wren = 1'b1,
    output wire  [31:0] datatable_data,
    input  wire  [31:0] datatable_q,

    // Request from the host side (quasi-static while a request is outstanding)
    input  wire         req_tog,            // clk_sys domain toggle
    input  wire  [31:0] req_src,
    input  wire  [24:0] req_len,            // validated <= 0x1000000 on the host side's 32 bits
    input  wire         req_len_big,        // length >= 2^25 (always out of range)
    input  wire  [23:0] req_dst,
    input  wire  [23:0] req_floor,

    // Response (held stable after resp_tog changes)
    output reg          resp_tog = 0,
    output reg    [7:0] resp_code = 0,
    output reg          resp_final = 0,

    // Slot table result
    output reg   [31:0] slot_size = 0,
    output reg          slot_found = 0,

    // FIFO read side (clk_sys)
    input  wire         clk_sys,
    input  wire         fifo_rdreq,
    output wire  [53:0] fifo_q,             // {word address [23:2], data [31:0] big-endian}
    output wire         fifo_empty
);

    localparam [7:0] E_OK = 8'h00, E_ALIGN = 8'h01, E_RANGE = 8'h02, E_NOSLOT = 8'h03,
                     E_TIMEOUT = 8'h07, E_OVERFLOW = 8'h08, E_APF = 8'h10;

    assign datatable_data = SAVE_SIZE;

    // core_bridge_cmd copies these when it queues the command; the request inputs are stable from
    // before req_tog changes until the response, so they drive the parameters directly.
    assign target_dataslot_id         = SLOT_ID;
    assign target_dataslot_slotoffset = req_src;
    assign target_dataslot_bridgeaddr = {8'h20, req_dst};
    assign target_dataslot_length     = {7'd0, req_len};

    ////////////////////////////////////////////////////////////////////////////////////////
    // Data slot table: entry k is {word 2k: id, word 2k+1: size}, in data.json order. Every few
    // clocks the save slot's size is (re)written as upstream did continuously; in between, the
    // stream slot's entry (SLOT_INDEX) is read. mf_datatable registers the address and the output,
    // so q follows datatable_addr (a register here) after 3 clocks; each read waits 4.
    localparam [9:0] ID_WORD = {SLOT_INDEX, 1'b0}, SIZE_WORD = {SLOT_INDEX, 1'b1};
    reg  [3:0] dt_c = 0;
    always @(posedge clk_74a) begin
        dt_c <= dt_c + 1'd1;
        case (dt_c)
        4'd0:  begin datatable_addr <= 10'd3;   datatable_wren <= 1'b1; end   // save size
        4'd1:  begin datatable_addr <= ID_WORD; datatable_wren <= 1'b0; end
        4'd5:  begin
            slot_found <= datatable_q[15:0] == SLOT_ID;
            datatable_addr <= SIZE_WORD;
        end
        4'd9:  begin
            slot_size <= datatable_q;
            if (datatable_q == 0) slot_found <= 0;
        end
        default: ;
        endcase
    end

    ////////////////////////////////////////////////////////////////////////////////////////
    // Request handling
    reg  [2:0] req_s = 0;
    always @(posedge clk_74a) req_s <= {req_s[1:0], req_tog};
    reg        req_seen = 0;

    // Validation (inputs are stable for many clocks before req_tog arrives here)
    wire [25:0] dst_end  = {2'b00, req_dst} + {1'b0, req_len};
    wire        bad_align = req_len == 0 || req_len[0] || req_dst[1:0] != 2'b00;
    wire        bad_range = req_len_big || dst_end > 26'h1000000 ||
                            req_dst[23:9] < req_floor[23:9];   // floor is 512-byte aligned

    localparam [2:0] S_IDLE = 0, S_CHECK = 1, S_ISSUE = 2, S_WAITCLR = 3, S_WAITDONE = 4, S_RESP = 5;
    reg  [2:0] st = S_IDLE;
    reg  [3:0] delay = 0;
    reg [TIMEOUT_BIT:0] timer = 0;
    reg        timed_out = 0;
    reg        armed = 0;               // accept bridge writes into the FIFO
    reg        overflow = 0;            // set by the FIFO writer below, cleared through ovf_clr
    reg        ovf_clr = 0;

    always @(posedge clk_74a) begin
        target_dataslot_read <= 0;
        ovf_clr <= 0;
        case (st)
        S_IDLE: begin
            if (req_s[2] != req_seen) begin
                req_seen <= req_s[2];
                delay <= 0;
                st <= S_CHECK;
            end
        end
        S_CHECK: begin
            delay <= delay + 1'd1;
            if (delay == 4'd7) begin
                resp_final <= 1;
                if      (bad_align)   begin resp_code <= E_ALIGN;    st <= S_RESP; end
                else if (bad_range)   begin resp_code <= E_RANGE;    st <= S_RESP; end
                else if (!slot_found) begin resp_code <= E_NOSLOT;   st <= S_RESP; end
                // A file offset/length past the end of the file is the Pocket's to refuse: its
                // result 2 ("error or out of range") comes back as E_APF | 2.
                else begin
                    ovf_clr   <= 1;
                    timed_out <= 0;
                    timer     <= 0;
                    st <= S_ISSUE;
                end
            end
        end
        S_ISSUE: begin
            armed <= 1;
            target_dataslot_read <= 1;  // core_bridge_cmd queues on the rising edge
            st <= S_WAITCLR;
        end
        S_WAITCLR, S_WAITDONE: begin
            timer <= timer + 1'd1;
            // core_bridge_cmd clears done when it starts the command, then sets it on the result.
            if (st == S_WAITCLR && (!target_dataslot_done || target_dataslot_ack)) st <= S_WAITDONE;
            if (st == S_WAITDONE && target_dataslot_done) begin
                armed <= 0;
                resp_final <= 1;
                resp_code  <= target_dataslot_err != 0 ? (E_APF | {5'd0, target_dataslot_err}) :
                              overflow ? E_OVERFLOW : timed_out ? E_TIMEOUT : E_OK;
                st <= S_RESP;
            end else if (timer[TIMEOUT_BIT] && !timed_out) begin
                // Report the timeout now, but keep the request outstanding (and the window busy)
                // until the host answers: its writes may still arrive.
                timed_out  <= 1;
                resp_final <= 0;
                resp_code  <= E_TIMEOUT;
                resp_tog   <= ~resp_tog;
            end
        end
        S_RESP: begin
            resp_tog <= ~resp_tog;
            st <= S_IDLE;
        end
        default: st <= S_IDLE;
        endcase
    end

    ////////////////////////////////////////////////////////////////////////////////////////
    // Bridge writes -> FIFO
    reg         bwr_d = 0;
    wire        fifo_full;
    wire        bword = bridge_wr && !bwr_d && bridge_addr[31:28] == 4'h2 && armed;
    wire        push  = bword && !fifo_full;
    always @(posedge clk_74a) begin
        bwr_d <= bridge_wr;
        if (ovf_clr) overflow <= 0;
        else if (bword && fifo_full) overflow <= 1;
    end

    dcfifo #(
        .intended_device_family ( "Cyclone V" ),
        .lpm_numwords           ( 256 ),
        .lpm_showahead          ( "ON" ),
        .lpm_type               ( "dcfifo" ),
        .lpm_width              ( 54 ),
        .lpm_widthu             ( 8 ),
        .overflow_checking      ( "ON" ),
        .underflow_checking     ( "ON" ),
        .rdsync_delaypipe       ( 4 ),
        .wrsync_delaypipe       ( 4 ),
        .use_eab                ( "ON" ),
        .clocks_are_synchronized ( "FALSE" )
    ) fifo (
        .wrclk   ( clk_74a ),
        .wrreq   ( push ),
        .data    ( {bridge_addr[23:2], bridge_wr_data} ),
        .wrfull  ( fifo_full ),
        .rdclk   ( clk_sys ),
        .rdreq   ( fifo_rdreq ),
        .q       ( fifo_q ),
        .rdempty ( fifo_empty ),
        .aclr    ( 1'b0 ),
        .eccstatus (),
        .rdfull (), .rdusedw (), .wrempty (), .wrusedw ()
    );

endmodule


module pocket_stream_host (
    input  wire         clk,                // clk_sys
    input  wire         reset,              // console reset (also held during ROM loading)

    // 68000 bus (Genesis side, before the 32X)
    input  wire  [23:1] va,
    input  wire  [15:0] vdo,                // 68000 write data
    input  wire         time_n,             // $A130xx cycle
    input  wire         lwr_n,
    input  wire         uwr_n,
    output wire         sel,                // $A130A0-$A130BF: hide from the cart mapper
    output reg   [15:0] rd_data,            // read data for sel cycles

    // Bridge half
    output reg          req_tog = 0,
    output wire  [31:0] req_src,
    output wire  [24:0] req_len,
    output wire         req_len_big,
    output wire  [23:0] req_dst,
    output wire  [23:0] req_floor,
    input  wire         resp_tog,
    input  wire   [7:0] resp_code,
    input  wire         resp_final,
    input  wire  [31:0] slot_size,          // clk_74a domain, quasi-static
    input  wire         slot_found,

    output wire         fifo_rdreq,
    input  wire  [53:0] fifo_q,
    input  wire         fifo_empty,

    // SDRAM port 3 (cart ROM at SDRAM byte 0)
    output wire  [23:0] sdr_addr,           // word address (held while sdr_wr)
    output wire  [15:0] sdr_din,            // {byte at even address, byte at odd}
    output reg          sdr_wr = 0,
    input  wire         sdr_busy,

    // Completed transfer, for the mapper's ROM size (pulse with the new end address)
    output reg          ext = 0,
    output reg   [24:0] ext_end = 0
);

    localparam [15:0] ID = 16'h5053;            // 'PS'
    localparam [15:0] VERSION = 16'h0100;       // interface 1.0
    localparam [15:0] CMD_START = 16'h5354, CMD_CLEAR = 16'h434C, CMD_LOCK = 16'h4C4B;
    localparam [7:0]  E_OVERFLOW = 8'h08, E_SHORT = 8'h09, E_TIMEOUT = 8'h07;

    // The slot size (clk_74a) changes only while the Pocket loads files, with the console held in
    // reset; the guest reads it long after, so it is used directly as a static value.
    wire [32:0] slot_s = {slot_found, slot_size};

    // Response toggle
    reg [2:0] resp_s = 0;
    always @(posedge clk) resp_s <= {resp_s[1:0], resp_tog};
    reg       resp_seen = 0;            // not reset: tracks the bridge half across console resets
    reg       final_tog = 0;            // toggles with each final response (not reset)
    wire      outstanding = req_tog != final_tog;

    // Registers. The parameters are write-only; write them with word or long accesses.
    reg [31:0] r_src = 0, r_len = 0;
    reg [23:0] r_dst = 0;
    reg [23:9] r_floor = 15'h0001;      // $000200: header and vectors protected by default
    reg        r_locked = 0;
    reg        st_done = 0, st_err = 0, st_rej = 0;
    reg  [7:0] st_code = 0;
    reg  [7:0] r_seq = 0;
    reg [24:0] r_bytes = 0;             // bytes committed to SDRAM in the current transfer
    reg        active = 0;              // current request belongs to this console session
    reg        draining = 0;
    reg  [4:0] drain_cnt = 0;
    reg  [7:0] final_code = 0;

    assign req_src     = r_src;
    assign req_len     = r_len[24:0];
    assign req_len_big = |r_len[31:25];
    assign req_dst     = r_dst;
    assign req_floor   = {r_floor, 9'd0};

    wire busy = outstanding | draining;

    assign sel = va[23:5] == (24'hA130A0 >> 5);
    reg old_lwr_n = 1, old_uwr_n = 1;
    always @(posedge clk) begin
        old_lwr_n <= lwr_n;
        old_uwr_n <= uwr_n;
    end
    wire        we_l = !lwr_n && old_lwr_n;
    wire        we_u = !uwr_n && old_uwr_n;
    wire        wr_cycle = !time_n && sel && (we_l || we_u);

    wire [15:0] status = {st_code, 1'b0, 1'b0, st_rej, r_locked, slot_s[32], st_err, st_done, busy};

    always @(*) begin
        case (va[4:1])
        4'h0: rd_data = ID;
        4'h1: rd_data = VERSION;
        4'h2: rd_data = status;
        4'h3: rd_data = {8'd0, r_seq};
        4'hA: rd_data = {7'd0, r_bytes[24:16]};
        4'hB: rd_data = r_bytes[15:0];
        4'hC: rd_data = slot_s[31:16];
        4'hD: rd_data = slot_s[15:0];
        default: rd_data = 16'h0000;
        endcase
    end

    ////////////////////////////////////////////////////////////////////////////////////////
    // SDRAM writer. A FIFO entry is one bridge word = two SDRAM words. The Pocket writes a read's
    // words in order from the destination up, so an entry is taken only if it is the next word
    // expected (else dropped), and each half only while bytes remain: nothing is ever written
    // outside [dest, dest + length) of a request this session owns.
    localparam [1:0] W_IDLE = 0, W_REQ = 1, W_ACK = 2, W_GAP = 3;
    reg  [1:0] w_st = W_IDLE;
    reg        w_pop = 0;
    reg        w_half = 0;              // 0: high SDRAM word of the FIFO head, 1: low
    reg [22:0] w_wa = 0;                // next expected bridge word address (byte address / 4)
    wire [53:0] w_ent = fifo_q;         // show-ahead head; stays put until popped
    assign sdr_addr   = {1'b0, w_ent[53:32], w_half};
    assign sdr_din    = w_half ? w_ent[15:0] : w_ent[31:16];
    assign fifo_rdreq = w_pop;
    wire        w_left = r_bytes != r_len[24:0];
    wire        w_mine = active && {1'b0, w_ent[53:32]} == w_wa;
    wire        w_idle = w_st == W_IDLE && fifo_empty && !w_pop;

    always @(posedge clk) begin
        w_pop <= 0;
        case (w_st)
        W_IDLE: if (!fifo_empty && !w_pop) begin
            if (w_mine && w_left) begin
                sdr_wr <= 1;            // sdram.sv takes it on the next mid edge
                w_st   <= W_REQ;
            end else begin              // not ours, or past the end: drop the word
                if (w_mine) w_wa <= w_wa + 1'd1;
                w_pop <= 1;
            end
        end
        W_REQ: if (sdr_busy) w_st <= W_ACK;
        W_ACK: if (!sdr_busy) begin     // written
            sdr_wr  <= 0;
            r_bytes <= r_bytes + 25'd2;
            if (!w_half) begin
                w_half <= 1;
                w_st   <= W_GAP;
            end else begin
                w_half <= 0;
                w_wa   <= w_wa + 1'd1;
                w_pop  <= 1;
                w_st   <= W_IDLE;
            end
        end
        default: begin                  // W_GAP: the request was low for this clock: a fresh edge
            if (active && w_left) begin
                sdr_wr <= 1;
                w_st   <= W_REQ;
            end else begin
                w_half <= 0;
                w_wa   <= w_wa + 1'd1;
                w_pop  <= 1;
                w_st   <= W_IDLE;
            end
        end
        endcase

        ////////////////////////////////////////////////////////////////////////////////////
        // Requests, responses, registers
        ext <= 0;

        if (resp_s[2] != resp_seen) begin
            resp_seen <= resp_s[2];
            if (resp_final) begin
                // Drain the FIFO before BUSY drops, also for a request a reset abandoned (its
                // last words are discarded), so no stale word can meet the next request.
                final_tog  <= ~final_tog;
                final_code <= st_code == E_TIMEOUT ? E_TIMEOUT : resp_code;
                draining   <= 1;
                drain_cnt  <= 0;
            end else if (active) begin
                // Non-final (timeout): error now, window stays busy until the final response.
                st_err  <= 1;
                st_code <= resp_code;
            end
        end

        if (draining) begin
            if (drain_cnt != 5'd31) drain_cnt <= drain_cnt + 1'd1;
            else if (w_idle) begin
                draining <= 0;
                active   <= 0;
                if (active) begin
                    r_seq <= r_seq + 1'd1;
                    if (final_code != 0) begin
                        st_err  <= 1;
                        st_code <= final_code;
                    end else if (w_left) begin
                        st_err  <= 1;
                        st_code <= E_SHORT;
                    end else begin
                        st_done <= 1;
                        st_code <= 0;
                        ext     <= 1;
                        ext_end <= {w_wa, 2'b00};   // end of the window, rounded up to 4
                    end
                end
            end
        end

        if (wr_cycle) begin
            case (va[4:1])
            4'h0: if (we_l && we_u) begin
                if (vdo == CMD_START) begin
                    if (busy) st_rej <= 1;
                    else begin
                        req_tog  <= ~req_tog;
                        active   <= 1;
                        r_bytes  <= 0;
                        w_wa     <= {1'b0, r_dst[23:2]};
                        st_done  <= 0;
                        st_err   <= 0;
                        st_code  <= 0;
                    end
                end else if (vdo == CMD_CLEAR) begin
                    st_rej <= 0;
                    if (!busy) begin st_done <= 0; st_err <= 0; st_code <= 0; end
                end else if (vdo == CMD_LOCK) r_locked <= 1;
            end
            4'h4: if (!busy) r_src[31:16] <= vdo;
            4'h5: if (!busy) r_src[15:0]  <= vdo;
            4'h6: if (!busy) r_len[31:16] <= vdo;
            4'h7: if (!busy) r_len[15:0]  <= vdo;
            4'h8: if (!busy) r_dst[23:16] <= vdo[7:0];
            4'h9: if (!busy) r_dst[15:0]  <= vdo;
            4'hE: if (!busy && !r_locked) r_floor[23:16] <= vdo[7:0];
            4'hF: if (!busy && !r_locked) r_floor[15:9]  <= vdo[15:9];
            default: ;
            endcase
        end

        if (reset) begin
            // A request the bridge half still owns stays outstanding (busy) across the reset;
            // its data is dropped (active = 0) instead of written, and a drain in progress
            // finishes before BUSY drops.
            active   <= 0;
            st_done  <= 0;
            st_err   <= 0;
            st_rej   <= 0;
            st_code  <= 0;
            r_locked <= 0;
            r_floor  <= 15'h0001;
            ext      <= 0;
        end
    end

endmodule

`default_nettype wire
