/* Original bounded diagnostic COMM record receiver; executes only in RAM. */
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
        lea 0xa15120,a0
receive:
        tst.w (a0)
        beq receive
        moveq #0,d0
        move.w 2(a0),d0
        cmpi.w #0xffff,d0
        beq final_record
        cmpi.w #0xd7f4,d0
        bhi invalid_record
        move.w d0,d1
        andi.w #3,d1
        bne invalid_record
        lea 0xff2000,a1
        adda.l d0,a1
        bra write_record
final_record:
        lea 0xff0800,a1
write_record:
        move.l 8(a0),4(a1)
        move.l 12(a0),8(a1)
        move.l 4(a0),(a1)
        clr.w (a0)
        bra receive
invalid_record:
        move.l #0x4641494c,0xff0800
        clr.w (a0)
        bra receive
ram_end:
stopped:
        bra stopped
