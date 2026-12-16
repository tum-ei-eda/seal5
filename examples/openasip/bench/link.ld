ENTRY(_start)
SECTIONS {
 . = 0x1000;
 .text : { *(.text.init) *(.text*) }
 .rodata : { *(.rodata*) *(.srodata*) }
 . = 0x80000;
 .data : { *(.data*) *(.sdata*) }
 .bss : { *(.bss*) *(.sbss*) }
}
