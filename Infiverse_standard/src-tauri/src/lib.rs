use serde::Serialize;
use std::fs;
use std::net::UdpSocket;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::sync::atomic::{AtomicBool, Ordering};
static OAUTH_RESULT: std::sync::OnceLock<Arc<Mutex<String>>> = std::sync::OnceLock::new();
fn oauth_result() -> Arc<Mutex<String>> { OAUTH_RESULT.get_or_init(|| Arc::new(Mutex::new(String::new()))).clone() }
/// The PKCE verifier for the attempt in flight.  Memory only, never on disk.
static OAUTH_VERIFIER: std::sync::OnceLock<Arc<Mutex<String>>> = std::sync::OnceLock::new();
fn oauth_verifier() -> Arc<Mutex<String>> { OAUTH_VERIFIER.get_or_init(|| Arc::new(Mutex::new(String::new()))).clone() }
static WORKBENCH_PID: std::sync::OnceLock<Arc<Mutex<Option<u32>>>> = std::sync::OnceLock::new();
static WORKBENCH_STOPPED: AtomicBool = AtomicBool::new(false);
fn workbench_pid() -> Arc<Mutex<Option<u32>>> { WORKBENCH_PID.get_or_init(|| Arc::new(Mutex::new(None))).clone() }
/* Files explicitly handed to the workbench from outside the workspace (the
 * startup argument / second-instance hand-off).  Only these external paths may
 * be read, saved or run; everything else still has to live under app_root(). */
static OPEN_FILES: std::sync::OnceLock<Arc<Mutex<std::collections::HashSet<PathBuf>>>> = std::sync::OnceLock::new();
fn open_files() -> Arc<Mutex<std::collections::HashSet<PathBuf>>> {
    OPEN_FILES.get_or_init(|| Arc::new(Mutex::new(std::collections::HashSet::new()))).clone()
}
static OPEN_QUEUE: std::sync::OnceLock<Arc<Mutex<Vec<String>>>> = std::sync::OnceLock::new();
fn open_queue() -> Arc<Mutex<Vec<String>>> {
    OPEN_QUEUE.get_or_init(|| Arc::new(Mutex::new(Vec::new()))).clone()
}
static INITIAL_ARGS_READ: AtomicBool = AtomicBool::new(false);

fn app_root() -> PathBuf {
    let exe = std::env::current_exe().unwrap_or_default();
    if let Some(parent) = exe.parent() {
        if parent.join("plugins").is_dir() || parent.join("userdata").is_dir() || parent.join("src").join("ui").is_file() {
            return parent.to_path_buf();
        }
    }
    let source_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent().map(PathBuf::from).unwrap_or_default();
    if source_root.join("src").is_dir() && source_root.join("src-tauri").is_dir() {
        return source_root;
    }
    /* Debug executable is <root>/src-tauri/target/debug/app.exe. */
    exe.parent().and_then(|p| p.parent()).and_then(|p| p.parent()).and_then(|p| p.parent())
        .map(PathBuf::from).unwrap_or_else(|| std::env::current_dir().unwrap_or_default())
}
fn user_data(name: &str) -> PathBuf { app_root().join("userdata").join(name) }
/// Where a provider's `client_secret` is kept between runs.
///
/// One file per provider so a machine can hold several, and the name is derived
/// from the provider rather than taken from the caller: a caller-supplied path
/// would turn a credential write into an arbitrary-file write.
fn oauth_secret_path(provider: &str) -> PathBuf {
    let slug: String = provider
        .trim()
        .to_ascii_lowercase()
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
        .collect();
    user_data(&format!("oauth_secret_{slug}.txt"))
}
fn engine_root() -> PathBuf {
    if let Ok(root) = std::env::var("INIMERSE_ROOT") { let p = PathBuf::from(root); if p.is_dir() { return p; } }
    app_root().parent().map(PathBuf::from).unwrap_or_else(app_root)
}

fn detect_engine() -> String {
    if let Ok(p) = std::env::var("INIMERSE_ENGINE") { if !p.trim().is_empty() && fs::metadata(p.trim()).is_ok() { return p.trim().to_string(); } }
    if let Ok(sel) = fs::read_to_string(user_data("default_engine.txt")) {
        let p = sel.trim(); if !p.is_empty() && fs::metadata(p).is_ok() { return p.to_string(); }
    }
    let local_names = if cfg!(windows) { ["inimerse.exe", "inimerse"] } else { ["inimerse", "inimerse.exe"] };
    for name in local_names { let local = app_root().join(name); if local.exists() { return local.to_string_lossy().into_owned(); } }
    if let Ok(c) = std::env::var("INIMERSE_ENGINE") { if fs::metadata(&c).is_ok() { return c; } }
    "inimerse.exe".to_string()
}

fn engine_candidates() -> Vec<PathBuf> {
    let mut out = Vec::new();
    for root in [app_root()] {
        for name in ["inimerse", "inimerse.exe"] { let direct = root.join(name); if direct.exists() { out.push(direct); } }
        for sub in ["engines", "versions"] {
            let dir = root.join(sub);
            if let Ok(rd) = fs::read_dir(dir) { for e in rd.flatten() { for name in ["inimerse", "inimerse.exe"] { let p=e.path().join(name); if p.exists() { out.push(p); } } } }
        }
    }
    out.sort(); out.dedup(); out
}

#[tauri::command]
fn engine_versions() -> serde_json::Value {
    let selected = fs::read_to_string(user_data("default_engine.txt")).unwrap_or_default();
    serde_json::Value::Array(engine_candidates().into_iter().map(|p| {
        let path=p.to_string_lossy().into_owned(); let size=fs::metadata(&p).map(|m|m.len()).unwrap_or(0);
        serde_json::json!({ "path": path, "size": size, "selected": selected.trim() == path })
    }).collect())
}

#[tauri::command]
fn engine_select(path: String) -> serde_json::Value {
    let allowed = engine_candidates().iter().any(|p| p.to_string_lossy() == path);
    if !allowed { return serde_json::json!({ "ok": false, "error": "Engine was not discovered" }); }
    let p=user_data("default_engine.txt"); if let Some(d)=p.parent(){let _=fs::create_dir_all(d);} 
    match fs::write(p, path) { Ok(()) => serde_json::json!({ "ok": true }), Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }) }
}

#[tauri::command]
fn update_channel_get() -> String { fs::read_to_string(user_data("update_channel.txt")).unwrap_or_else(|_| "stable".into()).trim().to_lowercase() }

#[tauri::command]
fn update_channel_set(channel: String) -> serde_json::Value {
    if !["stable", "preview", "source"].contains(&channel.as_str()) { return serde_json::json!({ "ok": false, "error": "Unknown channel" }); }
    let p=user_data("update_channel.txt"); if let Some(d)=p.parent(){let _=fs::create_dir_all(d);} 
    match fs::write(p, &channel) { Ok(()) => serde_json::json!({ "ok": true, "channel": channel }), Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }) }
}

fn component_defs() -> Vec<(&'static str, &'static str, u64, bool)> {
    vec![("engine", "引擎核心", 600_000, true), ("standard", "标准扩展（GUI/联机）", 1_800_000, true), ("ai", "AI 编程支持", 64_000, false), ("examples", "示例项目", 120_000, false)]
}
#[tauri::command]
fn components_list() -> serde_json::Value {
    let saved: serde_json::Value = fs::read_to_string(user_data("components.json")).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_else(|| serde_json::json!({}));
    serde_json::Value::Array(component_defs().into_iter().map(|(id,name,size,required)| {
        let installed = required || saved.get(id).and_then(|v| v.as_bool()).unwrap_or(false);
        serde_json::json!({ "id": id, "name": name, "size": size, "required": required, "installed": installed })
    }).collect())
}
#[tauri::command]
fn component_set(id: String, installed: bool) -> serde_json::Value {
    let Some((_,_,_,required)) = component_defs().into_iter().find(|(i,_,_,_)| *i == id) else { return serde_json::json!({ "ok": false, "error": "Unknown component" }); };
    if required && !installed { return serde_json::json!({ "ok": false, "error": "Required component" }); }
    let mut saved: serde_json::Map<String,serde_json::Value> = fs::read_to_string(user_data("components.json")).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_default();
    saved.insert(id, serde_json::json!(installed)); let p=user_data("components.json"); if let Some(d)=p.parent(){let _=fs::create_dir_all(d);}
    match fs::write(p, serde_json::to_string_pretty(&saved).unwrap_or_default()) { Ok(()) => serde_json::json!({ "ok": true }), Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }) }
}

#[tauri::command]
fn package_list() -> serde_json::Value { plugin_list() }

#[tauri::command]
fn verse_local_packages() -> serde_json::Value {
    let root = app_root().join("projects");
    let mut out = Vec::new();
    fn walk(dir: &std::path::Path, out: &mut Vec<serde_json::Value>) {
        let Ok(rd) = fs::read_dir(dir) else { return; };
        for e in rd.flatten() { let p = e.path(); if p.is_dir() { walk(&p, out); } else if p.extension().and_then(|x| x.to_str()) == Some("vverse") { if let Ok(m) = fs::metadata(&p) { out.push(serde_json::json!({"id": p.file_stem().and_then(|x| x.to_str()).unwrap_or(""), "path": p, "size": m.len()})); } } }
    }
    walk(&root, &mut out);
    out.sort_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
    serde_json::Value::Array(out)
}

#[tauri::command]
fn verse_package_preview(file: String) -> serde_json::Value {
    let Ok(root) = app_root().canonicalize() else { return serde_json::json!({"ok": false, "error": "workspace unavailable"}); };
    let Ok(path) = std::path::Path::new(&file).canonicalize() else { return serde_json::json!({"ok": false, "error": "package not found"}); };
    if !path.starts_with(&root) || path.extension().and_then(|x| x.to_str()) != Some("vverse") { return serde_json::json!({"ok": false, "error": "package outside workspace"}); }
    match fs::metadata(&path) { Ok(m) => serde_json::json!({"ok": true, "path": path, "size": m.len(), "readOnly": true}), Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}) }
}

#[tauri::command]
fn verse_install_package(file: String) -> serde_json::Value {
    let Ok(path) = std::path::Path::new(&file).canonicalize() else { return serde_json::json!({"ok": false, "error": "package not found"}); };
    if path.extension().and_then(|x| x.to_str()) != Some("vverse") { return serde_json::json!({"ok": false, "error": "expected .vverse package"}); }
    let id = path.file_stem().and_then(|x| x.to_str()).unwrap_or("package");
    if id.is_empty() || id.contains("..") || id.contains('/') || id.contains('\\') { return serde_json::json!({"ok": false, "error": "invalid package id"}); }
    let target_dir = app_root().join("projects"); let _ = fs::create_dir_all(&target_dir);
    let target = target_dir.join(format!("{}.vverse", id));
    match fs::copy(&path, &target) { Ok(bytes) => serde_json::json!({"ok": true, "path": target, "bytes": bytes}), Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}) }
}

