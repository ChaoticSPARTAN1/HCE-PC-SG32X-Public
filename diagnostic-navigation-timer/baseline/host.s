/* Original RAM-resident two-port controller service for this diagnostic. */
        .text
        .global entry
entry:
        jmp start+0x880000
        jmp stopped+0x880000
        rte
        .word 0x4e71
        rte
start:
        move.w #0x2700,sr
        move.b #0,0xa15107
wait_master:
        cmpi.l #0x4d5f4f4b,0xa15120
        bne wait_master
wait_slave:
        cmpi.l #0x535f4f4b,0xa15124
        bne wait_slave
        lea ram_loop(pc),a0
        lea 0xff1000,a1
        move.w #ram_end-ram_loop-1,d0
copy_ram:
        move.b (a0)+,(a1)+
        dbra d0,copy_ram
        jmp 0xff1000
ram_loop:
        move.w #0x8003,0xa15100
        lea 0xa15120,a4
        clr.l (a4)
        clr.l 4(a4)
        clr.l 8(a4)
        clr.l 12(a4)
        move.b #0x40,0xa10009
        move.b #0x40,0xa1000b
        move.b #0x40,0xa10003
        move.b #0x40,0xa10005
        /* Start an original idle Z80 program so bus requests can be acknowledged.
           No audio driver is installed or claimed by this diagnostic. */
        move.w #0x100,0xa11100
        move.w #0x100,0xa11200
        move.w #2047,d0
init_z80:
        btst #0,0xa11100
        beq init_z80_ready
        dbra d0,init_z80
        move.w #2,12(a4)
        move.l #0x4641494c,0xff0800
        bra init_failed
init_z80_ready:
        move.b #0xf3,0xa00000
        move.b #0x76,0xa00001
        move.b #0x18,0xa00002
        move.b #0xfd,0xa00003
        move.w #0,0xa11200
        move.w #0,0xa11100
        nop
        nop
        nop
        nop
        move.w #0x100,0xa11200
wait_ready:
        cmpi.w #0x1357,14(a4)
        bne wait_ready
wait_active:
        move.b 0xc00008,d0
        cmpi.b #16,d0
        blo wait_active
        cmpi.b #224,d0
        bhs wait_active
wait_blank:
        move.b 0xc00008,d0
        cmpi.b #224,d0
        blo wait_blank
        addq.w #1,(a4)
        moveq #0,d7
        move.b 0xa11100,d0
        btst #0,d0
        beq poll_ports
        moveq #1,d7
        move.w #0x100,0xa11100
        move.w #2047,d5
wait_z80:
        btst #0,0xa11100
        beq poll_ports
        dbra d5,wait_z80
        clr.l 0xff0840
        clr.w 0xff0844
        clr.l 0xff0850
        clr.w 0xff0854
        move.w #1,0xff0820
        bra release_bus
poll_ports:
        clr.w 0xff0820
        lea 0xa10003,a2
        lea 0xff0840,a3
        move.w 8(a4),d6
        lsr.w #8,d6
        bsr pad_sample
        lea 0xa10005,a2
        lea 0xff0850,a3
        move.w 8(a4),d6
        bsr pad_sample
release_bus:
        tst.b d7
        beq publish
        move.w #0,0xa11100
publish:
        move.w 0xff0842,2(a4)
        move.w 0xff0852,4(a4)
        moveq #0,d0
        move.b 0xff0844,d0
        lsl.w #8,d0
        move.b 0xff0854,d0
        move.w d0,6(a4)
        moveq #0,d0
        move.b 0xff0845,d0
        lsl.w #8,d0
        move.b 0xff0855,d0
        move.w d0,10(a4)
        move.w 0xff0820,12(a4)
        addq.w #1,(a4)
        move.l #0x494e5036,0xff0800
        move.l (a4),0xff0804
        move.l 4(a4),0xff0808
        move.l 8(a4),0xff080c
        move.l 12(a4),0xff0810
        bra wait_active
init_failed:
        bra init_failed
        .include "pad_service.s"
ram_end:
stopped:
        bra stopped
