/* Infiverse 桌面应用 — UI 骨架（B0）
 * 8 模块活动栏 + 一期三屏闭环：主页 → 工作台 → Inimerse 管理
 * Tauri 壳就绪后：window.__invoke = Tauri IPC；当前为本地占位实现
 */
'use strict';

const MODULES = {
  home:     { name: '主页', sub: '账号 · 成就 · 下载' },
  chat:     { name: '聊天', sub: '好友 · 群聊 · AI 好友' },
  browse:   { name: '资源与联机', sub: '项目下载 · 热/冷联机' },
  workbench:{ name: '工作台', sub: '项目 · declare 参数面板' },
  inimerse: { name: 'Inimerse 管理', sub: '引擎 · 一键更新 · 组件化安装' },
  toolbox:  { name: '工具箱', sub: '常用工具' },
  plugins:  { name: '插件库', sub: '插件浏览与安装' },
  settings: { name: '设置', sub: '外观 · 路径 · 关于' },
};

/* ---- 占位数据（后续接 identity_mod / verse / engine） ---- */
const PROFILE = {
  avatar: 'I', name: 'Infiverse 用户', uid: 'UID-0001',
  verse: 'verse://hub/0001', ip: '192.168.1.100', credit: 128,
};
const DOWNLOADS = [
  { name: 'Inimerse 标准版', size: '7.2 MB', time: '2026-08-16', state: '已安装' },
  { name: '桌面应用 B0 骨架', size: '0.6 MB', time: '2026-08-16', state: '最新' },
];
const ACHIEVEMENTS = [
  { icon: '🚀', name: '首次运行', desc: '启动 Inimerse 引擎', done: true },
  { icon: '🧩', name: '模组作者', desc: '通过契约测试 65 项', done: true },
  { icon: '🌐', name: '联机先锋', desc: '完成一次 verse 联机', done: false },
];
const PROJECTS = [
  { name: 'test_im.im', engine: 'v0.9.2', params: [['mem', '64MB'], ['time', '10s'], ['fps', '60']] },
  { name: 'game_demo.im', engine: 'v0.9.2', params: [['mem', '128MB'], ['world', '0']] },
];
const ENGINE = {
  path: 'D:\\inimerse_stable\\inimerse.exe', version: 'v0.9.2 (2026-08-16)', status: '正常',
};
const COMPONENTS = [
  { name: '引擎核心', size: '586 KB', state: '已安装' },
  { name: '标准扩展（GUI/联机）', size: '—', state: '已安装' },
  { name: 'AI 模型（Qwen2.5-7B）', size: '3.7 GB', state: '未安装' },
];

const $ = (s) => document.querySelector(s);

/* ---- Tauri IPC（withGlobalTauri） ---- */
async function invoke(cmd, args) {
  const t = window.__TAURI__;
  if (t && t.core) {
    try {
      const result = await t.core.invoke(cmd, args || {});
      if (cmd === 'workbench_run' && result && Array.isArray(result.diagnostics)) {
        const old = document.querySelector('[data-wb-diagnostics]'); if (old) old.remove();
        if (result.diagnostics.length) {
          const box = document.createElement('pre'); box.dataset.wbDiagnostics = '1'; box.className = 'code wb-diagnostics';
          box.textContent = result.diagnostics.map(d => `${d.file || ''}:${d.line || 1}:${d.column || 1} ${d.message || ''}`).join('\n');
          const out = document.querySelector('#wb-output'); if (out && out.parentElement) out.parentElement.appendChild(box);
        }
      }
      return result;
    }
    catch (e) { console.error('invoke ' + cmd + ' failed:', e); return null; }
  }
  return null; // 浏览器预览模式：返回 null，保持占位数据
}

/* ---- 主页真实数据（B1：identity_mod / 本机 IP / 引擎探测） ---- */
async function loadHomeData() {
  const tauriOk = !!(window.__TAURI__ && window.__TAURI__.core);
  const diag = $('#hp-engine');
  if (diag) diag.textContent = tauriOk ? 'IPC: 已连接（Tauri）' : 'IPC: 未连接（浏览器预览）';
  const [id, ips, eng] = await Promise.all([
    invoke('get_identity'), invoke('get_local_ip'), invoke('get_engine_info'),
  ]);
  if (id) {
    // 主页可能在异步 IPC 返回前被切走（例如启动参数直接打开工作台），此时
    // 这些节点已不在文档里，不能假设它们存在。
    const avatar = $('#hp-avatar'), name = $('#hp-name'), uid = $('#hp-uid'), verse = $('#hp-verse');
    if (avatar) avatar.textContent = (id.name || 'I').slice(0, 1);
    if (name) name.textContent = id.name || PROFILE.name;
    if (uid) uid.textContent = (id.id || PROFILE.uid) + ' · 信用 ' + PROFILE.credit;
    if (verse) verse.textContent = id.verse || PROFILE.verse;
    if (id.bio && uid) uid.textContent += ' — ' + id.bio;
  }
  const ipBox = $('#hp-ip');
  if (ips && ips.length && ipBox) ipBox.textContent = '本机 IP：' + ips.join(', ');
  const pub = await invoke('get_public_ip');
  if (pub && ipBox) ipBox.textContent += ' · 公网 IP：' + pub;
  if (eng && eng.path) {
    const mb = eng.size ? (eng.size / 1048576).toFixed(1) : '?';
    const engBox = $('#hp-engine');
    if (engBox) engBox.textContent = '引擎：' + eng.path + ' (' + mb + ' MB)';
    ENGINE.path = eng.path;
  }
  const qr = await invoke('get_qr_svg', { text: (id && id.verse) || PROFILE.verse });
  const qbox = $('#hp-qr');
  if (qr && qbox) qbox.innerHTML = qr;
  const ach = await invoke('get_achievements');
  const abox = $('#hp-ach');
  if (ach && ach.items && abox) {
    abox.innerHTML = ach.items.map(a => `<div class="step"><span class="dot">${a.done ? '✔' : a.icon}</span><div><b>${a.name}</b><div class="muted">${a.desc}（累计 ${ach.runs} 次）</div></div></div>`).join('');
  }
}

/* ---- 渲染 ---- */
function el(html) { const d = document.createElement('div'); d.innerHTML = html.trim(); return d.firstChild; }

function achBlock() {
  return `<div class="card"><h3>🏅 成就墙</h3><div id="hp-ach">${ACHIEVEMENTS.map(a => `
    <div class="step"><span class="dot">${a.done ? '✔' : a.icon}</span>
    <div><b>${a.name}</b><div class="muted">${a.desc}</div></div></div>`).join('')}</div></div>`;
}
function dlBlock() {
  return `<div class="card"><h3>⬇️ 我的下载</h3><table><tr><th>名称</th><th>大小</th><th>状态</th></tr>
    ${DOWNLOADS.map(d => `<tr><td>${d.name}</td><td>${d.size}</td><td><span class="tag ${d.state === '已安装' ? 'ok' : ''}">${d.state}</span></td></tr>`).join('')}
  </table></div>`;
}
function renderHome() {
  const idCard = `
  <div class="row" style="gap:20px;margin-bottom:18px">
    <div class="avatar" id="hp-avatar">${PROFILE.avatar}</div>
    <div>
      <div style="font-size:20px;font-weight:600" id="hp-name">${PROFILE.name}</div>
      <div class="muted" id="hp-uid">${PROFILE.uid} · 信用 ${PROFILE.credit}</div>
      <div class="muted" id="hp-verse">${PROFILE.verse}</div>
      <div class="muted" id="hp-ip">本机 IP：${PROFILE.ip}</div>
      <div class="muted" id="hp-engine" style="margin-top:6px"></div>
      <div id="hp-qr" style="margin-top:8px"></div>
    </div>
  </div>`;
  const edit = `<div class="card"><h3>✎ 编辑资料</h3><div class="row"><input id="profile-name" placeholder="昵称" style="padding:8px;flex:1"><input id="profile-avatar" placeholder="头像字符" style="padding:8px;width:120px"></div><textarea id="profile-bio" rows="2" placeholder="简介" style="width:100%;padding:8px;margin-top:8px"></textarea><button class="btn primary" id="profile-save" style="margin-top:8px">保存资料</button><span id="profile-msg" class="muted" style="margin-left:8px"></span></div>`;
  if (homeTab === 'achievements') return idCard + achBlock();
  if (homeTab === 'downloads') return idCard + dlBlock();
  return idCard + edit + '<div class="grid">' + achBlock() + dlBlock() + '</div>' +
    `<button class="btn primary" data-go="workbench">进入工作台 →</button>`;
}

function bindProfileEditor() {
  const save = $('#profile-save'); if (!save) return;
  invoke('get_identity').then(id => { if (!id) return; $('#profile-name').value=id.name||''; $('#profile-avatar').value=id.avatar||''; $('#profile-bio').value=id.bio||''; });
  save.addEventListener('click', async () => { const r=await invoke('update_identity',{name:$('#profile-name').value,avatar:$('#profile-avatar').value,bio:$('#profile-bio').value}); const msg=$('#profile-msg'); if(msg) msg.textContent=r&&r.ok?'✅ 已保存':'❌ '+((r&&r.error)||'保存失败'); if(r&&r.ok) loadHomeData(); });
}