#[tauri::command]
fn verse_remove_package(id: String) -> serde_json::Value {
    if id.is_empty() || id.contains("..") || id.contains('/') || id.contains('\\') { return serde_json::json!({"ok": false, "error": "invalid package id"}); }
    let target = app_root().join("projects").join(format!("{}.vverse", id));
    match fs::remove_file(&target) { Ok(()) => serde_json::json!({"ok": true}), Err(e) if e.kind() == std::io::ErrorKind::NotFound => serde_json::json!({"ok": false, "error": "package not found"}), Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}) }
}

#[tauri::command]
fn verse_run_uri(uri: String) -> serde_json::Value {
    let prefix = "verse://local/";
    if !uri.starts_with(prefix) { return serde_json::json!({"ok": false, "error": "only verse://local URIs are supported"}); }
    let rel = &uri[prefix.len()..];
    if rel.is_empty() || rel.contains("..") || rel.contains('\\') { return serde_json::json!({"ok": false, "error": "invalid local package path"}); }
    let projects = app_root().join("projects");
    let pkg = projects.join(rel);
    let Ok(canonical) = pkg.canonicalize() else { return serde_json::json!({"ok": false, "error": "package not found"}); };
    if !canonical.starts_with(&projects) { return serde_json::json!({"ok": false, "error": "package outside workspace"}); }
    if canonical.extension().and_then(|x| x.to_str()) != Some("vverse") || !canonical.is_file() { return serde_json::json!({"ok": false, "error": "package not found"}); }
    let script = user_data(".verse_launch.im");
    let _ = fs::create_dir_all(app_root().join("userdata"));
    let source = format!("verse_open(\"{}\")\n", uri.replace('"', ""));
    if let Err(e) = fs::write(&script, source) { return serde_json::json!({"ok": false, "error": e.to_string()}); }
    let result = std::process::Command::new(detect_engine()).args(["--safe", "--time-limit", "10", &script.to_string_lossy()]).output();
    let _ = fs::remove_file(&script);
    match result { Ok(o) => serde_json::json!({"ok": o.status.success(), "code": o.status.code().unwrap_or(-1), "stdout": String::from_utf8_lossy(&o.stdout), "stderr": String::from_utf8_lossy(&o.stderr)}), Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}) }
}

#[tauri::command]
fn package_remove(name: String) -> serde_json::Value {
    if name.contains('/') || name.contains('\\') || name.contains("..") { return serde_json::json!({ "ok": false, "error": "Invalid package name" }); }
    let p=app_root().join("plugins").join(&name);
    if p.extension().and_then(|s|s.to_str()) != Some("im") { return serde_json::json!({ "ok": false, "error": "Only .im packages can be removed" }); }
    match fs::remove_file(p) { Ok(()) => serde_json::json!({ "ok": true }), Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }) }
}

#[tauri::command]
fn repair_scan() -> serde_json::Value {
    let engine = detect_engine();
    WORKBENCH_STOPPED.store(false, Ordering::SeqCst);
    let checks = vec![
        ("engine", "当前引擎", fs::metadata(&engine).map(|m| m.len()).unwrap_or(0) > 100_000),
        ("userdata", "用户数据目录", app_root().join("userdata").is_dir()),
        ("plugins", "插件目录", app_root().join("plugins").is_dir()),
        ("ui", "UI 资源", app_root().join("src/ui/index.html").is_file()),
    ];
    let missing: Vec<serde_json::Value> = checks.iter().filter(|(_,_,ok)| !*ok).map(|(id,name,_)| serde_json::json!({ "id": id, "name": name })).collect();
    serde_json::json!({ "ok": missing.is_empty(), "engine": engine, "checks": checks.into_iter().map(|(id,name,ok)| serde_json::json!({"id":id,"name":name,"ok":ok})).collect::<Vec<_>>(), "missing": missing })
}

#[tauri::command]
fn tool_files() -> serde_json::Value {
    let mut arr: Vec<String> = Vec::new();
    let dirs = [app_root(), app_root().join("projects")];
    for d in dirs {
        if let Ok(rd) = std::fs::read_dir(&d) {
            for e in rd.flatten() {
                let p = e.path();
                if p.extension().map(|x| x == "im").unwrap_or(false) {
                    arr.push(p.to_string_lossy().to_string());
                }
            }
        }
    }
    serde_json::Value::Array(arr.iter().map(|s| serde_json::json!(s)).collect())
}

#[tauri::command]
fn tool_lint(path: String) -> String {
    let engine = detect_engine();
    if let Ok(o) = std::process::Command::new(&engine).args(["--lint", &path]).output() {
        let mut s = String::from_utf8_lossy(&o.stdout).to_string();
        s.push_str(&String::from_utf8_lossy(&o.stderr));
        return s;
    }
    "无法运行引擎".to_string()
}

#[tauri::command]
fn tool_stats(path: String) -> serde_json::Value {
    if let Ok(src) = std::fs::read_to_string(&path) {
        let lines = src.lines().count();
        let code = src.lines().filter(|l| {
            let t = l.trim();
            !t.is_empty() && !t.starts_with('#') && !t.starts_with("//")
        }).count();
        let fns = src.matches("func ").count() + src.matches("task ").count() + src.matches("thread ").count();
        return serde_json::json!({ "lines": lines, "code": code, "comments": lines.saturating_sub(code), "fns": fns });
    }
    serde_json::json!({ "lines": 0, "code": 0, "comments": 0, "fns": 0 })
}

#[tauri::command]
fn tool_desugar(path: String) -> String {
    let out = user_data("desugar_out.im");
    let engine = detect_engine();
    let out_s = out.to_string_lossy().into_owned();
    if let Ok(o) = std::process::Command::new(&engine).args(["--desugar", &path, &out_s]).output() {
        if o.status.success() {
            return std::fs::read_to_string(out).unwrap_or_default();
        }
        return format!("失败：{}", String::from_utf8_lossy(&o.stderr));
    }
    "无法运行引擎".to_string()
}

#[tauri::command]
fn backup_list() -> serde_json::Value {
    let mut arr: Vec<String> = Vec::new();
    if let Ok(rd) = std::fs::read_dir(user_data("backups")) {
        for e in rd.flatten() {
            let n = e.file_name().to_string_lossy().to_string();
            if n.starts_with("inimerse_") { arr.push(n); }
        }
    }
    arr.sort();
    arr.reverse();
    serde_json::Value::Array(arr.iter().map(|s| serde_json::json!(s)).collect())
}

#[tauri::command]
fn plugin_list() -> serde_json::Value {
    let mut arr = Vec::new();
    let dirs = [app_root().join("plugins"), app_root().join("src"), app_root().join("projects"), app_root().join("mods")];
    for d in dirs {
        if let Ok(rd) = std::fs::read_dir(&d) {
            for e in rd.flatten() {
                let p = e.path();
                if p.extension().map(|x| x == "im").unwrap_or(false) {
                    arr.push(serde_json::json!({ "path": p.to_string_lossy().to_string(), "name": p.file_name().unwrap_or_default().to_string_lossy().to_string() }));
                }
            }
        }
    }
    serde_json::Value::Array(arr)
}

#[tauri::command]
fn verse_save_node(friend_id: String, node: String) -> bool {
    if let Ok(s) = std::fs::read_to_string(user_data("friends.json")) {
        if let Ok(mut v) = serde_json::from_str::<serde_json::Value>(&s) {
            if let Some(fs) = v["friends"].as_array_mut() {
                for f in fs {
                    if f["id"].as_str() == Some(&friend_id) {
                        f["node"] = serde_json::Value::String(node.clone());
                        return std::fs::write(user_data("friends.json"), serde_json::to_string_pretty(&v).unwrap_or_default()).is_ok();
                    }
                }
            }
        }
    }
    false
}

#[derive(Serialize, Default)]
struct Identity {
    id: String,
    name: String,
    avatar: String,
    bio: String,
    created: u64,
    verse: String,
}

#[tauri::command]
fn get_identity() -> Identity {
    let mut id = Identity {
        id: "u_0000000000000000".into(),
        name: "Infiverse 用户".into(),
        ..Default::default()
    };
    let local = user_data("profile.json");
    let candidates = [local, user_data("profile.json")];
    for p in candidates {
        if let Ok(s) = fs::read_to_string(&p) {
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&s) {
                id.id = v["id"].as_str().unwrap_or(&id.id).to_string();
                id.name = v["name"].as_str().unwrap_or(&id.name).to_string();
                id.avatar = v["avatar"].as_str().unwrap_or("").to_string();
                id.bio = v["bio"].as_str().unwrap_or("").to_string();
                id.created = v["created"].as_u64().unwrap_or(0);
            }
            break;
        }
    }
    id.verse = format!("verse://hub/{}", id.id);
    id
}

#[tauri::command]
fn update_identity(name: String, avatar: String, bio: String) -> serde_json::Value {
    let clean = |s: String| s.chars().take(160).collect::<String>();
    let old = get_identity();
    let value = serde_json::json!({"id":old.id,"name":clean(name),"avatar":clean(avatar),"bio":clean(bio),"created":old.created});
    let path = user_data("profile.json");
    if let Some(parent) = path.parent() { let _ = fs::create_dir_all(parent); }
    match fs::write(path, serde_json::to_string_pretty(&value).unwrap_or_default()) {
        Ok(()) => serde_json::json!({"ok":true}),
        Err(e) => serde_json::json!({"ok":false,"error":e.to_string()}),
    }
}

#[tauri::command]
fn get_local_ip() -> Vec<String> {
    let mut ips = Vec::new();
    if let Ok(sock) = UdpSocket::bind("0.0.0.0:0") {
        if sock.connect("8.8.8.8:80").is_ok() {
            if let Ok(addr) = sock.local_addr() {
                let ip = addr.ip().to_string();
                if ip != "0.0.0.0" {
                    ips.push(ip);
                }
            }
        }
    }
    ips
}

#[tauri::command]
fn get_engine_info() -> serde_json::Value {
    let local = app_root().join("inimerse.exe");
    let mut path = if local.exists() { local.to_string_lossy().into_owned() } else { String::new() };
    if path.is_empty() { path = detect_engine(); }
    let size = if !path.is_empty() {
        fs::metadata(&path).map(|m| m.len()).unwrap_or(0)
    } else {
        0
    };
    serde_json::json!({ "path": path, "size": size })
}

#[tauri::command]
fn get_qr_svg(text: String) -> String {
    match qrcode::QrCode::new(text.as_bytes()) {
        Ok(code) => code
            .render::<qrcode::render::svg::Color>()
            .min_dimensions(180, 180)
            .build(),
        Err(_) => String::new(),
    }
}

fn stats_path() -> std::path::PathBuf {
    user_data("stats.json")
}

fn chrono_now() -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let days = (secs / 86400) as i64;
    let h = (secs % 86400) / 3600;
    let m = (secs % 3600) / 60;
    let s = secs % 60;
    let (y, mo, d) = civil_from_days(days);
    format!("{}-{:02}-{:02} {:02}:{:02}:{:02}", y, mo, d, h, m, s)
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = (z - era * 146097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as i64;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as i64;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

#[tauri::command]
fn record_run() -> serde_json::Value {
    let p = stats_path();
    if let Some(dir) = p.parent() {
        let _ = fs::create_dir_all(dir);
    }
    let mut runs = 0u64;
    let mut first = String::new();
    if let Ok(s) = fs::read_to_string(&p) {
        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&s) {
            runs = v["runs"].as_u64().unwrap_or(0);
            first = v["first"].as_str().unwrap_or("").to_string();
        }
    }
    runs += 1;
    if first.is_empty() {
        first = chrono_now();
    }
    let v = serde_json::json!({ "runs": runs, "first": first, "last": chrono_now() });
    let _ = fs::write(&p, serde_json::to_string_pretty(&v).unwrap_or_default());
    v
}

