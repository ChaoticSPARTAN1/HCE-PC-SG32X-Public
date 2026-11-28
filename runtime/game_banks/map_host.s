/* Wait in WRAM for an interrupted peripheral command before either SH2 can
   inspect the mutable cartridge. A fatal handoff retains RV and enters only
   the resident SH2 terminal reporter. */
map_boot_sync:
        movem.l d0-d3/d7/a3,-(sp)
        ori.b #1,0xa15107
        btst #0,0xa15107
        beq map_boot_failed
        lea 0xa130d1,a3
        move.l #2000000,d7
map_boot_wait:
        move.w 3(a3),d1
        andi.w #0xfff8,d1
        cmpi.w #0x55a8,d1
        bne map_boot_tick
        move.w 3(a3),d1
        andi.w #0xfffa,d1
        cmpi.w #0x55a0,d1
        beq map_boot_idle
map_boot_tick:
        subq.l #1,d7
        bne map_boot_wait
map_boot_failed:
        move.w #0xa004,12(a4)
        clr.l 4(a4)
        clr.l 8(a4)
        clr.l (a4)
map_boot_park:
        bra map_boot_park
map_boot_idle:
        move.b #0,(a3)
        move.b #0,(a3)
        move.w #2047,d7
map_boot_drain:
        move.w 1(a3),d1
        andi.w #0x7ff,d1
        beq map_boot_close
        move.b (a3),d1
        dbra d7,map_boot_drain
        bra map_boot_failed
map_boot_close:
        move.b #0xce,d0
        bsr map_host_command
        bsr map_host_status
        cmpi.w #0xff,d3
        beq map_boot_failed
        andi.b #0xfe,0xa15107
        btst #0,0xa15107
        bne map_boot_failed
        movem.l (sp)+,d0-d3/d7/a3
        rts

/* WRAM service for read-only SD transfers into bounded cartridge RAM. */
map_host_service:
        movem.l d0-d7/a0-a3,-(sp)
        move.w (a4),d0
        btst #0,d0
        bne map_host_return
        addq.w #1,(a4)
        move.w 12(a4),-(sp)
        move.w #0xa800,12(a4)
        move.l #500000,d7
map_host_wait_request:
        move.w 8(a4),d0
        bpl map_host_release
        btst #8,d0
        bne map_host_request
        subq.l #1,d7
        bne map_host_wait_request
        bra map_host_release
map_host_request:
        moveq #0,d6
        move.w 2(a4),d6
        swap d6
        move.w 4(a4),d6
        moveq #0,d5
        move.w 6(a4),d5
        swap d5
        move.w 10(a4),d5
        andi.w #0x00ff,d0
        move.l #0xf20000,d4
        cmpi.w #1,d0
        bne map_host_previews
        tst.l d6
        bne map_host_invalid
        cmpi.l #512,d5
        bne map_host_invalid
        bra map_host_start
map_host_previews:
        move.l #0xf00000,d4
        cmpi.w #2,d0
        bne map_host_overlay
        cmpi.l #512,d6
        bne map_host_invalid
        cmpi.l #0x1f200,d5
        bne map_host_invalid
        bra map_host_start
map_host_overlay:
        cmpi.w #3,d0
        bne map_host_invalid
        move.l #0x1f000,d4
        cmpi.l #0x1f400,d6
        blo map_host_invalid
        move.l d6,d0
        andi.w #511,d0
        bne map_host_invalid
        cmpi.l #0x3e1000,d5
        blo map_host_invalid
        cmpi.l #0xee1000,d5
        bhi map_host_invalid
        move.l d5,d0
        add.l d4,d0
        andi.l #0x7ffff,d0
        bne map_host_invalid
map_host_start:
        btst #0,0xa15107
        bne map_host_invalid
        ori.b #1,0xa15107
        btst #0,0xa15107
        beq map_host_invalid
        lea 0xa130d1,a3
        move.w #2047,d7