function renderWorkbench() {
  return `
  <div class="grid">
    <div class="card"><h3>📁 项目 / 脚本</h3>
      <div id="wb-files"><div class="muted">加载中…</div></div>
    </div>
    <div class="card"><h3>🧮 declare 参数面板</h3>
      <div id="wb-panel"><div class="muted">← 点击左侧文件加载 declare 参数（只显示可变参数）</div></div>
    </div>
  </div>`;
}
async function bindWorkbench() {
  const files = await invoke('workbench_load');
  const list = $('#wb-files');
  const panel = $('#wb-panel');
  if (!list || !panel) return;
  if (!files || !files.length) { list.innerHTML = '<div class="muted">未找到 .im 文件</div>'; return; }
  list.innerHTML = files.map((f, i) => `<div class="sb-item" data-wb="${i}">${f.file.replace(/.*[\\\\/]/, '')} <span class="muted">(${(f.declares || []).length} 参数)</span></div>`).join('');
  const render = (f) => {
    const ds = f.declares || [];
    if (!ds.length) { panel.innerHTML = '<div class="muted">该文件无 declare 参数</div>'; return; }
    panel.innerHTML = `<div class="muted" style="margin-bottom:8px">${f.file}</div>
      ${ds.map((d, i) => `<div class="step"><span style="width:90px">${d.key}</span>
        <input data-wb-val="${i}" value="${d.val}" style="flex:1;padding:6px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--fg)">
        <span class="muted" style="width:40px">${d.unit || ''}</span></div>`).join('')}
      <div class="row" style="margin-top:10px">
        <button class="btn primary" id="wb-apply">💾 应用参数</button>
        <span class="muted" id="wb-msg"></span>
      </div>`;
    panel.querySelectorAll('[data-wb-val]').forEach(inp => {});
    const apply = $('#wb-apply');
    if (apply) apply.addEventListener('click', async () => {
      const items = ds.map((d, i) => {
        const inp = panel.querySelector('[data-wb-val="' + i + '"]');
        let v = inp ? parseInt(inp.value) : d.val;
        if (isNaN(v)) v = d.val;
        return { key: d.key, val: v, unit: d.unit };
      });
      const r = await invoke('workbench_apply', { file: f.file, items });
      const msg = $('#wb-msg');
      if (msg) msg.textContent = r && r.ok ? '✅ ' + r.msg : '❌ ' + (r ? r.msg : '失败');
    });
  };
  list.querySelectorAll('[data-wb]').forEach(el => el.addEventListener('click', () => {
    render(files[parseInt(el.dataset.wb)]);
  }));
  // 默认选第一个有参数的
  const first = files.find(f => (f.declares || []).length > 0);
  if (first) { const idx = files.indexOf(first); const el = list.querySelector('[data-wb="' + idx + '"]'); if (el) { el.classList.add('active'); render(first); } }
}


const WB_FILE_ICON_BY_EXT = {
  im: 'file-im', inim: 'file-inim', imbuild: 'file-imbuild', imt: 'file-imt',
  params: 'file-params', st: 'file-st', vverse: 'file-vverse',
  json: 'file-data', csv: 'file-data', tsv: 'file-data', data: 'file-data',
};
const WB_ICON_NAMES = ['folder', 'file-im', 'file-inim', 'file-imbuild', 'file-imt', 'file-params', 'file-st', 'file-vverse', 'file-data', 'file-generic'];
const WB_ICON_FALLBACK_SVG = {
  folder: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path fill="#d9a441" d="M1 3.5h4.6l1.5 1.5H15v8H1z"/></svg>',
  file: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path fill="#aeb9c6" d="M3 1h7l3 3v11H3z"/><path fill="#eef2f7" d="M10 1v3h3z"/></svg>',
};
const wbIconUrls = {};
let wbPendingOpen = null;
let wbOpenExternalHandler = null;