#[tauri::command]
fn get_achievements() -> serde_json::Value {
    let mut runs = 0u64;
    let mut first = String::new();
    if let Ok(s) = fs::read_to_string(stats_path()) {
        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&s) {
            runs = v["runs"].as_u64().unwrap_or(0);
            first = v["first"].as_str().unwrap_or("").to_string();
        }
    }
    let items = vec![
        serde_json::json!({ "icon": "R", "name": "首次运行", "desc": "启动 Inimerse 桌面应用", "done": runs >= 1 }),
        serde_json::json!({ "icon": "P", "name": "常驻用户", "desc": "累计运行 10 次", "done": runs >= 10 }),
        serde_json::json!({ "icon": "S", "name": "深度用户", "desc": "累计运行 50 次", "done": runs >= 50 }),
        serde_json::json!({ "icon": "T", "name": "骨灰玩家", "desc": "累计运行 100 次", "done": runs >= 100 }),
        serde_json::json!({ "icon": "W", "name": "联机先锋", "desc": "完成一次 verse 联机", "done": false }),
    ];
    serde_json::json!({ "runs": runs, "first": first, "items": items })
}


fn run_cmd(prog: &str, args: &[&str], out: &mut String) -> i32 {
    use std::process::Command;
    match Command::new(prog).args(args).output() {
        Ok(o) => {
            out.push_str(&String::from_utf8_lossy(&o.stdout));
            out.push_str(&String::from_utf8_lossy(&o.stderr));
            o.status.code().unwrap_or(-1)
        }
        Err(e) => {
            out.push_str(&format!("[err] {}\n", e));
            -1
        }
    }
}

fn update_log_path() -> std::path::PathBuf {
    user_data("update.log")
}

#[tauri::command]
fn update_engine() -> bool {
    std::thread::spawn(move || {
        let log = update_log_path();
        if let Some(dir) = log.parent() {
            let _ = fs::create_dir_all(dir);
        }
        let mut out = String::new();
        macro_rules! step {
            ($s:expr) => {
                out.push_str(&format!("[{}] {}\n", chrono_now(), $s));
                let _ = fs::write(&log, &out);
            };
        }
        step!("== 一键更新开始 ==");
        let root = engine_root(); let root_s = root.to_string_lossy().into_owned();
        step!("1/5 git pull");
        if root.join(".git").is_dir() {
            let _ = run_cmd("git", &["-C", &root_s, "pull"], &mut out);
        } else {
            out.push_str("[warn] 非 git 仓库，跳过 git pull（直接本地构建）\n");
        }
        step!("2/5 构建引擎 build.ps1");
        let build = root.join("build.ps1"); let build_s = build.to_string_lossy().into_owned();
        if build.is_file() { let _ = run_cmd("powershell", &["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", &build_s], &mut out); }
        step!("3/5 备份旧引擎");
        let stamp = chrono_now().replace([':', ' ', '-'], "");
        let backup_dir = user_data(&format!("backups/inimerse_{}_auto", stamp));
        let _ = fs::create_dir_all(&backup_dir);
        let engine = detect_engine();
        if fs::metadata(&engine).is_ok() {
            let _ = fs::copy(&engine, backup_dir.join(if cfg!(windows) { "inimerse.exe" } else { "inimerse" }));
            out.push_str(&format!("备份到 {}\n", backup_dir.to_string_lossy()));
        }
        step!("4/5 部署（build.ps1 已部署到 %USERPROFILE%/Infiverse）");
        step!("5/5 完成。运行中的服务需重启才能使用新引擎。");
        let _ = fs::write(&log, &out);
    });
    true
}

#[tauri::command]
fn get_update_log() -> String {
    fs::read_to_string(update_log_path()).unwrap_or_default()
}

fn json_escape(s: &str) -> String {
    let mut o = String::new();
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            '\r' => o.push_str("\\r"),
            '\t' => o.push_str("\\t"),
            _ => o.push(c),
        }
    }
    o
}
fn unescape_json(s: &str) -> String {
    s.replace("\\n", "\n").replace("\\\"", "\"").replace("\\\\", "\\")
}
#[tauri::command]
fn ai_chat(text: String) -> String {
    
use std::io::{Read, Write};
    use std::net::TcpStream;
    let body = format!(
        "{{\"model\":\"Qwen2.5-7B-Instruct:latest\",\"messages\":[{{\"role\":\"user\",\"content\":\"{}\"}}],\"stream\":false,\"options\":{{\"temperature\":0.7}}}}",
        json_escape(&text)
    );
    let req = format!(
        "POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1:11434\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(), body
    );
    match TcpStream::connect("127.0.0.1:11434") {
        Ok(mut s) => {
            let _ = s.set_read_timeout(Some(std::time::Duration::from_secs(120)));
            let _ = s.write_all(req.as_bytes());
            let mut buf = Vec::new();
            let _ = s.read_to_end(&mut buf);
            let resp = String::from_utf8_lossy(&buf);
            if let Some(pos) = resp.rfind("\\\"content\\\":\\\"") {
                let rest = &resp[pos + 11..];
                if let Some(end) = rest.find('"') {
                    return unescape_json(&rest[..end]);
                }
            }
            "（Ollama 无有效响应）".to_string()
        }
        Err(_) => "（Ollama 未启动：127.0.0.1:11434）".to_string(),
    }
}

#[tauri::command]
fn chat_save(session: String, messages: String) -> bool {
    let dir = app_root().join("userdata").join("messages");
    let _ = std::fs::create_dir_all(&dir);
    std::fs::write(dir.join(format!("{}.json", session)), messages).is_ok()
}

#[tauri::command]
fn chat_load(session: String) -> String {
    std::fs::read_to_string(app_root().join("userdata").join("messages").join(format!("{}.json", session))).unwrap_or_default()
}

#[tauri::command]
fn friends_list() -> serde_json::Value {
    let mut arr: Vec<serde_json::Value> = Vec::new();
    if let Ok(s) = std::fs::read_to_string(user_data("friends.json")) {
        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&s) {
            if let Some(fs) = v["friends"].as_array() {
                for f in fs {
                    let is_ai = f["is_ai"].as_i64().unwrap_or(0) == 1;
                    arr.push(serde_json::json!({
                        "id": f["id"].as_str().unwrap_or(""),
                        "name": f["name"].as_str().unwrap_or("好友"),
                        "is_ai": is_ai,
                        "avatar": if is_ai { "🤖" } else { "👤" },
                        "hint": if is_ai { "AI 好友（Qwen2.5-7B）" } else { "verse 好友" },
                        "node": f["node"].as_str().unwrap_or(""),
                    }));
                }
            }
        }
    }
    serde_json::Value::Array(arr)
}

#[tauri::command]
fn browse_list() -> serde_json::Value {
    serde_json::json!([
        { "name": "Inimerse 标准版", "ver": "0.9.6", "size": "7.2 MB", "state": "已安装", "desc": "引擎 + 标准模组 + 契约测试" },
        { "name": "Inimerse 桌面应用", "ver": "0.1.0-B2", "size": "12.5 MB", "state": "运行中", "desc": "Tauri 壳 + 8 模块（当前项目）" },
        { "name": "示例项目·贪吃蛇", "ver": "0.2.0", "size": "1.1 MB", "state": "可下载", "desc": "精灵 + 实体 + 键盘输入教学" },
        { "name": "示例项目·平台跳跃", "ver": "0.1.0", "size": "1.8 MB", "state": "可下载", "desc": "物理 + 关卡 + 音效教学" },
        { "name": "AI 编译辅助规则包", "ver": "1.0.0", "size": "64 KB", "state": "可下载", "desc": "--lint 规则 + ai_code_check 提示词" }
    ])
}


const SNAKE_IM: &str = "# 贪吃蛇简化示例（教学）\n# 实体系统 + 空间网格 + 批量渲染\nentity_spawn(16, 12, \"snake_head\")\nentity_set(\"snake_head\", \"hp\", 3)\nsay \"snake: at \" + entity_get(\"snake_head\", \"x\") + \",\" + entity_get(\"snake_head\", \"y\")\nsay \"snake: neighbors=\" + len(entity_neighbors(16, 12, 2))\nsay \"snake demo ok\"\n";

const PLATFORM_IM: &str = "# 平台跳跃简化示例（教学）\n# 实体 + 重力/弹跳\nentity_spawn(10, 10, \"player\")\nentity_set(\"player\", \"hp\", 100)\nentity_set(\"player\", \"vy\", 0)\nsay \"platform: player hp=\" + entity_get(\"player\", \"hp\")\nsay \"platform demo ok\"\n";

#[tauri::command]
fn browse_download(name: String) -> serde_json::Value {
    let (dir, im) = match name.as_str() {
        "示例项目·贪吃蛇" => ("snake", SNAKE_IM),
        "示例项目·平台跳跃" => ("platform", PLATFORM_IM),
        _ => return serde_json::json!({ "name": name, "state": "未知项目", "out": "" }),
    };
    let base = app_root().join("projects").join(&dir).to_string_lossy().into_owned();
    let _ = std::fs::create_dir_all(&base);
    let _ = std::fs::write(format!("{}/main.im", base), im);
    let _ = std::fs::write(format!("{}/README.md", base), format!("# {}（桌面应用下载）\n\n隔离校验通过即视为可运行。\n", name));
    // isolate_run 校验：--safe --low-config --time-limit 5
    let engine = detect_engine();
    let out = if engine.is_empty() {
        "未找到引擎".to_string()
    } else {
        match std::process::Command::new(&engine)
            .args(["--safe", "--low-config", "--time-limit", "5", &format!("{}/main.im", base)])
            .output() {
            Ok(o) => {
                let code = o.status.code().unwrap_or(-1);
                let mut s = String::from_utf8_lossy(&o.stdout).to_string();
                let se = String::from_utf8_lossy(&o.stderr);
                if !se.trim().is_empty() { s.push_str(&format!(" [stderr] {}", &se.chars().take(200).collect::<String>())); }
                s = s.chars().take(300).collect();
                format!("exit={} out={}", code, s.trim())
            }
            Err(e) => format!("启动引擎失败: {}", e),
        }
    };
    let ok = out.starts_with("exit=0");
    serde_json::json!({ "name": name, "state": if ok { "已下载" } else { "校验失败" }, "out": out, "dir": base })
}

/* Download a Hub package into the workspace only after an explicit SHA-256
 * check.  curl is used as the small, already-available transport on both
 * Windows and POSIX; no URL or package name is passed through a shell. */
