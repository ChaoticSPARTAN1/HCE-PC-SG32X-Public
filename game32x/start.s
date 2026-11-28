! The cartridge header fixes these vector bases and both entry addresses.
        .section .vectors,"a"
        .global master_entry, slave_entry
        .long master_entry,0x0603e000,master_entry,0x0603e000
        .rept 60
        .long halt
        .endr
        .rept 8
        .long external_irq
        .endr
slave_vectors:
        .long slave_entry,0x06040000,slave_entry,0x06040000
        .rept 60
        .long halt
        .endr
        .rept 8
        .long external_irq
        .endr
master_entry:
        bra master
        nop
slave_entry:
        bra slave_audio
        nop
master:
        mov #0xf0,r0
        ldc r0,sr
        mov.l stack,r15
        mov.l master_p2,r0
        jmp @r0
        nop
master_init:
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
        bra clear_bss
        add #4,r1
fill_stack:
        mov.l stack_bottom,r1
        mov.l stack,r2
        mov.l canary,r0
fill_loop:
        mov.l r0,@r1
        add #4,r1
        cmp/hs r2,r1
        bf fill_loop
        ! Probe the master divider with interrupts masked, after BSS initialization.
        mov.l divider_init,r0
        jsr @r0
        nop
        mov.l c_main,r3
        bra wait_for_host
        nop
slave_audio:
        mov #0xf0,r0
        ldc r0,sr
        mov.l slave_vbr,r0
        ldc r0,vbr
        mov.l slave_stack,r15
        mov.l slave_p2,r0
        jmp @r0
        nop
slave_init:
        mov.l slave_c,r3
wait_for_host:
        mov.l comm,r1
wait_host:
        mov.l @r1,r0
        tst r0,r0
        bf wait_host
        ! Both processors execute this sequence through the uncached SDRAM alias.
        mov.l ccr,r1
        mov #0x10,r0
        mov.b r0,@r1
        mov #0x11,r0
        mov.b r0,@r1
        ! FRT setup for the external interrupt synchronization input (Sega DTS #27).
        mov.w frt,r1
        mov #0,r0
        mov.b r0,@r1           ! TIER
        mov #-30,r0
        mov.b r0,@(7,r1)       ! TOCR selects OCRA
        mov #0,r0
        mov.b r0,@(4,r1)       ! OCRA high byte must precede the low byte
        mov #1,r0
        mov.b r0,@(5,r1)       ! OCRA = 1
        mov #0,r0
        mov.b r0,@(6,r1)       ! TCR selects the internal clock
        mov #1,r0
        mov.b r0,@(1,r1)       ! FTCSR clears the counter on compare A
        mov #0,r0
        mov.b r0,@(2,r1)       ! FRC high then low
        mov.b r0,@(3,r1)
        mov #0xc0,r0
        ldc r0,sr
        jmp @r3
        nop
! Sega DTS #27 pairs adjacent accepted levels and synchronizes FRT on entry.
external_irq:
        mov.l r0,@-r15
        mov.l r1,@-r15
        stc sr,r1
        mov #-16,r0
        ldc r0,sr
        mov.l r1,@-r15
        mov.w frt,r1
        mov #0,r0
        mov.b r0,@(7,r1)
        mov.b @(7,r1),r0
        mov.l @r15+,r0
        shlr2 r0
        shlr2 r0
        and #14,r0
        cmp/eq #14,r0
        bt warm_reset
        cmp/eq #6,r0
        bf return_irq
        mov.l reset_clear,r1
        mov.w r0,@(8,r1)       ! acknowledge this CPU's PWM source
        mov.w frt,r1
        mov #2,r0
        mov.b r0,@(7,r1)
        mov.b @(7,r1),r0
        mov.l reset_clear,r1
        mov.w @(8,r1),r0       ! allow >8 clocks before RTE, including ISR prologue
        mov.l @r15+,r1
        mov.l pwm_handler,r0
        jmp @r0
        mov.l @r15+,r0
return_irq:
        mov.l @r15+,r1
        mov.l @r15+,r0
        rte
        nop
! Abandon both old stacks before restarting the controller/audio mailbox protocol.
warm_reset:
        mov.l reset_clear,r1
        mov.w r0,@r1
        stc vbr,r0
        mov.l slave_vbr,r1
        cmp/eq r1,r0
        mov.l comm,r1
        bf reset_master
        mov.l ready_slave,r0
        mov.l r0,@(4,r1)
slave_wait_release:
        mov.l @(4,r1),r0
        tst r0,r0
        bf slave_wait_release
        bra slave_audio
        nop
reset_master:
        mov.l ready_slave,r2
wait_reset_slave:
        mov.l @(4,r1),r0
        cmp/eq r2,r0
        bf wait_reset_slave
        mov.l ready_master,r0
        mov.l r0,@r1
        bra master
        nop
halt:
        bra halt
        nop
frt: .word 0xfe10
        .align 2
stack: .long 0x0603e000
stack_bottom: .long 0x0603a800
canary: .long 0x51ac7e39
ccr: .long 0xfffffe92
bss_start: .long __bss_start
bss_end: .long __bss_end
comm: .long 0x20004020
c_main: .long _benchmark_main
divider_init: .long _divide_unit_init

        .align 2
slave_vbr: .long slave_vectors
slave_stack: .long 0x06040000
slave_c: .long _game_audio_slave_entry
master_p2: .long master_init + 0x20000000
slave_p2: .long slave_init + 0x20000000
pwm_handler: .long _game_audio_pwm_isr
reset_clear: .long 0x20004014
ready_master: .long 0x4d5f4f4b
ready_slave: .long 0x535f4f4b
