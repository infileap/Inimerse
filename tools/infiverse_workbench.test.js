'use strict';
/*
 * Infiverse workbench: recursive explorer, CodeMirror editor, save/run,
 * startup-argv file open and second-instance event.
 *
 * DOM required: jsdom, like tools/infiverse_panels.test.js, this suite
 * self-skips with an explicit message when jsdom is absent.  It loads the real
 * vendored CodeMirror bundle and the real app.js, with a recording IPC stub.
 * A pass proves the frontend contract and the backend shape it expects; it
 * does NOT prove the Tauri window/shell works (that needs webkit2gtk and is
 * reported as unverified in the upgrade report).
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const UI_DIR = path.resolve(__dirname, '..', 'Infiverse_standard', 'src', 'ui');
const INDEX = path.join(UI_DIR, 'index.html');
const APP_JS = path.join(UI_DIR, 'app.js');
const BUNDLE = path.join(UI_DIR, 'vendor', 'codemirror.bundle.js');
const LICENSES = path.join(UI_DIR, 'vendor', 'THIRD_PARTY_LICENSES.md');

let JSDOM;
try {
  ({ JSDOM } = require('jsdom'));
} catch {
  console.log('infiverse workbench test skipped (jsdom not installed -- npm i jsdom)');
  process.exit(0);
}

const html = fs.readFileSync(INDEX, 'utf8');
const appJs = fs.readFileSync(APP_JS, 'utf8');
const bundleJs = fs.readFileSync(BUNDLE, 'utf8');

const TREE = [{
  name: 'projects', path: '/tmp/workbench/projects', kind: 'dir', children: [{
    name: 'demo', path: '/tmp/workbench/projects/demo', kind: 'dir', children: [
      { name: 'main.im', path: '/tmp/workbench/projects/demo/main.im', kind: 'file', ext: 'im', declares: [{ key: 'speed', val: 1, unit: 'x' }] },
      { name: 'notes.md', path: '/tmp/workbench/projects/demo/notes.md', kind: 'file', ext: 'md', declares: [] },
    ],
  }],
}, {
  name: 'plugins', path: '/tmp/workbench/plugins', kind: 'dir', children: [
    { name: 'sample.im', path: '/tmp/workbench/plugins/sample.im', kind: 'file', ext: 'im', declares: [] },
  ],
}];

const CONTENTS = {
  '/tmp/workbench/projects/demo/main.im': 'fn main() {\n  say("hi")\n}\n',
  '/tmp/workbench/projects/demo/notes.md': '# notes\n',
  '/tmp/workbench/plugins/sample.im': 'fn sample() {}\n',
  '/tmp/external/event.im': '# from event\n',
  '/tmp/external/argv.im': '# from argv\n',
};

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function makeDom(options) {
  const opts = options || {};
  const calls = [];
  const listeners = {};
  const bodies = html.replace(/<script\s+src="[^"]+"><\/script>/g, '');
  const dom = new JSDOM(bodies, {
    runScripts: 'dangerously',
    url: 'http://127.0.0.1/',
    pretendToBeVisual: true,
    beforeParse(win) {
      // jsdom has no layout engine; CodeMirror asks for rects while measuring.
      win.Range.prototype.getClientRects = () => [];
      win.Range.prototype.getBoundingClientRect = () => ({ left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 });
      win.Element.prototype.getClientRects = () => [];
      win.Element.prototype.getBoundingClientRect = () => ({ left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 });
      const runState = { takes: opts.startupFiles ? [opts.startupFiles.slice()] : [] };
      win.__TAURI__ = {
        event: {
          listen(name, cb) { listeners[name] = cb; return Promise.resolve(() => {}); },
        },
        core: {
          invoke(cmd, args) {
            calls.push({ cmd, args });
            if (cmd === 'get_identity') return Promise.resolve({ name: 'Infiverse 用户', uid: 'UID-0001' });
            if (cmd === 'get_local_ip') return Promise.resolve(['192.168.1.100']);
            if (cmd === 'get_public_ip') return Promise.resolve('203.0.113.7');
            if (cmd === 'get_engine_info') return Promise.resolve({ path: '/usr/bin/inimerse', version: 'v0.9.2', status: '正常' });
            if (cmd === 'get_qr_svg') return Promise.resolve('<svg></svg>');
            if (cmd === 'get_achievements') return Promise.resolve([]);
            if (cmd === 'tool_files') return Promise.resolve([]);
            if (cmd === 'list_projects') return Promise.resolve([]);
            if (cmd === 'list_downloads') return Promise.resolve([]);
            if (cmd === 'plugins_list') return Promise.resolve([]);
            if (cmd === 'workbench_take_open_files') return Promise.resolve(runState.takes.length ? runState.takes.shift() : []);
            if (cmd === 'workbench_root') return Promise.resolve('/tmp/workbench');
            if (cmd === 'workbench_tree') return Promise.resolve({ ok: true, root: '/tmp/workbench', tree: TREE });
            if (cmd === 'workbench_load') return Promise.resolve([]);
            if (cmd === 'workbench_icon') {
              if (/^[a-z0-9_-]+$/.test(args && args.name)) return Promise.resolve({ ok: true, name: args.name, svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M0 0h16v16H0z"/></svg>' });
              return Promise.resolve({ ok: false });
            }
            if (cmd === 'workbench_read') return Promise.resolve({ ok: true, content: CONTENTS[args && args.file] || '' });
            if (cmd === 'workbench_save') return Promise.resolve({ ok: true });
            if (cmd === 'workbench_check') return Promise.resolve({ ok: true, diagnostics: [{ file: args && args.file, line: 2, column: 1, message: '示例错误' }] });
            if (cmd === 'workbench_run') return Promise.resolve({ ok: true, stdout: 'hello\n', stderr: '' });
            if (cmd === 'workbench_stop') return Promise.resolve({ ok: true });
            if (cmd === 'workbench_create_project') return Promise.resolve({ ok: true });
            if (cmd === 'ai_chat') return Promise.resolve('fn main() {}\n');
            return Promise.resolve(null);
          },
        },
      };
      win.__wbTest = { calls, listeners };
    },
  });
  return { dom, win: dom.window, calls, listeners, run: () => {
    const s1 = dom.window.document.createElement('script'); s1.textContent = bundleJs; dom.window.document.body.appendChild(s1);
    const s2 = dom.window.document.createElement('script'); s2.textContent = appJs; dom.window.document.body.appendChild(s2);
  } };
}

async function main() {
  // Static wiring: the offline editor bundle must ship with the app and load
  // before app.js; nothing may come from a remote CDN.
  assert.match(html, /<script src="vendor\/codemirror\.bundle\.js"><\/script>\s*<script src="app\.js"><\/script>/, 'index.html must load the vendored editor bundle before app.js');
  assert.ok(!/<script[^>]+src="https?:\/\//.test(html), 'index.html must not load scripts from the network');
  assert.ok(bundleJs.length > 100000, 'vendored CodeMirror bundle must be the real build, not a stub');
  assert.ok(fs.existsSync(LICENSES), 'vendor/THIRD_PARTY_LICENSES.md must exist');
  const lic = fs.readFileSync(LICENSES, 'utf8');
  assert.match(lic, /MIT/, 'license file must record the MIT license');
  assert.match(lic, /CodeMirror/, 'license file must name CodeMirror');

  // (1) No startup file: the default module stays home; a second-instance
  //     event opens the requested file in the workbench.
  const ctx = makeDom({ startupFiles: null });
  ctx.run();
  await sleep(80);
  assert.strictEqual(ctx.dom.window.document.querySelector('#view-title').textContent, '主页', 'no startup file must keep the home page');
  assert.strictEqual(ctx.dom.window.InfiverseEditor && ctx.dom.window.InfiverseEditor.version, 'cm6', 'vendored editor must expose InfiverseEditor');
  assert.ok(ctx.listeners['workbench-open-file'], 'app must subscribe to workbench-open-file');
  ctx.listeners['workbench-open-file']({ payload: '/tmp/external/event.im' });
  await sleep(120);
  const doc = ctx.dom.window.document;
  assert.strictEqual(doc.querySelector('#view-title').textContent, '工作台', 'open event must switch to the workbench');
  const extRow = doc.querySelector('#wb-open-external [data-wb-file="/tmp/external/event.im"]');
  assert.ok(extRow, 'opened file must appear in the explorer');
  assert.strictEqual(doc.querySelector('#wb-file-title').textContent, 'event.im', 'opened file name must be shown');
  const host = doc.querySelector('#wb-code');
  assert.ok(host.querySelector('.cm-editor'), 'workbench must mount the CodeMirror editor');
  assert.strictEqual(host.cmView.state.doc.toString(), '# from event\n', 'opened file content must be loaded into the editor');
  assert.match(extRow.querySelector('.wb-icon').getAttribute('src'), /^data:image\/svg\+xml/, 'file type icon must be loaded from the backend svg');

  // (2) Tree rendering, file open, edit, find/replace, save, diagnostics, run.
  //     The second-instance event above already mounted the workbench, so this
  //     reuses that render rather than switching modules again (which would
  //     replace the host node the assertions below hold on to).
  const dirs = [...doc.querySelectorAll('#wb-ide-files [data-wb-dir]')].map((el) => el.dataset.wbDir);
  assert.ok(dirs.includes('/tmp/workbench/projects') && dirs.includes('/tmp/workbench/plugins'), 'recursive tree must include projects and plugins');
  const files = [...doc.querySelectorAll('#wb-ide-files [data-wb-file]')].map((el) => el.dataset.wbFile);
  assert.deepEqual(files.sort(), [
    '/tmp/workbench/plugins/sample.im',
    '/tmp/workbench/projects/demo/main.im',
    '/tmp/workbench/projects/demo/notes.md',
  ].sort(), 'tree must list nested files recursively');
  const mdRow = doc.querySelector('#wb-ide-files [data-wb-file="/tmp/workbench/projects/demo/notes.md"]');
  assert.match(mdRow.querySelector('.wb-icon').getAttribute('src'), /^data:image\/svg\+xml/, 'unknown extension must still get a generic icon');
  const mainRow = doc.querySelector('#wb-ide-files [data-wb-file="/tmp/workbench/projects/demo/main.im"]');
  mainRow.dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true }));
  await sleep(80);
  assert.strictEqual(doc.querySelector('#wb-file-title').textContent, 'main.im');
  assert.strictEqual(doc.querySelector('#wb-save').disabled, false, 'save must be enabled after opening a file');
  assert.strictEqual(doc.querySelector('#wb-run').disabled, false, 'run must be enabled for a .im file');
  assert.match(doc.querySelector('#wb-ide-panel').textContent, /speed/, 'declare params must render for a .im file');
  assert.strictEqual(host.cmView.state.doc.toString(), CONTENTS['/tmp/workbench/projects/demo/main.im']);
  assert.strictEqual(doc.querySelector('#wb-ide-files .wb-file-row.active').dataset.wbFile, '/tmp/workbench/projects/demo/main.im', 'selected row must be highlighted');

  // Edit through CodeMirror's transaction API (the same path typing takes).
  host.cmView.dispatch({ changes: { from: 0, insert: '# edited\n' } });
  await sleep(60);
  const find = doc.querySelector('#wb-find'), replace = doc.querySelector('#wb-replace');
  find.value = 'say'; replace.value = 'print';
  doc.querySelector('#wb-replace-all').dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true }));
  assert.match(host.cmView.state.doc.toString(), /^# edited\nfn main\(\) \{\n  print\("hi"\)/, 'replace all must update the document');
  await sleep(600);
  assert.ok(doc.querySelector('[data-wb-diagnostics]'), 'diagnostics must appear after a debounced check');
  doc.querySelector('#wb-save').dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true }));
  await sleep(60);
  const saves = ctx.calls.filter((c) => c.cmd === 'workbench_save');
  assert.ok(saves.length >= 1, 'save must invoke workbench_save');
  assert.strictEqual(saves[saves.length - 1].args.file, '/tmp/workbench/projects/demo/main.im');
  assert.match(saves[saves.length - 1].args.content, /print\("hi"\)/, 'save must send the edited content');
  assert.ok(!/未保存/.test(doc.querySelector('#wb-state').textContent), 'state must clear after save');

  doc.querySelector('#wb-run').dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true }));
  await sleep(100);
  const runCall = ctx.calls.filter((c) => c.cmd === 'workbench_run').pop();
  assert.ok(runCall, 'run must invoke workbench_run');
  assert.strictEqual(runCall.args.file, '/tmp/workbench/projects/demo/main.im');
  assert.match(doc.querySelector('#wb-output').textContent, /hello/, 'run output must be shown');

  // Markdown is editable but not runnable.
  doc.querySelector('#wb-ide-files [data-wb-file="/tmp/workbench/projects/demo/notes.md"]').dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true }));
  await sleep(60);
  assert.strictEqual(doc.querySelector('#wb-file-title').textContent, 'notes.md');
  assert.strictEqual(doc.querySelector('#wb-run').disabled, true, 'non-.im files must not offer run');
  assert.strictEqual(doc.querySelector('#wb-save').disabled, false, 'non-.im editable files must still be saveable');

  // (3) Startup argv path: no click, no event — the queued file opens itself.
  const ctx2 = makeDom({ startupFiles: ['/tmp/external/argv.im'] });
  ctx2.run();
  await sleep(160);
  const doc2 = ctx2.dom.window.document;
  assert.strictEqual(doc2.querySelector('#view-title').textContent, '工作台', 'startup .im argument must open the workbench');
  assert.strictEqual(doc2.querySelector('#wb-file-title').textContent, 'argv.im', 'startup .im argument must be opened in the editor');
  assert.ok(doc2.querySelector('#wb-code').cmView, 'startup file must mount the editor');
  assert.strictEqual(doc2.querySelector('#wb-code').cmView.state.doc.toString(), '# from argv\n', 'startup file content must load');
  assert.ok(ctx2.calls.some((c) => c.cmd === 'workbench_take_open_files'), 'app must drain the startup queue');

  console.log('infiverse workbench: ok (tree, icons, CodeMirror, edit/save/run, startup argv, second-instance event)');
}

main().catch((err) => { console.error(err); process.exit(1); });
