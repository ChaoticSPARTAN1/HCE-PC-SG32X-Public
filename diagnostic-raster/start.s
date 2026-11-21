! Original SH2 benchmark entry; no game backend status is implied.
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
        bt fill_stack
        mov.l r0,@r1
        add #4,r1
        bra clear_bss
        nop
fill_stack:
        mov.l stack_bottom,r1
        mov.l stack,r2
        mov.l canary,r0
fill_loop:
        mov.l r0,@r1
        add #4,r1
        cmp/hs r2,r1
        bf fill_loop
        mov.l comm,r1
wait_host:
        mov.l @r1,r0
        tst r0,r0
        bf wait_host
        mov.l ccr,r1
        .ifdef BENCH_CACHE_DISABLED
        mov #0x10,r0
        .else
        mov #0x11,r0
        .endif
        mov.b r0,@r1
        mov.l c_main,r0
        jsr @r0
        nop
halt:
        bra halt
        nop
        .align 2
stack: .long 0x0603f000
stack_bottom: .long 0x0603d000
canary: .long 0x51ac7e39
ccr: .long 0xfffffe92
bss_start: .long __bss_start
bss_end: .long __bss_end
comm: .long 0x20004020
c_main: .long _benchmark_main
