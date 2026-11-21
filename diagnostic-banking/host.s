/* The host runs the mapper transaction from WRAM with interrupts masked. */
        .text
        .global entry
entry:
        jmp start+0x880000
        jmp stop+0x880000
        rte
        .word 0x4e71
        rte
start:
        move.w #0x2700,sr
        andi.b #0xfe,0xa15107
wait_master:
        cmpi.l #0x4d5f4f4b,0xa15120
        bne wait_master
wait_slave:
        cmpi.l #0x535f4f4b,0xa15124
        bne wait_slave
        lea service(pc),a0
        lea 0xff1000,a1
        move.w #service_end-service-1,d0
copy:
        move.b (a0)+,(a1)+
        dbra d0,copy
        jmp 0xff1000
stop:
        bra stop
service:
        lea 0xa15120,a4
        lea 0xa15107,a5
        lea 0xff0840,a6
        moveq #0,d5
        move.w #0x8003,0xa15100
        clr.l 0xff0800
        clr.l 0xff0804
        clr.l 0xff0808
        clr.l 0xff080c
        clr.l 8(a4)
        clr.l 12(a4)
        clr.l 4(a4)
        clr.l (a4)
        move.l #0x53534631,0xff0800
poll:
        move.w 14(a4),0xff0804
        move.w d5,0xff0806
        move.l 8(a4),0xff0808
        move.w 12(a4),0xff080c
        move.w (a4),d0
        cmp.w d5,d0
        beq poll
        moveq #0,d1
        move.w 2(a4),d1
        cmpi.w #27,d1
        bhi bad_request
        cmpi.w #7,d0
        bhi bad_request
        move.w d0,d6
        subq.w #1,d6
        cmp.w d5,d6
        bne bad_request
        /* Keep three RV observations in bits 0, 1 and 2 respectively. */
        moveq #0,d2
        move.b (a5),d2
        andi.w #1,d2
        ori.b #1,(a5)
        moveq #0,d3
        move.b (a5),d3
        andi.w #1,d3
        lsl.w #1,d3
        or.w d3,d2
        cmpi.w #2,d2
        bne clear_rv
        .ifndef BANK_SKIP_WRITE
        move.b d1,0xa130ff
        .endif
clear_rv:
        andi.b #0xfe,(a5)
        moveq #0,d3
        move.b (a5),d3
        andi.w #1,d3
        lsl.w #2,d3
        or.w d3,d2
        move.w d0,(a6)+
        move.w d1,(a6)+
        move.w d2,(a6)+
        move.w #0x5752,(a6)+
        move.w d2,6(a4)
        move.w d0,d5
        move.w d5,4(a4)
        bra poll
bad_request:
        andi.b #0xfe,(a5)
        move.w #0x8000,6(a4)
        move.w d0,d5
        move.w d5,4(a4)
        bra poll
service_end:
