OUTPUT_FORMAT("elf32-sh")
OUTPUT_ARCH(sh)
ENTRY(master_entry)
SECTIONS {
  . = 0x06000000;
  .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) *(.data*) }
  . = ALIGN(4); __load_end = .;
  .bss (NOLOAD) : { __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(4); __bss_end = .; }
  ASSERT(__bss_end < 0x0603b000, "Static benchmark storage overlaps stack guard")
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
