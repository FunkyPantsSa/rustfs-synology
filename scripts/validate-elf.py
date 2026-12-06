#!/usr/bin/env python3
"""Validate the ELF structures needed to package a Linux executable, without running it.

Only ELF64 little-endian x86-64 and AArch64 inputs are supported. ET_DYN needs
an interpreter or DF_1_PIE, so an ordinary shared library is not treated as PIE.
This is a structural check, not a CPU instruction or dynamic-linker audit.
"""
import argparse
from collections import namedtuple
import os
from pathlib import Path
import stat
import struct
import sys


ELF_HEADER = struct.Struct('<16sHHIQQQIHHHHHH')
PROGRAM_HEADER = struct.Struct('<IIQQQQQQ')
SECTION_HEADER = struct.Struct('<IIQQQQIIQQ')
DYNAMIC_ENTRY = struct.Struct('<qQ')
Header = namedtuple('Header', 'ident type machine version entry phoff shoff flags '
                    'ehsize phentsize phnum shentsize shnum shstrndx')
Program = namedtuple('Program', 'type flags offset vaddr paddr filesz memsz align')
Section = namedtuple('Section', 'name type flags addr offset size link info addralign entsize')
MACHINES = {'x86_64': 62, 'armv8': 183}
UINT64_MAX = (1 << 64) - 1
PT_LOAD, PT_DYNAMIC, PT_INTERP, PT_PHDR = 1, 2, 3, 6
DT_FLAGS_1, DF_1_PIE = 0x6ffffffb, 0x08000000


class InvalidELF(ValueError):
    """The input cannot be packaged as a supported ELF executable."""


def require(condition, message):
    if not condition:
        raise InvalidELF(message)


def check_range(offset, size, file_size, label):
    # Subtraction also documents the overflow-safe check required in a native
    # implementation. Python integers do not wrap at the ELF64 boundary.
    require(0 <= offset <= file_size and 0 <= size <= file_size - offset,
            f'{label} is outside the ELF file (offset {offset}, size {size}, file {file_size})')


def read_at(stream, offset, size):
    stream.seek(offset)
    data = stream.read(size)
    require(len(data) == size, 'ELF file was truncated while being validated')
    return data


def check_sections(stream, header, file_size):
    """Check optional section metadata too, including extended section counts.

    A runnable stripped ELF can omit its section table entirely. SHT_NOBITS
    sections have no file contents, so their memory size is not a file range.
    """
    if not header.shoff:
        require(header.shnum == 0 and header.shstrndx == 0,
                'ELF section counts require a section header table')
        require(header.shentsize in (0, SECTION_HEADER.size),
                'Invalid ELF section header size')
        return
    require(header.shoff >= ELF_HEADER.size, 'ELF section table overlaps the ELF header')
    require(header.shentsize == SECTION_HEADER.size, 'Invalid ELF section header size')
    check_range(header.shoff, SECTION_HEADER.size, file_size, 'ELF section header zero')
    first = Section(*SECTION_HEADER.unpack(read_at(stream, header.shoff, SECTION_HEADER.size)))
    require(first.type == 0, 'ELF section header zero must be SHT_NULL')
    count = header.shnum or first.size
    require(count > 0, 'ELF section header table is empty')
    check_range(header.shoff, count * SECTION_HEADER.size, file_size, 'ELF section header table')
    string_index = first.link if header.shstrndx == 0xffff else header.shstrndx
    require(string_index == 0 or string_index < count, 'ELF section string table index is out of range')
    for index in range(1, count):
        section = Section(*SECTION_HEADER.unpack(
            read_at(stream, header.shoff + index * SECTION_HEADER.size, SECTION_HEADER.size)))
        if section.type not in (0, 8):  # SHT_NULL and SHT_NOBITS do not describe file data.
            check_range(section.offset, section.size, file_size, f'ELF section {index}')
        if index == string_index:
            require(section.type == 3, 'ELF section name table must be SHT_STRTAB')


def mapped_by_load(program, loads):
    for load in loads:
        delta = program.offset - load.offset
        if (0 <= delta <= load.filesz and program.filesz <= load.filesz - delta
                and program.vaddr == load.vaddr + delta
                and program.memsz <= load.memsz - delta):
            return True
    return False


def dynamic_flags(stream, program):
    require(program.filesz >= DYNAMIC_ENTRY.size and program.filesz % DYNAMIC_ENTRY.size == 0,
            'ELF PT_DYNAMIC must contain complete dynamic entries')
    require(program.memsz >= program.filesz, 'ELF PT_DYNAMIC file size exceeds memory size')
    stream.seek(program.offset)
    remaining = program.filesz
    flags, seen_flags = 0, False
    # Stream large tables rather than allocating a buffer controlled by the input.
    while remaining:
        size = min(65536, remaining)
        data = stream.read(size)
        require(len(data) == size, 'ELF dynamic table was truncated while being validated')
        remaining -= size
        for tag, value in DYNAMIC_ENTRY.iter_unpack(data):
            if tag == 0:  # DT_NULL terminates the table; later padding is immaterial.
                return flags
            if tag == DT_FLAGS_1:
                require(not seen_flags, 'ELF has duplicate DT_FLAGS_1 entries')
                flags, seen_flags = value, True
    raise InvalidELF('ELF PT_DYNAMIC is missing its DT_NULL terminator')


def validate_elf(path, architecture):
    """Raise InvalidELF/OSError unless path has a supported executable layout."""
    require(architecture in MACHINES, f'Unsupported Synology architecture: {architecture}')
    with Path(path).open('rb') as stream:
        file_stat = os.fstat(stream.fileno())
        require(stat.S_ISREG(file_stat.st_mode), 'ELF input must be a regular file')
        file_size = file_stat.st_size
        require(file_size >= ELF_HEADER.size, 'Truncated ELF header (ELF64 needs 64 bytes)')
        header = Header(*ELF_HEADER.unpack(read_at(stream, 0, ELF_HEADER.size)))
        require(header.ident[:7] == b'\x7fELF\x02\x01\x01',
                'Binary must be a 64-bit little-endian Linux ELF executable')
        require(header.ident[7] in (0, 3), 'ELF OS ABI must be System V or GNU/Linux')
        require(header.machine == MACHINES[architecture],
                f'ELF CPU does not match Synology architecture {architecture}')
        require(header.type in (2, 3), 'ELF input must be an executable or PIE binary')
        require(header.version == 1, 'Invalid ELF header version')
        require(header.ehsize == ELF_HEADER.size, 'Invalid ELF64 header size')
        require(header.phentsize == PROGRAM_HEADER.size, 'Invalid ELF64 program header size')
        # Linux limits the program header table to 64 KiB and does not load
        # PN_XNUM extended program counts, even though ELF section counts can extend.
        require(0 < header.phnum <= 65536 // PROGRAM_HEADER.size,
                'ELF program header count must fit the Linux 64 KiB limit')
        require(header.phoff >= ELF_HEADER.size, 'ELF program table overlaps the ELF header')
        table_size = header.phnum * PROGRAM_HEADER.size
        check_range(header.phoff, table_size, file_size, 'ELF program header table')
        programs = [Program(*PROGRAM_HEADER.unpack(
            read_at(stream, header.phoff + index * PROGRAM_HEADER.size, PROGRAM_HEADER.size)))
            for index in range(header.phnum)]
        loads, interpreters, dynamics, phdrs = [], [], [], []
        for index, program in enumerate(programs):
            if program.type == 0:  # PT_NULL fields are unspecified and ignored by loaders.
                continue
            check_range(program.offset, program.filesz, file_size, f'ELF program header {index} file range')
            require(program.memsz <= UINT64_MAX - program.vaddr,
                    f'ELF program header {index} virtual address range overflows')
            require(program.align in (0, 1) or program.align & (program.align - 1) == 0,
                    f'ELF program header {index} alignment must be a power of two')
            if program.type == PT_LOAD:
                require(program.filesz <= program.memsz, 'ELF PT_LOAD file size exceeds memory size')
                if program.align > 1:
                    require(program.vaddr % program.align == program.offset % program.align,
                            'ELF PT_LOAD offset and virtual address have inconsistent alignment')
                require(program.vaddr % 4096 == program.offset % 4096,
                        'ELF PT_LOAD offset and virtual address must agree within a Linux page')
                require(not loads or program.vaddr >= loads[-1].vaddr,
                        'ELF PT_LOAD segments must be ordered by virtual address')
                loads.append(program)
            elif program.type == PT_INTERP:
                interpreters.append(program)
            elif program.type == PT_DYNAMIC:
                dynamics.append(program)
            elif program.type == PT_PHDR:
                phdrs.append(program)
        require(loads, 'ELF executable needs at least one PT_LOAD segment')
        require(header.entry != 0 and any(
            load.flags & 1 and load.vaddr <= header.entry < load.vaddr + load.filesz for load in loads),
            'ELF entry point must be in file-backed executable PT_LOAD data')
        if architecture == 'armv8':
            require(header.entry % 4 == 0, 'AArch64 ELF entry point must be 4-byte aligned')
        require(len(interpreters) <= 1, 'ELF has more than one PT_INTERP segment')
        for interpreter in interpreters:
            require(2 <= interpreter.filesz <= 4096, 'ELF PT_INTERP pathname has invalid size')
            pathname = read_at(stream, interpreter.offset, interpreter.filesz)
            require(pathname[-1:] == b'\0' and b'\0' not in pathname[:-1],
                    'ELF PT_INTERP pathname must end in a single NUL')
        require(len(dynamics) <= 1, 'ELF has more than one PT_DYNAMIC segment')
        flags = 0
        for dynamic in dynamics:
            require(mapped_by_load(dynamic, loads), 'ELF PT_DYNAMIC must be mapped by a file-backed PT_LOAD')
            flags = dynamic_flags(stream, dynamic)
        require(len(phdrs) <= 1, 'ELF has more than one PT_PHDR segment')
        for phdr in phdrs:
            require(phdr.offset == header.phoff and phdr.filesz == table_size
                    and phdr.memsz >= phdr.filesz and mapped_by_load(phdr, loads),
                    'ELF PT_PHDR must describe the mapped program header table')
        if header.type == 3:
            require(interpreters or flags & DF_1_PIE,
                    'ELF ET_DYN needs PT_INTERP or DF_1_PIE to identify a PIE executable, not a shared library')
        check_sections(stream, header, file_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', required=True, type=Path)
    parser.add_argument('--synology-arch', required=True, choices=tuple(MACHINES))
    args = parser.parse_args()
    try:
        validate_elf(args.binary, args.synology_arch)
    except (InvalidELF, OSError) as error:
        print(f'ELF validation failed for {args.binary}: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
