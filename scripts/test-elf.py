#!/usr/bin/env python3
"""Regression tests for ELF validation and safe SPK publication (standard library only)."""
import importlib.util
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location('validate_elf', ROOT / 'scripts/validate-elf.py')
ELF = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ELF)
HEADER = struct.Struct('<16sHHIQQQIHHHHHH')
PROGRAM = struct.Struct('<IIQQQQQQ')
SECTION = struct.Struct('<IIQQQQIIQQ')


def minimal_elf(machine=62, kind='exec', osabi=0):
    """Create a complete ET_EXEC, interpreter PIE, or static PIE test binary."""
    code = (b'\xb8\x3c\x00\x00\x00\x31\xff\x0f\x05' if machine == 62
            else b'\x00\x00\x80\xd2\xa8\x0b\x80\xd2\x01\x00\x00\xd4')
    base = 0x400000 if kind == 'exec' else 0
    phnum = 1 if kind == 'exec' else 2
    code_offset = HEADER.size + phnum * PROGRAM.size
    payload = code
    extra = b''
    if kind == 'interp':
        pathname = b'/lib/ld-test.so\0'
        extra = PROGRAM.pack(3, 4, code_offset + len(code), base + code_offset + len(code),
                             0, len(pathname), len(pathname), 1)
        payload += pathname
    elif kind == 'static-pie':
        dynamic_offset = (code_offset + len(code) + 7) & ~7
        payload += bytes(dynamic_offset - code_offset - len(code))
        dynamic = struct.pack('<qQqQ', 0x6ffffffb, 0x08000000, 0, 0)
        extra = PROGRAM.pack(2, 4, dynamic_offset, base + dynamic_offset, 0,
                             len(dynamic), len(dynamic), 8)
        payload += dynamic
    size = code_offset + len(payload)
    ident = b'\x7fELF\x02\x01\x01' + bytes([osabi]) + bytes(8)
    header = HEADER.pack(ident, 2 if kind == 'exec' else 3, machine, 1,
                         base + code_offset, HEADER.size, 0, 0,
                         HEADER.size, PROGRAM.size, phnum, 0, 0, 0)
    load = PROGRAM.pack(1, 5, 0, base, base, size, size, 0x1000)
    return header + load + extra + payload


def header_fields(data, **changes):
    names = ('ident type machine version entry phoff shoff flags ehsize phentsize phnum '
             'shentsize shnum shstrndx').split()
    values = list(HEADER.unpack_from(data))
    for name, value in changes.items():
        values[names.index(name)] = value
    return HEADER.pack(*values) + data[HEADER.size:]


def program_fields(data, index=0, **changes):
    names = 'type flags offset vaddr paddr filesz memsz align'.split()
    offset = HEADER.size + index * PROGRAM.size
    values = list(PROGRAM.unpack_from(data, offset))
    for name, value in changes.items():
        values[names.index(name)] = value
    return data[:offset] + PROGRAM.pack(*values) + data[offset + PROGRAM.size:]


class ELFValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='rustfs-elf-test-')
        self.root = Path(self.tmp.name)
        self.binary = self.root / 'rustfs'

    def tearDown(self):
        self.tmp.cleanup()

    def write_binary(self, data):
        self.binary.write_bytes(data)
        self.binary.chmod(0o755)
        return self.binary

    def validate(self, data, architecture='x86_64'):
        ELF.validate_elf(self.write_binary(data), architecture)

    def assert_invalid(self, data, message, architecture='x86_64'):
        with self.assertRaisesRegex(ELF.InvalidELF, message):
            self.validate(data, architecture)

    def build(self, binary=None, output=None, env=None):
        output = output or self.root / 'out'
        result = subprocess.run(
            ['bash', str(ROOT / 'scripts/build-spk.sh'), '--binary', str(binary or self.binary),
             '--synology-arch', 'x86_64', '--build-date', '20261207', '--output-dir', str(output)],
            text=True, capture_output=True,
            env=dict(env or os.environ, TMPDIR=str(self.root)), timeout=30)
        self.assertEqual(list(self.root.glob('rustfs-spk.*')), [], result.stderr)
        self.assertEqual(list(output.glob('.rustfs-spk.*')), [], result.stderr)
        return result

    def test_minimal_executables_and_pie_for_both_cpus(self):
        for architecture, machine in [('x86_64', 62), ('armv8', 183)]:
            for kind in ('exec', 'interp', 'static-pie'):
                for osabi in (0, 3):
                    with self.subTest(architecture=architecture, kind=kind, osabi=osabi):
                        self.validate(minimal_elf(machine, kind, osabi), architecture)

    def test_every_truncated_header_and_program_table_is_rejected(self):
        fixture = minimal_elf()
        for size in range(HEADER.size + PROGRAM.size):
            with self.subTest(size=size):
                self.assert_invalid(fixture[:size], 'ELF')
        self.assert_invalid(fixture[:-1], 'outside the ELF file')

    def test_identity_header_sizes_counts_and_architecture(self):
        fixture = minimal_elf()
        for offset, value in [(0, 0), (4, 1), (5, 2), (6, 0), (7, 9)]:
            with self.subTest(ident_offset=offset):
                data = bytearray(fixture)
                data[offset] = value
                self.assert_invalid(data, 'ELF')
        for changes in ({'type': 1}, {'version': 0}, {'ehsize': 63},
                        {'phentsize': 55}, {'phentsize': 64}, {'phnum': 0},
                        {'phnum': 0xffff}, {'phnum': 1171}):
            with self.subTest(changes=changes):
                self.assert_invalid(header_fields(fixture, **changes), 'ELF')
        self.assert_invalid(minimal_elf(183), 'CPU does not match')
        self.assert_invalid(minimal_elf(), 'CPU does not match', 'armv8')
        self.assert_invalid(header_fields(fixture, machine=3), 'CPU does not match')

    def test_program_table_offsets_and_segment_ranges(self):
        fixture = minimal_elf()
        for offset in (0, 63, len(fixture), (1 << 64) - 1):
            with self.subTest(offset=offset):
                self.assert_invalid(header_fields(fixture, phoff=offset), 'ELF')
        for changes in ({'offset': len(fixture) + 1}, {'offset': (1 << 64) - 1},
                        {'filesz': len(fixture) + 1}, {'filesz': (1 << 64) - 1},
                        {'memsz': len(fixture) - 1},
                        {'vaddr': (1 << 64) - 16, 'memsz': 32},
                        {'align': 3}, {'vaddr': 0x400001},
                        {'align': 1, 'vaddr': 0x400001}):
            with self.subTest(changes=changes):
                self.assert_invalid(program_fields(fixture, **changes), 'ELF')
        self.assert_invalid(program_fields(fixture, type=4), 'PT_LOAD')
        bss = program_fields(fixture, memsz=len(fixture) + 4096)
        self.validate(bss)
        self.assert_invalid(header_fields(bss, entry=0x400000 + len(fixture)), 'entry point')

    def test_entry_point_is_executable_file_backed_and_arch_aligned(self):
        fixture = minimal_elf()
        for entry in (0, 0x3fffff, 0x400000 + len(fixture), (1 << 64) - 1):
            with self.subTest(entry=entry):
                self.assert_invalid(header_fields(fixture, entry=entry), 'entry point')
        self.assert_invalid(program_fields(fixture, flags=4), 'entry point')
        self.assert_invalid(header_fields(minimal_elf(183), entry=0x400079), '4-byte aligned', 'armv8')

    def test_shared_object_needs_positive_pie_evidence(self):
        self.assert_invalid(header_fields(minimal_elf(), type=3), 'not a shared library')
        data = minimal_elf(kind='static-pie')
        dynamic_offset = PROGRAM.unpack_from(data, HEADER.size + PROGRAM.size)[2]
        no_pie = bytearray(data)
        struct.pack_into('<Q', no_pie, dynamic_offset + 8, 1)
        self.assert_invalid(no_pie, 'not a shared library')
        after_null = bytearray(data)
        struct.pack_into('<qQqQ', after_null, dynamic_offset, 0, 0, 0x6ffffffb, 0x08000000)
        self.assert_invalid(after_null, 'not a shared library')

    def test_dynamic_table_is_bounded_mapped_complete_and_terminated(self):
        fixture = minimal_elf(kind='static-pie')
        for changes in ({'filesz': 31}, {'filesz': 0}, {'memsz': 16},
                        {'offset': len(fixture)}, {'vaddr': 0x100000}):
            with self.subTest(changes=changes):
                self.assert_invalid(program_fields(fixture, 1, **changes), 'ELF')
        no_null = bytearray(fixture)
        struct.pack_into('<qQ', no_null, len(no_null) - 16, 1, 0)
        self.assert_invalid(no_null, 'DT_NULL')
        duplicate_flags = bytearray(fixture)
        struct.pack_into('<qQ', duplicate_flags, len(duplicate_flags) - 16, 0x6ffffffb, 0x08000000)
        self.assert_invalid(duplicate_flags, 'duplicate DT_FLAGS_1')

    def test_interpreter_path_has_a_bounded_single_nul_terminator(self):
        fixture = minimal_elf(kind='interp')
        for changes in ({'filesz': 0}, {'filesz': 4097}):
            with self.subTest(changes=changes):
                self.assert_invalid(program_fields(fixture, 1, **changes), 'ELF')
        self.assert_invalid(fixture[:-1] + b'x', 'single NUL')
        data = bytearray(fixture)
        data[-3] = 0
        self.assert_invalid(data, 'single NUL')

    def test_multiple_loads_and_mapped_program_header_table(self):
        fixture = minimal_elf(kind='interp')
        table_size = 2 * PROGRAM.size
        phdr = program_fields(fixture, 1, type=6, offset=HEADER.size,
                              vaddr=HEADER.size, filesz=table_size, memsz=table_size, align=8)
        phdr = header_fields(phdr, type=2)
        self.validate(phdr)
        self.assert_invalid(program_fields(phdr, 1, filesz=table_size - 1), 'PT_PHDR')
        self.assert_invalid(program_fields(phdr, 1, vaddr=0x1000), 'PT_PHDR')
        loads = program_fields(phdr, 0, vaddr=0x400000, paddr=0x400000)
        loads = program_fields(loads, 1, type=1, offset=0, vaddr=0x300000,
                               filesz=len(loads), memsz=len(loads), align=4096)
        self.assert_invalid(loads, 'ordered by virtual address')

    def test_optional_section_table_bounds_and_nobits(self):
        fixture = minimal_elf()
        section_offset = (len(fixture) + 7) & ~7
        sections = bytes(SECTION.size) + SECTION.pack(0, 8, 3, 0, 1 << 40, 1 << 30, 0, 0, 8, 0)
        data = fixture + bytes(section_offset - len(fixture)) + sections
        data = header_fields(data, shoff=section_offset, shentsize=SECTION.size, shnum=2)
        self.validate(data)  # NOBITS occupies memory, including when its size exceeds the file.
        extended = bytearray(header_fields(data, shnum=0))
        struct.pack_into('<Q', extended, section_offset + 32, 2)
        self.validate(extended)
        for changes in ({'shoff': 63}, {'shoff': (1 << 64) - 1}, {'shentsize': 63},
                        {'shnum': 3}, {'shstrndx': 2}, {'shstrndx': 1}):
            with self.subTest(changes=changes):
                self.assert_invalid(header_fields(data, **changes), 'ELF')
        self.assert_invalid(data[:-1], 'section header table')
        file_section = bytearray(data)
        struct.pack_into('<I', file_section, section_offset + SECTION.size + 4, 1)
        self.assert_invalid(file_section, 'ELF section 1')
        self.assert_invalid(header_fields(fixture, shnum=1), 'section header table')

    def test_validator_command_line_rejects_with_a_diagnostic(self):
        self.write_binary(minimal_elf()[:20])
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/validate-elf.py'),
                                 '--binary', str(self.binary), '--synology-arch', 'x86_64'],
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Truncated ELF header', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_real_dist_binaries_and_wrong_architectures(self):
        for architecture, other in [('x86_64', 'armv8'), ('armv8', 'x86_64')]:
            with self.subTest(architecture=architecture):
                binary = ROOT / 'dist' / architecture / 'rustfs'
                if not binary.is_file():
                    self.skipTest(f'Actual dist input is not present: {binary}')
                ELF.validate_elf(binary, architecture)
                with self.assertRaisesRegex(ELF.InvalidELF, 'CPU does not match'):
                    ELF.validate_elf(binary, other)

    def test_build_rejects_twenty_byte_forgery_without_creating_output(self):
        self.write_binary(minimal_elf()[:20])
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Truncated ELF header', result.stderr)
        self.assertFalse((self.root / 'out').exists())

    def test_build_packages_validated_bytes_and_refuses_existing_output(self):
        fixture = minimal_elf()
        self.write_binary(fixture)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.root / 'out'
        package = output / 'rustfs-1.0.7-20261207-r01-synology-x86_64.spk'
        original = package.read_bytes()
        with tarfile.open(package) as archive:
            with tarfile.open(fileobj=io.BytesIO(archive.extractfile('package.tgz').read()), mode='r:gz') as payload:
                self.assertEqual(payload.extractfile('bin/rustfs').read(), fixture)
        second = self.build()
        self.assertNotEqual(second.returncode, 0)
        self.assertIn('Refusing to overwrite existing package', second.stderr)
        self.assertEqual(package.read_bytes(), original)
        self.assertEqual(list(output.iterdir()), [package])

    def stub(self, name, body):
        directory = self.root / 'stubs'
        directory.mkdir(exist_ok=True)
        executable = directory / name
        executable.write_text('#!' + sys.executable + '\n' + body)
        executable.chmod(0o755)
        return dict(os.environ, PATH=str(directory) + os.pathsep + os.environ['PATH'])

    def test_failed_archive_does_not_publish_partial_output(self):
        self.write_binary(minimal_elf())
        env = self.stub('tar',
                        'import os, sys\n'
                        'from pathlib import Path\n'
                        'if sys.argv[1] == "-cf":\n'
                        ' Path(sys.argv[2]).write_bytes(b"partial SPK")\n'
                        ' sys.exit(73)\n'
                        'os.execv(os.environ["REAL_TAR"], ["tar", *sys.argv[1:]])\n')
        env['REAL_TAR'] = shutil.which('tar')
        result = self.build(env=env)
        self.assertEqual(result.returncode, 73, result.stderr)
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_terminated_build_cleans_partial_output(self):
        self.write_binary(minimal_elf())
        env = self.stub('tar',
                        'import os, signal, sys\n'
                        'from pathlib import Path\n'
                        'if sys.argv[1] == "-cf":\n'
                        ' Path(sys.argv[2]).write_bytes(b"partial SPK")\n'
                        ' os.kill(os.getppid(), signal.SIGTERM)\n'
                        ' sys.exit(0)\n'
                        'os.execv(os.environ["REAL_TAR"], ["tar", *sys.argv[1:]])\n')
        env['REAL_TAR'] = shutil.which('tar')
        result = self.build(env=env)
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_copy_is_validated_after_source_replacement(self):
        self.write_binary(minimal_elf())
        env = self.stub('cp',
                        'import os, sys\n'
                        'from pathlib import Path\n'
                        'if Path(sys.argv[-1]).name == "rustfs":\n'
                        ' Path(sys.argv[-1]).write_bytes(b"not an ELF")\n'
                        ' sys.exit(0)\n'
                        'os.execv(os.environ["REAL_CP"], ["cp", *sys.argv[1:]])\n')
        env['REAL_CP'] = shutil.which('cp')
        result = self.build(env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Truncated ELF header', result.stderr)
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_concurrent_destination_creation_is_never_overwritten(self):
        self.write_binary(minimal_elf())
        package = self.root / 'out/rustfs-1.0.7-20261207-r01-synology-x86_64.spk'
        env = self.stub('tar',
                        'import os, sys\n'
                        'from pathlib import Path\n'
                        'if sys.argv[1] == "-cf":\n'
                        ' Path(os.environ["RACING_PACKAGE"]).write_bytes(b"another publisher")\n'
                        'os.execv(os.environ["REAL_TAR"], ["tar", *sys.argv[1:]])\n')
        env.update(REAL_TAR=shutil.which('tar'), RACING_PACKAGE=str(package))
        result = self.build(env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Refusing to overwrite existing package', result.stderr)
        self.assertEqual(package.read_bytes(), b'another publisher')
        self.assertEqual(list(package.parent.iterdir()), [package])

    def test_dangling_output_symlink_is_not_followed(self):
        self.write_binary(minimal_elf())
        output = self.root / 'out'
        output.mkdir()
        package = output / 'rustfs-1.0.7-20261207-r01-synology-x86_64.spk'
        target = self.root / 'must-not-be-created'
        package.symlink_to(target)
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(package.is_symlink())
        self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