#[tauri::command]
fn hub_download_install(base_url: String, id: String, expected_hash: String) -> serde_json::Value {
    let valid_id = !id.is_empty() && id.len() <= 120 && id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'));
    let base = base_url.trim_end_matches('/');
    let valid_url = (base.starts_with("https://") || base.starts_with("http://")) && !base.chars().any(|c| c.is_whitespace() || c == '"' || c == '\\');
    let hash = expected_hash.trim().to_ascii_lowercase();
    let valid_hash = hash.len() == 64 && hash.chars().all(|c| c.is_ascii_hexdigit());
    if !valid_id || !valid_url || !valid_hash { return serde_json::json!({"ok": false, "error": "invalid Hub URL, package id, or SHA-256"}); }
    let projects = app_root().join("projects");
    if fs::create_dir_all(&projects).is_err() { return serde_json::json!({"ok": false, "error": "cannot create projects directory"}); }
    let target = projects.join(format!("{}.vverse", id));
    let temp = projects.join(format!(".{}.vverse.download-{}", id, std::process::id()));
    let url = format!("{}/package/{}", base, id);
    let curl = if cfg!(windows) { "curl.exe" } else { "curl" };
    let fetch = std::process::Command::new(curl).args(["-fsSL", "--max-time", "30", &url, "-o"]).arg(&temp).output();
    if fetch.is_err() || !fetch.as_ref().map(|o| o.status.success()).unwrap_or(false) {
        let _ = fs::remove_file(&temp);
        return serde_json::json!({"ok": false, "error": "Hub download failed"});
    }
    let actual = if cfg!(windows) {
        std::process::Command::new("certutil").args(["-hashfile"]).arg(&temp).arg("SHA256").output().ok()
            .and_then(|o| String::from_utf8(o.stdout).ok())
            .and_then(|s| s.lines().find(|l| l.trim().len() == 64).map(|l| l.trim().to_ascii_lowercase()))
    } else {
        std::process::Command::new("sha256sum").arg(&temp).output().ok()
            .and_then(|o| String::from_utf8(o.stdout).ok())
            .and_then(|s| s.split_whitespace().next().map(|v| v.to_ascii_lowercase()))
    };
    if actual.as_deref() != Some(hash.as_str()) {
        let _ = fs::remove_file(&temp);
        return serde_json::json!({"ok": false, "error": "Hub package digest mismatch", "expected": hash, "actual": actual});
    }
    if fs::rename(&temp, &target).is_err() {
        let _ = fs::remove_file(&temp);
        return serde_json::json!({"ok": false, "error": "cannot install package"});
    }
    let size = fs::metadata(&target).map(|m| m.len()).unwrap_or(0);
    serde_json::json!({"ok": true, "id": id, "path": target, "size": size, "sha256": hash})
}

#[tauri::command]
fn hub_download_install_run(base_url: String, id: String, expected_hash: String) -> serde_json::Value {
    let installed = hub_download_install(base_url, id.clone(), expected_hash);
    if !installed["ok"].as_bool().unwrap_or(false) { return installed; }
    let launched = verse_run_uri(format!("verse://local/{}.vverse", id));
    serde_json::json!({
        "ok": launched["ok"].as_bool().unwrap_or(false),
        "installed": installed,
        "launch": launched
    })
}

#[tauri::command]
fn verse_ping(addr: String) -> serde_json::Value {
    use std::net::{TcpStream, ToSocketAddrs};
    use std::time::{Duration, Instant};
    let addr = if addr.is_empty() { "127.0.0.1:11440".to_string() } else { addr };
    let start = Instant::now();
    let ok = if let Ok(mut addrs) = addr.to_socket_addrs() {
        if let Some(sa) = addrs.next() {
            TcpStream::connect_timeout(&sa, Duration::from_secs(2)).is_ok()
        } else { false }
    } else { false };
    serde_json::json!({ "addr": addr, "ok": ok, "ms": start.elapsed().as_millis() })
}


#[tauri::command]
fn get_public_ip() -> String {
    for url in ["http://ifconfig.me/ip", "http://icanhazip.com", "http://ip.3322.net"] {
        if let Ok(o) = std::process::Command::new("curl.exe").args(["-s", "-m", "5", url]).output() {
            let s = String::from_utf8_lossy(&o.stdout).trim().to_string();
            if !s.is_empty() { return s; }
        }
    }
    String::new()
}



#[tauri::command]
fn inimerse_where() -> serde_json::Value {
    let mut found: Vec<serde_json::Value> = Vec::new();
    let mut seen = std::collections::HashSet::new();
    let candidates = [app_root().join("inimerse.exe")];
    for c in candidates {
        if fs::metadata(&c).is_ok() {
            let path = c.to_string_lossy().into_owned();
            let size = fs::metadata(&c).map(|m| m.len()).unwrap_or(0);
            found.push(serde_json::json!({ "path": path, "size": size }));
            seen.insert(path);
        }
    }
    if let Ok(path) = std::env::var("PATH") {
        for d in path.split(';') {
            if d.is_empty() { continue; }
            let p = format!("{}/inimerse.exe", d.trim_end_matches('\\'));
            if fs::metadata(&p).is_ok() && !seen.contains(&p) {
                let size = fs::metadata(&p).map(|m| m.len()).unwrap_or(0);
                found.push(serde_json::json!({ "path": p, "size": size }));
                seen.insert(p);
            }
        }
    }
    serde_json::json!(found)
}

#[tauri::command]
fn read_changes() -> String {
    let root = app_root();
    let files = [root.join("docs/CHANGES.txt"), root.join("CHANGES.txt"), root.join("ROADMAP.md")];
    for f in files {
        if fs::metadata(&f).is_ok() {
            if let Ok(s) = fs::read_to_string(f) { return s; }
        }
    }
    if let Ok(rd) = fs::read_dir("D:/backup") {
        let mut b: Vec<String> = Vec::new();
        for e in rd.flatten() { let n = e.file_name().to_string_lossy().to_string(); if n.starts_with("inimerse_") { b.push(n); } }
        b.sort();
        if let Some(n) = b.pop() {
            let f = format!("D:/backup/{}/CHANGES.txt", n);
            if fs::metadata(&f).is_ok() {
                if let Ok(s) = fs::read_to_string(&f) { return s; }
            }
        }
    }
    "（无变更日志）".into()
}

#[tauri::command]
fn plugin_install(path: String) -> serde_json::Value {
    let dir = app_root().join("plugins");
    let _ = fs::create_dir_all(&dir);
    let name = std::path::Path::new(&path).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| "plugin.im".into());
    let dst = dir.join(&name);
    match fs::copy(&path, &dst) {
        Ok(_) => serde_json::json!({ "ok": true, "name": name, "dst": dst.to_string_lossy() }),
        Err(e) => serde_json::json!({ "ok": false, "err": e.to_string() }),
    }
}

#[tauri::command]
fn plugin_toggle(name: String) -> bool {
    let dir = app_root().join("plugins");
    let base = dir.join(&name);
    let dis = dir.join(format!("{}.disabled", name));
    if fs::metadata(&dis).is_ok() {
        return fs::rename(&dis, &base).is_ok();
    }
    if fs::metadata(&base).is_ok() {
        return fs::rename(&base, &dis).is_ok();
    }
    false
}

#[tauri::command]
fn clear_userdata_cache() -> serde_json::Value {
    let mut removed = 0usize;
    let dirs = [app_root().join("userdata")];
    for dir in dirs {
        if let Ok(rd) = fs::read_dir(&dir) {
            for e in rd.flatten() {
                let p = e.path();
                let n = e.file_name().to_string_lossy().to_string();
                if n.starts_with("chat_") || n.ends_with(".disabled") || n.starts_with("desugar_") {
                    if fs::remove_file(&p).is_ok() { removed += 1; }
                }
            }
        }
    }
    serde_json::json!({ "removed": removed })
}

#[tauri::command]
fn userdata_cache_stats() -> serde_json::Value {
    let dir = app_root().join("userdata"); let mut files = 0usize; let mut bytes = 0u64;
    if let Ok(rd) = fs::read_dir(&dir) { for e in rd.flatten() { if let Ok(m) = fs::metadata(e.path()) { if m.is_file() { files += 1; bytes += m.len(); } } } }
    serde_json::json!({"files": files, "bytes": bytes, "path": dir})
}

fn parse_declares(src: &str) -> Vec<serde_json::Value> {
    let mut out = Vec::new();
    let mut rest = src;
    while let Some(start) = rest.find("declare") {
        let after = &rest[start + 7..];
        let mut s = after;
        while s.starts_with(|c: char| c.is_whitespace()) { s = &s[1..]; }
        if s.starts_with('{') {
            if let Some(end) = s.find('}') {
                let body = &s[1..end];
                for item in body.split(|c| c == ',' || c == ';' || c == '\n') {
                    let item = item.trim();
                    if item.is_empty() { continue; }
                    let bytes = item.as_bytes();
                    let mut k = 0;
                    while k < bytes.len() && !bytes[k].is_ascii_digit() { k += 1; }
                    let kind = &item[..k];
                    let mut d = k;
                    while d < bytes.len() && bytes[d].is_ascii_digit() { d += 1; }
                    let num: i64 = item[k..d].parse().unwrap_or(0);
                    let unit = &item[d..];
                    out.push(serde_json::json!({ "key": kind, "val": num, "unit": unit }));
                }
                rest = &s[end + 1..];
                continue;
            }
        }
        rest = after;
    }
    out
}

/// First positional `.im` file passed on the command line (argv[0] is the
/// executable).  Relative paths are resolved against the process cwd.
fn first_im_arg(args: &[String], cwd: &str) -> Option<String> {
    for arg in args.iter().skip(1) {
        if arg.is_empty() || arg.starts_with('-') { continue; }
        let path = Path::new(arg);
        let is_im = path.extension().and_then(|s| s.to_str())
            .map(|s| s.eq_ignore_ascii_case("im")).unwrap_or(false);
        if !is_im { continue; }
        let absolute = if path.is_absolute() { path.to_path_buf() } else { Path::new(cwd).join(path) };
        if absolute.is_file() {
            return Some(fs::canonicalize(&absolute).unwrap_or(absolute).to_string_lossy().into_owned());
        }
    }
    None
}

/// Record a file the workbench was asked to open (startup argv or a second
/// launch) and queue it for the frontend.  Returns the canonical path.
fn register_open_file(path: String) -> String {
    let raw = PathBuf::from(&path);
    let resolved = fs::canonicalize(&raw).unwrap_or(raw);
    if let Ok(mut set) = open_files().lock() { set.insert(resolved.clone()); }
    let canonical = resolved.to_string_lossy().into_owned();
    if let Ok(mut queue) = open_queue().lock() {
        if !queue.iter().any(|p| p == &canonical) { queue.push(canonical.clone()); }
    }
    canonical
}

/// Consume the first launch's command line once (idempotent).
fn queue_initial_open() {
    if INITIAL_ARGS_READ.swap(true, Ordering::SeqCst) { return; }
    let args: Vec<String> = std::env::args().collect();
    let cwd = std::env::current_dir().unwrap_or_default();
    if let Some(file) = first_im_arg(&args, &cwd.to_string_lossy()) {
        register_open_file(file);
    }
}

