/* Included inside the copied WRAM service. Caller supplies COMM in a4. */
bank_host_service:
        movem.l d0-d3,-(sp)
        move.w 8(a4),d0
        bpl bank_host_return
        move.w (a4),d1
        btst #0,d1
        bne bank_host_return
        move.w 12(a4),d3
        addq.w #1,(a4)
        move.w d0,d1
        andi.w #31,d1
        cmpi.w #7,d1
        blo bank_host_error
        btst #0,0xa15107
        bne bank_host_error
        ori.b #1,0xa15107
        btst #0,0xa15107
        beq bank_host_error
        move.b d1,0xa130ff
        andi.b #0xfe,0xa15107
        btst #0,0xa15107
        beq bank_host_ack
bank_host_error:
        ori.w #0x4000,d0
bank_host_ack:
        move.w d0,12(a4)
bank_host_wait_release:
        tst.w 8(a4)
        bmi bank_host_wait_release
        move.w d3,12(a4)
        addq.w #1,(a4)
bank_host_return:
        movem.l (sp)+,d0-d3
        rts

/* A pending command carries the same overrides the pad sampler would read. */
bank_host_pad_override:
        move.w 8(a4),d6
        bpl bank_host_pad_return
        movem.l d0/a0,-(sp)
        move.w d6,d0
        lsr.w #5,d0
        andi.w #15,d0
        moveq #0,d6
        cmpi.w #8,d0
        bhi bank_host_pad_restore
        add.w d0,d0
        lea bank_host_modes(pc),a0
        move.w (a0,d0.w),d6
bank_host_pad_restore:
        movem.l (sp)+,d0/a0
bank_host_pad_return:
        rts
        .align 2
bank_host_modes:
        .word 0x0000,0x0003,0x0006,0x0300,0x0303,0x0306,0x0600,0x0603,0x0606
