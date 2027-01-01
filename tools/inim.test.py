import functools, http.server, json, os, subprocess, sys, tempfile, threading, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = [sys.executable, str(HERE / 'inim.py')]

def run(*args):
    return subprocess.run(CLI + list(args), check=True, capture_output=True, text=True, encoding="utf-8", errors="replace")

def main():
    with tempfile.TemporaryDirectory(prefix='inim-test-') as td:
        root = Path(td) / 'app'; run('init', str(root), '--name', 'demo/app')
        (root / 'src' / 'main.im').write_text('say("ok")\n', encoding='utf-8')
        pkg = Path(td) / 'demo.inim'; run('pack', str(root), '-o', str(pkg))
        dep_root = Path(td) / 'dep'; run('init', str(dep_root), '--name', 'other/lib')
        dep_pkg = Path(td) / 'other.inim'; run('pack', str(dep_root), '-o', str(dep_pkg))
        run('add', '--package', str(dep_pkg), '-p', str(root))
        target = Path(td) / 'target'; target.mkdir(); run('install', str(pkg), '-t', str(target))
        lock = json.loads((target / 'lock.json').read_text(encoding='utf-8'))
        if not (lock['packages']['demo/app']['version'] == '0.1.0'): raise AssertionError
        if not ((target / '.inim-cache' / 'demo' / 'app' / '0.1.0' / 'src' / 'main.im').is_file()): raise AssertionError
        run('install', '-t', str(root))
        if not ((root / '.inim-cache' / 'other' / 'lib' / '0.1.0').is_dir()): raise AssertionError
        dep_spec = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))['dependencies']['other/lib']
        if not (dep_spec['sha256']): raise AssertionError
        run('add', 'other/lib', '>=0.1.0 <1.0.0', '-p', str(root))
        run('doctor', str(root))
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
        if not (manifest['dependencies']['other/lib'] == '>=0.1.0 <1.0.0'): raise AssertionError
        (root / 'manifest.json').write_text(json.dumps({**manifest, 'version': 'bad'}, indent=2), encoding='utf-8')
        if not (subprocess.run(CLI + ['pack', str(root), '-o', str(Path(td) / 'bad.inim')]).returncode != 0): raise AssertionError
        (root / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        run('publish', '-p', str(dep_root), '-o', str(Path(td) / 'dist'))
        run('publish', '-p', str(root), '-o', str(Path(td) / 'dist'))
        index = json.loads((Path(td) / 'dist' / 'index.json').read_text(encoding='utf-8'))
        if not (index['packages']['demo/app']['0.1.0']['file'].endswith('.inim')): raise AssertionError
        run('verify', str(Path(td) / 'dist'))
        key = Path(td) / 'registry-key.pem'
        public = Path(td) / 'registry-key.pub.pem'
        run('keygen', '-o', str(key), '--public-output', str(public))
        signed_dist = Path(td) / 'signed-dist'
        run('publish', '-p', str(dep_root), '-o', str(signed_dist), '--signing-key', str(key))
        run('publish', '-p', str(root), '-o', str(signed_dist), '--signing-key', str(key))
        signed_index = json.loads((signed_dist / 'index.json').read_text(encoding='utf-8'))
        signed_item = signed_index['packages']['demo/app']['0.1.0']
        if not (signed_item['signature']['algorithm'] == 'ed25519'): raise AssertionError
        if not (signed_index['signature']['algorithm'] == 'ed25519'): raise AssertionError
        run('verify', str(signed_dist), '--require-signature', '--trusted-key', str(public))
        run('update', '-p', str(root), '-r', str(signed_dist),
            '--require-signature', '--trusted-key', str(public))
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(signed_dist))
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run('update', '-p', str(root), '-r',
                f'http://127.0.0.1:{server.server_port}',
                '--require-signature', '--trusted-key', str(public))
            remote_index = json.loads((signed_dist / 'index.json').read_text(encoding='utf-8'))
            remote_index['packages']['other/lib']['0.1.0']['file'] = '../outside.inim'
            remote_index.pop('signature', None)
            (signed_dist / 'index.json').write_text(json.dumps(remote_index), encoding='utf-8')
            escaped = subprocess.run(
                CLI + ['update', '-p', str(root), '-r',
                       f'http://127.0.0.1:{server.server_port}'],
                capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
            if not (escaped.returncode != 0): raise AssertionError
            if not ('package URL escapes registry' in escaped.stderr): raise AssertionError
            remote_index['packages']['other/lib']['0.1.0']['file'] = '%2e%2e/outside.inim'
            (signed_dist / 'index.json').write_text(json.dumps(remote_index), encoding='utf-8')
            encoded_escape = subprocess.run(
                CLI + ['update', '-p', str(root), '-r',
                       f'http://127.0.0.1:{server.server_port}'],
                capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
            if not (encoded_escape.returncode != 0): raise AssertionError
            if not ('package URL escapes registry' in encoded_escape.stderr): raise AssertionError
        finally:
            (signed_dist / 'index.json').write_text(json.dumps(signed_index), encoding='utf-8')
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        # The remote archive is content-addressed in the project cache, so
        # dependency installation remains reproducible after the registry is
        # unavailable.
        run('install', '-t', str(root), '--offline')
        cached_archives = list((root / '.inim-cache' / 'archives').glob('*.inim'))
        if not (cached_archives): raise AssertionError
        other_key = Path(td) / 'other-key.pem'
        other_public = Path(td) / 'other-key.pub.pem'
        run('keygen', '-o', str(other_key), '--public-output', str(other_public))
        if not (subprocess.run(
            CLI + ['verify', str(signed_dist), '--require-signature', '--trusted-key', str(other_public)],
            capture_output=True, text=True, encoding="utf-8", errors="replace"
        ).returncode != 0): raise AssertionError
        signed_item['signature']['signature'] = 'A' * 88
        (signed_dist / 'index.json').write_text(json.dumps(signed_index), encoding='utf-8')
        if not (subprocess.run(CLI + ['verify', str(signed_dist)]).returncode != 0): raise AssertionError
        run('update', '-p', str(root), '-r', str(Path(td) / 'dist'))
        prev_engine = os.environ.get('INIMERSE_ENGINE_VERSION'); os.environ['INIMERSE_ENGINE_VERSION'] = '0.3.0'
        if not (subprocess.run(CLI + ['install', str(dep_pkg), '-t', str(target)]).returncode != 0): raise AssertionError
        if prev_engine is None: os.environ.pop('INIMERSE_ENGINE_VERSION', None)
        else: os.environ['INIMERSE_ENGINE_VERSION'] = prev_engine
        (Path(td) / 'dist' / index['packages']['demo/app']['0.1.0']['file']).write_bytes(b'tampered')
        if not (subprocess.run(CLI + ['verify', str(Path(td) / 'dist')]).returncode != 0): raise AssertionError
        malicious_index = {'index_version': 1, 'packages': {'evil': {'1.0.0': {'file': '../outside.inim', 'sha256': '0' * 64}}}}
        (Path(td) / 'dist' / 'index.json').write_text(json.dumps(malicious_index), encoding='utf-8')
        if not (subprocess.run(CLI + ['verify', str(Path(td) / 'dist')]).returncode != 0): raise AssertionError
        run('remove', 'demo/app', '-p', str(target))
        if not (not (target / '.inim-cache' / 'demo' / 'app' / '0.1.0').exists()): raise AssertionError
        bad = Path(td) / 'bad.inim'
        with zipfile.ZipFile(bad, 'w') as z:
            z.writestr('manifest.json', '{"name":"bad","version":"1.0.0"}')
            z.writestr('../escape.txt', 'no')
        if not (subprocess.run(CLI + ['install', str(bad), '-t', str(target)]).returncode != 0): raise AssertionError
        bad_name = Path(td) / 'bad-name.inim'
        with zipfile.ZipFile(bad_name, 'w') as z:
            z.writestr('manifest.json', '{"name":"../escape","version":"1.0.0"}')
        if not (subprocess.run(CLI + ['install', str(bad_name), '-t', str(target)]).returncode != 0): raise AssertionError
        hi = Path(td) / 'hi.im'
        hi.write_text('say("hi")\n', encoding='utf-8')
        fake = Path(td) / ('fake-engine.cmd' if os.name == 'nt' else 'fake-engine')
        if os.name == 'nt':
            fake.write_text('@echo off\r\necho ARGS:%*\r\necho 1\r\n', encoding='utf-8')
        else:
            fake.write_text(
                '#!/bin/sh\n'
                'echo "ARGS:$*"\n'
                'echo 1\n',
                encoding='utf-8',
            )
            fake.chmod(0o755)
        if os.name != 'nt':
            got = run('run', str(hi), '--engine', str(fake))
            if f'ARGS:{hi}' not in got.stdout: raise AssertionError
            got = run(
                'compile', str(hi), str(Path(td) / 'hi.inim'),
                '--engine', str(fake), '-O1', '--desugar',
                '--show-markers', '--lang', 'en',
            )
            if not ('-O1' in got.stdout and 'compile' in got.stdout
                    and '--desugar' in got.stdout and '--show-markers' in got.stdout
                    and '--lang en' in got.stdout): raise AssertionError
            got = run('open', 'verse://hub:1/v', '--engine', str(fake))
            if got.returncode != 0: raise AssertionError
            got = run('run', str(pkg), '--engine', str(fake))
            if not (str(Path(td) / 'src' / 'main.im').endswith('src/main.im')
                    or 'src' in got.stdout): raise AssertionError
            got = run('run', '-p', str(root), '--engine', str(fake))
            if 'src' not in got.stdout: raise AssertionError
        got = run('files', str(td), '--json')
        rows = json.loads(got.stdout)
        kinds = {Path(r['path']).name: r['kind'] for r in rows}
        if kinds.get('hi.im') != 'source' or kinds.get('demo.inim') != 'package':
            raise AssertionError(kinds)
        got = run('env', '--engine', str(fake))
        if f'INIMERSE_EXE={fake.resolve()}' not in got.stdout: raise AssertionError
        missing = subprocess.run(CLI + ['run', str(hi), '--engine', str(Path(td) / 'nope')],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace")
        if missing.returncode == 0 or 'engine not found' not in missing.stderr:
            raise AssertionError('bad engine should be rejected')
        got = run('install-shell', '--platform', 'windows', '--engine', str(fake), '--dry-run')
        if 'HKCU\\Software\\Classes' not in got.stdout or 'HKCU\\Environment' not in got.stdout:
            raise AssertionError(got.stdout)
        if os.name != 'nt':
            home = Path(td) / 'home'; home.mkdir()
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_DATA_HOME=str(home / '.local' / 'share'))
            subprocess.run(CLI + ['install-shell', '--platform', 'linux', '--engine', str(fake)],
                           env=env, check=True, capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
            if not (home / '.local' / 'bin' / 'inim').is_file(): raise AssertionError
            if not (home / '.bashrc').read_text(encoding='utf-8').count('# >>> inim shell setup >>>'):
                raise AssertionError
            subprocess.run(CLI + ['install-shell', '--platform', 'linux', '--engine', str(fake), '--uninstall'],
                           env=env, check=True, capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
            if (home / '.local' / 'bin' / 'inim').exists(): raise AssertionError
            if '# >>> inim shell setup >>>' in (home / '.bashrc').read_text(encoding='utf-8'):
                raise AssertionError
    print('inim tests: ok')

if __name__ == '__main__': main()