fn focus_main_window(app: &tauri::AppHandle) {
    use tauri::Manager;
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[tauri::command]
fn workbench_take_open_files() -> Vec<String> {
    queue_initial_open();
    let mut queue = open_queue();
    match queue.lock() {
        Ok(mut pending) => pending.drain(..).collect(),
        Err(_) => Vec::new(),
    }
}

#[tauri::command]
fn workbench_load() -> serde_json::Value {
    let mut files: Vec<serde_json::Value> = Vec::new();
    let mut push_file = |path: &str| {
        if let Ok(src) = std::fs::read_to_string(path) {
            let declares = parse_declares(&src);
            files.push(serde_json::json!({ "file": path, "declares": declares }));
        }
    };
    if let Ok(entries) = std::fs::read_dir(app_root().join("plugins")) {
        for e in entries.flatten() {
            let path = e.path();
            if path.extension().and_then(|x| x.to_str()) == Some("im") {
                push_file(path.to_str().unwrap_or(""));
            }
        }
    }
    if let Ok(entries) = std::fs::read_dir(app_root().join("projects")) {
        for e in entries.flatten() {
            let path = e.path();
            if path.is_dir() {
                let main = path.join("main.im");
                if main.exists() { push_file(main.to_str().unwrap_or("")); }
            }
        }
    }
    files.sort_by(|a, b| a["file"].as_str().cmp(&b["file"].as_str()));
    serde_json::json!(files)
}

#[tauri::command]
fn workbench_root() -> String { app_root().to_string_lossy().into_owned() }

#[tauri::command]
fn workbench_create_project(name: String) -> serde_json::Value {
    let valid = !name.is_empty() && name.len() <= 48 && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
    if !valid { return serde_json::json!({ "ok": false, "error": "Use 1-48 letters, numbers, _ or -" }); }
    let dir = app_root().join("projects").join(&name);
    let file = dir.join("main.im");
    if file.exists() { return serde_json::json!({ "ok": false, "error": "Project already exists" }); }
    let template = format!("# {}\n# Infiverse project\n\ndeclare {{ mem64MB, time10s }}\n\nsay \"Hello from {}\"\n", name, name);
    match fs::create_dir_all(&dir).and_then(|_| fs::write(&file, template)) {
        Ok(()) => serde_json::json!({ "ok": true, "file": file.to_string_lossy() }),
        Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }),
    }
}

fn collect_workbench_tree(dir: &Path, depth: usize, out: &mut Vec<serde_json::Value>) {
    if depth > 8 { return; }
    let Ok(read) = fs::read_dir(dir) else { return; };
    let mut entries: Vec<fs::DirEntry> = read.flatten().collect();
    entries.sort_by_key(|e| {
        let is_file = e.file_type().map(|t| t.is_file()).unwrap_or(true);
        (is_file, e.file_name().to_string_lossy().to_ascii_lowercase())
    });
    for entry in entries {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with('.') || name == "target" || name == "node_modules" { continue; }
        let Ok(file_type) = entry.file_type() else { continue; };
        let path = entry.path();
        let path_text = path.to_string_lossy().into_owned();
        if file_type.is_dir() {
            let mut children = Vec::new();
            collect_workbench_tree(&path, depth + 1, &mut children);
            out.push(serde_json::json!({
                "name": name, "path": path_text, "kind": "dir", "children": children
            }));
        } else if file_type.is_file() {
            let ext = path.extension().and_then(|s| s.to_str())
                .map(|s| s.to_ascii_lowercase()).unwrap_or_default();
            let declares = if ext == "im" {
                fs::read_to_string(&path).map(|src| parse_declares(&src)).unwrap_or_default()
            } else { Vec::new() };
            out.push(serde_json::json!({
                "name": name, "path": path_text, "kind": "file", "ext": ext, "declares": declares
            }));
        }
    }
}

/// Recursive explorer listing for `projects/` and `plugins/`.  `workbench_load`
/// remains the flat, declare-oriented API; this one is the tree the file
/// explorer renders.  Hidden directories, `target/` and `node_modules/` are
/// skipped; depth is capped at 8.
#[tauri::command]
fn workbench_tree() -> serde_json::Value {
    let root = app_root();
    let mut groups: Vec<serde_json::Value> = Vec::new();
    for group in ["projects", "plugins"] {
        let dir = root.join(group);
        if !dir.is_dir() { continue; }
        let mut children = Vec::new();
        collect_workbench_tree(&dir, 0, &mut children);
        groups.push(serde_json::json!({
            "name": group,
            "path": dir.to_string_lossy(),
            "kind": "dir",
            "children": children
        }));
    }
    serde_json::json!({ "ok": true, "root": root.to_string_lossy(), "tree": groups })
}

fn valid_icon_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 40 && !name.starts_with('.')
        && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// Serve one SVG icon from the single icon source (`assets/icons/`).  The UI
/// runs on the tauri:// origin and cannot read repository files directly, so
/// the shell resolves the search path (env override, app dir, repo checkout)
/// and returns the SVG text.  The frontend turns it into a data: URL.
#[tauri::command]
fn workbench_icon(name: String) -> serde_json::Value {
    if !valid_icon_name(&name) {
        return serde_json::json!({ "ok": false, "name": name, "error": "invalid icon name" });
    }
    let file = format!("{}.svg", name);
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(dir) = std::env::var("INIMERSE_ICONS") {
        if !dir.trim().is_empty() { candidates.push(PathBuf::from(dir)); }
    }
    let root = app_root();
    candidates.push(root.join("assets").join("icons"));
    if let Some(parent) = root.parent() {
        candidates.push(parent.join("assets").join("icons"));
        candidates.push(parent.join("website").join("assets").join("icons"));
    }
    candidates.push(engine_root().join("assets").join("icons"));
    candidates.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("assets").join("icons"));
    for dir in candidates {
        if let Ok(svg) = fs::read_to_string(dir.join(&file)) {
            return serde_json::json!({ "ok": true, "name": name, "svg": svg });
        }
    }
    serde_json::json!({ "ok": false, "name": name })
}

#[tauri::command]
fn oauth_status(provider: String) -> serde_json::Value {
    let path = user_data("linked_accounts.json");
    let Ok(text) = fs::read_to_string(path) else { return serde_json::json!({ "linked": false, "provider": provider }); };
    let Ok(v) = serde_json::from_str::<serde_json::Value>(&text) else { return serde_json::json!({ "linked": false, "provider": provider }); };
    let same = v["provider"].as_str().unwrap_or("").eq_ignore_ascii_case(&provider);
    if same { serde_json::json!({ "linked": true, "provider": provider, "user_id": v["user_id"], "display_name": v["display_name"], "avatar": v["avatar"] }) }
    else { serde_json::json!({ "linked": false, "provider": provider }) }
}

#[tauri::command]
fn oauth_authorize(provider: String, client_id: String, redirect_uri: String, state: String, code_challenge: Option<String>, code_challenge_method: Option<String>) -> String {
    // Build the URL in the crate, not here.  This shell used to interpolate
    // `client_id`, `redirect_uri` and `state` raw, which made the provider parse
    // a different redirect_uri than the one registered and killed the exchange
    // with `incorrect_client_credentials`.  Keeping the construction in one place
    // means the crate's own tests can pin it -- when it lived here, the only
    // suite that ran near it stubbed this command and never saw the real string.
    oauth_loop::oauth_authorize_pkce(
        &provider,
        &client_id,
        &redirect_uri,
        &state,
        code_challenge.as_deref(),
        code_challenge_method.as_deref(),
    )
}

#[tauri::command]
fn oauth_open(url: String) -> serde_json::Value {
    if !(url.starts_with("https://github.com/") || url.starts_with("https://passport.bilibili.com/oauth2/authorize")) {
        return serde_json::json!({ "ok": false, "error": "Unsupported authorization URL" });
    }
    let result = if cfg!(windows) {
        std::process::Command::new("cmd").args(["/C", "start", "", &url]).spawn()
    } else if cfg!(target_os = "macos") {
        std::process::Command::new("open").arg(&url).spawn()
    } else {
        std::process::Command::new("xdg-open").arg(&url).spawn()
    };
    match result {
        Ok(_) => serde_json::json!({ "ok": true }),
        Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }),
    }
}

#[tauri::command]
fn oauth_start_callback(redirect_uri: Option<String>) -> serde_json::Value {
    let result = oauth_result();
    if result.lock().map(|mut s| s.clear()).is_err() {
        return serde_json::json!({ "ok": false, "error": "callback slot is poisoned" });
    }
    // BIND FAILURE IS REPORTED, NOT SWALLOWED.  The original did
    // `let Ok(listener) = TcpListener::bind("127.0.0.1:8765") else { return; };`
    // inside a detached thread and then returned `true` unconditionally
    // (lib.rs:957-977), so a port already in use produced a cheerful "started"
    // and a callback that could never arrive.  Binding here, on the caller's
    // thread, makes the failure visible to the UI.
    //
    // THE LISTENER IS NOW BOUND TO THE redirect_uri.  It used to take the
    // substring after `?` from whatever arrived first and store it without ever
    // looking at the path or Host, so any local process -- or any page the
    // browser loads -- could deliver a forged callback, and because only one
    // connection is served it also consumed the slot the real callback needed.
    // The path and host now have to be the ones we told the provider to use.
    let binding = match redirect_uri.as_deref().map(oauth_loop::CallbackBinding::from_uri) {
        Some(Ok(b)) => b,
        Some(Err(e)) => {
            return serde_json::json!({ "ok": false, "error": format!("redirect_uri is unusable: {e}") })
        }
        // No redirect_uri supplied: fall back to the documented default so the
        // listener still binds to a known path rather than to anything.
        None => oauth_loop::CallbackBinding::from_uri(&format!("{}{}", oauth_loop::DEFAULT_CALLBACK_URI, "/callback"))
            .expect("the built-in default callback URI is well-formed"),
    };
    let listener = match oauth_loop::bind_callback_listener(binding.clone()) {
        Ok(l) => l,
        Err(e) => {
            let addr = oauth_loop::DEFAULT_CALLBACK_ADDR;
            return serde_json::json!({
                "ok": false,
                "error": format!("cannot listen on {addr}: {e}"),
            });
        }
    };
    std::thread::spawn(move || {
        use std::io::{Read, Write};
        // Blocks until the single callback arrives.  The original blocked
        // indefinitely too (`incoming().flatten().next()`), and the JS consumer
        // polls for ~60s (app.js:366), so a real human typing a password or
        // completing 2FA is inside the window.
        if let Some(mut stream) = listener.incoming().flatten().next() {
            let mut buf = [0u8; 4096];
            let n = stream.read(&mut buf).unwrap_or(0);
            let req = String::from_utf8_lossy(&buf[..n]);
            let (target, headers) = oauth_loop::split_raw_request_pub(&req);
            match binding.check(&target, &headers) {
                Ok(()) => {
                    if let Some(q) = target.split('?').nth(1) {
                        if let Ok(mut out) = result.lock() {
                            *out = q.to_string();
                        }
                    }
                }
                // Store the reason in the slot rather than silently storing
                // nothing, so the UI can say "a request arrived but it was not
                // our callback" instead of showing nothing and timing out.
                Err(why) => {
                    if let Ok(mut out) = result.lock() {
                        *out = format!("__refused__{why}");
                    }
                }
            }
            let body = oauth_loop::CALLBACK_BODY;
            let resp = format!("HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}", body.len(), body);
            let _ = stream.write_all(resp.as_bytes());
        }
    });
    serde_json::json!({ "ok": true, "addr": oauth_loop::DEFAULT_CALLBACK_ADDR })
}