function escapeAttr(value) {
  return escapeHtml(value).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function wbFallbackIconUrl(kind) {
  const svg = kind === 'folder' ? WB_ICON_FALLBACK_SVG.folder : WB_ICON_FALLBACK_SVG.file;
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}

async function loadWbIcon(name) {
  if (Object.prototype.hasOwnProperty.call(wbIconUrls, name)) return wbIconUrls[name];
  let result = null;
  try { result = await invoke('workbench_icon', { name }); } catch (e) { result = null; }
  wbIconUrls[name] = (result && result.ok && result.svg)
    ? ('data:image/svg+xml;charset=utf-8,' + encodeURIComponent(result.svg))
    : null;
  return wbIconUrls[name];
}

function wbIconNameFor(node) {
  if (node && node.kind === 'dir') return 'folder';
  const ext = String((node && node.ext) || '').toLowerCase();
  return WB_FILE_ICON_BY_EXT[ext] || 'file-generic';
}

function wbIconSrc(name, kind) {
  return wbIconUrls[name] || wbFallbackIconUrl(kind);
}

function wbRenderTreeNodes(nodes, depth) {
  if (!Array.isArray(nodes) || !nodes.length) return '';
  return nodes.map((node) => {
    const indent = 6 + Math.max(0, depth || 0) * 14;
    const name = node.name || String(node.path || node.file || '').replace(/.*[\\/]/, '');
    const path = node.path || node.file || '';
    const icon = wbIconSrc(wbIconNameFor(node), node.kind === 'dir' ? 'folder' : 'file');
    if (node.kind === 'dir') {
      return `<div class="wb-tree-dir"><div class="wb-tree-row wb-dir-row" data-wb-dir="${escapeAttr(path)}" title="${escapeAttr(path)}" style="padding-left:${indent}px"><span class="wb-caret">▾</span><img class="wb-icon" src="${icon}" alt="">${escapeHtml(name)}</div><div class="wb-tree-children" data-wb-children="${escapeAttr(path)}">${wbRenderTreeNodes(node.children || [], (depth || 0) + 1)}</div></div>`;
    }
    return `<div class="wb-tree-row wb-file-row" data-wb-file="${escapeAttr(path)}" title="${escapeAttr(path)}" style="padding-left:${indent}px"><span class="wb-caret"></span><img class="wb-icon" src="${icon}" alt="">${escapeHtml(name)}</div>`;
  }).join('');
}

function wbRequestOpen(file) {
  if (!file || typeof file !== 'string') return;
  wbPendingOpen = file;
  if (current !== 'workbench') { switchModule('workbench'); return; }
  if (wbOpenExternalHandler) wbOpenExternalHandler(file);
}

function renderWorkbenchIDE() {
  return `<div class="workbench-layout">
    <aside class="card wb-files"><h3>📁 项目文件</h3><div class="row" style="margin-bottom:10px"><input id="wb-new-name" placeholder="new_project" style="width:100%;padding:7px"><button class="btn" id="wb-new">新建</button></div><div id="wb-open-external"></div><div id="wb-ide-files"><div class="muted">加载中…</div></div></aside>
    <section class="card wb-editor"><div class="wb-toolbar"><div><h3 id="wb-file-title">未选择文件</h3><span id="wb-state" class="muted">选择一个 .im 文件开始编辑</span></div><div class="row"><button class="btn" id="wb-save" disabled>保存</button><button class="btn primary" id="wb-run" disabled>运行</button><button class="btn danger" id="wb-stop" disabled>停止</button></div></div><div class="row wb-find"><input id="wb-find" class="code" placeholder="查找" disabled><input id="wb-replace" class="code" placeholder="替换为" disabled><button class="btn" id="wb-find-next" disabled>查找下一个</button><button class="btn" id="wb-replace-all" disabled>全部替换</button></div><div id="wb-code" class="wb-code-host"><div class="wb-placeholder">选择左侧文件开始编辑…</div></div><pre id="wb-output" class="code hidden"></pre></section>
    <aside class="card wb-params"><h3>🧮 declare 参数</h3><div id="wb-ide-panel"><div class="muted">选择文件后显示可变参数</div></div><hr class="wb-rule"><h3>✦ AI 编程</h3><textarea id="wb-ai-prompt" rows="4" placeholder="描述要生成或修复的代码…"></textarea><button class="btn primary" id="wb-ai">生成建议</button><button class="btn" id="wb-ai-apply" disabled>应用到编辑器</button><pre id="wb-ai-out" class="code hidden"></pre></aside>
  </div>`;
}
async function bindWorkbenchIDE() {
  const list = $('#wb-ide-files'), panel = $('#wb-ide-panel'), host = $('#wb-code'), save = $('#wb-save'), run = $('#wb-run'), stop = $('#wb-stop'), state = $('#wb-state'), output = $('#wb-output');
  const find = $('#wb-find'), replace = $('#wb-replace'), findNext = $('#wb-find-next'), replaceAll = $('#wb-replace-all');
  const externalBox = $('#wb-open-external');
  if (!list || !panel || !host || !save || !run) return;

  const rootResp = await invoke('workbench_root');
  const root = (typeof rootResp === 'string' && rootResp) ? rootResp : 'unknown';
  const treeResp = await invoke('workbench_tree');
  const hasTree = treeResp && Array.isArray(treeResp.tree);
  let tree = hasTree ? treeResp.tree : [];
  let flat = null;
  if (!hasTree) {
    flat = await invoke('workbench_load');
    tree = Array.isArray(flat) ? flat.map((f) => {
      const ext = String(f.file || '').split('.').pop().toLowerCase();
      return { kind: 'file', name: String(f.file || '').replace(/.*[\\/]/, ''), path: f.file, file: f.file, ext, declares: f.declares || [] };
    }) : [];
  }
  await Promise.all(WB_ICON_NAMES.map((name) => loadWbIcon(name)));

  const fileNodes = new Map();
  const collectNodes = (nodes) => {
    for (const node of (nodes || [])) {
      if (node.kind === 'dir') collectNodes(node.children || []);
      else if (node.path) fileNodes.set(node.path, node);
    }
  };
  collectNodes(tree);

  if (tree.length) {
    list.innerHTML = wbRenderTreeNodes(tree, 0);
  } else {
    list.innerHTML = '<div class="muted">未找到可编辑文件<br><br>扫描目录：<br>' + escapeHtml(root) + '/plugins<br>' + escapeHtml(root) + '/projects</div>';
  }
  const fileRows = new Map();
  list.querySelectorAll('[data-wb-file]').forEach((el) => fileRows.set(el.dataset.wbFile, el));
  const externalRows = new Map();

  const lineInfo = document.createElement('div');
  lineInfo.className = 'wb-line-info';
  lineInfo.textContent = '行 1';
  if (host.parentElement) host.parentElement.insertBefore(lineInfo, host);

  let currentFile = null, dirty = false, editor = null, suppressChange = false, checkTimer = null;
  const setState = (text) => { if (state) state.textContent = text; };
  const updateLineInfo = (line, col) => {
    if (!lineInfo) return;
    const lineNo = line || (editor && editor.getCursorLine ? editor.getCursorLine() : 1);
    lineInfo.textContent = '行 ' + lineNo + (col ? '，列 ' + col : '');
  };
  const setDirty = (value) => { dirty = value; setState(value ? '未保存的更改' : (currentFile ? '已保存' : '选择一个 .im 文件开始编辑')); };
  const scheduleCheck = () => {
    if (checkTimer) clearTimeout(checkTimer);
    checkTimer = setTimeout(async () => {
      if (!currentFile || !editor || !/\.im$/i.test(currentFile.file)) return;
      const r = await invoke('workbench_check', { file: currentFile.file, content: editor.getValue() });
      const old = document.querySelector('[data-wb-diagnostics]'); if (old) old.remove();
      if (r && Array.isArray(r.diagnostics) && r.diagnostics.length) {
        const box = document.createElement('pre'); box.dataset.wbDiagnostics = '1'; box.className = 'code wb-diagnostics';
        box.textContent = r.diagnostics.map(d => `${d.file || ''}:${d.line || 1}:${d.column || 1} ${d.message || ''}`).join('\n');
        if (output && output.parentElement) output.parentElement.appendChild(box);
      }
    }, 450);
  };
  const doSave = async () => {
    if (!currentFile || !editor) return false;
    const r = await invoke('workbench_save', { file: currentFile.file, content: editor.getValue() });
    if (r && r.ok) { setDirty(false); setState('已保存'); return true; }
    setState('保存失败：' + ((r && r.error) || 'unknown'));
    return false;
  };
  const ensureEditor = () => {
    if (editor) return editor;
    host.innerHTML = '';
    if (window.InfiverseEditor && typeof window.InfiverseEditor.create === 'function') {
      editor = window.InfiverseEditor.create(host, {
        doc: '',
        readOnly: true,
        onDocChange: () => { if (suppressChange) return; setDirty(true); scheduleCheck(); },
        onSave: () => { doSave(); },
        onFind: () => { if (find) { find.focus(); if (find.select) find.select(); } },
        onCursor: (line, col) => updateLineInfo(line, col),
      });
    } else {
      const ta = document.createElement('textarea');
      ta.className = 'wb-code-fallback'; ta.spellcheck = false; ta.placeholder = '选择左侧文件开始编辑…'; ta.disabled = true;
      host.appendChild(ta);
      const onInput = () => { if (suppressChange) return; setDirty(true); scheduleCheck(); updateLineInfo(); };
      ta.addEventListener('input', onInput);
      ta.addEventListener('click', () => updateLineInfo());
      ta.addEventListener('keyup', () => updateLineInfo());
      ta.addEventListener('keydown', (e) => {
        if (e.key === 'Tab') {
          e.preventDefault();
          const a = ta.selectionStart, b = ta.selectionEnd;
          if (typeof ta.setRangeText === 'function') ta.setRangeText('    ', a, b, 'end');
          else ta.value = ta.value.slice(0, a) + '    ' + ta.value.slice(b);
          onInput();
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); doSave(); }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') { e.preventDefault(); if (find) { find.focus(); if (find.select) find.select(); } }
      });
      editor = {
        isCodeMirror: false,
        getValue: () => ta.value,
        setValue(text) { suppressChange = true; ta.value = text; suppressChange = false; },
        focus: () => ta.focus(),
        setReadOnly(value) { ta.disabled = !!value; },
        selectLine(lineNumber) {
          const lines = ta.value.split('\n');
          let pos = 0;
          for (let i = 0; i < lineNumber - 1 && i < lines.length; i++) pos += lines[i].length + 1;
          if (lineNumber >= 1 && lineNumber <= lines.length) { ta.focus(); ta.setSelectionRange(pos, pos + lines[lineNumber - 1].length); }
          updateLineInfo(lineNumber, 1);
        },
        findNext(query, from) {
          if (!query) return -1;
          const src = ta.value;
          let i = src.indexOf(query, Math.max(0, from || 0));
          if (i < 0) i = src.indexOf(query);
          if (i >= 0) { ta.focus(); ta.setSelectionRange(i, i + query.length); updateLineInfo(); }
          return i;
        },
        replaceAll(query, replacement) {
          if (!query) return 0;
          const src = ta.value;
          const count = src.split(query).length - 1;
          if (!count) return 0;
          ta.value = src.split(query).join(replacement || '');
          onInput();
          return count;
        },
        getSelection() { return { from: ta.selectionStart || 0, to: ta.selectionEnd || 0 }; },
        getCursorLine() { return ta.value.slice(0, ta.selectionStart || 0).split('\n').length; },
        destroy() { if (ta.parentElement) ta.parentElement.removeChild(ta); },
      };
    }
    return editor;
  };
  const renderParams = (f) => {
    const ds = f.declares || [];
    panel.innerHTML = ds.length ? ds.map(d => `<div class="step"><span style="width:78px">${escapeHtml(d.key)}</span><span class="code" style="padding:4px 7px">${d.val}${escapeHtml(d.unit || '')}</span></div>`).join('') : '<div class="muted">此文件没有 declare 参数</div>';
  };
  const openFile = async (f, el) => {
    const filePath = f.file || f.path || '';
    if (!filePath) return;
    const r = await invoke('workbench_read', { file: filePath });
    if (!r || !r.ok) { setState('读取失败：' + ((r && r.error) || 'unknown')); return; }
    currentFile = { file: filePath, name: f.name || filePath.replace(/.*[\\/]/, ''), ext: String(f.ext || filePath.split('.').pop() || '').toLowerCase(), declares: f.declares || [] };
    const ed = ensureEditor();
    suppressChange = true;
    ed.setValue(r.content || '');
    suppressChange = false;
    ed.setReadOnly(false);
    ed.focus();
    save.disabled = false;
    run.disabled = !/\.im$/i.test(filePath);
    if (stop) stop.disabled = true;
    [find, replace, findNext, replaceAll].forEach(x => { if (x) x.disabled = false; });
    const title = $('#wb-file-title');
    if (title) { title.textContent = currentFile.name; title.title = filePath; }
    list.querySelectorAll('[data-wb-file]').forEach(x => x.classList.remove('active'));
    if (el && el.classList) el.classList.add('active');
    setDirty(false);
    renderParams(currentFile);
    updateLineInfo(1, 1);
    const oldDiag = document.querySelector('[data-wb-diagnostics]'); if (oldDiag) oldDiag.remove();
  };
  list.addEventListener('click', (e) => {
    const dirRow = e.target.closest ? e.target.closest('[data-wb-dir]') : null;
    if (dirRow) {
      const path = dirRow.dataset.wbDir;
      const children = Array.from(list.querySelectorAll('[data-wb-children]')).find(x => x.dataset.wbChildren === path);
      if (children) {
        children.classList.toggle('hidden');
        const caret = dirRow.querySelector('.wb-caret');
        if (caret) caret.textContent = children.classList.contains('hidden') ? '▸' : '▾';
      }
      return;
    }
    const fileRow = e.target.closest ? e.target.closest('[data-wb-file]') : null;
    if (fileRow) {
      const node = fileNodes.get(fileRow.dataset.wbFile);
      if (node) openFile(node, fileRow);
    }
  });
  const openExternal = async (filePath) => {
    if (!host.isConnected) return false;
    if (wbPendingOpen === filePath) wbPendingOpen = null;
    let row = fileRows.get(filePath);
    let node = fileNodes.get(filePath);
    if (!node) {
      const ext = String(filePath.split('.').pop() || '').toLowerCase();
      node = { kind: 'file', name: filePath.replace(/.*[\\/]/, ''), path: filePath, file: filePath, ext, declares: [] };
      fileNodes.set(filePath, node);
    }
    if (!row) {
      row = externalRows.get(filePath);
      if (!row) {
        row = document.createElement('div');
        row.className = 'wb-tree-row wb-file-row';
        row.dataset.wbFile = filePath;
        row.title = filePath;
        const icon = wbIconSrc(wbIconNameFor(node), 'file');
        row.innerHTML = `<span class="wb-caret"></span><img class="wb-icon" src="${icon}" alt="">${escapeHtml(node.name)}`;
        if (externalBox) externalBox.appendChild(row);
        externalRows.set(filePath, row);
      }
      fileRows.set(filePath, row);
    }
    await openFile(node, row);
    return true;
  };
  if (findNext) findNext.addEventListener('click', () => { if (!editor || !find) return; const q = find.value; if (!q) return; const sel = editor.getSelection ? editor.getSelection() : { to: 0 }; editor.findNext(q, sel.to || 0); });
  if (replaceAll) replaceAll.addEventListener('click', () => { if (!editor || !find) return; const q = find.value; if (!q) return; const count = editor.replaceAll(q, replace.value || ''); if (count > 0) { setDirty(true); scheduleCheck(); } });
  save.addEventListener('click', () => { doSave(); });
  run.addEventListener('click', async () => {
    if (!currentFile || run.disabled || !editor) return;
    if (dirty) { const ok = await doSave(); if (!ok) return; }
    run.disabled = true; save.disabled = true;
    if (output) { output.classList.remove('hidden'); output.textContent = '运行中…'; }
    const r = await invoke('workbench_run', { file: currentFile.file });
    const text = r ? ((r.stdout || '') + (r.stderr ? '\n' + r.stderr : '')) : '';
    if (output) output.textContent = text || (r && r.error) || '无输出';
    setState(r && r.ok ? '运行完成' : '运行失败（查看输出）');
    const canRun = /\.im$/i.test(currentFile.file);
    run.disabled = !canRun; save.disabled = false;
    if (r && !r.ok) {
      let lineNo = null;
      const m = text.match(/(?:line|行)\s*[:#]?\s*(\d+)/i);
      if (m) lineNo = Number(m[1]);
      else if (Array.isArray(r.diagnostics) && r.diagnostics[0] && r.diagnostics[0].line) lineNo = Number(r.diagnostics[0].line);
      if (lineNo && editor) editor.selectLine(lineNo);
    }
  });
  run.addEventListener('click', () => { const b = $('#wb-stop'); if (b) b.disabled = false; });
  const stopButton = $('#wb-stop');
  if (stopButton) stopButton.addEventListener('click', async () => { stopButton.disabled = true; const r = await invoke('workbench_stop'); setState(r && r.ok ? '正在停止…' : ((r && r.error) || '停止失败')); });
  const create = $('#wb-new');
  if (create) create.addEventListener('click', async () => { const name = ($('#wb-new-name').value || '').trim(); const r = await invoke('workbench_create_project', { name }); if (r && r.ok) switchModule('workbench'); else setState('创建失败：' + ((r && r.error) || 'unknown')); });
  const ai = $('#wb-ai'), aiOut = $('#wb-ai-out'), aiApply = $('#wb-ai-apply');
  if (ai) ai.addEventListener('click', async () => {
    const prompt = ($('#wb-ai-prompt').value || '').trim(); if (!prompt) return;
    ai.disabled = true; aiOut.classList.remove('hidden'); aiOut.textContent = '生成中…';
    const context = currentFile && editor ? '\n\nCurrent code:\n' + editor.getValue().slice(0, 6000) : '';
    const answer = await invoke('ai_chat', { text: prompt + context });
    aiOut.textContent = answer || 'AI 服务未返回内容'; ai.disabled = false; aiApply.disabled = !answer;
  });
  if (aiApply) aiApply.addEventListener('click', () => {
    if (!editor || !aiOut.textContent || aiOut.textContent === '生成中…') return;
    const value = aiOut.textContent.replace(/^```(?:im)?\s*/i, '').replace(/\s*```$/, '');
    suppressChange = true; editor.setValue(value); suppressChange = false;
    setDirty(true); scheduleCheck();
  });
  const openExternalHandler = (filePath) => { openExternal(filePath); };
  wbOpenExternalHandler = openExternalHandler;
  if (wbPendingOpen) openExternal(wbPendingOpen);
}

let chatMsgs = {};
const BROWSE = [
  { name: 'Inimerse 标准版', ver: '0.9.6', size: '7.2 MB', state: '已安装', desc: '引擎 + 标准模组 + 契约测试' },
  { name: 'Inimerse 桌面应用', ver: '0.1.0-B2', size: '12.5 MB', state: '运行中', desc: 'Tauri 壳 + 8 模块（当前项目）' },
  { name: '示例项目·贪吃蛇', ver: '0.2.0', size: '1.1 MB', state: '可下载', desc: '精灵 + 实体 + 键盘输入教学' },
  { name: '示例项目·平台跳跃', ver: '0.1.0', size: '1.8 MB', state: '可下载', desc: '物理 + 关卡 + 音效教学' },
  { name: 'AI 编译辅助规则包', ver: '1.0.0', size: '64 KB', state: '可下载', desc: '--lint 规则 + ai_code_check 提示词' },
];
function renderBrowse() {
  return `
  <div class="card"><h3>📦 项目下载</h3>
    ${BROWSE.map(p => `<div class="b-card">
      <div class="b-name">${p.name} <span class="muted">v${p.ver} · ${p.size}</span>
        <span class="tag ${p.state === '已安装' || p.state === '运行中' ? 'ok' : 'danger'}">${p.state}</span></div>
      <div class="muted">${p.desc}</div>
      <button class="btn primary" data-browse="${p.name}">${p.state === '已安装' ? '重新下载' : p.state === '运行中' ? '打开' : '下载'}</button>
    </div>`).join('')}
  </div>
  <div class="card"><h3>🌐 联机</h3>
    <div class="step"><span class="dot">🔗</span><div>本机地址：<span class="code" style="display:inline;padding:2px 8px">${PROFILE.verse}</span></div></div>
    <div class="step"><span class="dot">📡</span><div>模式：${['单机', '热联机', '冷联机'].map((m, i) => `<label class="radio"><input type="radio" name="netmode" ${i === 0 ? 'checked' : ''}> ${m}</label>`).join('')}</div></div>
    <div class="step"><span class="dot">🛰️</span><div>节点探测：<input id="net-addr" class="code" style="width:180px" value="127.0.0.1:11460">
      <button class="btn" id="btn-ping">探测</button> <span id="net-msg" class="muted"></span></div></div>
    <div class="muted">热联机 = 实时同步（verse 节点）；冷联机 = 离线交换存档/模组（.vverse 文件）</div>
  </div>
  <div class="card"><h3>👥 好友节点配置</h3><div id="friend-node-list" class="muted">加载中…</div>
    <button class="btn primary" id="btn-save-nodes" style="margin-top:6px">保存节点地址</button>
    <span class="muted" id="node-msg"></span></div>
  <div class="card"><h3>🔗 关联</h3>
    <div class="step"><span class="dot">🐙</span><div><b>GitHub</b> <span id="oauth-gh-status" class="muted">未关联</span><br><input id="oauth-client" class="code" style="width:180px" placeholder="OAuth Client ID"><input id="oauth-secret" class="code" type="password" style="width:200px" placeholder="OAuth Client Secret"><span id="oauth-secret-note" class="muted"></span><input id="oauth-redirect" class="code" style="width:240px" value="http://127.0.0.1:8765/callback"><button class="btn" id="oauth-gh">授权</button><button class="btn" id="oauth-device">设备码授权</button></div></div>
    <div class="step"><span class="dot">📺</span><div><b>Bilibili</b> <span id="oauth-bili-status" class="muted">未关联</span><br><button class="btn" id="oauth-bili">打开授权页</button></div></div>
    <div class="step" id="oauth-device-box" style="display:none"><span class="dot">🔢</span><div>在浏览器打开 <a href="https://github.com/login/device" target="_blank" rel="noreferrer">github.com/login/device</a> 并输入：<br><b id="oauth-user-code" class="code" style="font-size:16px;letter-spacing:2px"></b><button class="btn" id="oauth-copy-code" style="margin-left:8px">复制设备码</button></div></div>
    <div class="muted" id="links-msg">两种 GitHub 授权方式：<b>授权</b>走浏览器回调（需要 client secret —— GitHub 不接受纯 PKCE 的兑换，PKCE 是加固而非替代）；<b>设备码授权</b>不需要 secret，官方文档写明「The client_secret is not needed for the device flow」，代价是手动输入 8 位码。授权成功后保存到 linked_accounts.json；GitHub 请把 OAuth App 的 callback 设为上面的地址。</div>
  </div>
  <button class="btn" data-go="workbench">→ 去工作台</button>`;
}
function bindBrowse() {
  if (!$('#hub-install')) {
    const host = $('#view-content');
    if (host) {
      const card = document.createElement('div'); card.className = 'card';
      card.innerHTML = '<h3>Hub 包安装</h3><div class="muted">输入 Hub 地址、包 ID 和 SHA-256，校验后安装到本地 projects。</div><input id="hub-url" class="code" style="width:260px" placeholder="https://hub.example/api"><input id="hub-id" class="code" style="width:150px" placeholder="package-id"><input id="hub-hash" class="code" style="width:300px" placeholder="SHA-256 (64 hex)"><button class="btn primary" id="hub-install">下载并安装</button><button class="btn" id="hub-install-run">下载并启动</button> <span id="hub-msg" class="muted"></span>';
      host.prepend(card);
    }
  }
  const hubInstall = $('#hub-install');
  if (hubInstall) hubInstall.addEventListener('click', async () => {
    const url = ($('#hub-url') && $('#hub-url').value || '').trim();
    const id = ($('#hub-id') && $('#hub-id').value || '').trim();
    const hash = ($('#hub-hash') && $('#hub-hash').value || '').trim();
    const msg = $('#hub-msg'); hubInstall.disabled = true;
    if (msg) msg.textContent = '下载中…';
    const r = await invoke('hub_download_install', { baseUrl: url, id, expectedHash: hash });
    if (msg) msg.textContent = r && r.ok ? '✅ 安装完成 (' + r.size + ' bytes)' : '❌ ' + ((r && r.error) || '失败');
    hubInstall.disabled = false;
    if (r && r.ok) bindBrowse();
  });
  const hubRun = $('#hub-install-run');
  if (hubRun) hubRun.addEventListener('click', async () => {
    const url = ($('#hub-url') && $('#hub-url').value || '').trim();
    const id = ($('#hub-id') && $('#hub-id').value || '').trim();
    const hash = ($('#hub-hash') && $('#hub-hash').value || '').trim();
    const msg = $('#hub-msg'); hubRun.disabled = true;
    const r = await invoke('hub_download_install_run', { baseUrl: url, id, expectedHash: hash });
    if (msg) msg.textContent = r && r.ok ? '已安装并启动' : '✗ ' + ((r && (r.error || (r.launch && r.launch.error))) || '启动失败');
    hubRun.disabled = false;
    if (r && r.installed && r.installed.ok) bindBrowse();
  });
  const runTimer = setInterval(() => { document.querySelectorAll('[data-vp-remove]').forEach(row => { if (row.parentElement && !row.parentElement.querySelector('[data-vp-run]')) { const b = document.createElement('button'); b.className = 'btn primary'; b.textContent = '启动'; b.dataset.vpRun = row.dataset.vpRemove; b.addEventListener('click', async () => { const r = await invoke('verse_run_uri', { uri: 'verse://local/' + b.dataset.vpRun + '.vverse' }); alert(r && r.ok ? '已启动' : ((r && r.error) || '启动失败')); }); row.parentElement.insertBefore(b, row); } }); if (document.querySelector('[data-vp-run]')) clearInterval(runTimer); }, 200);
  const packagePanel = document.createElement('div'); packagePanel.className = 'card'; packagePanel.innerHTML = '<h3>本地 Verse 包</h3><div class="muted">加载中…</div>'; const view = $('#view-content'); if (view) view.prepend(packagePanel);
  invoke('verse_local_packages').then(pkgs => { const items = Array.isArray(pkgs) ? pkgs : []; packagePanel.innerHTML = '<h3>本地 Verse 包</h3>' + (items.length ? items.map(p => '<div class="step"><span>' + escapeHtml(p.id || '') + '</span><span class="muted">' + String(p.size || 0) + ' bytes</span><button class="btn" data-vp-preview="' + escapeHtml(p.path || '') + '">预览</button><button class="btn danger" data-vp-remove="' + escapeHtml(p.id || '') + '">删除</button></div>').join('') : '<div class="muted">暂无本地包</div>'); packagePanel.querySelectorAll('[data-vp-preview]').forEach(b => b.addEventListener('click', async () => { const r = await invoke('verse_package_preview', { file: b.dataset.vpPreview }); alert(r && r.ok ? ('包大小：' + r.size + ' bytes') : ((r && r.error) || '预览失败')); })); packagePanel.querySelectorAll('[data-vp-remove]').forEach(b => b.addEventListener('click', async () => { const r = await invoke('verse_remove_package', { id: b.dataset.vpRemove }); if (r && r.ok) bindBrowse(); else alert((r && r.error) || '删除失败'); })); }).catch(() => { packagePanel.innerHTML = '<h3>本地 Verse 包</h3><div class="muted">加载失败</div>'; });
  document.querySelectorAll('[data-browse]').forEach(btn => btn.addEventListener('click', async () => {
    const name = btn.dataset.browse;
    const item = BROWSE.find(b => b.name === name);
    if (!item || item.state === '下载中') return;
    item.state = '下载中';
    $('#view-content').innerHTML = renderBrowse();
    bindBrowse();
    const r = await invoke('browse_download', { name });
    if (r && r.state) {
      item.state = r.state;
      $('#view-content').innerHTML = renderBrowse();
      bindBrowse();
      const out = document.createElement('div');
      out.className = 'muted code';
      out.textContent = '校验：' + (r.out || '');
      const card = document.querySelector('.b-card');
      if (card) card.appendChild(out);
    }
  }));
  const ping = $('#btn-ping');
  if (ping) ping.addEventListener('click', async () => {
    const addr = $('#net-addr').value || '127.0.0.1:11460';
    const msg = $('#net-msg');
    if (msg) msg.textContent = '探测中...';
    const r = await invoke('verse_ping', { addr });
    if (msg) msg.textContent = r.ok ? ('✅ 可达 ' + r.ms + 'ms') : ('❌ 不可达（' + r.ms + 'ms；端口无服务：引擎 11460(HTTP 11470)需 start_all.ps1，桌面 verse 服务 11480）');
  });
  const ghStatus = $('#oauth-gh-status'), biStatus = $('#oauth-bili-status');
  invoke('oauth_status', { provider: 'github' }).then(r => { if (ghStatus && r && r.linked) ghStatus.textContent = '已关联 · ' + (r.display_name || r.user_id || 'GitHub'); });
  invoke('oauth_status', { provider: 'bilibili' }).then(r => { if (biStatus && r && r.linked) biStatus.textContent = '已关联 · ' + (r.display_name || r.user_id || 'Bilibili'); });
  const openAuth = async (provider) => {
    // Trim: a client id pasted from the browser picks up whitespace often
    // enough that GitHub's authorize endpoint tolerates it while the token
    // endpoint rejects it.  The box also wins outright now -- the stored value
    // used to take over whenever the box was empty, so a stale id could keep
    // overriding a freshly typed one.
    const box = (($('#oauth-client') && $('#oauth-client').value) || '').trim();
    const cid = box || (localStorage.getItem('oauth_client_id') || '').trim();
    // GitHub refuses a token exchange that omits the client secret: its docs
    // list client_secret as Required, with no "unless PKCE" clause.  The secret
    // lives in userdata via the `oauth_set_secret` command -- not in
    // localStorage, which the WebView keeps in a plainly readable place.
    const secret = (($('#oauth-secret') && $('#oauth-secret').value) || '').trim();
    if (secret) {
      const stored = await invoke('oauth_set_secret', { provider, secret });
      if (!stored || !stored.ok) {
        if ($('#links-msg')) $('#links-msg').textContent = '❌ 无法保存 client secret：' + ((stored && stored.error) || '未知错误');
        return;
      }
    }
    const red = (($('#oauth-redirect') && $('#oauth-redirect').value) || 'http://127.0.0.1:8765/callback').trim();
    if (!cid) { if ($('#links-msg')) $('#links-msg').textContent = '请先填写 GitHub OAuth Client ID'; return; }
    localStorage.setItem('oauth_client_id', cid);
    const state = crypto.randomUUID ? crypto.randomUUID() : String(Date.now());
    // The listener is bound to this exact path and host, so it has to be the
    // same redirect_uri we hand to the provider and to oauth_bind.  Passed
    // first, before the browser is opened, because oauth_start_callback binds
    // on the caller's thread and can refuse a URI it cannot serve.
    const started = await invoke('oauth_start_callback', { redirectUri: red });
    if (!started || !started.ok) {
      if ($('#links-msg')) $('#links-msg').textContent = '❌ 无法监听回调端口：' + ((started && started.error) || '未知错误');
      return;
    }
    const pkce = await invoke('oauth_pkce_start');
    if (!pkce || !pkce.ok) { if ($('#links-msg')) $('#links-msg').textContent = '❌ 无法生成 PKCE 参数'; return; }
    const url = await invoke('oauth_authorize', { provider, clientId: cid, redirectUri: red, state, codeChallenge: pkce.challenge, codeChallengeMethod: pkce.method });
    if (url) {
      const opened = await invoke('oauth_open', { url });
      if (!opened || !opened.ok) { try { window.open(url, '_blank'); } catch (e) {} }
      if ($('#links-msg')) $('#links-msg').textContent = opened && opened.ok ? '✅ 已在默认浏览器打开授权页' : '请复制授权地址到浏览器打开';
      let tries = 0; const timer = setInterval(async () => {
        const q = await invoke('oauth_poll_callback');
        if (!q && ++tries <= 60) return;
        clearInterval(timer);
        if (!q) { if ($('#links-msg')) $('#links-msg').textContent = '⌛ 等待回调超时（60 秒）'; return; }
        // A refused callback is not a callback.  The listener answers 200 but
        // stores why it refused instead of a query; showing that reason is the
        // difference between "someone sent us the wrong thing" and a 60-second
        // wait that looks like nothing happened.
        if (q.startsWith('__refused__')) {
          if ($('#links-msg')) $('#links-msg').textContent = '❌ 收到一个请求但不是我们的回调：' + q.slice('__refused__'.length);
          return;
        }
        // 收到回调不等于绑定成功：state 校验、code 兑换与写盘都在 oauth_bind 里，
        // 失败必须把原因显示出来。
        if ($('#links-msg')) $('#links-msg').textContent = '正在校验并兑换授权码…';
        const bound = await invoke('oauth_bind', { provider, expectedState: state, clientId: cid, redirectUri: red });
        if ($('#links-msg')) $('#links-msg').textContent = bound && bound.ok
          ? '✅ 已关联并保存资料'
          : '❌ 绑定失败：' + ((bound && bound.error) || '未知错误');
        if (bound && bound.ok) {
          const st = await invoke('oauth_status', { provider });
          const el = provider === 'github' ? $('#oauth-gh-status') : $('#oauth-bili-status');
          if (el && st && st.linked) el.textContent = '已关联';
        }
      }, 1000);
    } else if ($('#links-msg')) $('#links-msg').textContent = '无法生成授权地址';
  };
  const ghBtn = $('#oauth-gh'), biBtn = $('#oauth-bili');
  if (ghBtn) ghBtn.addEventListener('click', () => openAuth('github'));
  if (biBtn) biBtn.addEventListener('click', () => openAuth('bilibili'));

  // Device flow: the one GitHub path that needs no client secret.  The user
  // types an 8-character code in a browser instead of being redirected back to
  // a loopback listener, so none of the callback machinery is involved.
  const deviceAuth = async () => {
    const msg = $('#links-msg');
    const box = $('#oauth-device-box'), codeEl = $('#oauth-user-code');
    const cid = (($('#oauth-client') && $('#oauth-client').value) || localStorage.getItem('oauth_client_id') || '').trim();
    if (!cid) { if (msg) msg.textContent = '请先填写 GitHub OAuth Client ID'; return; }
    localStorage.setItem('oauth_client_id', cid);
    if (msg) msg.textContent = '正在申请设备码…';
    const started = await invoke('oauth_device_start', { provider: 'github', clientId: cid, scope: 'read:user user:email' });
    if (!started || !started.ok) {
      if (msg) msg.textContent = '❌ 无法开始设备码授权：' + ((started && started.error) || '未知错误');
      return;
    }
    if (box) box.style.display = '';
    if (codeEl) codeEl.textContent = started.userCode;
    if (msg) msg.textContent = '⌛ 等待你在浏览器中确认…';
    try { await invoke('oauth_open', { url: started.verificationUri || 'https://github.com/login/device' }); } catch (e) {}

    // Poll at the interval the provider asked for.  `slow_down` raises that
    // floor and must be obeyed: ignoring it earns more slow_downs, and the
    // provider's rate limit is what eventually ends the flow.
    let interval = (started.interval || 5) * 1000;
    const deadline = Date.now() + (started.expiresIn || 900) * 1000;
    const tick = async () => {
      if (Date.now() > deadline) {
        if (msg) msg.textContent = '⌛ 设备码已过期，请重新开始';
        if (box) box.style.display = 'none';
        return;
      }
      const r = await invoke('oauth_device_poll', { provider: 'github', clientId: cid, deviceCode: started.deviceCode });
      if (!r || !r.ok) {
        if (msg) msg.textContent = '❌ 设备码授权失败：' + ((r && r.error) || '未知错误');
        if (box) box.style.display = 'none';
        return;
      }
      if (r.status === 'token') {
        if (msg) msg.textContent = '✅ 已关联并保存资料';
        if (box) box.style.display = 'none';
        const st = await invoke('oauth_status', { provider: 'github' });
        if (st && st.linked && $('#oauth-gh-status')) $('#oauth-gh-status').textContent = '已关联';
        return;
      }
      if (r.status === 'slow_down') interval = (r.interval || 5) * 1000;
      if (r.status === 'denied') {
        if (msg) msg.textContent = '⚠️ 你在浏览器中取消了授权';
        if (box) box.style.display = 'none';
        return;
      }
      if (r.status === 'expired') {
        if (msg) msg.textContent = '⌛ 设备码已过期，请重新开始';
        if (box) box.style.display = 'none';
        return;
      }
      // pending, or a slow_down we have already absorbed: keep waiting.
      setTimeout(tick, interval);
    };
    setTimeout(tick, interval);
  };
  const devBtn = $('#oauth-device');
  if (devBtn) devBtn.addEventListener('click', deviceAuth);

  // Copying the code is the whole point of showing it: the user has to carry
  // eight characters to another window.  WebKit only exposes the async clipboard
  // API in a secure context, so a failure must not be silent -- falling back to
  // selecting the text is useful, pretending it was copied is not.
  const copyBtn = $('#oauth-copy-code');
  if (copyBtn) copyBtn.addEventListener('click', async () => {
    const msg = $('#links-msg'), codeEl = $('#oauth-user-code');
    const code = ((codeEl && codeEl.textContent) || '').trim();
    if (!code) return;
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(code);
        copied = true;
      }
    } catch (e) { copied = false; }
    if (!copied) {
      try {
        const range = document.createRange();
        range.selectNodeContents(codeEl);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      } catch (e) { /* selection is best-effort */ }
    }
    if (msg) msg.textContent = copied ? '✅ 已复制设备码，去浏览器粘贴' : '已选中设备码，请按 Ctrl+C 复制';
  });

  // A saved secret is not shown in the field (blank field must not wipe it), so
  // its length is reported instead -- otherwise a stale value poisons every
  // attempt while the panel looks empty.
  if ($('#oauth-secret-note')) {
    invoke('oauth_secret_status', { provider: 'github' }).then(st => {
      const note = $('#oauth-secret-note');
      if (!note || !st || !st.ok) return;
      if (!st.saved) { note.textContent = '未保存 client secret'; return; }
      note.textContent = st.problem
        ? '⚠️ 已保存的 secret 只有 ' + st.length + ' 位，不能是有效的'
        : '已保存 client secret（' + st.length + ' 位）';
    });
  }

  // ---- merged from the duplicate bindBrowse that used to shadow this one ----
  document.querySelectorAll('[data-browse]').forEach(b => b.addEventListener('click', () => {
    const name = b.dataset.browse;
    b.textContent = '下载中…';
    invoke('browse_download', { name }).then(r => {
      const card = b.closest('.b-card');
      const st = card ? card.querySelector('.tag') : null;
      if (st) st.textContent = (r && r.state) || '';
      if (card) {
        let tip = card.querySelector('.b-tip');
        if (!tip) { tip = document.createElement('div'); tip.className = 'muted b-tip'; card.appendChild(tip); }
        tip.textContent = r && r.out ? ('校验：' + String(r.out).slice(0, 90)) : '';
      }
      b.textContent = '重新下载';
    });
  }));
  // 好友节点配置
  const fl = $('#friend-node-list');
  if (fl) invoke('friends_list').then(friends => {
    const real = (friends || []).filter(f => !f.is_ai && f.id);
    fl.innerHTML = real.length ? real.map(f => '<div class="step"><span class="dot">👤</span><div>' + escapeHtml(f.name) + ' <span class="muted">' + escapeHtml(f.id) + '</span><br><input data-fid="' + escapeHtml(f.id) + '" class="code" value="' + escapeHtml(f.node || '') + '" placeholder="节点地址，如 192.168.1.5:11480" /></div></div>').join('') : '<div class="muted">暂无 verse 好友（friends.json）</div>';
  });
  const sb = $('#btn-save-nodes');
  if (sb) sb.addEventListener('click', () => {
    document.querySelectorAll('[data-fid]').forEach(inp => {
      invoke('verse_save_node', { friendId: inp.dataset.fid, node: inp.value.trim() });
    });
    const msg = $('#node-msg');
    if (msg) { msg.textContent = '✅ 节点配置已保存（friends.json）'; setTimeout(() => { msg.textContent = ''; }, 2500); }
  });
}

