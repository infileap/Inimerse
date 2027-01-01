#!/usr/bin/env python3
"""Inim file-manager helpers and desktop/shell integration.

The package manager (``tools/inim.py``) owns manifests, locks and registries.
This module extends the same CLI with direct .im/.inim handling and the
one-command shell integration used by the right-click / verse:// workflows.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

MARK_START = '# >>> inim shell setup >>>'
MARK_END = '# <<< inim shell setup <<<'
ENGINE_NAMES = ('inimerse.exe', 'inimerse')


def repo_root():
    return Path(__file__).resolve().parent.parent


def resolve_engine(value=None):
    if value:
        found = _find_engine(value)
        if not found:
            raise SystemExit(f'inim: engine not found: {value}')
        return found
    env = os.environ.get('INIMERSE_EXE')
    if env:
        found = _find_engine(env)
        if not found:
            raise SystemExit(f'inim: INIMERSE_EXE does not exist: {env}')
        return found
    found = _find_engine('inimerse')
    if found:
        return found
    root = repo_root()
    for candidate in (root / 'build' / 'inimerse', root / 'inimerse'):
        if candidate.is_file():
            return str(candidate.resolve())
    raise SystemExit(
        'inim: engine not found; set INIMERSE_EXE, pass --engine, or build build/inimerse'
    )


def _find_engine(value):
    p = Path(str(value)).expanduser()
    if p.is_file():
        return str(p.resolve())
    exe = shutil.which(str(value))
    if exe:
        return str(Path(exe).resolve())
    return None


def _engine_home(engine):
    env = os.environ.get('INIMERSE_HOME')
    if env:
        return env
    return str(Path(engine).resolve().parent)


def _looks_like_target(arg):
    if arg.startswith(('verse://', 'infiverse://', 'file://')):
        return True
    p = Path(arg).expanduser()
    return p.suffix.lower() in ('.im', '.inim', '.vverse') and p.exists()


def run_file(engine, path, extra=()):
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise SystemExit(f'inim: script not found: {p}')
    if p.suffix.lower() == '.inim' and zipfile.is_zipfile(p):
        return _run_package_archive(engine, p, extra)
    return subprocess.call([engine, str(p), *extra])


def _run_package_archive(engine, pkg, extra=()):
    with tempfile.TemporaryDirectory(prefix='inim-run-') as td:
        base = Path(td).resolve()
        try:
            with zipfile.ZipFile(pkg) as z:
                for name in z.namelist():
                    target = (base / name).resolve()
                    if target != base and base not in target.parents:
                        raise SystemExit(f'inim: unsafe package path: {name}')
                z.extractall(base)
        except zipfile.BadZipFile as exc:
            raise SystemExit(f'inim: invalid package: {exc}') from exc
        manifest = base / 'manifest.json'
        if not manifest.is_file():
            raise SystemExit('inim: package has no manifest.json')
        try:
            m = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f'inim: invalid package manifest: {exc}') from exc
        entry = (base / str(m.get('entry', ''))).resolve()
        if entry != base and base not in entry.parents:
            raise SystemExit('inim: package entry escapes package root')
        if not entry.is_file():
            raise SystemExit(f'inim: package entry not found: {m.get("entry", "")}')
        return subprocess.call([engine, str(entry), *extra])


def open_verse(engine, uri):
    """Open a verse:// URL through the engine's verse_open builtin.

    verse_open downloads, verifies and unpacks the verse, then launches its
    entry point in the background itself. The temporary wrapper only reports
    success (1) or failure (0) so callers such as file managers and protocol
    handlers see a meaningful exit status.
    """
    with tempfile.TemporaryDirectory(prefix='inim-verse-') as td:
        script = Path(td) / 'open.im'
        text = str(uri).replace('\\', '\\\\').replace('"', '\\"')
        script.write_text(f'say(verse_open("{text}"))\n', encoding='utf-8')
        proc = subprocess.run(
            [engine, str(script)],
            stdout=subprocess.PIPE,
            stderr=None,
            text=True,
            encoding='utf-8',
            errors='replace',
        )
        lines = [line.strip() for line in (proc.stdout or '').splitlines()]
        if proc.returncode == 0 and '1' in lines:
            return 0
        return proc.returncode or 1


def run_command(args):
    """Handle ``inim run`` for both package projects and direct files."""
    engine = resolve_engine(args.engine)
    direct = bool(args.args) and args.path == '.' and _looks_like_target(args.args[0])
    if direct:
        target = args.args[0]
        if target.startswith('verse://'):
            code = open_verse(engine, target)
        elif target.startswith('infiverse://'):
            raise SystemExit('inim: this engine supports verse:// URLs, not infiverse://')
        elif target.lower().endswith('.vverse'):
            p = Path(target).expanduser().resolve()
            if not p.is_file():
                raise SystemExit(f'inim: verse package not found: {p}')
            code = open_verse(engine, 'verse://local/' + p.as_posix())
        else:
            code = run_file(engine, target, args.args[1:])
        if code:
            raise SystemExit(code)
        return 0
    root = Path(args.path).resolve()
    manifest = root / 'manifest.json'
    if not manifest.is_file():
        raise SystemExit(f'inim: missing {manifest}')
    try:
        m = json.loads(manifest.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f'inim: invalid manifest: {exc}') from exc
    entry = (root / str(m.get('entry', ''))).resolve()
    if root not in entry.parents and entry != root:
        raise SystemExit('inim: entry escapes project root')
    if not entry.is_file():
        raise SystemExit(f'inim: entry not found: {entry}')
    code = subprocess.call([engine, str(entry), *args.args])
    if code:
        raise SystemExit(code)
    return 0


def cmd_compile(args):
    engine = resolve_engine(args.engine)
    inp = Path(args.input).expanduser()
    if not inp.is_file():
        raise SystemExit(f'inim: script not found: {inp}')
    cmd = [engine]
    if args.opt is not None:
        cmd.append(f'-O{args.opt}')
    cmd += ['compile', str(inp)]
    if args.output:
        cmd.append(args.output)
    if args.desugar:
        cmd.append('--desugar')
    if args.show_markers:
        cmd.append('--show-markers')
    if args.lang:
        cmd += ['--lang', args.lang]
    code = subprocess.call(cmd)
    if code:
        raise SystemExit(code)
    return 0


def cmd_open(args):
    engine = resolve_engine(args.engine)
    target = args.target
    if target.startswith('verse://'):
        code = open_verse(engine, target)
    elif target.startswith('infiverse://'):
        raise SystemExit('inim: this engine supports verse:// URLs, not infiverse://')
    elif target.startswith('file://'):
        from urllib.parse import unquote, urlparse
        target = unquote(urlparse(target).path)
        code = _open_path(engine, target)
    elif target.lower().endswith('.vverse'):
        p = Path(target).expanduser().resolve()
        if not p.is_file():
            raise SystemExit(f'inim: verse package not found: {p}')
        code = open_verse(engine, 'verse://local/' + p.as_posix())
    else:
        code = _open_path(engine, target)
    if code:
        raise SystemExit(code)
    return 0


def _open_path(engine, target):
    p = Path(target).expanduser().resolve()
    if p.is_dir():
        raise SystemExit(f'inim: {p} is a directory; use "inim files {p}"')
    if not p.exists():
        raise SystemExit(f'inim: file not found: {p}')
    return run_file(engine, p)


def _file_kind(p):
    if p.suffix.lower() == '.vverse':
        return 'verse'
    if p.suffix.lower() == '.im':
        return 'source'
    if p.suffix.lower() == '.inim':
        return 'package' if zipfile.is_zipfile(p) else 'bytecode'
    return 'other'


def cmd_files(args):
    base = Path(args.path).expanduser().resolve()
    if not base.exists():
        raise SystemExit(f'inim: path not found: {base}')
    skip = {'.git', '.inim-cache', 'build', 'node_modules', '__pycache__'}
    rows = []
    if base.is_file():
        candidates = [base]
    else:
        def walk(directory):
            for child in sorted(directory.iterdir(), key=lambda x: x.name.lower()):
                if child.is_dir():
                    if args.all or child.name not in skip:
                        yield from walk(child)
                elif child.is_file():
                    yield child
        candidates = list(walk(base))
    for p in candidates:
        if p.suffix.lower() not in ('.im', '.inim', '.vverse'):
            continue
        rows.append({'path': str(p), 'kind': _file_kind(p), 'size': p.stat().st_size})
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"{row['kind']}\t{row['size']}\t{row['path']}")
    return 0


def cmd_env(args):
    engine = resolve_engine(args.engine)
    root = repo_root()
    print(f'INIMERSE_EXE={engine}')
    print(f'INIMERSE_HOME={_engine_home(engine)}')
    print(f'INIM_PYTHON={sys.executable}')
    print(f'INIM_TOOL={root / "tools" / "inim.py"}')
    print(f'INIM_REPO={root}')
    return 0


def cmd_install_shell(args):
    platform = args.platform
    if platform == 'auto':
        platform = 'windows' if os.name == 'nt' else 'linux'
    engine = resolve_engine(args.engine)
    if platform == 'linux':
        return install_linux(engine, args)
    if platform == 'windows':
        return install_windows(engine, args)
    raise SystemExit(f'inim: unsupported platform: {platform}')


def _upsert_block(path, block, remove=False):
    """Add/replace or remove our managed block in a shell rc file."""
    old = path.read_text(encoding='utf-8') if path.exists() else ''
    start = old.find(MARK_START)
    end = old.find(MARK_END, start) if start >= 0 else -1
    if remove:
        if start < 0 or end < 0:
            return False
        tail = end + len(MARK_END)
        new = (old[:start].rstrip('\n') + '\n' + old[tail:].lstrip('\n')).strip('\n')
        new = new + '\n' if new else ''
    elif start >= 0 and end >= 0:
        tail = end + len(MARK_END)
        new = old[:start] + block + old[tail:].lstrip('\n')
    else:
        new = old.rstrip('\n')
        if new:
            new += '\n\n'
        new += block
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding='utf-8')
    return True


def _desktop_quote(value):
    value = str(value).replace('\\', '\\\\').replace('"', '\\"')
    value = value.replace('$', '\\$').replace('`', '\\`')
    return '"' + value + '"'


def _desktop_entry(name, title, exec_line, mime_types, terminal=True):
    lines = [
        '[Desktop Entry]',
        'Type=Application',
        f'Name={title}',
        f'Exec={exec_line}',
        f'MimeType={";".join(mime_types)};',
        f'Terminal={"true" if terminal else "false"}',
        'NoDisplay=false',
        'Categories=Development;',
    ]
    return '\n'.join(lines) + '\n'


def _write_desktop(dirname, name, content, dry, actions):
    path = dirname / name
    actions.append(f'write {path}')
    if not dry:
        dirname.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')


def _refresh_linux_desktop(data_dir, dry):
    if dry:
        return []
    notes = []
    for exe, arg in (
        ('update-mime-database', str(data_dir / 'mime')),
        ('update-desktop-database', str(data_dir / 'applications')),
    ):
        if shutil.which(exe):
            subprocess.run([exe, arg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if shutil.which('xdg-mime'):
        for mime, desktop in (
            ('application/x-inimerse-source', 'inimerse-run.desktop'),
            ('application/x-inimerse-bytecode', 'inimerse-open-inim.desktop'),
            ('x-scheme-handler/verse', 'inimerse-verse.desktop'),
        ):
            subprocess.run(
                ['xdg-mime', 'default', desktop, mime],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    else:
        notes.append('xdg-mime not found; desktop files installed, default associations not refreshed')
    return notes


def _linux_paths():
    home = Path.home()
    config = Path(os.environ.get('XDG_CONFIG_HOME') or (home / '.config'))
    data = Path(os.environ.get('XDG_DATA_HOME') or (home / '.local' / 'share'))
    return home, config, data


def install_linux(engine, args):
    home, config, data = _linux_paths()
    bin_dir = Path(args.bin_dir).expanduser().resolve() if args.bin_dir else home / '.local' / 'bin'
    env_file = config / 'inim' / 'inim.env'
    wrapper = bin_dir / 'inim'
    apps = data / 'applications'
    mime_dir = data / 'mime' / 'packages'
    actions = []
    dry = bool(args.dry_run)
    if args.uninstall:
        for path in (
            wrapper,
            env_file,
            apps / 'inimerse-run.desktop',
            apps / 'inimerse-compile.desktop',
            apps / 'inimerse-open-inim.desktop',
            apps / 'inimerse-verse.desktop',
            mime_dir / 'inimerse.xml',
        ):
            actions.append(f'remove {path}')
            if not dry:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
        for rc in (home / '.bashrc', home / '.zshrc', home / '.profile'):
            actions.append(f'remove managed block from {rc}')
            if not dry and rc.exists():
                _upsert_block(rc, '', remove=True)
        if not dry:
            for path in (
                apps / 'inimerse-run.desktop',
                apps / 'inimerse-compile.desktop',
                apps / 'inimerse-open-inim.desktop',
                apps / 'inimerse-verse.desktop',
                mime_dir / 'inimerse.xml',
            ):
                pass
            _refresh_linux_desktop(data, dry)
        if dry:
            print('\n'.join(f'[dry-run] {a}' for a in actions))
        else:
            print(f'inim: removed shell integration for {home}')
        return 0
    action_lines = []
    env_text = (
        '# Managed by "inim install-shell"\n'
        f'export INIMERSE_EXE={shlex.quote(engine)}\n'
        'case ":$PATH:" in\n'
        f'  *:{shlex.quote(str(bin_dir))}:*) ;;\n'
        f'  *) export PATH={shlex.quote(str(bin_dir))}:"$PATH" ;;\n'
        'esac\n'
    )
    wrapper_text = (
        '#!/bin/sh\n'
        f'exec {shlex.quote(str(Path(sys.executable).resolve()))} '
        f'{shlex.quote(str(repo_root() / "tools" / "inim.py"))} "$@"\n'
    )
    block = (
        f'{MARK_START}\n'
        f'[ -f {shlex.quote(str(env_file))} ] && . {shlex.quote(str(env_file))}\n'
        f'{MARK_END}\n'
    )
    action_lines.append(f'write {env_file}')
    action_lines.append(f'write {wrapper} (executable)')
    action_lines.append(f'add managed block to shell rc files')
    for path in (apps / 'inimerse-run.desktop', apps / 'inimerse-compile.desktop',
                 apps / 'inimerse-open-inim.desktop', apps / 'inimerse-verse.desktop',
                 mime_dir / 'inimerse.xml'):
        action_lines.append(f'write {path}')
    action_lines.append('refresh MIME/desktop associations')
    if dry:
        print('\n'.join(f'[dry-run] {a}' for a in action_lines))
        return 0
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(env_text, encoding='utf-8')
    bin_dir.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(wrapper_text, encoding='utf-8')
    wrapper.chmod(0o755)
    for rc in (home / '.bashrc', home / '.zshrc', home / '.profile'):
        if rc.exists() or rc.name == '.bashrc':
            _upsert_block(rc, block)
    exec_prefix = _desktop_quote(str(wrapper))
    _write_desktop(apps, 'inimerse-run.desktop', _desktop_entry(
        'inimerse-run.desktop', 'Inimerse Interpret Run (.im)',
        f'{exec_prefix} run %f', ['application/x-inimerse-source']), dry, actions)
    _write_desktop(apps, 'inimerse-compile.desktop', _desktop_entry(
        'inimerse-compile.desktop', 'Inimerse Compile to .inim',
        f'{exec_prefix} compile %f', ['application/x-inimerse-source']), dry, actions)
    _write_desktop(apps, 'inimerse-open-inim.desktop', _desktop_entry(
        'inimerse-open-inim.desktop', 'Inimerse Open .inim',
        f'{exec_prefix} open %f', ['application/x-inimerse-bytecode']), dry, actions)
    _write_desktop(apps, 'inimerse-verse.desktop', _desktop_entry(
        'inimerse-verse.desktop', 'Inimerse Open verse://',
        f'{exec_prefix} open %u', ['x-scheme-handler/verse'], terminal=False), dry, actions)
    mime_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-inimerse-source">
    <comment>Inimerse source</comment>
    <glob pattern="*.im"/>
  </mime-type>
  <mime-type type="application/x-inimerse-bytecode">
    <comment>Inimerse bytecode or package</comment>
    <glob pattern="*.inim"/>
  </mime-type>
</mime-info>
'''
    _write_desktop(mime_dir, 'inimerse.xml', mime_xml, dry, actions)
    notes = _refresh_linux_desktop(data, dry)
    print(f'inim: installed shell integration for {home}')
    print(f'  engine: {engine}')
    print(f'  wrapper: {wrapper}')
    print(f'  env: {env_file}')
    for note in notes:
        print(f'  note: {note}')
    return 0


def _win_registry_plan(engine, repo, uninstall):
    script = repo / 'tools' / 'inim.py'
    py = str(Path(sys.executable).resolve())
    cmd_prefix = f'"{py}" "{script}"'
    plan = []
    classes = r'Software\Classes'
    if uninstall:
        plan.append(('delete_key', classes + r'\SystemFileAssociations\.im\shell\InimerseRun'))
        plan.append(('delete_key', classes + r'\SystemFileAssociations\.im\shell\InimerseCompile'))
        plan.append(('delete_key', classes + r'\SystemFileAssociations\.inim\shell\InimerseOpen'))
        plan.append(('delete_key_if', classes + r'\verse', None))
        plan.append(('delete_key_if', classes + r'\Inimerse.im', classes + r'\.im'))
        plan.append(('delete_env', 'INIMERSE_EXE', None))
        plan.append(('remove_path_entry', None))
    else:
        base = classes + r'\SystemFileAssociations'
        plan.append(('set_default', base + r'\.im\shell\InimerseRun', '用 Inimerse 解释运行'))
        plan.append(('set_default', base + r'\.im\shell\InimerseRun\command',
                     f'{cmd_prefix} run "%1"'))
        plan.append(('set_default', base + r'\.im\shell\InimerseCompile', '用 Inimerse 编译为 .inim'))
        plan.append(('set_default', base + r'\.im\shell\InimerseCompile\command',
                     f'{cmd_prefix} compile "%1"'))
        plan.append(('set_default', base + r'\.inim\shell\InimerseOpen', '用 Inimerse 打开'))
        plan.append(('set_default', base + r'\.inim\shell\InimerseOpen\command',
                     f'{cmd_prefix} open "%1"'))
        plan.append(('set_default', classes + r'\verse', 'URL:Inimerse Verse Protocol'))
        plan.append(('set_value', classes + r'\verse', 'URL Protocol', ''))
        plan.append(('set_default', classes + r'\verse\shell\open\command',
                     f'{cmd_prefix} open "%1"'))
        plan.append(('set_default', classes + r'\.im', 'Inimerse.im'))
        plan.append(('set_default', classes + r'\Inimerse.im', 'Inimerse source'))
        plan.append(('set_default', classes + r'\Inimerse.im\shell\open\command',
                     f'{cmd_prefix} open "%1"'))
        plan.append(('set_env', 'INIMERSE_EXE', str(engine)))
        plan.append(('add_path_entry', None))
    return plan


def _win_app_dir():
    local = os.environ.get('LOCALAPPDATA')
    return Path(local) / 'Inimerse' if local else Path.home() / 'AppData' / 'Local' / 'Inimerse'


def _win_reg_delete_tree(root, path):
    import winreg
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    sub = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _win_reg_delete_tree(root, path + '\\' + sub)
        winreg.DeleteKey(root, path)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _win_set_default(root, path, value):
    import winreg
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, value)


def _win_set_value(root, path, name, value):
    import winreg
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def _win_get_default(root, path):
    import winreg
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, '')
            return value
    except OSError:
        return None


def _win_env_get(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0, winreg.KEY_READ) as key:
            value, kind = winreg.QueryValueEx(key, name)
            return value, kind
    except OSError:
        return None, None


def _win_env_set(name, value, kind=None):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        if kind is None:
            kind = winreg.REG_SZ
        winreg.SetValueEx(key, name, 0, kind, value)


def _win_env_delete(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except OSError:
        pass


def install_windows(engine, args):
    root = repo_root()
    dry = bool(args.dry_run)
    uninstall = bool(args.uninstall)
    py = str(Path(sys.executable).resolve())
    script = root / 'tools' / 'inim.py'
    app_dir = _win_app_dir()
    shim = app_dir / 'inim.cmd'
    plan = _win_registry_plan(engine, root, uninstall)
    if dry:
        for op in plan:
            if op[0] == 'set_default':
                print(f'[dry-run] set HKCU\\{op[1]} default = {op[2]}')
            elif op[0] == 'set_value':
                print(f'[dry-run] set HKCU\\{op[1]}\\{op[2]} = {op[3]}')
            elif op[0] == 'set_env':
                print(f'[dry-run] set HKCU\\Environment\\{op[1]} = {op[2]}')
            elif op[0] == 'add_path_entry':
                print(f'[dry-run] add {app_dir} to HKCU\\Environment\\PATH')
                print(f'[dry-run] write {shim}')
            elif op[0] == 'delete_key':
                print(f'[dry-run] delete HKCU\\{op[1]}')
            elif op[0] == 'delete_key_if':
                print(f'[dry-run] delete HKCU\\{op[1]} if it points to Inimerse')
            elif op[0] == 'delete_env':
                print('[dry-run] delete HKCU\\Environment\\INIMERSE_EXE if it points to Inimerse')
            elif op[0] == 'remove_path_entry':
                print(f'[dry-run] remove {app_dir} from HKCU\\Environment\\PATH')
                print(f'[dry-run] remove {shim}')
        return 0
    if os.name != 'nt':
        raise SystemExit('inim: Windows shell integration must be run on Windows '
                         '(use --dry-run to inspect it elsewhere)')
    import winreg
    hkcu = winreg.HKEY_CURRENT_USER
    if uninstall:
        for op in plan:
            if op[0] == 'delete_key':
                _win_reg_delete_tree(hkcu, op[1])
            elif op[0] == 'delete_key_if':
                target = op[1]
                if target.endswith('Inimerse.im'):
                    if _win_get_default(hkcu, op[2]) != 'Inimerse.im':
                        continue
                elif target.endswith('\\verse'):
                    command = _win_get_default(hkcu, target + r'\shell\open\command') or ''
                    if 'inim.py' not in command:
                        continue
                _win_reg_delete_tree(hkcu, target)
            elif op[0] == 'delete_env':
                value, _ = _win_env_get('INIMERSE_EXE')
                if value and Path(value).resolve() == Path(engine).resolve():
                    _win_env_delete('INIMERSE_EXE')
            elif op[0] == 'remove_path_entry':
                value, kind = _win_env_get('PATH')
                if value:
                    parts = [p for p in value.split(os.pathsep) if p]
                    parts = [p for p in parts if Path(p).expanduser().resolve() != app_dir.resolve()]
                    _win_env_set('PATH', ';'.join(parts), kind or winreg.REG_EXPAND_SZ)
                try:
                    shim.unlink()
                except FileNotFoundError:
                    pass
                try:
                    app_dir.rmdir()
                except OSError:
                    pass
        print('inim: removed Windows shell integration')
        return 0
    for op in plan:
        if op[0] == 'set_default':
            _win_set_default(hkcu, op[1], op[2])
        elif op[0] == 'set_value':
            _win_set_value(hkcu, op[1], op[2], op[3])
        elif op[0] == 'set_env':
            _win_env_set(op[1], op[2], winreg.REG_SZ)
        elif op[0] == 'add_path_entry':
            value, kind = _win_env_get('PATH')
            parts = [p for p in (value or '').split(os.pathsep) if p]
            if not any(Path(p).expanduser().resolve() == app_dir.resolve() for p in parts):
                parts.append(str(app_dir))
            _win_env_set('PATH', ';'.join(parts), kind or winreg.REG_EXPAND_SZ)
            app_dir.mkdir(parents=True, exist_ok=True)
            shim.write_text(f'@echo off\r\n"{py}" "{script}" %*\r\n', encoding='utf-8')
    print('inim: installed Windows context menus, verse:// handler and INIMERSE_EXE')
    print(f'  engine: {engine}')
    print(f'  shim: {shim}')
    return 0