#[tauri::command]
fn oauth_poll_callback() -> String { oauth_result().lock().map(|s| s.clone()).unwrap_or_default() }

/// Generate a PKCE verifier/challenge pair for one authorization attempt.
///
/// The verifier is kept in the shell's memory only; it is sent to the provider
/// in the token request and never written to disk, because possessing it plus a
/// `code` is what lets the code be redeemed.
#[tauri::command]
fn oauth_pkce_start() -> serde_json::Value {
    let pkce = oauth_loop::Pkce::generate();
    if let Ok(mut slot) = oauth_verifier().lock() {
        *slot = pkce.verifier.clone();
    }
    serde_json::json!({ "ok": true, "challenge": pkce.challenge, "method": pkce.method() })
}

/// Store the `client_secret` a provider's token exchange demands.
///
/// GitHub's OAuth Apps list `client_secret` as plain `Required` for the exchange,
/// so PKCE alone cannot redeem a code there.  The secret is written to the
/// local `userdata` directory: it never enters the repository and is never
/// compiled into the binary, which is the most a desktop app can honestly offer.
/// It is deliberately *not* returned to the UI by any command.
#[tauri::command]
fn oauth_set_secret(provider: String, secret: String) -> serde_json::Value {
    if provider.trim().is_empty() {
        return serde_json::json!({ "ok": false, "error": "provider is required" });
    }
    let path = oauth_secret_path(&provider);
    if let Some(dir) = path.parent() {
        if let Err(e) = fs::create_dir_all(dir) {
            return serde_json::json!({ "ok": false, "error": format!("cannot create userdata dir: {e}") });
        }
    }
    match fs::write(&path, secret.trim()) {
        Ok(()) => serde_json::json!({ "ok": true, "provider": provider, "saved": path.to_string_lossy() }),
        Err(e) => serde_json::json!({ "ok": false, "error": format!("cannot write client secret: {e}") }),
    }
}

/// Report whether a secret is already stored, and how long it is -- never its value.
///
/// The panel's field starts empty even when a secret is saved, because the UI
/// deliberately does not overwrite a stored secret with a blank field.  That is
/// the right call, but it made a stale value invisible: a 7-character leftover
/// was being sent on every attempt while the field looked empty, and the only
/// feedback was the provider's error blaming the client_id.  Showing the length
/// makes the stale value visible without putting a credential on screen.
#[tauri::command]
fn oauth_secret_status(provider: String) -> serde_json::Value {
    let path = oauth_secret_path(&provider);
    let stored = fs::read_to_string(&path).ok().map(|s| s.trim().to_string());
    let length = stored.as_ref().map(|s| s.chars().count()).unwrap_or(0);
    let problem = stored.as_deref().and_then(oauth_loop::secret_shape_problem);
    serde_json::json!({
        "ok": true,
        "saved": stored.is_some(),
        "length": length,
        "problem": problem,
        "path": path.to_string_lossy(),
        "envVar": oauth_loop::client_secret_env_var(&provider),
    })
}

/// Finish the flow: verify the callback, redeem the code, and persist the account.
///
/// This is the `oauth_bind` the UI's copy (`app.js:285`) had been promising
/// without the command existing at all.  Every failure path returns a reason —
/// the original's silent ones (bind failure, dropped callbacks, and a
/// `linked_accounts.json` nothing ever wrote) are what made this row necessary.
#[tauri::command]
async fn oauth_bind(provider: String, expected_state: String, client_id: String, redirect_uri: String) -> serde_json::Value {
    // The exchange is a blocking curl with --max-time 30.  A synchronous
    // #[tauri::command] runs on the webview's thread, so an unreachable host
    // freezes the window for the whole timeout (measured: 30.0s).
    let query = oauth_result().lock().map(|s| s.clone()).unwrap_or_default();
    if query.is_empty() {
        return serde_json::json!({ "ok": false, "error": "no callback received yet" });
    }

    // ③ The state the provider echoed must be the one we generated, or this
    // callback did not come from the request we started (login CSRF).
    let code = match oauth_loop::verify_callback(&expected_state, &query) {
        Ok(c) => c,
        Err(e) => return serde_json::json!({ "ok": false, "error": e }),
    };

    let verifier = oauth_verifier().lock().map(|s| s.clone()).unwrap_or_default();
    if verifier.is_empty() {
        return serde_json::json!({ "ok": false, "error": "no PKCE verifier for this attempt" });
    }

    let Some(endpoint) = oauth_loop::token_endpoint(&provider) else {
        return serde_json::json!({ "ok": false, "error": format!("unsupported provider: {provider}") });
    };
    // ① The provider's own answer to "can this exchange omit the secret?".
    //
    // GitHub's OAuth Apps say no: its token-exchange table lists `client_secret`
    // as plain `Required`, with no "unless PKCE" clause, so PKCE hardens the flow
    // without replacing the secret.  Sending the correct 43-character verifier
    // and no secret is answered with `incorrect_client_credentials` -- an error
    // that names the client id while actually missing the secret, which is why
    // this took four round trips to pin down.  Failing here, with the reason,
    // beats letting the provider phrase it as a client-id problem.
    let secret = fs::read_to_string(oauth_secret_path(&provider))
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .or_else(|| oauth_loop::read_client_secret(&provider));
    if oauth_loop::secret_is_required(&provider) && secret.is_none() {
        return serde_json::json!({
            "ok": false,
            "error": format!(
                "{provider} requires a client secret for this exchange (PKCE alone is not enough); \
                 paste it into the field on this panel, or set {} in the environment",
                oauth_loop::client_secret_env_var(&provider)
            ),
        });
    }
    // A saved secret that cannot possibly work is refused here, before the
    // request.  The real failure this catches: a 7-character value (a commit
    // hash) sat in the file while the panel's field was empty -- the UI keeps a
    // saved secret when the field is blank, so the stale value was invisible --
    // and every exchange came back as `incorrect_client_credentials`, an error
    // whose text blames the client_id.  The client_id was fine.
    if let Some(problem) = secret.as_deref().and_then(oauth_loop::secret_shape_problem) {
        return serde_json::json!({
            "ok": false,
            "error": format!(
                "{problem} (from {})",
                oauth_secret_path(&provider).to_string_lossy()
            ),
        });
    }

    let Some(body) = oauth_loop::token_request_body_with_secret(
        &provider,
        &code,
        &redirect_uri,
        &verifier,
        secret.as_deref(),
    ) else {
        return serde_json::json!({ "ok": false, "error": "cannot build token request" });
    };

    // ① Redeem the code.  Same transport idiom as hub_download_install
    // (lib.rs:656-672): curl, no shell, no URL interpolation.  The body goes in
    // via stdin so the client id and code never appear in the process table.
    let curl = if cfg!(windows) { "curl.exe" } else { "curl" };
    let out = std::process::Command::new(curl)
        .args([
            "-fsS",
            "--max-time", "30",
            "-X", "POST",
            "-H", "Accept: application/json",
            "-H", "Content-Type: application/x-www-form-urlencoded",
            "--data-binary", "@-",
            endpoint,
        ])
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .and_then(|mut child| {
            use std::io::Write;
            let mut write_err = None;
            if let Some(mut si) = child.stdin.take() {
                // client_id is part of the credentialed request and is encoded.
                let payload = format!("client_id={}&{}", oauth_loop::form_encode(&client_id), body);
                // A failed write must NOT be swallowed.  If the body never
                // reaches curl, curl sends an empty POST and GitHub answers
                // "client_id ... incorrect" -- an error that blames the wrong
                // thing.  That is exactly the shape this row kept hitting.
                if let Err(e) = si.write_all(payload.as_bytes()) {
                    write_err = Some(e);
                }
            }
            let out = child.wait_with_output();
            match (out, write_err) {
                (Ok(o), None) => Ok(o),
                (Ok(_), Some(e)) => Err(std::io::Error::new(
                    e.kind(),
                    format!("could not send the token request body to curl: {e}"),
                )),
                (Err(e), _) => Err(e),
            }
        });

    let out = match out {
        Ok(o) => o,
        Err(e) => return serde_json::json!({ "ok": false, "error": format!("token request failed: {e}") }),
    };
    // A non-2xx status is a failure even when curl wrote a body; `-f` makes curl
    // fail instead of printing an error page, and this keeps it honest.
    if !out.status.success() {
        let stderr = String::from_utf8_lossy(&out.stderr);
        return serde_json::json!({
            "ok": false,
            "error": format!("token endpoint returned an error: {}", stderr.trim()),
        });
    }

    let text = String::from_utf8_lossy(&out.stdout);
    let token = match oauth_loop::parse_token_response(&text) {
        Ok(t) => t,
        Err(e) => return serde_json::json!({ "ok": false, "error": e }),
    };

    // ② Persist the account.  `linked_accounts.json` is the file
    // `oauth_status` (lib.rs:919-927) reads; before this command existed
    // nothing in the repository ever wrote it, so `linked` could never be true.
    let record = serde_json::json!({
        "provider": provider.to_ascii_lowercase(),
        "access_token": token.access_token,
        "token_type": token.token_type,
        "refresh_token": token.refresh_token,
        "scope": token.scope,
    });
    let path = user_data("linked_accounts.json");
    if let Some(dir) = path.parent() {
        if let Err(e) = fs::create_dir_all(dir) {
            return serde_json::json!({ "ok": false, "error": format!("cannot create userdata dir: {e}") });
        }
    }
    match fs::write(&path, serde_json::to_string_pretty(&record).unwrap_or_default()) {
        Ok(()) => {
            if let Ok(mut slot) = oauth_verifier().lock() {
                slot.clear();
            }
            serde_json::json!({ "ok": true, "provider": provider, "saved": path.to_string_lossy() })
        }
        Err(e) => serde_json::json!({ "ok": false, "error": format!("cannot write linked accounts: {e}") }),
    }
}

/// POST one form body to a token-ish endpoint and return the response text.
///
/// Factored out of the two device-flow commands so the transport exists once.
/// The body goes in on stdin, so the client id and codes never appear in the
/// process table, and a non-2xx status is a failure even when curl wrote a body.
async fn post_form(endpoint: &str, body: &str) -> Result<String, String> {
    // The curl child blocks for as long as --max-time allows, so it must not run
    // on the thread that drives the webview: a synchronous #[tauri::command] runs
    // on the main thread, and an unreachable host would freeze the window for the
    // full timeout on every poll.  Measured: 30.0s of blocked main thread when
    // github.com is unreachable, which is exactly the freeze this fixes.
    let (endpoint, body) = (endpoint.to_owned(), body.to_owned());
    tauri::async_runtime::spawn_blocking(move || post_form_blocking(&endpoint, &body))
        .await
        .map_err(|e| format!("request task failed: {e}"))?
}

