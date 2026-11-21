! The adapter bootstrap copies these vectors and the program into SDRAM.
        .section .vectors,"a"
        .global master_entry,slave_entry
        .long master_entry,0x0603f000,master_entry,0x0603f000
        .rept 68
        .long parked
        .endr
        .long slave_entry,0x06040000,slave_entry,0x06040000
        .rept 68
        .long parked
        .endr
master_entry:
        bra master
        nop
slave_entry:
        bra slave
        nop
master:
        mov #0xf0,r0
        ldc r0,sr
        mov.l master_stack,r15
        mov.l comm0,r1
master_wait:
        mov.w @r1,r0
        tst r0,r0
        bf master_wait
        mov.l main_address,r0
        jsr @r0
        nop
        bra parked
        nop
slave:
        mov #0xf0,r0
        ldc r0,sr
        mov.l comm0,r1
slave_wait:
        mov.w @r1,r0
        tst r0,r0
        bf slave_wait
        mov.l slave_status,r1
        mov.w slave_token,r0
        mov.w r0,@r1
parked:
        bra parked
        nop
        .align 2
master_stack: .long 0x0603f000
comm0: .long 0x20004020
        .ifdef BANK_RUNTIME_SERVICE
slave_status: .long 0x2603a800
        .else
slave_status: .long 0x2000402c
        .endif
main_address: .long _banking_main
slave_token: .word 0x5350
