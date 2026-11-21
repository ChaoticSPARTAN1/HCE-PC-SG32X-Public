OUTPUT_FORMAT("elf32-sh")
OUTPUT_ARCH(sh)
ENTRY(master_entry)
SECTIONS {
  . = 0x06000000;
  .text : { *(.text*) *(.rodata*) }
  /DISCARD/ : { *(.comment) *(.note*) }
}
