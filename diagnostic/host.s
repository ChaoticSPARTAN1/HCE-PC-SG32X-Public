/* Original post-bootstrap 68000 service. Required startup input is external. */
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
        move.l #0,0xa15120
idle:
        bra idle
ram_end:
stopped:
        bra stopped
