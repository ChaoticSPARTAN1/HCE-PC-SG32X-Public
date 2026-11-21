! Source-independent SH-2 framebuffer diagnostic. No game runtime is linked.
        .section .text
        .global master_entry, slave_entry
        .long master_entry, 0x0603f000, master_entry, 0x0603f000
        .rept 68
        .long halt
        .endr
        .long slave_entry, 0x06040000, slave_entry, 0x06040000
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
        mov.l cache_control,r1
        mov #0x10,r0
        mov.b r0,@r1
        mov.l comm,r1
wait_host:
        mov.l @r1,r0
        tst r0,r0
        bf wait_host
        mov.l palette_address,r1
        mov.l palette_data,r2
        mov #16,r3
palette_loop:
        mov.w @r2+,r0
        mov.w r0,@r1
        add #2,r1
        dt r3
        bf palette_loop
        mov.l vdp,r14
        mov #1,r0
        mov.w r0,@r14
        mov #0,r10
        mov #0,r11
        bsr initialize_bank
        nop
        bsr flip
        nop
        bsr initialize_bank
        nop
frame_loop:
        bsr counter
        nop
        bsr marker
        nop
        bsr flip
        nop
        add #1,r10
        bra frame_loop
        nop
        .align 2
stack: .long 0x0603f000
cache_control: .long 0xfffffe92
comm: .long 0x20004020
vdp: .long 0x20004100
palette_address: .long 0x20004200
palette_data: .long palette

initialize_bank:
        mov.l framebuffer,r1
        mov.l line_words,r3
        mov.l first_line,r0
        mov #80,r2
        shll r2
line_loop:
        mov.w r0,@r1
        add #2,r1
        add r2,r0
        dt r3
        bf line_loop
        mov.l pixels_address,r1
        mov.l picture_address,r2
        mov.l picture_longs,r3
picture_loop:
        mov.l @r2+,r0
        mov.l r0,@r1
        add #4,r1
        dt r3
        bf picture_loop
        rts
        nop
        .align 2
framebuffer: .long 0x24000000
pixels_address: .long 0x24000200
line_words: .long 224
first_line: .long 256
picture_address: .long picture
picture_longs: .long 17920

flip:
        mov.w @(10,r14),r0
        extu.w r0,r0
        mov.l vblank_mask,r1
        tst r1,r0
        bf flip
wait_vblank:
        mov.w @(10,r14),r0
        extu.w r0,r0
        tst r1,r0
        bt wait_vblank
        mov #1,r0
        xor r0,r11
        mov r11,r0
        mov.w r0,@(10,r14)
wait_flip:
        mov.w @(10,r14),r0
        and #1,r0
        cmp/eq r11,r0
        bf wait_flip
        rts
        nop
        .align 2
vblank_mask: .long 0x8000

! Sixteen binary squares reflect the actual SH-2 loop counter.
counter:
        mov.l counter_top,r1
        mov.l counter_bottom,r2
        mov r10,r4
        mov #16,r5
counter_bit:
        mov r4,r0
        and #1,r0
        add #4,r0
        mov r0,r6
        shll8 r0
        or r6,r0
        mov #8,r7
        mov r1,r8
        mov r2,r9
counter_row:
        mov.w r0,@r8
        mov.w r0,@r9
        mov.w r0,@(2,r8)
        mov.w r0,@(2,r9)
        mov.w r0,@(4,r8)
        mov.w r0,@(4,r9)
        mov.w r0,@(6,r8)
        mov.w r0,@(6,r9)
        mov.l stride,r3
        add r3,r8
        add r3,r9
        dt r7
        bf counter_row
        add #12,r1
        add #12,r2
        shlr r4
        dt r5
        bf counter_bit
        rts
        nop
        .align 2
counter_top: .long 0x24000200 + 320*70 + 16
counter_bottom: .long 0x24000200 + 320*182 + 16
stride: .long 320

marker:
        mov.l marker_top,r1
        mov.l marker_bottom,r2
        mov.l marker_words,r3
        mov.l marker_background,r0
clear_marker:
        mov.w r0,@r1
        mov.w r0,@r2
        add #2,r1
        add #2,r2
        dt r3
        bf clear_marker
        mov r10,r0
        and #127,r0
        shll r0
        mov.l marker_top,r1
        mov.l marker_bottom,r2
        add r0,r1
        add r0,r2
        mov #8,r3
marker_row:
        mov.l top_color,r0
        mov.w r0,@r1
        mov.w r0,@(2,r1)
        mov.w r0,@(4,r1)
        mov.w r0,@(6,r1)
        mov.l bottom_color,r0
        mov.w r0,@r2
        mov.w r0,@(2,r2)
        mov.w r0,@(4,r2)
        mov.w r0,@(6,r2)
        mov.l marker_stride,r0
        add r0,r1
        add r0,r2
        dt r3
        bf marker_row
        rts
        nop
        .align 2
marker_top: .long 0x24000200 + 320*90 + 16
marker_bottom: .long 0x24000200 + 320*202 + 16
marker_words: .long 1280
marker_background: .long 0x0202
top_color: .long 0x0606
bottom_color: .long 0x0707
marker_stride: .long 320
halt:
        bra halt
        nop
        .align 2
palette:
        .word 0x0000,0x0800,0x1800,0x2842
        .word 0x2108,0x7fff,0x7fe0,0x03ff
        .word 0x001f,0x03e0,0x7c00,0x03ff
        .word 0x7fe0,0x7c1f,0x4210,0x7fff
picture:
        .incbin "picture.raw"