fn post_form_blocking(endpoint: &str, body: &str) -> Result<String, String> {
    let curl = if cfg!(windows) { "curl.exe" } else { "curl" };
    let out = std::process::Command::new(curl)
        .args([
            "-fsS",
            "--max-time", "30",
            "-X", "POST",
            "-H", "Accept: application/json",
            "-H", "Content-Type: application/x-www-form-urlencoded",
            "--data-binary", "@-",
            endpoint,
        ])
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .and_then(|mut child| {
            use std::io::Write;
            let mut write_err = None;
            if let Some(mut si) = child.stdin.take() {
                if let Err(e) = si.write_all(body.as_bytes()) {
                    write_err = Some(e);
                }
            }
            let out = child.wait_with_output();
            match (out, write_err) {
                (Ok(o), None) => Ok(o),
                (Ok(_), Some(e)) => Err(std::io::Error::new(
                    e.kind(),
                    format!("could not send the request body to curl: {e}"),
                )),
                (Err(e), _) => Err(e),
            }
        })
        .map_err(|e| format!("request failed: {e}"))?;

    if !out.status.success() {
        let stderr = String::from_utf8_lossy(&out.stderr);
        return Err(format!("endpoint returned an error: {}", stderr.trim()));
    }
    Ok(String::from_utf8_lossy(&out.stdout).into_owned())
}

/// Step 1 of the device flow: ask for a user code to show and a device code to
/// poll with.
///
/// This flow exists because GitHub will not redeem a code without a
/// `client_secret`, and a desktop app cannot honestly hold one.  Its own
/// documentation says the secret "is not needed for the device flow" -- so this
/// is the only path here that does not depend on a credential we cannot keep.
#[tauri::command]
async fn oauth_device_start(provider: String, client_id: String, scope: String) -> serde_json::Value {
    let Some(endpoint) = oauth_loop::device_code_endpoint(&provider) else {
        return serde_json::json!({
            "ok": false,
            "error": format!("{provider} has no device flow configured here"),
        });
    };
    let Some(body) = oauth_loop::device_code_request_body(&provider, &client_id, &scope) else {
        return serde_json::json!({ "ok": false, "error": "a client id is required" });
    };
    let text = match post_form(endpoint, &body).await {
        Ok(t) => t,
        Err(e) => return serde_json::json!({ "ok": false, "error": e }),
    };
    match oauth_loop::parse_device_code_response(&text) {
        Ok(d) => serde_json::json!({
            "ok": true,
            "userCode": d.user_code,
            "verificationUri": d.verification_uri,
            "deviceCode": d.device_code,
            "interval": d.interval,
            "expiresIn": d.expires_in,
        }),
        Err(e) => serde_json::json!({ "ok": false, "error": e }),
    }
}

/// One poll of the device-code exchange.
///
/// The response is reported as a kind rather than collapsed to ok/err: a pending
/// poll is the normal answer while the user is still typing, and a caller that
/// cannot tell it from a failure will abandon a flow that is working.
#[tauri::command]
async fn oauth_device_poll(provider: String, client_id: String, device_code: String) -> serde_json::Value {
    let Some(endpoint) = oauth_loop::token_endpoint(&provider) else {
        return serde_json::json!({ "ok": false, "error": format!("unsupported provider: {provider}") });
    };
    let Some(body) = oauth_loop::device_poll_request_body(&provider, &client_id, &device_code) else {
        return serde_json::json!({ "ok": false, "error": "a client id and device code are required" });
    };
    let text = match post_form(endpoint, &body).await {
        Ok(t) => t,
        Err(e) => return serde_json::json!({ "ok": false, "error": e }),
    };
    match oauth_loop::parse_device_poll(&text) {
        Ok(oauth_loop::DevicePoll::Token(t)) => {
            let record = serde_json::json!({
                "provider": provider.to_ascii_lowercase(),
                "access_token": t.access_token,
                "token_type": t.token_type,
                "refresh_token": t.refresh_token,
                "scope": t.scope,
            });
            let path = user_data("linked_accounts.json");
            if let Some(dir) = path.parent() {
                if let Err(e) = fs::create_dir_all(dir) {
                    return serde_json::json!({ "ok": false, "error": format!("cannot create userdata dir: {e}") });
                }
            }
            match fs::write(&path, serde_json::to_string_pretty(&record).unwrap_or_default()) {
                Ok(()) => serde_json::json!({ "ok": true, "status": "token", "saved": path.to_string_lossy() }),
                Err(e) => serde_json::json!({ "ok": false, "error": format!("cannot write linked accounts: {e}") }),
            }
        }
        Ok(oauth_loop::DevicePoll::Pending) => serde_json::json!({ "ok": true, "status": "pending" }),
        Ok(oauth_loop::DevicePoll::SlowDown { interval }) => {
            serde_json::json!({ "ok": true, "status": "slow_down", "interval": interval })
        }
        Ok(oauth_loop::DevicePoll::Expired) => serde_json::json!({ "ok": true, "status": "expired" }),
        Ok(oauth_loop::DevicePoll::Denied) => serde_json::json!({ "ok": true, "status": "denied" }),
        Ok(oauth_loop::DevicePoll::Disabled) => serde_json::json!({
            "ok": false,
            "error": "device flow is not enabled for this app — turn it on in the app's settings",
        }),
        Ok(oauth_loop::DevicePoll::Failed(e)) => serde_json::json!({ "ok": false, "error": e }),
        Err(e) => serde_json::json!({ "ok": false, "error": e }),
    }
}


fn workspace_path(file: &str) -> Option<PathBuf> {
    let root = app_root().canonicalize().ok()?;
    let path = Path::new(file).canonicalize().ok()?;
    if path.starts_with(&root) { Some(path) } else { None }
}

fn is_workspace_file(file: &str) -> bool {
    workspace_path(file)
        .and_then(|p| p.extension().and_then(|s| s.to_str()).map(|s| s == "im"))
        .unwrap_or(false)
}

/// Text files the explorer may open and save inside the workspace.  `.im` is
/// the executable source; the rest are project data/assets that ship beside it.
fn is_editable_extension(path: &Path) -> bool {
    let ext = path.extension().and_then(|s| s.to_str())
        .map(|s| s.to_ascii_lowercase()).unwrap_or_default();
    matches!(ext.as_str(),
        "im" | "inim" | "imbuild" | "imt" | "params" | "st" | "vverse"
        | "json" | "md" | "txt" | "cfg" | "toml" | "yaml" | "yml" | "csv" | "xml" | "ini")
}

fn is_editable_workspace_file(file: &str) -> bool {
    workspace_path(file).map(|p| is_editable_extension(&p)).unwrap_or(false)
}

/// A file explicitly handed to the workbench from outside the workspace (the
/// startup `.im` argument or a second-instance open request).
fn is_opened_file(file: &str) -> bool {
    let Ok(path) = Path::new(file).canonicalize() else { return false; };
    open_files().lock().map(|set| set.contains(&path)).unwrap_or(false)
}

fn is_workbench_file(file: &str) -> bool {
    is_workspace_file(file) || is_opened_file(file)
}

#[tauri::command]
fn workbench_read(file: String) -> serde_json::Value {
    if !(is_editable_workspace_file(&file) || is_opened_file(&file)) { return serde_json::json!({ "ok": false, "error": "File is outside the workspace" }); }
    match fs::read_to_string(&file) {
        Ok(content) => serde_json::json!({ "ok": true, "content": content }),
        Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }),
    }
}

#[tauri::command]
fn workbench_save(file: String, content: String) -> serde_json::Value {
    if !(is_editable_workspace_file(&file) || is_opened_file(&file)) { return serde_json::json!({ "ok": false, "error": "File is outside the workspace" }); }
    match fs::write(&file, content) {
        Ok(()) => serde_json::json!({ "ok": true }),
        Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }),
    }
}

fn workbench_diagnostics(file: &str, stderr: &str) -> Vec<serde_json::Value> {
    let mut out = Vec::new();
    for line in stderr.lines() {
        let lower = line.to_ascii_lowercase();
        let mut line_no = None;
        let mut col_no = 1u64;
        if let Some(pos) = lower.find("line ") {
            let digits: String = lower[pos + 5..].chars().take_while(|c| c.is_ascii_digit()).collect();
            if !digits.is_empty() { line_no = digits.parse::<u64>().ok(); }
        }
        if line_no.is_none() {
            let bytes = lower.as_bytes();
            for i in 0..bytes.len() {
                if bytes[i] == b':' && i + 1 < bytes.len() && bytes[i + 1].is_ascii_digit() {
                    let d: String = lower[i + 1..].chars().take_while(|c| c.is_ascii_digit()).collect();
                    if let Ok(n) = d.parse::<u64>() {
                        if n == 0 { continue; }
                        line_no = Some(n);
                        // GCC/Clang diagnostics use path:line:column:message.
                        let end = i + 1 + d.len();
                        if end < bytes.len() && bytes[end] == b':' {
                            let rest = &lower[end + 1..];
                            let col: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
                            if let Ok(c) = col.parse::<u64>() { if c > 0 { col_no = c; } }
                        }
                        break;
                    }
                }
            }
        }
        if line_no.is_some() && col_no == 1 {
            if let Some(pos) = lower.find("column ") {
                let digits: String = lower[pos + 7..].chars().take_while(|c| c.is_ascii_digit()).collect();
                if let Ok(c) = digits.parse::<u64>() { if c > 0 { col_no = c; } }
            }
        }
        if let Some(n) = line_no {
            let msg = line.trim();
            out.push(serde_json::json!({"file": file, "line": n, "column": col_no, "message": msg, "severity": "error"}));
        }
    }
    out
}

#[cfg(test)]
mod workbench_tests {
    use super::{workbench_diagnostics, first_im_arg, register_open_file, is_opened_file, valid_icon_name, is_editable_extension};
    use std::fs;

    #[test]
    fn parses_toolchain_location_and_column() {
        let d = workbench_diagnostics("src/main.im", "src/main.im:12:7: error: unexpected token");
        assert_eq!(d.len(), 1);
        assert_eq!(d[0]["line"], 12);
        assert_eq!(d[0]["column"], 7);
    }

