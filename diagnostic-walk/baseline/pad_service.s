/* Original four-phase TH service. Protocol references: PROVENANCE.md.
   Included in a RAM-relocated 68000 section; all calls/branches are PC-relative.
   Input: a2=data port, a3=12-byte output, d6.b=override(0/3/6).
   Output: raw held word, effective held word, detected/effective bytes,
   five raw phase bytes. d0-d5 are scratch. TH ends high. */
pad_phase:
        move.b #0,(a2)
        nop
        nop
        nop
        nop
        moveq #0,d0
        move.b (a2),d0
        move.b #0x40,(a2)
        nop
        nop
        nop
        nop
        moveq #0,d1
        move.b (a2),d1
        rts
pad_sample:
        bsr pad_phase
        move.b d0,6(a3)
        move.b d1,7(a3)
        bsr pad_phase
        bsr pad_phase
        move.b d0,8(a3)
        move.b d1,9(a3)
        bsr pad_phase
        move.b d0,10(a3)
        clr.w (a3)
        clr.w 2(a3)
        clr.w 4(a3)
        move.b 6(a3),d0
        andi.w #0x000c,d0
        bne pad_return
        moveq #3,d4
        moveq #0,d0
        move.b 8(a3),d0
        andi.w #15,d0
        bne pad_base
        move.b 10(a3),d0
        andi.w #12,d0
        cmpi.w #12,d0
        bne pad_base
        moveq #6,d4
pad_base:
        moveq #0,d2
        move.b 6(a3),d2
        andi.w #0x30,d2
        lsl.w #2,d2
        moveq #0,d3
        move.b 7(a3),d3
        andi.w #0x3f,d3
        or.w d3,d2
        eori.w #0x00ff,d2
        cmpi.b #6,d4
        bne pad_capability
        moveq #0,d3
        move.b 9(a3),d3
        andi.w #15,d3
        eori.w #15,d3
        lsl.w #8,d3
        or.w d3,d2
pad_capability:
        move.w d2,(a3)
        move.b d4,4(a3)
        cmpi.b #3,d6
        beq pad_override
        cmpi.b #6,d6
        bne pad_mask
pad_override:
        move.b d6,d4
pad_mask:
        move.b d4,5(a3)
        cmpi.b #3,d4
        bne pad_store
        andi.w #0x00ff,d2
pad_store:
        .ifdef INPUT_FORCE_NO_BUTTONS
        clr.w d2
        .endif
        move.w d2,2(a3)
pad_return:
        rts