function renderChat() {
  return `
  <div class="chat-wrap">
    <div class="chat-list" id="chat-list">
      <div class="sb-title">会话</div>
      ${CHAT_SESSIONS.map(s => `
        <div class="sb-item ${chatActive === s.id ? 'active' : ''}" data-chat="${s.id}">${s.avatar} ${s.name}
          <div class="muted" style="font-size:11px">${s.hint}</div></div>`).join('') || '<div class="muted">加载中…</div>'}
    </div>
    <div class="chat-main">
      <div class="chat-head" id="chat-head">${CHAT_SESSIONS.find(s => s.id === chatActive)?.name || '选择会话'}</div>
      <div class="chat-msgs" id="chat-msgs">${renderMsgs()}</div>
      <div class="chat-input">
        <input id="chat-text" placeholder="输入消息，回车发送" />
        <button class="btn primary" id="chat-send">发送</button>
      </div>
    </div>
  </div>`;
}
function renderMsgs() {
  const list = chatMsgs[chatActive] || [];
  return list.map(m => `
    <div class="msg ${m.who === 'me' ? 'msg-me' : 'msg-other'}">
      <div class="msg-bubble">${escapeHtml(m.text)}</div>
    </div>`).join('');
}
function escapeHtml(s) { return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
function saveChat() {
  invoke('chat_save', { session: chatActive, messages: JSON.stringify(chatMsgs[chatActive] || []) });
}
async function loadChat(session) {
  const saved = await invoke('chat_load', { session });
  if (saved) {
    try {
      const arr = JSON.parse(saved);
      if (Array.isArray(arr)) { chatMsgs[session] = arr; $('#chat-msgs').innerHTML = renderMsgs(); }
    } catch (e) {}
  }
}

async function bindChat() {
  invoke('verse_start');
  const list = $('#chat-list');
  if (list) list.querySelectorAll('[data-chat]').forEach(el => el.addEventListener('click', () => {
    chatActive = el.dataset.chat;
    renderSidebar();
    $('#view-content').innerHTML = renderChat();
    bindChat();
    $('#chat-text').focus();
    if (!AI_SESSIONS.has(chatActive)) loadChat(chatActive);
  }));
  const send = () => {
    const input = $('#chat-text');
    const text = (input.value || '').trim();
    if (!text) return;
    if (chatActive === 'g1' && !(chatMsgs.g1 || []).length) chatMsgs.g1 = [{ who: 'me', text: '大家好～' }];
    (chatMsgs[chatActive] = chatMsgs[chatActive] || []).push({ who: 'me', text });
    $('#chat-msgs').innerHTML = renderMsgs();
    input.value = '';
    saveChat();
    if (!AI_SESSIONS.has(chatActive) && chatActive !== 'g1') {
      const head = $('#chat-head');
      const nm = CHAT_SESSIONS.find(s => s.id === chatActive)?.name || '';
      if (head) head.textContent = nm + ' · verse 推送中…';
      const fr = CHAT_SESSIONS.find(s => s.id === chatActive);
      invoke('verse_send', { addr: (fr && fr.node) || '127.0.0.1:11480', text }).then(r => {
        if (head) head.textContent = nm + (r && r.ok ? ' · ✅ 已推送' : ' · ⚠ 节点离线，仅本地记录');
        setTimeout(() => { if (head) head.textContent = nm; }, 2500);
      });
    }
    if (AI_SESSIONS.has(chatActive)) {
      if (!chatMsgs[chatActive]) chatMsgs[chatActive] = [];
      (chatMsgs[chatActive]).push({ who: 'sys', text: '…' });
      $('#chat-msgs').innerHTML = renderMsgs();
      invoke('ai_chat', { text }).then(reply => {
        (chatMsgs[chatActive] || []).pop();
        (chatMsgs[chatActive] = chatMsgs[chatActive] || []).push({ who: 'ai', text: reply || '（无回复）' });
        $('#chat-msgs').innerHTML = renderMsgs();
        saveChat();
      });
    } else {
      (chatMsgs[chatActive] = chatMsgs[chatActive] || []).push({ who: 'ai', text: '（消息已记录，联机回复待 B3）' });
      $('#chat-msgs').innerHTML = renderMsgs();
      saveChat();
    }
  };
  const btn = $('#chat-send');
  if (btn) btn.addEventListener('click', send);
  const input = $('#chat-text');
  if (input) input.addEventListener('keydown', e => { if (e.key === 'Enter') send(); });
  const friends = await invoke('friends_list');
  if (friends && friends.length) {
    CHAT_SESSIONS = friends.map(f => ({ id: f.id, name: f.name, avatar: f.avatar, hint: f.hint, is_ai: !!f.is_ai }))
      .concat([{ id: 'g1', name: '我的群聊', avatar: '👥', hint: '好友群聊（待 B3 联机）' }]);
    AI_SESSIONS = new Set(CHAT_SESSIONS.filter(s => s.is_ai).map(s => s.id));
    if (!CHAT_SESSIONS.find(s => s.id === chatActive)) chatActive = CHAT_SESSIONS[0].id;
    const head = $('#chat-head');
    if (head) head.textContent = CHAT_SESSIONS.find(s => s.id === chatActive)?.name || '选择会话';
    const lst = $('#chat-list');
    if (lst) {
      lst.innerHTML = CHAT_SESSIONS.map(s => `<div class="sb-item ${chatActive === s.id ? 'active' : ''}" data-chat="${s.id}">${s.avatar} ${s.name}
        <div class="muted" style="font-size:11px">${s.hint}</div></div>`).join('');
      lst.querySelectorAll('[data-chat]').forEach(el => el.addEventListener('click', () => {
        chatActive = el.dataset.chat;
        renderSidebar();
        $('#view-content').innerHTML = renderChat();
        bindChat();
        $('#chat-text').focus();
        if (!AI_SESSIONS.has(chatActive)) loadChat(chatActive);
      }));
    }
    $('#chat-msgs').innerHTML = renderMsgs();
  }
  if (window._chatPoll) clearInterval(window._chatPoll);
  window._chatPoll = setInterval(() => {
    if (chatActive && !AI_SESSIONS.has(chatActive) && chatActive !== 'g1') loadChat(chatActive);
  }, 3000);
}

function renderTools() {
  return `
  <div class="card"><h3>🧰 工具箱</h3>
    <div class="step"><span class="dot">📄</span><div>脚本：<select id="tool-file" class="code"></select></div></div>
    <div class="step"><span class="dot">🔍</span><button class="btn primary" data-tool="lint">lint 检查</button>
      <button class="btn" data-tool="stats">代码统计</button>
      <button class="btn" data-tool="desugar">一键脱糖</button></div>
    <div class="step"><span class="dot">💾</span><button class="btn" data-tool="backup">备份列表</button>
      <span class="muted" id="tool-bk"></span></div>
    <pre class="code-block" id="tool-out">选择脚本后运行工具</pre>
  </div>
  <div class="card"><h3>📡 节点探测</h3>
    <div class="step"><span class="dot">🖥</span><div>地址：<input id="tool-ping" class="code" value="127.0.0.1:11460" />
      <button class="btn primary" data-tool="ping">探测</button>
      <span class="muted" id="tool-ping-out"></span></div></div>
  </div>`;
}
function bindTools() {
  const sel = $('#tool-file');
  if (sel) invoke('tool_files').then(files => {
    sel.innerHTML = files.map(f => '<option value="' + escapeHtml(f) + '">' + escapeHtml(f.split('/').pop()) + '</option>').join('');
  });
  document.querySelectorAll('[data-tool]').forEach(b => b.addEventListener('click', () => {
    const act = b.dataset.tool;
    const out = $('#tool-out');
    const path = sel ? sel.value : '';
    if (act === 'lint') { out.textContent = '运行中…'; invoke('tool_lint', { path }).then(r => out.textContent = r || '（无警告）'); }
    else if (act === 'stats') { invoke('tool_stats', { path }).then(r => out.textContent = r ? '行数=' + r.lines + ' 代码=' + r.code + ' 注释=' + r.comments + ' 函数/任务=' + r.fns : '（无）'); }
    else if (act === 'desugar') { out.textContent = '运行中…'; invoke('tool_desugar', { path }).then(r => out.textContent = r || '（空）'); }
    else if (act === 'backup') { invoke('backup_list').then(r => $('#tool-bk').textContent = r && r.length ? '最新：' + r[0] + '（共' + r.length + '个）' : '（无备份）'); }
    else if (act === 'ping') {
      const po = $('#tool-ping-out');
      po.textContent = '探测中…';
      invoke('verse_ping', { addr: ($('#tool-ping').value || '127.0.0.1:11460') }).then(r => {
        po.textContent = r && r.ok ? '✅ 可达 ' + r.ms + 'ms' : '❌ 不可达（端口无服务：引擎 11460(HTTP 11470)需 start_all.ps1，桌面 verse 服务 11480）';
      });
    }
  }));
}
function renderPlugins() {
  return `
  <div class="card"><h3>📥 安装插件</h3>
    <div class="step"><span class="dot">📄</span><div>
      <select id="pl-install-src" class="code" style="width:280px"></select>
      <button class="btn primary" id="pl-install-btn">安装到 plugins/</button>
      <span id="pl-install-msg" class="muted"></span>
    </div></div>
  </div>
  <div class="card"><h3>🧩 插件列表</h3><input id="pl-search" placeholder="搜索插件名称或路径…" style="width:100%;padding:9px;margin-bottom:10px"><div id="pl-list">加载中…</div></div>`;
}
function bindPlugins() {
  const src = $('#pl-install-src');
  if (src) {
    invoke('tool_files').then(files => {
      if (files && files.length) {
        src.innerHTML = files.map(f => `<option value="${f}">${f.split('/').pop()}</option>`).join('');
      }
    });
    const btn = $('#pl-install-btn');
    if (btn) btn.addEventListener('click', async () => {
      const msg = $('#pl-install-msg');
      const r = await invoke('plugin_install', { path: src.value });
      if (r && r.ok) { msg.textContent = '✅ 已安装: ' + r.name; refreshPluginList(); }
      else msg.textContent = '❌ 失败: ' + (r && r.err ? r.err : '');
    });
  }
  refreshPluginList();
}
function refreshPluginList() {
  const list = $('#pl-list');
  if (!list) return;
  invoke('plugin_list').then(plugins => {
    const q = (($('#pl-search') && $('#pl-search').value) || '').trim().toLowerCase();
    const visible = (plugins || []).filter(pl => !q || (pl.name + ' ' + pl.path).toLowerCase().indexOf(q) >= 0);
    if (!visible.length) { list.innerHTML = '<div class="muted">' + (q ? '没有匹配的插件' : '暂无插件（可安装或查看 mods/projects 脚本）') + '</div>'; return; }
    list.innerHTML = visible.map(pl => {
      const name = pl.name;
      const dis = pl.path && pl.path.indexOf('.disabled') >= 0;
      const stars = localStorage.getItem('pl-rate-' + name) || '0';
      return `<div class="step" style="margin:6px 0"><span class="dot">${dis ? '⏸️' : '✅'}</span><div>
        <b>${name}</b> <span class="muted">${pl.path}</span><br>
        <button class="btn" data-pl-toggle="${name}" data-pl-dis="${dis ? 1 : 0}">${dis ? '启用' : '停用'}</button>
        ${pl.path && /[\\/]plugins[\\/]/i.test(pl.path) ? `<button class="btn danger" data-pl-remove="${name}">移除</button>` : ''}
        <span class="muted">评分:</span>
        ` + [1,2,3,4,5].map(s => `<button class="btn" data-pl-rate="${name}" data-pl-s="${s}" style="padding:2px 6px">${s <= +stars ? '★' : '☆'}</button>`).join('') + `
      </div></div>`;
    }).join('');
    list.querySelectorAll('[data-pl-toggle]').forEach(b => b.addEventListener('click', async () => {
      await invoke('plugin_toggle', { name: b.dataset.plToggle });
      refreshPluginList();
    }));
    list.querySelectorAll('[data-pl-rate]').forEach(b => b.addEventListener('click', () => {
      localStorage.setItem('pl-rate-' + b.dataset.plRate, b.dataset.plS);
      refreshPluginList();
    }));
    list.querySelectorAll('[data-pl-remove]').forEach(b => b.addEventListener('click', async () => { if (!confirm('确认移除 ' + b.dataset.plRemove + '？')) return; const r = await invoke('package_remove', { name: b.dataset.plRemove }); if (r && r.ok) refreshPluginList(); }));
  });
  const search = $('#pl-search');
  if (search && !search.dataset.bound) { search.dataset.bound = '1'; search.addEventListener('input', refreshPluginList); }
}
/* A second `function bindBrowse()` used to sit here.  JavaScript hoists
   function declarations and the LAST one wins, so it silently replaced the
   first -- which is why the OAuth authorize button, wired only in the first
   copy, did absolutely nothing when clicked.  Its unique wiring was merged
   into the surviving copy above.  Do not add a second declaration here:
   tools/infiverse_panels.test.js fails if any top-level function name is
   declared twice in this file. */
function renderPluginsAndBind() { bindPlugins(); }

function renderInimerse() {
  const steps = ['git pull', 'build.ps1', '备份旧 exe', '替换', '重启'];
  return `
  <div class="card"><h3>🧩 引擎</h3>
    <div class="step"><span class="dot">📍</span><div>路径：<span class="code" style="display:inline;padding:2px 8px">${ENGINE.path}</span>
      <span class="muted">（inimerse where）</span></div></div>
    <div class="step"><span class="dot">ℹ️</span><div>版本：${ENGINE.version} <span class="tag ok">${ENGINE.status}</span></div></div>
    <div class="row" style="margin-top:10px">
      <button class="btn primary" id="btn-update">🔄 一键更新</button>
      <button class="btn" id="btn-which">🔎 重新发现路径</button>
      <select id="update-channel" class="code"><option value="stable">Stable</option><option value="preview">Preview</option><option value="source">Source</option></select>
    </div>
    <div id="update-log" class="code hidden" style="margin-top:10px"></div>
  </div>
  <div class="card"><h3>🔎 引擎发现（inimerse where）</h3><div id="where-list" class="muted">探测中…</div></div>
  <div class="card"><h3>🗂️ 引擎版本</h3><div id="engine-versions" class="muted">扫描版本中…</div></div>
  <div class="card" id="engine-components"><h3>📦 组件化安装</h3><div id="components-list">加载中…</div></div>
  <div class="card"><h3>🛠️ Repair 自检</h3><button class="btn" id="btn-repair">扫描安装完整性</button><span id="repair-msg" class="muted" style="margin-left:8px"></span><div id="repair-list" class="code hidden" style="margin-top:10px"></div></div>
  <div class="card" id="engine-changes"><h3>📜 变更日志</h3><div id="changes-box" class="code" style="max-height:220px;overflow:auto">加载中…</div></div>
  <button class="btn" data-go="home">← 返回主页</button>`;
}

/* Inimerse 管理：一键更新真实流水线 */
function bindEngineActions() {
  const btn = $('#btn-update');
  if (!btn) return;
  invoke('inimerse_where').then(r => {
    const el = $('#where-list');
    if (!el) return;
    if (r && r.length) {
      el.innerHTML = r.map(x => `<div>📍 ${x.path} <span class="muted">(${x.size} B)</span></div>`).join('');
    } else el.textContent = '未找到 inimerse.exe';
  });
  invoke('read_changes').then(c => {
    const el = $('#changes-box');
    if (el) el.textContent = c || '（无变更日志）';
  });
  invoke('engine_versions').then(list => {
    const el = $('#engine-versions'); if (!el) return;
    el.innerHTML = list && list.length ? list.map(x => `<div class="step"><span class="dot">${x.selected ? '✅' : '⚙️'}</span><div style="flex:1"><span class="code" style="padding:3px 7px">${escapeHtml(x.path)}</span><span class="muted"> ${x.size} B</span></div><button class="btn" data-engine-select="${escapeHtml(x.path)}" ${x.selected ? 'disabled' : ''}>${x.selected ? '当前版本' : '设为默认'}</button></div>`).join('') : '<div class="muted">未发现引擎版本。可将版本放入 engines/ 或 versions/ 目录。</div>';
    el.querySelectorAll('[data-engine-select]').forEach(b => b.addEventListener('click', async () => { const r = await invoke('engine_select', { path: b.dataset.engineSelect }); if (r && r.ok) bindEngineActions(); }));
  });
  invoke('components_list').then(list => {
    const el=$('#components-list'); if(!el) return;
    el.innerHTML=(list||[]).map(c => `<div class="step"><span class="dot">${c.installed?'✅':'⬇️'}</span><div style="flex:1"><b>${escapeHtml(c.name)}</b><span class="muted"> · ${(c.size/1048576).toFixed(2)} MB${c.required?' · 必需':''}</span></div><button class="btn" data-component="${c.id}" data-installed="${c.installed?1:0}" ${c.required?'disabled':''}>${c.installed?'卸载':'安装'}</button></div>`).join('');
    el.querySelectorAll('[data-component]').forEach(b=>b.addEventListener('click',async()=>{const r=await invoke('component_set',{id:b.dataset.component,installed:b.dataset.installed!=='1'}); if(r&&r.ok) bindEngineActions();}));
  });
  const channel = $('#update-channel');
  if (channel) {
    invoke('update_channel_get').then(v => { channel.value = v || 'stable'; });
    channel.addEventListener('change', async () => { const r = await invoke('update_channel_set', { channel: channel.value }); const log = $('#update-log'); if (log) log.textContent = r && r.ok ? '更新通道已设为 ' + channel.value : '通道设置失败'; });
  }
  const repair = $('#btn-repair');
  if (repair) repair.addEventListener('click', async () => { repair.disabled=true; const r=await invoke('repair_scan'); const msg=$('#repair-msg'), box=$('#repair-list'); if(msg) msg.textContent=r&&r.ok?'✅ 核心文件完整':'⚠ 发现缺失或异常文件'; if(box){box.classList.remove('hidden'); box.textContent=(r&&r.checks||[]).map(x=>(x.ok?'✅ ':'❌ ')+x.name).join('\n');} repair.disabled=false; });
  const which = $('#btn-which');
  if (which) which.addEventListener('click', async () => {
    const r = await invoke('inimerse_where');
    const el = $('#where-list');
    if (el) el.innerHTML = r && r.length
      ? r.map(x => `<div>📍 ${escapeHtml(x.path)} <span class="muted">(${x.size} B)</span></div>`).join('')
      : '未找到 inimerse.exe';
  });
  btn.addEventListener('click', async () => {
    const logEl = $('#update-log');
    logEl.classList.remove('hidden');
    logEl.textContent = '启动流水线...';
    await invoke('update_engine');
    // 轮询日志
    const poll = setInterval(async () => {
      const log = await invoke('get_update_log');
      if (logEl) logEl.textContent = log || '（等待日志...）';
      if (log && log.includes('5/5 完成')) {
        clearInterval(poll);
        btn.textContent = '✅ 已更新（重启服务生效）';
      }
    }, 1200);
  });
}

const PLACEHOLDERS = {
  chat: `<div class="card"><h3>💬 聊天</h3><div class="muted">好友 / 群聊 / AI 好友（对接 identity_mod + ai_mod，Discord 式布局）— B2</div></div>`,
  browse: `<div class="card"><h3>🌐 资源与联机</h3><div class="muted">Inimerse 项目下载 · GitHub/B站关联 · 单机/热联机/冷联机（verse_dist + server_mod）— B3</div></div>`,
  toolbox: `<div class="card"><h3>🛠️ 工具箱</h3><div class="muted">常用工具 — B6</div></div>`,
  plugins: `<div class="card"><h3>🧲 插件库</h3><div class="muted">插件浏览与安装 — B7</div></div>`,
  settings: `<div class="card"><h3>⚡ 设置</h3>
    <div class="step"><span style="width:120px">外观</span><button class="btn" id="theme-toggle-2">切换深/浅色</button></div>
    <div class="step"><span style="width:120px">引擎路径</span><span class="code" style="display:inline;padding:2px 8px">${ENGINE.path}</span></div>
    <div class="muted" style="margin-top:8px">Infiverse 桌面应用 — B0 骨架（Tauri 壳待接）</div>
  </div>`,
};

/* ---- 模块切换 ---- */
let homeTab = 'overview';
let chatActive = '';
let CHAT_SESSIONS = [];
let AI_SESSIONS = new Set();
let current = 'home';
function renderSidebar() {
  const s = $('#sidebar-content');
  if (current === 'workbench') {
    s.innerHTML = `<div class="sb-title">项目</div>
      ${PROJECTS.map(p => `<div class="sb-item active">${p.name}</div>`).join('')}
      <div class="sb-meta">工作台 — 参数面板只读 declare 可变参数</div>`;
  } else if (current === 'inimerse') {
    s.innerHTML = `<div class="sb-title">Inimerse</div>
      <div class="sb-item active" data-engine-section="top">引擎管理</div><div class="sb-item" data-engine-section="engine-components">组件安装</div><div class="sb-item" data-engine-section="engine-changes">变更日志</div>
      <div class="sb-meta">source 一键更新：git pull → build.ps1 → 替换 → 重启</div>`;
    s.querySelectorAll('[data-engine-section]').forEach(el => el.addEventListener('click', () => {
      const id = el.dataset.engineSection;
      if (id === 'top') { $('#view-content').scrollTo({ top: 0, behavior: 'smooth' }); return; }
      const target = document.getElementById(id);
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
  } else if (current === 'home') {
    s.innerHTML = `<div class="sb-title">主页</div>
      <div class="sb-item ${homeTab === 'overview' ? 'active' : ''}" data-home-tab="overview">概览</div>
      <div class="sb-item ${homeTab === 'achievements' ? 'active' : ''}" data-home-tab="achievements">成就</div>
      <div class="sb-item ${homeTab === 'downloads' ? 'active' : ''}" data-home-tab="downloads">下载记录</div>`;
    s.querySelectorAll('[data-home-tab]').forEach(el => el.addEventListener('click', () => {
      homeTab = el.dataset.homeTab;
      renderSidebar();
      $('#view-content').innerHTML = renderHome();
      loadHomeData();
    }));
  } else {
    s.innerHTML = `<div class="sb-title">${MODULES[current].name}</div><div class="sb-item active">${MODULES[current].name}</div>`;
  }
}
function switchModule(name) {
  current = name;
  document.querySelectorAll('.ab-item[data-mod]').forEach(b => b.classList.toggle('active', b.dataset.mod === name));
  $('#view-title').textContent = MODULES[name].name;
  $('#view-sub').textContent = MODULES[name].sub;
  $('#view-content').innerHTML = name === 'chat' ? renderChat() : name === 'browse' ? renderBrowse()
    : name === 'home' ? renderHome()
    : name === 'workbench' ? renderWorkbenchIDE()
    : name === 'inimerse' ? renderInimerse()
    : name === 'toolbox' ? renderTools()
    : name === 'plugins' ? renderPlugins()
    : name === 'settings' ? renderSettings()
    : PLACEHOLDERS[name];
  renderSidebar();
  if (name === 'chat') bindChat();
  if (name === 'workbench') bindWorkbenchIDE();
  if (name === 'toolbox') bindTools();
  if (name === 'plugins') bindPlugins();
  if (name === 'inimerse') bindEngineActions();
  if (name === 'settings') bindSettings();
  if (name === 'browse') bindBrowse();
  location.hash = name;
  if (name === 'home') loadHomeData();
  if (name === 'home') bindProfileEditor();
}

/* ---- 事件 ---- */
document.querySelectorAll('.ab-item[data-mod]').forEach(b =>
  b.addEventListener('click', () => switchModule(b.dataset.mod)));

/* 启动埋点：record_run（成就统计；等 Tauri 全局就绪） */
setTimeout(() => {
  invoke('record_run').then(v => {
    if (v && v.runs) {
      const el2 = $('#hp-engine');
      if (el2) el2.textContent = '引擎：' + (ENGINE.path || '?') + ' · 已记录 ' + v.runs + ' 次运行';
    }
  });
}, 1200);

/* 启动即启动 verse 消息服务（127.0.0.1:11480，供好友消息跨端同步） */
setTimeout(() => invoke('verse_start'), 800);

/* /�˹record_run1ߡ	 */
invoke('record_run');

$('#view-content').addEventListener('click', (e) => {
  const go = e.target.closest('[data-go]');
  if (go) { switchModule(go.dataset.go); return; }
  if (e.target.closest('[data-run]')) {
    $('#view-sub').textContent = `运行 ${e.target.closest('[data-run]').dataset.run}…（对接引擎）`;
  }
  if (e.target.closest('[data-open]')) { /* 项目打开占位 */ }
});


/* 主题切换 */
function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme');
  document.documentElement.setAttribute('data-theme', cur === 'dark' ? 'light' : 'dark');
}
$('#theme-toggle').addEventListener('click', toggleTheme);
$('#view-content').addEventListener('click', (e) => { if (e.target.closest('#theme-toggle-2')) toggleTheme(); });

/* 启动 */

function renderSettings() {
  const net = JSON.parse(localStorage.getItem('net-cfg') || '{}');
  return `
  <div class="card"><h3>🌐 网络</h3>
    <div class="step"><span class="dot">📡</span><div>引擎地址：
      <input id="set-net-addr" class="code" style="width:180px" value="${net.addr || '127.0.0.1:11460'}">
      <span class="muted">（探测/联机默认）</span></div></div>
    <button class="btn primary" id="set-net-save">保存网络设置</button> <span id="set-net-msg" class="muted"></span>
  </div>
  <div class="card"><h3>🗣️ 语言</h3>
    <div class="step"><span class="dot">🌏</span><div>
      <select id="set-lang" class="code"><option value="zh">中文</option><option value="en">English</option></select>
      <span class="muted">（界面文案切换开发中，先记录偏好）</span></div></div>
  </div>
  <div class="card"><h3>📚 教程</h3>
    <div class="step"><span class="dot">📖</span><div><button class="btn" id="set-tut">打开 API_REFERENCE.md</button>
      <button class="btn" id="set-tut2">打开 ROADMAP</button></div></div>
  </div>
  <div class="card"><h3>🧹 清除缓存</h3>
    <div class="step"><span class="dot">🗑️</span><div><button class="btn danger" id="set-clear">清除本地缓存（聊天记录/脱糖输出）</button>
      <span id="set-cache-stats" class="muted">Cache stats loading…</span> <span id="set-clear-msg" class="muted"></span></div></div>
  </div>`;
}
function bindSettings() {
  const stats = $('#set-cache-stats');
  if (stats) invoke('userdata_cache_stats').then(r => { stats.textContent = r ? ('Cache: ' + (r.files || 0) + ' files, ' + (((r.bytes || 0) / 1024).toFixed(1)) + ' KB') : 'Cache stats unavailable'; }).catch(() => { stats.textContent = 'Cache stats unavailable'; });
  const lang = $('#set-lang');
  if (lang) lang.value = localStorage.getItem('lang') || 'zh';
  if (lang) lang.addEventListener('change', () => localStorage.setItem('lang', lang.value));
  const sa = $('#set-net-save');
  if (sa) sa.addEventListener('click', () => {
    const addr = $('#set-net-addr').value || '127.0.0.1:11460';
    localStorage.setItem('net-cfg', JSON.stringify({ addr }));
    const msg = $('#set-net-msg'); if (msg) msg.textContent = '✅ 已保存（探测默认改为 ' + addr + '）';
  });
  const tut = $('#set-tut');
  if (tut) tut.addEventListener('click', () => { try { window.open('file:///D:/inimerse_stable/docs/API_REFERENCE.md'); } catch (e) {} });
  const tut2 = $('#set-tut2');
  if (tut2) tut2.addEventListener('click', () => { try { window.open('file:///D:/inimerse_stable/docs/ROADMAP.md'); } catch (e) {} });
  const clr = $('#set-clear');
  if (clr) clr.addEventListener('click', async () => {
    const r = await invoke('clear_userdata_cache');
    localStorage.clear();
    const msg = $('#set-clear-msg'); if (msg) msg.textContent = '✅ 已清除（缓存文件 ' + (r && r.removed ? r.removed : 0) + ' 个）';
  });
}

async function initWorkbenchFileOpen() {
  const tauri = window.__TAURI__;
  if (!tauri) return;
  try {
    if (tauri.event && typeof tauri.event.listen === 'function') {
      await tauri.event.listen('workbench-open-file', (event) => {
        const file = event && event.payload;
        if (typeof file === 'string') wbRequestOpen(file);
      });
    }
  } catch (e) {}
  try {
    const files = await invoke('workbench_take_open_files');
    if (Array.isArray(files)) files.forEach((file) => wbRequestOpen(file));
  } catch (e) {}
}

const fromHash = location.hash.replace('#', '');
switchModule(MODULES[fromHash] ? fromHash : 'home');
initWorkbenchFileOpen();