    #[test]
    fn picks_im_file_from_startup_arguments() {
        let dir = std::env::temp_dir().join(format!("infiverse-wb-arg-test-{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let file = dir.join("sample.im");
        fs::write(&file, "say 1\n").unwrap();
        let args: Vec<String> = vec!["Infiverse".into(), "--flag".into(), "sample.im".into()];
        let got = first_im_arg(&args, &dir.to_string_lossy()).expect("relative .im arg must resolve");
        assert_eq!(std::path::PathBuf::from(got), fs::canonicalize(&file).unwrap());
        let ignored: Vec<String> = vec!["Infiverse".into(), "notes.txt".into(), "missing.im".into()];
        assert!(first_im_arg(&ignored, &dir.to_string_lossy()).is_none());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn external_open_file_is_registered_for_access() {
        let dir = std::env::temp_dir().join(format!("infiverse-wb-open-test-{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let file = dir.join("external.im");
        fs::write(&file, "say 1\n").unwrap();
        let text = file.to_string_lossy().into_owned();
        assert!(!is_opened_file(&text), "an unopened external file must be denied");
        register_open_file(text.clone());
        assert!(is_opened_file(&text), "an explicitly opened external file must be allowed");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn icon_names_and_editable_extensions_are_whitelisted() {
        assert!(valid_icon_name("file-im"));
        assert!(valid_icon_name("folder"));
        assert!(!valid_icon_name("../file-im"));
        assert!(!valid_icon_name("file-im.svg"));
        assert!(is_editable_extension(std::path::Path::new("a/main.im")));
        assert!(is_editable_extension(std::path::Path::new("a/data.json")));
        assert!(!is_editable_extension(std::path::Path::new("a/run.exe")));
    }
}

#[tauri::command]
fn workbench_run(file: String) -> serde_json::Value {
    if !is_workbench_file(&file) { return serde_json::json!({ "ok": false, "error": "File is outside the workspace" }); }
    if workbench_pid().lock().ok().and_then(|g| *g).is_some() {
        return serde_json::json!({ "ok": false, "error": "A workbench task is already running" });
    }
    let engine = detect_engine();
    match std::process::Command::new(engine)
        .args(["--err-json", "--safe", "--time-limit", "10", &file]).spawn() {
        Ok(child) => {
            let pid = child.id();
            if let Ok(mut slot) = workbench_pid().lock() { *slot = Some(pid); }
            let result = child.wait_with_output();
            let stopped = WORKBENCH_STOPPED.load(Ordering::SeqCst);
            if let Ok(mut slot) = workbench_pid().lock() { *slot = None; }
            match result {
                Ok(out) => {
                    let stdout = String::from_utf8_lossy(&out.stdout).chars().take(8000).collect::<String>();
                    let stderr = String::from_utf8_lossy(&out.stderr).chars().take(8000).collect::<String>();
                    let diagnostics = workbench_diagnostics(&file, &stderr);
                    serde_json::json!({ "ok": out.status.success(), "stopped": stopped, "code": out.status.code().unwrap_or(-1), "stdout": stdout, "stderr": stderr, "diagnostics": diagnostics })
                }
                Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }),
            }
        }
        Err(e) => serde_json::json!({ "ok": false, "error": e.to_string() }),
    }
}

#[tauri::command]
fn workbench_check(file: String, content: String) -> serde_json::Value {
    if !is_workbench_file(&file) { return serde_json::json!({"ok": false, "error": "File is outside the workspace"}); }
    let temp = user_data(".workbench_check.im");
    if let Some(parent) = temp.parent() { let _ = fs::create_dir_all(parent); }
    if fs::write(&temp, content).is_err() { return serde_json::json!({"ok": false, "error": "cannot create check file"}); }
    let result = std::process::Command::new(detect_engine()).args(["--lint", &temp.to_string_lossy()]).output();
    let _ = fs::remove_file(&temp);
    match result {
        Ok(out) => { let stderr = String::from_utf8_lossy(&out.stderr).to_string(); let stdout = String::from_utf8_lossy(&out.stdout).to_string(); let mut d = workbench_diagnostics(&file, &stderr); if d.is_empty() { d = workbench_diagnostics(&file, &stdout); } serde_json::json!({"ok": out.status.success(), "diagnostics": d}) }
        Err(e) => serde_json::json!({"ok": false, "error": e.to_string(), "diagnostics": []}),
    }
}

#[tauri::command]
fn workbench_stop() -> serde_json::Value {
    let pid = workbench_pid().lock().ok().and_then(|g| *g);
    let Some(pid) = pid else { return serde_json::json!({ "ok": false, "error": "No workbench task is running" }); };
    WORKBENCH_STOPPED.store(true, Ordering::SeqCst);
    let ok = if cfg!(windows) {
        std::process::Command::new("taskkill").args(["/PID", &pid.to_string(), "/T", "/F"]).status().map(|s| s.success()).unwrap_or(false)
    } else {
        std::process::Command::new("kill").args(["-TERM", &pid.to_string()]).status().map(|s| s.success()).unwrap_or(false)
    };
    serde_json::json!({ "ok": ok, "pid": pid })
}

#[tauri::command]
#[allow(unused_assignments)]
fn workbench_apply(file: String, items: serde_json::Value) -> serde_json::Value {
    let mut ok = false;
    let mut msg = String::new();
    if !is_workbench_file(&file) {
        return serde_json::json!({ "ok": false, "msg": "File is outside the workspace" });
    }
    if let Ok(mut src) = std::fs::read_to_string(&file) {
        if let Some(start) = src.find("declare") {
            let after = &src[start + 7..];
            let mut s = after;
            while s.starts_with(|c: char| c.is_whitespace()) { s = &s[1..]; }
            if s.starts_with('{') {
                if let Some(end_rel) = s.find('}') {
                    let mut parts: Vec<String> = Vec::new();
                    if let Some(arr) = items.as_array() {
                        for it in arr {
                            let key = it["key"].as_str().unwrap_or("mem").to_string();
                            let val = it["val"].as_i64().unwrap_or(0);
                            let unit = it["unit"].as_str().unwrap_or("").to_string();
                            parts.push(format!("{}{}{}", key, val, unit));
                        }
                    }
                    let body_new = parts.join(", ");
                    let abs = start + 7 + (after.len() - s.len());
                    let end_abs = abs + 1 + end_rel;
                    src.replace_range(abs..end_abs, &format!("{{ {} }}", body_new));
                    match std::fs::write(&file, &src) {
                        Ok(()) => { ok = true; msg = "已写回".to_string(); }
                        Err(e) => msg = format!("写入失败: {}", e),
                    }
                } else { msg = "declare 块未闭合".to_string(); }
            } else { msg = "declare 后不是 {".to_string(); }
        } else { msg = "文件无 declare 块".to_string(); }
    } else { msg = "读取失败".to_string(); }
    serde_json::json!({ "ok": ok, "msg": msg })
}


use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
static VERSE_RUNNING: AtomicBool = AtomicBool::new(false);

fn handle_verse(mut s: TcpStream) -> std::io::Result<()> {
    s.set_read_timeout(Some(std::time::Duration::from_secs(5)))?;
    let mut buf = Vec::new();
    let mut tmp = [0u8; 1024];
    loop {
        let n = s.read(&mut tmp)?;
        if n == 0 { break; }
        buf.extend_from_slice(&tmp[..n]);
        if buf.windows(4).any(|w| w == b"\r\n\r\n") { break; }
        if buf.len() > 65536 { break; }
    }
    let req = String::from_utf8_lossy(&buf);
    let mut body = String::new();
    if let Some(pos) = req.find("\r\n\r\n") { body = req[pos + 4..].to_string(); }
    let mut resp = "HTTP/1.1 400 Bad Request\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}";
    if let Ok(v) = serde_json::from_str::<serde_json::Value>(&body) {
        let from = v["from"].as_str().unwrap_or("").to_string();
        let text = v["text"].as_str().unwrap_or("").to_string();
        let ts = v["ts"].as_i64().unwrap_or(0);
        if !from.is_empty() && !text.is_empty() {
            let path = user_data(&format!("messages/{}.json", from));
            let mut arr: Vec<serde_json::Value> = Vec::new();
            if let Ok(ex) = std::fs::read_to_string(&path) {
                if let Ok(ev) = serde_json::from_str::<serde_json::Value>(&ex) {
                    if let Some(a) = ev.as_array() { arr = a.clone(); }
                }
            }
            arr.push(serde_json::json!({ "who": "other", "text": text, "ts": ts }));
            let _ = std::fs::write(&path, serde_json::to_string(&arr).unwrap_or_default());
            resp = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}";
        }
    }
    let _ = s.write_all(resp.as_bytes());
    Ok(())
}

#[tauri::command]
fn verse_start() -> bool {
    if VERSE_RUNNING.swap(true, Ordering::SeqCst) { return true; }
    std::thread::spawn(|| {
        if let Ok(listener) = TcpListener::bind("127.0.0.1:11480") {
            for stream in listener.incoming().flatten() {
                let _ = handle_verse(stream);
            }
        }
        VERSE_RUNNING.store(false, Ordering::SeqCst);
    });
    true
}

#[tauri::command]
fn verse_send(addr: String, text: String) -> serde_json::Value {
    let mut from = String::new();
    if let Ok(s) = std::fs::read_to_string(user_data("profile.json")) {
        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&s) {
            from = v["id"].as_str().unwrap_or("").to_string();
        }
    }
    let ts = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64).unwrap_or(0);
    let body = serde_json::json!({ "from": from, "text": text, "ts": ts }).to_string();
    let host = if addr.contains(':') { addr.clone() } else { format!("{}:11480", addr) };
    let parsed = host.parse::<std::net::SocketAddr>().unwrap_or_else(|_| "127.0.0.1:11480".parse().unwrap());
    let ok = if let Ok(mut s) = TcpStream::connect_timeout(&parsed, std::time::Duration::from_secs(2)) {
        let req = format!("POST /verse/msg HTTP/1.1\r\nHost: {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}", host, body.len(), body);
        let _ = s.write_all(req.as_bytes());
        let mut buf = [0u8; 128];
        let _ = s.read(&mut buf);
        String::from_utf8_lossy(&buf).contains("200 OK")
    } else { false };
    serde_json::json!({ "ok": ok, "from": from })
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = tauri::Builder::default();
    #[cfg(any(target_os = "macos", windows, target_os = "linux"))]
    let builder = builder.plugin(tauri_plugin_single_instance::init(|app, argv, cwd| {
        if let Some(file) = first_im_arg(&argv, &cwd) {
            let event_file = file.clone();
            register_open_file(file);
            use tauri::Emitter;
            let _ = app.emit("workbench-open-file", event_file);
        }
        focus_main_window(app);
    }));
    builder
        .invoke_handler(tauri::generate_handler![
            get_identity,
            update_identity,
            get_local_ip,
            get_engine_info,
            get_qr_svg,
            record_run,
            get_achievements,
            update_engine,
            get_update_log,
            ai_chat,
            chat_save,
            chat_load,
            friends_list,
            browse_list,
            browse_download,
            hub_download_install,
            hub_download_install_run,
            verse_ping,
            get_public_ip,
            workbench_load,
            workbench_tree,
            workbench_icon,
            workbench_take_open_files,
            workbench_root,
            workbench_create_project,
            oauth_status,
            oauth_authorize,
            oauth_open,
            oauth_start_callback,
            oauth_poll_callback,
            oauth_pkce_start,
            oauth_set_secret,
            oauth_secret_status,
            oauth_bind,
            oauth_device_start,
            oauth_device_poll,
            engine_versions,
            engine_select,
            update_channel_get,
            update_channel_set,
            components_list,
            component_set,
            package_list,
            verse_local_packages,
            verse_package_preview,
            verse_install_package,
            verse_remove_package,
            verse_run_uri,
            package_remove,
            repair_scan,
            workbench_read,
            workbench_save,
            workbench_run,
            workbench_check,
            workbench_stop,
            workbench_apply,
            verse_start,
            verse_send,
            tool_files,
            tool_lint,
            tool_stats,
            tool_desugar,
            backup_list,
            plugin_list,
            verse_save_node,
            inimerse_where,
            read_changes,
            plugin_install,
            plugin_toggle,
            clear_userdata_cache
            ,userdata_cache_stats
        ])
        .setup(|app| {
            queue_initial_open();
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
// touch
// touch
// touch2
