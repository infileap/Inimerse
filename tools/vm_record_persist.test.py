#!/usr/bin/env python3
"""Regression for nested `vm_exec` record-table isolation (record-persistence).

Record declarations are held in C-side tables (`record_meta` / `record_names`)
keyed by global index, not in the global value table itself.  `im_builtin_vm_exec`
used to save and restore the globals around a nested run but leave those record
tables shared.  A nested target that declared a record thus wrote its metadata
into the outer VM's table, so the outer VM's exit save serialized a nested entry
against the outer globals.  In the construction matrix that is the selfhost gap
`record-persistence`: the compiled target writes `{"hp":10}`, while the
selfhost-compiled outer compiler (which declares no records of its own) exits
with a leaked metadata entry and saves `{"hp":null}`.

Both directions are probed:
  * an outer program that owns a record must keep it and its snapshot unchanged
    after a nested run declares/uses a different record;
  * an outer program that declares no records must not write a leaked nested
    record over the save file the nested target itself produced.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from opcode_literals import HEADER, parse_enum  # noqa: E402


def opcode(name):
    """Read the current opcode number from `src/compiler/bytecode.h`.

    A hard-coded number would silently point at whatever occupies that slot
    after the enum is edited; an unreadable header fails the run instead.
    """
    header = Path(__file__).resolve().parent.parent / HEADER
    if not header.exists():
        raise SystemExit(f'vm record persist: cannot read {HEADER}')
    parsed = parse_enum(header.read_text(encoding='utf-8', errors='replace'))
    if parsed is None or name not in parsed[0]:
        raise SystemExit(f'vm record persist: {HEADER} does not declare {name}')
    return parsed[0][name]


def nested_record_bytecode():
    """A self-contained target that declares `record inner = 2` at global 0."""
    code = [
        [opcode('OP_LOADK_INT'), 0, 2, 0],
        [opcode('OP_RECORD'), 0, 0, 0],
        [opcode('OP_STORE_GLOBAL'), 0, 0, 0],
        [opcode('OP_HALT'), 0, 0, 0],
    ]
    return json.dumps({'code': code, 'strings': ['inner'],
                       'floats': [], 'funcs': []})


def run(engine, source, td, name):
    script = Path(td) / name
    script.write_text(source, encoding='utf-8')
    return subprocess.run([engine, '--no-mods', str(script)],
                          capture_output=True, text=True, encoding='utf-8',
                          errors='replace', check=False)


def main():
    engine = sys.argv[1]
    bc = nested_record_bytecode()

    # Outer owns a record and calls a nested target declaring a different one.
    with tempfile.TemporaryDirectory(prefix='vm-record-persist-outer-') as td:
        source = (
            'record outer = 1\n'
            f'bc = {bc}\n'
            'before = record_snapshot()\n'
            'say "vm=" + str(vm_exec(bc))\n'
            'after = record_snapshot()\n'
            'say "same=" + str(str(before) == str(after))\n'
            'say "inner_missing=" + str(record_get("inner") == nil)\n'
        )
        r = run(engine, source, td, 'probe.im')
        save = (Path(td) / 'save.dat').read_text(encoding='utf-8')
        if r.returncode != 0:
            raise SystemExit(f'outer-record probe failed rc={r.returncode}: '
                             f'{r.stderr.strip()[-300:]}')
        for needle in ('vm=1', 'same=true', 'inner_missing=true'):
            if needle not in r.stdout:
                raise SystemExit(f'outer-record probe missing {needle!r}: '
                                 f'stdout={r.stdout!r} stderr={r.stderr[-300:]!r}')
        if save != '{"outer":1}':
            raise SystemExit('outer-record probe: outer save file contains '
                             f'leaked/invalid records: {save!r}, expected '
                             '\'{"outer":1}\'')

    # Outer declares no records: the nested target's own save must survive
    # unchanged; the outer exit must not serialize leaked nested metadata.
    with tempfile.TemporaryDirectory(prefix='vm-record-persist-inner-') as td:
        source = (
            f'bc = {bc}\n'
            'say "vm=" + str(vm_exec(bc))\n'
            'say "inner_missing=" + str(record_get("inner") == nil)\n'
        )
        r = run(engine, source, td, 'probe.im')
        save = (Path(td) / 'save.dat').read_text(encoding='utf-8')
        if r.returncode != 0:
            raise SystemExit(f'no-outer-record probe failed rc={r.returncode}: '
                             f'{r.stderr.strip()[-300:]}')
        for needle in ('vm=1', 'inner_missing=true'):
            if needle not in r.stdout:
                raise SystemExit(f'no-outer-record probe missing {needle!r}: '
                                 f'stdout={r.stdout!r} stderr={r.stderr[-300:]!r}')
        if save != '{"inner":2}':
            raise SystemExit('no-outer-record probe: outer exit overwrote the '
                             f'nested target save: {save!r}, expected '
                             '\'{"inner":2}\'')

    print('vm record persist: ok (nested vm_exec keeps record metadata isolated '
          'in both directions)')


if __name__ == '__main__':
    main()
