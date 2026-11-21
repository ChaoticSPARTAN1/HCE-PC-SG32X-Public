! Original SH2 startup for the freestanding C diagnostic.
        .section .vectors,"a"
        .global master_entry, slave_entry
        .long master_entry,0x0603f000,master_entry,0x0603f000
        .rept 68
        .long halt
        .endr
        .long slave_entry,0x06040000,slave_entry,0x06040000
        .rept 68
        .long halt
        .endr
master_entry:
        bra master
        nop
slave_entry:
        bra halt
        nop
master:
        mov #0xf0,r0
        ldc r0,sr
        mov.l stack,r15
        mov.l ccr,r1
        mov #0x10,r0
        mov.b r0,@r1
        mov.l bss_start,r1
        mov.l bss_end,r2
        mov #0,r0
clear_bss:
        cmp/hs r2,r1
        bt bss_done
        mov.l r0,@r1
        add #4,r1
        bra clear_bss
        nop
bss_done:
        mov.l comm,r1
wait_host:
        mov.l @r1,r0
        tst r0,r0
        bf wait_host
        mov.l c_main,r0
        jsr @r0
        nop
halt:
        bra halt
        nop
        .align 2
stack: .long 0x0603f000
ccr: .long 0xfffffe92
bss_start: .long __bss_start
bss_end: .long __bss_end
comm: .long 0x20004020
c_main: .long _diagnostic_main
