/* WRAM service for read-only SD transfers into bounded cartridge RAM.
 * Pocket variant (Chaotics 32X core): the request checks, RV handling and mailbox replies are
 * those of Halo CE 32X runtime/game_banks/map_host.s; the EverDrive EDIO file commands are
 * replaced by the core's SD stream registers at $A130A0 (core/docs/STREAMING-INTERFACE.md),
 * which read MAPS.HXP from the core's stream data slot. Replies: 0xa000 done, 0xa002 no stream
 * interface, 0xa4xx core error xx (0xa4ff byte count mismatch), 0xa004 still busy (parked with
 * RV kept, as the EverDrive version does). */
/* The Pocket transport has no EverDrive MCU command state to drain. */
map_boot_sync:
        andi.b #0xfe,0xa15107
        rts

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
        lea 0xa130a0,a3
        cmpi.w #0x5053,(a3)
        beq map_host_pocket
        moveq #2,d3                     /* no stream interface: not the Chaotics 32X core */
        bra map_host_done
map_host_pocket:
        /* Protect the boot image below the overlay for the session (no-op once locked). */
        move.l #0x1f000,28(a3)
        move.w #0x4c4b,(a3)
        move.l d6,8(a3)                 /* file offset */
        move.l d5,12(a3)                /* length */
        move.l d4,16(a3)                /* cartridge destination */
        move.w #0x5354,(a3)             /* start */
        move.l #6000000,d7              /* about 60 s; the SH-2 gives up after 15 s */
map_host_wait:
        move.w 4(a3),d0
        btst #0,d0
        beq map_host_finished
        subq.l #1,d7
        bne map_host_wait
        /* Keep RV while the cartridge can still be writing. */
        move.w #0xa004,12(a4)
map_host_dma_park:
        bra map_host_dma_park
map_host_finished:
        btst #2,d0
        beq map_host_check_done
        lsr.w #8,d0                     /* core error code */
        ori.w #0x400,d0
        move.w d0,d3
        bra map_host_done
map_host_check_done:
        move.w #0x4fe,d3                /* neither done nor error */
        btst #1,d0
        beq map_host_done
        move.w #0x4ff,d3
        cmp.l 20(a3),d5                 /* bytes committed */
        bne map_host_done
        moveq #0,d3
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