map_host_detect:
        move.w 3(a3),d1
        andi.w #0xfff8,d1
        cmpi.w #0x55a8,d1
        bne map_host_detect_next
        move.w 3(a3),d1
        andi.w #0xfff8,d1
        cmpi.w #0x55a0,d1
        beq map_host_drain
map_host_detect_next:
        dbra d7,map_host_detect
        moveq #2,d3
        bra map_host_done
map_host_drain:
        move.w #2047,d7
map_host_drain_next:
        move.w 1(a3),d1
        andi.w #0x7ff,d1
        beq map_host_open
        move.b (a3),d1
        dbra d7,map_host_drain_next
        moveq #3,d3
        bra map_host_done
map_host_open:
        move.b #0xc9,d0
        bsr map_host_command
        move.b #1,(a3)
        move.b #0,(a3)
        move.b #map_host_path_end-map_host_path,(a3)
        lea map_host_path(pc),a0
        move.w #map_host_path_end-map_host_path-1,d2
map_host_path_loop:
        move.b (a0)+,(a3)
        dbra d2,map_host_path_loop
        bsr map_host_status
        tst.w d3
        bne map_host_done
        move.b #0xcf,d0
        bsr map_host_command
        move.l d6,d2
        bsr map_host_long
        bsr map_host_status
        tst.w d3
        bne map_host_close
        move.b #0xcb,d0
        bsr map_host_command
        move.l d4,d2
        bsr map_host_long
        move.l d5,d2
        bsr map_host_long
        move.w #2,3(a3)
        move.b #0,(a3)
        move.l #2000000,d7
map_host_dma_wait:
        move.w 3(a3),d1
        andi.w #0xfff8,d1
        cmpi.w #0x55a8,d1
        bne map_host_dma_tick
        move.w 3(a3),d1
        andi.w #0xfffa,d1
        cmpi.w #0x55a0,d1
        beq map_host_dma_done
map_host_dma_tick:
        subq.l #1,d7
        bne map_host_dma_wait
        /* Keep RV while the cartridge can still be writing. */
        move.w #0xa004,12(a4)
map_host_dma_park:
        bra map_host_dma_park
map_host_dma_done:
        bsr map_host_status
map_host_close:
        move.w d3,d6
        move.b #0xce,d0
        bsr map_host_command
        bsr map_host_status
        tst.w d6
        beq map_host_done
        move.w d6,d3
map_host_done:
        andi.b #0xfe,0xa15107
        btst #0,0xa15107
        beq map_host_ack
        move.w #0xa005,12(a4)
        bra map_host_dma_park
map_host_invalid:
        moveq #1,d3
map_host_ack:
        ori.w #0xa000,d3
        move.w d3,12(a4)
map_host_wait_release:
        tst.w 8(a4)
        bmi map_host_wait_release
map_host_release:
        move.w (sp)+,12(a4)
        addq.w #1,(a4)
map_host_return:
        movem.l (sp)+,d0-d7/a0-a3
        rts
map_host_long:
        moveq #3,d7
map_host_long_next:
        rol.l #8,d2
        move.b d2,(a3)
        dbra d7,map_host_long_next
        rts
map_host_status:
        move.b #0x10,d0
        bsr map_host_command
        bsr map_host_byte
        cmpi.w #0xa5,d1
        bne map_host_bad_status
        bsr map_host_byte
        move.w d1,d3
        rts
map_host_bad_status:
        move.w #0xff,d3
        rts
map_host_byte:
        move.l #200000,d7
map_host_byte_wait:
        move.w 1(a3),d1
        andi.w #0x7ff,d1
        bne map_host_byte_ready
        subq.l #1,d7
        bne map_host_byte_wait
        move.w #0xff,d1
        rts
map_host_byte_ready:
        moveq #0,d1
        move.b (a3),d1
        rts
map_host_command:
        move.b #0x2b,(a3)
        move.b #0xd4,(a3)
        move.b d0,(a3)
        not.b d0
        move.b d0,(a3)
        rts
map_host_path:
        .ascii "/4 Homebrew/Halo CE 32X/Streamed/MAPS.HXP"
map_host_path_end:
        .even
