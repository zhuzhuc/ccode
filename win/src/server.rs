//! Owns the bundled Python backend's lifecycle on Windows (mirrors macOS `ServerProcess.swift`).
//!
//! Responsibilities:
//!   1. Fast warm-attach to an already-running local server when `build_id` matches,
//!      or reclaim the preferred port if a stale ccode build is occupying it.
//!   2. Locate a Python 3 interpreter that already has the backend dependencies
//!      (using a cached SHA-256 venv stamp), or create a dedicated venv under
//!      `%LOCALAPPDATA%\CyberFox\venv` and install them.
//!   3. Spawn `python -m ccode.web` with `--parent-pid`, attach it to a Windows
//!      Job Object so it never outlives the app, wake immediately on Uvicorn's
//!      startup banner, verify `/api/version`, and publish `/?client=windows`.
//!   4. Provide a streaming loopback multipart uploader for dropped files.

use std::fs::{self, File};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::win32::{local_hms, pid_is_alive, process_image_name, ChildJobObject, CREATE_NO_WINDOW};

pub const MAX_UPLOAD_BYTES: u64 = 50 * 1024 * 1024;
const REQUIRED_MODULES: &[&str] = &[
    "fastapi", "uvicorn", "httpx", "pydantic", "multipart", "pymupdf", "openpyxl", "docx", "pptx",
    "xlrd",
];

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ServerPhase {
    Idle,
    LocatingPython,
    InstallingDependencies,
    StartingServer,
    Running(String),
    Failed(String),
}

impl ServerPhase {
    pub fn caption(&self) -> &'static str {
        match self {
            ServerPhase::Idle => "准备工作区",
            ServerPhase::LocatingPython => "检查本地环境",
            ServerPhase::InstallingDependencies => "安装运行依赖",
            ServerPhase::StartingServer => "启动本地服务",
            ServerPhase::Running(_) => "载入工作区",
            ServerPhase::Failed(_) => "本地服务启动失败",
        }
    }

    pub fn status_short(&self) -> &'static str {
        match self {
            ServerPhase::Idle => "就绪",
            ServerPhase::LocatingPython => "检查环境",
            ServerPhase::InstallingDependencies => "安装依赖",
            ServerPhase::StartingServer => "启动中",
            ServerPhase::Running(_) => "运行中",
            ServerPhase::Failed(_) => "启动失败",
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct PortRecord {
    port: u16,
    pid: Option<u32>,
    build_id: Option<String>,
    #[serde(default)]
    token: Option<String>,
}

#[derive(Clone, Debug)]
struct PythonCandidate {
    path: PathBuf,
    label: String,
}

#[derive(Clone, Debug)]
pub struct ServerSnapshot {
    pub phase: ServerPhase,
    pub logs: Vec<String>,
    pub previous_failure: Option<String>,
    pub active_url: Option<String>,
    pub auth_token: Option<String>,
}

impl ServerSnapshot {
    /// Returns the workspace URL including the one-time bootstrap `?token=`
    /// query parameter for WebView2 navigation (never shown in logs/dialogs).
    pub fn auth_launch_url(&self) -> Option<String> {
        let base = self.active_url.as_ref()?;
        match self.auth_token.as_deref().filter(|t| !t.is_empty()) {
            Some(tok) => {
                let sep = if base.contains('?') { '&' } else { '?' };
                Some(format!("{base}{sep}token={tok}"))
            }
            None => Some(base.clone()),
        }
    }
}

struct InnerState {
    phase: ServerPhase,
    logs: Vec<String>,
    previous_failure: Option<String>,
    child: Option<Child>,
    job: Option<ChildJobObject>,
    generation: u64,
    active_url: Option<String>,
    auth_token: Option<String>,
    log_file: PathBuf,
    auto_restarts: u8,
    last_crash: Option<Instant>,
}

pub struct ServerManager {
    inner: Arc<Mutex<InnerState>>,
    on_update: Arc<dyn Fn(ServerSnapshot) + Send + Sync>,
    data_dir: PathBuf,
    server_dir: PathBuf,
}

impl ServerManager {
    pub fn new(on_update: Arc<dyn Fn(ServerSnapshot) + Send + Sync>) -> Self {
        let data_dir = resolve_data_dir();
        let _ = fs::create_dir_all(&data_dir);
        let server_dir = resolve_server_dir();
        let log_file = data_dir.join("server.log");
        Self {
            inner: Arc::new(Mutex::new(InnerState {
                phase: ServerPhase::Idle,
                logs: Vec::new(),
                previous_failure: None,
                child: None,
                job: None,
                generation: 0,
                active_url: None,
                auth_token: None,
                log_file,
                auto_restarts: 0,
                last_crash: None,
            })),
            on_update,
            data_dir,
            server_dir,
        }
    }

    pub fn data_dir(&self) -> &Path {
        &self.data_dir
    }

    pub fn snapshot(&self) -> ServerSnapshot {
        let guard = self.inner.lock().unwrap();
        ServerSnapshot {
            phase: guard.phase.clone(),
            logs: guard.logs.clone(),
            previous_failure: guard.previous_failure.clone(),
            active_url: guard.active_url.clone(),
            auth_token: guard.auth_token.clone(),
        }
    }

    pub fn start(&self) {
        let gen = {
            let mut guard = self.inner.lock().unwrap();
            guard.generation += 1;
            guard.phase = ServerPhase::LocatingPython;
            guard.active_url = None;
            guard.auth_token = None;
            guard.generation
        };
        self.emit();

        let inner = Arc::clone(&self.inner);
        let on_update = Arc::clone(&self.on_update);
        let data_dir = self.data_dir.clone();
        let server_dir = self.server_dir.clone();

        thread::spawn(move || {
            let ctx = BootContext {
                inner,
                on_update,
                data_dir,
                server_dir,
                generation: gen,
            };
            ctx.boot();
        });
    }

    pub fn retry(&self) {
        self.stop();
        {
            let mut guard = self.inner.lock().unwrap();
            if let ServerPhase::Failed(msg) = &guard.phase {
                guard.previous_failure = Some(msg.clone());
            } else {
                guard.previous_failure = None;
            }
            guard.logs.clear();
            guard.auto_restarts = 0;
            guard.last_crash = None;
        }
        self.start();
    }

    pub fn record_page_retry(&self, failure: &str) {
        let mut guard = self.inner.lock().unwrap();
        guard.previous_failure = Some(failure.to_string());
    }

    pub fn stop(&self) {
        let (child, job) = {
            let mut guard = self.inner.lock().unwrap();
            guard.generation += 1;
            (guard.child.take(), guard.job.take())
        };
        // Fast path: Win32 TerminateJobObject kills the entire backend process tree in <1ms.
        let terminated_by_job = if let Some(j) = job {
            j.terminate_all();
            drop(j);
            true
        } else {
            false
        };
        if let Some(mut proc) = child {
            if !terminated_by_job {
                let pid = proc.id();
                kill_process_tree(pid);
            }
            let _ = proc.kill();
            let _ = proc.wait();
        }
    }

    fn emit(&self) {
        (self.on_update)(self.snapshot());
    }
}

impl Drop for ServerManager {
    fn drop(&mut self) {
        self.stop();
    }
}

struct BootContext {
    inner: Arc<Mutex<InnerState>>,
    on_update: Arc<dyn Fn(ServerSnapshot) + Send + Sync>,
    data_dir: PathBuf,
    server_dir: PathBuf,
    generation: u64,
}

impl BootContext {
    fn is_cancelled(&self) -> bool {
        self.inner.lock().unwrap().generation != self.generation
    }

    fn emit(&self) {
        let snap = {
            let guard = self.inner.lock().unwrap();
            if guard.generation != self.generation {
                return;
            }
            ServerSnapshot {
                phase: guard.phase.clone(),
                logs: guard.logs.clone(),
                previous_failure: guard.previous_failure.clone(),
                active_url: guard.active_url.clone(),
                auth_token: guard.auth_token.clone(),
            }
        };
        (self.on_update)(snap);
    }

    fn set_phase(&self, phase: ServerPhase) {
        {
            let mut guard = self.inner.lock().unwrap();
            if guard.generation != self.generation {
                return;
            }
            if let ServerPhase::Running(ref url) = phase {
                guard.active_url = Some(url.clone());
            }
            guard.phase = phase;
        }
        self.emit();
    }

    fn log(&self, line: &str) {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            return;
        }
        let stamp = format_hms();
        let entry = format!("[{stamp}] {trimmed}");
        append_rotated_log(&self.data_dir.join("server.log"), &entry, MAX_SERVER_LOG_BYTES);
        {
            let mut guard = self.inner.lock().unwrap();
            if guard.generation != self.generation {
                return;
            }
            guard.logs.push(entry);
            if guard.logs.len() > 240 {
                let excess = guard.logs.len() - 240;
                guard.logs.drain(0..excess);
            }
        }
        self.emit();
    }

    fn venv_dir(&self) -> PathBuf {
        self.data_dir.join("venv")
    }

    fn venv_python(&self) -> PathBuf {
        self.venv_dir().join("Scripts").join("python.exe")
    }

    fn venv_stamp_path(&self) -> PathBuf {
        self.venv_dir().join(".ccode-deps.stamp")
    }

    fn port_file_path(&self) -> PathBuf {
        self.data_dir.join("server-port.json")
    }

    fn requirements_path(&self) -> PathBuf {
        self.server_dir.join("requirements.txt")
    }

    fn bundled_build_id(&self) -> String {
        let path = self.server_dir.join("build-id.txt");
        fs::read_to_string(path)
            .map(|s| s.trim().to_string())
            .unwrap_or_default()
    }

    fn read_port_record(&self) -> Option<PortRecord> {
        let text = fs::read_to_string(self.port_file_path()).ok()?;
        let rec: PortRecord = serde_json::from_str(&text).ok()?;
        if rec.port >= 1024 {
            Some(rec)
        } else {
            None
        }
    }

    fn boot(&self) {
        if self.is_cancelled() {
            return;
        }

        // 1. Fast warm-attach first before checking Python candidates.
        if let Some((url, token)) = self.probe_existing_server() {
            {
                let mut guard = self.inner.lock().unwrap();
                if guard.generation == self.generation {
                    guard.auth_token = Some(token);
                }
            }
            self.log(&format!("复用已在运行的本地服务：{url}"));
            self.set_phase(ServerPhase::Running(url));
            return;
        }

        if self.is_cancelled() {
            return;
        }

        // 2. Verify backend resources exist.
        if !self.server_dir.join("ccode").join("web.py").is_file() {
            self.set_phase(ServerPhase::Failed(format!(
                "应用资源不完整（未找到 {}\\ccode\\web.py），请重新构建 Windows 客户端。",
                self.server_dir.display()
            )));
            return;
        }

        // 3. Locate a Python interpreter with required dependencies.
        // Probe zero-cost local candidates first (bundled/.venv/ccode venv) before
        // spawning external discovery tools (`where.exe` / `py.exe`), shaving
        // 200-400ms off every cold start when a local venv is present.
        let mut candidates = self.fast_python_candidates();
        let mut chosen: Option<PathBuf> = None;
        for cand in &candidates {
            if self.is_cancelled() {
                return;
            }
            if self.has_dependencies(&cand.path) {
                self.log(&format!("使用 Python：{}", cand.label));
                chosen = Some(cand.path.clone());
                break;
            }
        }
        if chosen.is_none() {
            let system_candidates = self.system_python_candidates(&candidates);
            for cand in &system_candidates {
                if self.is_cancelled() {
                    return;
                }
                if self.has_dependencies(&cand.path) {
                    self.log(&format!("使用 Python：{}", cand.label));
                    chosen = Some(cand.path.clone());
                    break;
                }
            }
            candidates.extend(system_candidates);
        }

        let python = match chosen {
            Some(p) => p,
            None => {
                self.set_phase(ServerPhase::InstallingDependencies);
                match self.ensure_venv(&candidates) {
                    Ok(p) => p,
                    Err(msg) => {
                        self.set_phase(ServerPhase::Failed(msg));
                        return;
                    }
                }
            }
        };

        if self.is_cancelled() {
            return;
        }

        self.set_phase(ServerPhase::StartingServer);
        self.spawn_server(&python);
    }

    fn probe_existing_server(&self) -> Option<(String, String)> {
        let record = self.read_port_record();
        let mut ports = Vec::new();
        if let Some(ref rec) = record {
            ports.push(rec.port);
        }
        if !ports.contains(&8765) {
            ports.push(8765);
        }
        let expected = self.bundled_build_id();

        for port in ports {
            if can_bind(port) {
                // Fast-path (<0.1ms): nothing is listening on this loopback port, so avoid
                // Windows' ~900ms TCP SYN-retry stall on closed loopback sockets.
                continue;
            }
            let rec_token = record
                .as_ref()
                .filter(|r| r.port == port)
                .and_then(|r| r.token.as_deref())
                .filter(|t| !t.is_empty());
            let Some(version) =
                fetch_server_version(port, rec_token, Duration::from_millis(450))
            else {
                continue;
            };
            let remote_build_id = version
                .get("build_id")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            if !expected.is_empty() && remote_build_id == expected {
                if let Some(tok) = rec_token {
                    return Some((
                        format!("http://127.0.0.1:{port}/?client=windows"),
                        tok.to_string(),
                    ));
                }
                self.log(&format!("检测到未启用会话令牌的旧服务（端口 {port}），正在安全重启…"));
                self.reclaim_stale_server(port, &version, record.as_ref());
                continue;
            }
            if !expected.is_empty() && !remote_build_id.is_empty() && remote_build_id != expected {
                self.log(&format!("检测到旧构建本地服务（端口 {port}），正在回收端口…"));
                self.reclaim_stale_server(port, &version, record.as_ref());
            }
        }
        None
    }

    fn reclaim_stale_server(&self, port: u16, version: &Value, record: Option<&PortRecord>) {
        let self_pid = std::process::id();
        let mut pids = Vec::new();
        if let Some(api_pid) = version.get("pid").and_then(|v| v.as_u64()) {
            if api_pid > 4 {
                pids.push(api_pid as u32);
            }
        }
        if let Some(rec) = record {
            if rec.port == port {
                if let Some(rec_pid) = rec.pid {
                    if rec_pid > 4 && !pids.contains(&rec_pid) {
                        pids.push(rec_pid);
                    }
                }
            }
        }

        for pid in pids {
            if pid == self_pid || !pid_is_alive(pid) || !is_likely_server_process(pid) {
                continue;
            }
            kill_process_tree(pid);
            let deadline = Instant::now() + Duration::from_secs(3);
            while Instant::now() < deadline {
                if !pid_is_alive(pid) && can_bind(port) {
                    return;
                }
                thread::sleep(Duration::from_millis(50));
            }
        }
    }

    /// Fast filesystem-only candidate discovery (zero subprocess overhead).
    fn fast_python_candidates(&self) -> Vec<PythonCandidate> {
        let mut out = Vec::new();
        let mut push_unique = |path: PathBuf, label: String| {
            if path.is_file() && !out.iter().any(|c: &PythonCandidate| c.path == path) {
                out.push(PythonCandidate { path, label });
            }
        };

        // 1. Optional bundled Python runtime next to ccode.exe
        if let Ok(exe) = std::env::current_exe() {
            if let Some(dir) = exe.parent() {
                push_unique(dir.join("python").join("python.exe"), "bundled python".into());
                push_unique(
                    dir.join(".venv").join("Scripts").join("python.exe"),
                    "local .venv".into(),
                );
            }
        }

        // 2. Provisioned dedicated venv under %LOCALAPPDATA%\CyberFox\venv
        push_unique(self.venv_python(), "ccode venv".into());

        // 3. Explicit environment override
        for key in ["CCODE_PYTHON", "CYBERFOX_PYTHON"] {
            if let Ok(raw) = std::env::var(key) {
                let p = PathBuf::from(raw.trim());
                let label = p.display().to_string();
                push_unique(p, label);
            }
        }

        // 4. Development checkout `.venv` if running from build/windows/ccode/
        if let Ok(exe) = std::env::current_exe() {
            for ancestor in exe.ancestors().skip(1).take(5) {
                let candidate = ancestor.join(".venv").join("Scripts").join("python.exe");
                if candidate.is_file() {
                    push_unique(candidate, "workspace .venv".into());
                    break;
                }
            }
        }

        out
    }

    /// Fallback system Python discovery (`where.exe`, `py.exe -3`, standard install dirs).
    fn system_python_candidates(&self, existing: &[PythonCandidate]) -> Vec<PythonCandidate> {
        let mut out = Vec::new();
        let mut push_unique = |path: PathBuf, label: String| {
            if path.is_file()
                && !existing.iter().any(|c| c.path == path)
                && !out.iter().any(|c: &PythonCandidate| c.path == path)
            {
                out.push(PythonCandidate { path, label });
            }
        };

        // 5. System PATH (`where python`)
        if let Ok(output) = Command::new("where.exe")
            .arg("python")
            .creation_flags(CREATE_NO_WINDOW)
            .output()
        {
            if output.status.success() {
                let text = String::from_utf8_lossy(&output.stdout);
                for line in text.lines() {
                    let trimmed = line.trim();
                    // Skip the Microsoft Store alias stub (`WindowsApps\python.exe`)
                    if trimmed.is_empty()
                        || trimmed
                            .to_ascii_lowercase()
                            .contains("\\microsoft\\windowsapps\\")
                    {
                        continue;
                    }
                    let p = PathBuf::from(trimmed);
                    push_unique(p, trimmed.to_string());
                }
            }
        }

        // 6. Windows Python Launcher (`py -3`)
        if let Ok(output) = run_capture_with_timeout(
            Command::new("py.exe")
                .args(["-3", "-c", "import sys; print(sys.executable)"])
                .creation_flags(CREATE_NO_WINDOW),
            Duration::from_secs(5),
        ) {
            if output.0 == Some(0) {
                let trimmed = output.1.trim();
                if !trimmed.is_empty() {
                    let p = PathBuf::from(trimmed);
                    push_unique(p, trimmed.to_string());
                }
            }
        }

        // 7. Standard Windows Python installation directories
        if let Ok(local_app_data) = std::env::var("LOCALAPPDATA") {
            let programs = PathBuf::from(local_app_data)
                .join("Programs")
                .join("Python");
            if let Ok(entries) = fs::read_dir(&programs) {
                let mut dirs: Vec<PathBuf> = entries
                    .flatten()
                    .map(|e| e.path())
                    .filter(|p| p.is_dir())
                    .collect();
                dirs.sort();
                dirs.reverse();
                for dir in dirs {
                    let py = dir.join("python.exe");
                    let label = py.display().to_string();
                    push_unique(py, label);
                }
            }
        }

        out
    }

    fn dependency_stamp(&self, python: &Path) -> Option<String> {
        let req_bytes = fs::read(self.requirements_path()).ok()?;
        let meta = fs::metadata(python).ok()?;
        let mtime = meta
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let mut hasher = Sha256::new();
        hasher.update(&req_bytes);
        let req_hash = hex_lower(&hasher.finalize());
        Some(format!(
            "v1|{}|{}|{}|{}",
            python.display(),
            mtime,
            req_hash,
            REQUIRED_MODULES.join(",")
        ))
    }

    fn write_venv_stamp(&self) {
        if let Some(stamp) = self.dependency_stamp(&self.venv_python()) {
            let _ = fs::write(self.venv_stamp_path(), stamp);
        }
    }

    fn has_dependencies(&self, python: &Path) -> bool {
        if let Some(dir) = python.parent() {
            if fs::read_to_string(dir.join(".ccode-bundled"))
                .is_ok_and(|stamp| stamp.trim() == "office-v1")
            {
                return true;
            }
        }
        if python == self.venv_python() {
            if let (Some(expected), Ok(saved)) = (
                self.dependency_stamp(python),
                fs::read_to_string(self.venv_stamp_path()),
            ) {
                if saved.trim() == expected {
                    return true;
                }
            }
        }
        let probe = REQUIRED_MODULES
            .iter()
            .map(|m| format!("import {m}"))
            .collect::<Vec<_>>()
            .join("; ");
        let ok = run_capture_with_timeout(
            Command::new(python)
                .args(["-c", &probe])
                .creation_flags(CREATE_NO_WINDOW),
            Duration::from_secs(20),
        )
        .map(|(code, _)| code == Some(0))
        .unwrap_or(false);
        if ok && python == self.venv_python() {
            self.write_venv_stamp();
        }
        ok
    }

    fn ensure_venv(&self, candidates: &[PythonCandidate]) -> Result<PathBuf, String> {
        let base = candidates
            .iter()
            .find(|c| c.path != self.venv_python())
            .ok_or_else(|| {
                "未找到 Python 3。请从 python.org 安装 Python 3.10+（勾选 Add Python to PATH），然后重新启动 ccode。"
                    .to_string()
            })?;

        let req = self.requirements_path();
        if !req.is_file() {
            return Err("应用资源不完整（缺少 server\\requirements.txt），请重新构建客户端。".into());
        }

        self.log(&format!("创建独立 Python 虚拟环境（基于 {}）", base.label));
        let _ = fs::remove_dir_all(self.venv_dir());
        let (venv_code, venv_detail) = run_streaming_with_timeout(
            Command::new(&base.path)
                .args(["-m", "venv"])
                .arg(self.venv_dir())
                .creation_flags(CREATE_NO_WINDOW),
            Duration::from_secs(180),
            |line| self.log(line),
            || self.is_cancelled(),
        )
        .map_err(|e| format!("无法执行 venv：{e}"))?;
        if venv_code != Some(0) {
            return Err(format!("虚拟环境创建失败：\n{}", tail_chars(&venv_detail, 400)));
        }

        self.log("安装后端依赖（pip install，首次运行可能需要 1–3 分钟）");
        let (pip_code, pip_detail) = run_streaming_with_timeout(
            Command::new(self.venv_python())
                .args([
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--progress-bar",
                    "off",
                    "-r",
                ])
                .arg(&req)
                .creation_flags(CREATE_NO_WINDOW),
            Duration::from_secs(900),
            |line| self.log(line),
            || self.is_cancelled(),
        )
        .map_err(|e| format!("无法执行 pip：{e}"))?;
        if pip_code != Some(0) {
            return Err(format!("依赖安装失败：\n{}", tail_chars(&pip_detail, 400)));
        }

        if !self.has_dependencies(&self.venv_python()) {
            return Err("安装后无法加载运行组件，请检查 Python 环境及办公文档依赖。".into());
        }
        self.log("依赖安装完成");
        Ok(self.venv_python())
    }

    fn spawn_server(&self, python: &Path) {
        let preferred_port = self.read_port_record().map(|r| r.port).unwrap_or(8765);
        let requested_port = if can_bind(8765) {
            8765
        } else if preferred_port != 8765 && can_bind(preferred_port) {
            preferred_port
        } else {
            0
        };
        let parent_pid = std::process::id().to_string();
        let auth_token = generate_auth_token();

        let mut cmd = Command::new(python);
        cmd.args([
            "-m",
            "ccode.web",
            "--host",
            "127.0.0.1",
            "--port",
            &requested_port.to_string(),
            "--parent-pid",
            &parent_pid,
        ])
        .current_dir(&self.data_dir)
        .env("PYTHONPATH", &self.server_dir)
        .env("PYTHONNOUSERSITE", "1")
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONUTF8", "1")
        .env("CCODE_UI_HOST", "127.0.0.1")
        .env("CYBERFOX_UI_HOST", "127.0.0.1")
        .env("CCODE_DATA_DIR", &self.data_dir)
        .env("CYBERFOX_DATA_DIR", &self.data_dir)
        .env("CCODE_AUTH_TOKEN", &auth_token)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .stdin(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW);

        let mut child = match cmd.spawn() {
            Ok(c) => c,
            Err(err) => {
                self.set_phase(ServerPhase::Failed(format!("无法启动 Python 进程：{err}")));
                return;
            }
        };

        if let Some(job) = ChildJobObject::new() {
            job.assign(child.as_raw_handle() as _);
            let mut guard = self.inner.lock().unwrap();
            if guard.generation == self.generation {
                guard.job = Some(job);
            } else {
                job.terminate_all();
            }
        }
        let child_pid = child.id();

        let port_waiter = Arc::new(PortWaiter::new());

        if let Some(stdout) = child.stdout.take() {
            let waiter = Arc::clone(&port_waiter);
            let inner = Arc::clone(&self.inner);
            let on_update = Arc::clone(&self.on_update);
            let gen = self.generation;
            thread::spawn(move || {
                drain_lossy_lines(stdout, |line| {
                    waiter.inspect(line);
                    push_log(&inner, &on_update, gen, line);
                });
            });
        }

        if let Some(stderr) = child.stderr.take() {
            let waiter = Arc::clone(&port_waiter);
            let inner = Arc::clone(&self.inner);
            let on_update = Arc::clone(&self.on_update);
            let data_dir = self.data_dir.clone();
            let server_dir = self.server_dir.clone();
            let gen = self.generation;
            thread::spawn(move || {
                drain_lossy_lines(stderr, |line| {
                    waiter.inspect(line);
                    push_log(&inner, &on_update, gen, line);
                });
                waiter.mark_eof();
                // If the backend exits unexpectedly while Running, automatically recover
                // with exponential backoff (up to 3 times per 2-minute window) before
                // falling back to the manual recovery screen.
                enum CrashOutcome {
                    Ignore,
                    Recover {
                        snap: ServerSnapshot,
                        next_gen: u64,
                        delay: Duration,
                    },
                    Fail(ServerSnapshot),
                }
                let outcome = {
                    let mut guard = inner.lock().unwrap();
                    if guard.generation == gen && matches!(guard.phase, ServerPhase::Running(_)) {
                        let since_secs = guard.last_crash.map(|t| t.elapsed().as_secs());
                        guard.active_url = None;
                        guard.auth_token = None;
                        guard.child = None;
                        if let Some((attempt, delay)) =
                            should_auto_recover(guard.auto_restarts, since_secs)
                        {
                            guard.auto_restarts = attempt;
                            guard.last_crash = Some(Instant::now());
                            guard.generation += 1;
                            let next_gen = guard.generation;
                            guard.phase = ServerPhase::StartingServer;
                            let note = format!(
                                "[{}] 检测到本地服务异常退出，将在 {}ms 后自动重启恢复（第 {attempt}/3 次）…",
                                format_hms(),
                                delay.as_millis()
                            );
                            append_rotated_log(&guard.log_file, &note, MAX_SERVER_LOG_BYTES);
                            guard.logs.push(note);
                            CrashOutcome::Recover {
                                snap: ServerSnapshot {
                                    phase: guard.phase.clone(),
                                    logs: guard.logs.clone(),
                                    previous_failure: guard.previous_failure.clone(),
                                    active_url: None,
                                    auth_token: None,
                                },
                                next_gen,
                                delay,
                            }
                        } else {
                            guard.phase = ServerPhase::Failed(
                                "本地服务多次异常退出，请查看日志后手动重新启动。".to_string(),
                            );
                            CrashOutcome::Fail(ServerSnapshot {
                                phase: guard.phase.clone(),
                                logs: guard.logs.clone(),
                                previous_failure: guard.previous_failure.clone(),
                                active_url: None,
                                auth_token: None,
                            })
                        }
                    } else {
                        CrashOutcome::Ignore
                    }
                };
                match outcome {
                    CrashOutcome::Ignore => {}
                    CrashOutcome::Fail(snap) => (on_update)(snap),
                    CrashOutcome::Recover {
                        snap,
                        next_gen,
                        delay,
                    } => {
                        (on_update)(snap);
                        thread::sleep(delay);
                        let ctx = BootContext {
                            inner,
                            on_update,
                            data_dir,
                            server_dir,
                            generation: next_gen,
                        };
                        if !ctx.is_cancelled() {
                            ctx.boot();
                        }
                    }
                }
            });
        }

        {
            let mut guard = self.inner.lock().unwrap();
            if guard.generation != self.generation {
                kill_process_tree(child_pid);
                let _ = child.kill();
                return;
            }
            guard.child = Some(child);
        }

        let bound_port = port_waiter.wait(Duration::from_secs(90));
        let Some(port) = bound_port else {
            self.kill_current_child();
            self.set_phase(ServerPhase::Failed(
                "本地服务启动超时或异常退出。请展开下方启动详情查看日志。".into(),
            ));
            return;
        };

        if !self.wait_for_ready(port, &auth_token, Duration::from_secs(15)) {
            self.kill_current_child();
            self.set_phase(ServerPhase::Failed(
                "本地服务未响应健康检查。请展开下方启动详情查看日志。".into(),
            ));
            return;
        }

        let url = format!("http://127.0.0.1:{port}/?client=windows");
        self.log(&format!("本地服务已就绪：{url}（已启用会话令牌保护）"));

        let record = PortRecord {
            port,
            pid: Some(child_pid),
            build_id: Some(self.bundled_build_id()),
            token: Some(auth_token.clone()),
        };
        if let Ok(json) = serde_json::to_string_pretty(&record) {
            let _ = fs::write(self.port_file_path(), json);
        }

        {
            let mut guard = self.inner.lock().unwrap();
            if guard.generation == self.generation {
                guard.auth_token = Some(auth_token);
            }
        }
        self.set_phase(ServerPhase::Running(url));
    }

    fn wait_for_ready(&self, port: u16, auth_token: &str, timeout: Duration) -> bool {
        let deadline = Instant::now() + timeout;
        while Instant::now() < deadline {
            if self.is_cancelled() {
                return false;
            }
            if fetch_server_version(port, Some(auth_token), Duration::from_millis(350)).is_some() {
                return true;
            }
            let alive = {
                let mut guard = self.inner.lock().unwrap();
                match guard.child.as_mut() {
                    Some(child) => child.try_wait().ok().flatten().is_none(),
                    None => false,
                }
            };
            if !alive {
                return false;
            }
            thread::sleep(Duration::from_millis(15));
        }
        false
    }

    fn kill_current_child(&self) {
        let child = {
            let mut guard = self.inner.lock().unwrap();
            guard.child.take()
        };
        if let Some(mut proc) = child {
            kill_process_tree(proc.id());
            let _ = proc.kill();
            let _ = proc.wait();
        }
    }
}

fn push_log(
    inner: &Arc<Mutex<InnerState>>,
    on_update: &Arc<dyn Fn(ServerSnapshot) + Send + Sync>,
    generation: u64,
    line: &str,
) {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return;
    }
    let entry = format!("[{}] {trimmed}", format_hms());
    let snap = {
        let mut guard = inner.lock().unwrap();
        if guard.generation != generation {
            return;
        }
        append_rotated_log(&guard.log_file, &entry, MAX_SERVER_LOG_BYTES);
        guard.logs.push(entry);
        if guard.logs.len() > 240 {
            let excess = guard.logs.len() - 240;
            guard.logs.drain(0..excess);
        }
        // Only wake the GUI event loop for log lines while on the boot screen;
        // once running, access logs still accumulate for the Status dialog without
        // flooding the Win32 message queue on every HTTP poll.
        if matches!(guard.phase, ServerPhase::Running(_)) {
            return;
        }
        ServerSnapshot {
            phase: guard.phase.clone(),
            logs: guard.logs.clone(),
            previous_failure: guard.previous_failure.clone(),
            active_url: guard.active_url.clone(),
            auth_token: guard.auth_token.clone(),
        }
    };
    (on_update)(snap);
}

/// Continuously drains a byte stream line-by-line using lossy UTF-8 decoding.
/// Never exits early on invalid UTF-8 / GBK bytes so child pipes can never fill and deadlock.
fn drain_lossy_lines<R: Read>(stream: R, mut on_line: impl FnMut(&str)) {
    let mut reader = BufReader::new(stream);
    let mut buf = Vec::with_capacity(512);
    loop {
        buf.clear();
        match reader.read_until(b'\n', &mut buf) {
            Ok(0) => break,
            Ok(_) => {
                while matches!(buf.last(), Some(b'\n' | b'\r')) {
                    buf.pop();
                }
                let text = String::from_utf8_lossy(&buf);
                on_line(&text);
            }
            Err(_) => break,
        }
    }
}

fn is_likely_server_process(pid: u32) -> bool {
    match process_image_name(pid) {
        Some(name) => {
            let lower = name.to_ascii_lowercase();
            lower.contains("python") || lower.contains("uvicorn") || lower.contains("ccode")
        }
        None => false,
    }
}

fn run_capture_with_timeout(
    cmd: &mut Command,
    timeout: Duration,
) -> std::io::Result<(Option<i32>, String)> {
    run_streaming_with_timeout(cmd, timeout, |_| {}, || false)
}

fn run_streaming_with_timeout(
    cmd: &mut Command,
    timeout: Duration,
    mut on_line: impl FnMut(&str),
    is_cancelled: impl Fn() -> bool,
) -> std::io::Result<(Option<i32>, String)> {
    cmd.stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .stdin(Stdio::null());
    let mut child = cmd.spawn()?;
    let pid = child.id();

    let collected = Arc::new(Mutex::new(String::new()));
    let (tx, rx) = std::sync::mpsc::channel::<String>();

    let mut handles = Vec::new();
    if let Some(stdout) = child.stdout.take() {
        let tx_out = tx.clone();
        let buf = Arc::clone(&collected);
        handles.push(thread::spawn(move || {
            drain_lossy_lines(stdout, |line| {
                if let Ok(mut guard) = buf.lock() {
                    if guard.len() < 16_384 {
                        guard.push_str(line);
                        guard.push('\n');
                    }
                }
                let _ = tx_out.send(line.to_string());
            });
        }));
    }
    if let Some(stderr) = child.stderr.take() {
        let tx_err = tx.clone();
        let buf = Arc::clone(&collected);
        handles.push(thread::spawn(move || {
            drain_lossy_lines(stderr, |line| {
                if let Ok(mut guard) = buf.lock() {
                    if guard.len() < 16_384 {
                        guard.push_str(line);
                        guard.push('\n');
                    }
                }
                let _ = tx_err.send(line.to_string());
            });
        }));
    }
    drop(tx);

    let deadline = Instant::now() + timeout;
    let mut exit_code: Option<i32> = None;
    let mut timed_out = false;

    loop {
        while let Ok(line) = rx.try_recv() {
            on_line(&line);
        }
        if is_cancelled() {
            kill_process_tree(pid);
            let _ = child.kill();
            let _ = child.wait();
            break;
        }
        if let Ok(Some(status)) = child.try_wait() {
            exit_code = status.code();
            break;
        }
        if Instant::now() >= deadline {
            timed_out = true;
            kill_process_tree(pid);
            let _ = child.kill();
            let _ = child.wait();
            break;
        }
        thread::sleep(Duration::from_millis(40));
    }

    for h in handles {
        let _ = h.join();
    }
    while let Ok(line) = rx.try_recv() {
        on_line(&line);
    }

    let mut out = collected.lock().map(|g| g.clone()).unwrap_or_default();
    if timed_out {
        out.push_str(&format!("\n[命令超时（{}s）]", timeout.as_secs()));
    }
    Ok((exit_code, out))
}

struct PortWaiter {
    state: Mutex<(Option<u16>, bool)>,
    cv: Condvar,
}

impl PortWaiter {
    fn new() -> Self {
        Self {
            state: Mutex::new((None, false)),
            cv: Condvar::new(),
        }
    }

    fn inspect(&self, line: &str) {
        if let Some(port) = parse_uvicorn_port(line) {
            let mut guard = self.state.lock().unwrap();
            if guard.0.is_none() {
                guard.0 = Some(port);
                guard.1 = true;
                self.cv.notify_all();
            }
        }
    }

    fn mark_eof(&self) {
        let mut guard = self.state.lock().unwrap();
        guard.1 = true;
        self.cv.notify_all();
    }

    fn wait(&self, timeout: Duration) -> Option<u16> {
        let deadline = Instant::now() + timeout;
        let mut guard = self.state.lock().unwrap();
        while !guard.1 {
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                break;
            }
            let (g, res) = self.cv.wait_timeout(guard, remaining).unwrap();
            guard = g;
            if res.timed_out() {
                break;
            }
        }
        guard.0
    }
}

pub fn parse_uvicorn_port(line: &str) -> Option<u16> {
    let needle = "Uvicorn running on http://127.0.0.1:";
    let idx = line.find(needle)?;
    let rest = &line[idx + needle.len()..];
    let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse::<u16>().ok()
}

pub fn can_bind(port: u16) -> bool {
    TcpListener::bind(("127.0.0.1", port)).is_ok()
}

/// Generate a 256-bit cryptographically random hex token using Windows CSPRNG
/// (`RtlGenRandom` / `SystemFunction036` in `advapi32.dll`).
pub fn generate_auth_token() -> String {
    #[link(name = "advapi32")]
    extern "system" {
        fn SystemFunction036(buffer: *mut u8, len: u32) -> u8;
    }

    let mut bytes = [0u8; 32];
    let ok = unsafe { SystemFunction036(bytes.as_mut_ptr(), bytes.len() as u32) } != 0;
    if !ok {
        let mut h = Sha256::new();
        h.update(std::process::id().to_le_bytes());
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        h.update(nanos.to_le_bytes());
        bytes.copy_from_slice(&h.finalize());
    }
    let mut out = String::with_capacity(64);
    for b in bytes {
        let _ = std::fmt::Write::write_fmt(&mut out, format_args!("{b:02x}"));
    }
    out
}

/// Minimal synchronous loopback HTTP GET `/api/version` (no TLS dependencies).
pub fn fetch_server_version(
    port: u16,
    auth_token: Option<&str>,
    timeout: Duration,
) -> Option<Value> {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let mut stream = TcpStream::connect_timeout(&addr, timeout).ok()?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let auth_hdr = match auth_token.filter(|t| !t.is_empty()) {
        Some(tok) => format!("X-CCode-Token: {tok}\r\n"),
        None => String::new(),
    };
    let req = format!(
        "GET /api/version HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{auth_hdr}Connection: close\r\n\r\n"
    );
    stream.write_all(req.as_bytes()).ok()?;

    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).ok()?;
    let text = String::from_utf8_lossy(&raw);
    let (head, body) = text.split_once("\r\n\r\n")?;
    let status_line = head.lines().next()?;
    if !status_line.contains(" 200 ") {
        return None;
    }
    let decoded = if head.to_ascii_lowercase().contains("transfer-encoding: chunked") {
        decode_chunked(body)
    } else {
        body.to_string()
    };
    serde_json::from_str(&decoded).ok()
}

#[derive(Debug, Clone)]
pub struct UploadedFile {
    pub filename: String,
    pub file_id: String,
    pub payload_json: String,
}

/// Stream a local file as `multipart/form-data` to `POST /api/upload` on 127.0.0.1.
pub fn upload_file_to_local(
    port: u16,
    auth_token: Option<&str>,
    file_path: &Path,
) -> Result<UploadedFile, String> {
    let filename = file_path
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("file");
    let meta = fs::metadata(file_path).map_err(|_| format!("无法读取文件: {filename}"))?;
    let file_size = meta.len();
    if file_size > MAX_UPLOAD_BYTES {
        return Err(format!("文件过大（超过 50 MiB 限制）: {filename}"));
    }

    let safe_name = filename.replace(['"', '\r', '\n'], "_");
    let boundary = format!(
        "----CCodeWinBoundary{:x}",
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0)
    );
    let header_part = format!(
        "--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{safe_name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
    );
    let footer_part = format!("\r\n--{boundary}--\r\n");
    let content_length = header_part.len() as u64 + file_size + footer_part.len() as u64;

    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(5))
        .map_err(|_| format!("上传失败: {filename}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(60)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(60)));

    let auth_hdr = match auth_token.filter(|t| !t.is_empty()) {
        Some(tok) => format!("X-CCode-Token: {tok}\r\n"),
        None => String::new(),
    };
    let http_head = format!(
        "POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{auth_hdr}Content-Type: multipart/form-data; boundary={boundary}\r\nContent-Length: {content_length}\r\nConnection: close\r\n\r\n"
    );
    stream
        .write_all(http_head.as_bytes())
        .and_then(|_| stream.write_all(header_part.as_bytes()))
        .map_err(|_| format!("上传失败: {filename}"))?;

    let mut file = File::open(file_path).map_err(|_| format!("无法读取文件: {filename}"))?;
    let mut buf = [0u8; 64 * 1024];
    loop {
        let n = file
            .read(&mut buf)
            .map_err(|_| format!("上传失败: {filename}"))?;
        if n == 0 {
            break;
        }
        stream
            .write_all(&buf[..n])
            .map_err(|_| format!("上传失败: {filename}"))?;
    }
    stream
        .write_all(footer_part.as_bytes())
        .map_err(|_| format!("上传失败: {filename}"))?;

    let mut raw = Vec::new();
    stream
        .read_to_end(&mut raw)
        .map_err(|_| format!("上传失败: {filename}"))?;
    let text = String::from_utf8_lossy(&raw);
    let (head, body) = text
        .split_once("\r\n\r\n")
        .ok_or_else(|| format!("上传失败: {filename}"))?;
    if !head.lines().next().unwrap_or("").contains(" 200 ") {
        return Err(format!("上传失败: {filename}"));
    }
    let decoded = if head.to_ascii_lowercase().contains("transfer-encoding: chunked") {
        decode_chunked(body)
    } else {
        body.to_string()
    };
    let json: Value =
        serde_json::from_str(&decoded).map_err(|_| format!("上传失败: {filename}"))?;
    let uploaded_name = json
        .get("filename")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| format!("上传失败: {filename}"))?;
    let file_id = json
        .get("file_id")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    Ok(UploadedFile {
        filename: uploaded_name.to_string(),
        file_id,
        payload_json: decoded,
    })
}

fn decode_chunked(body: &str) -> String {
    String::from_utf8_lossy(&decode_chunked_bytes(body.as_bytes())).into_owned()
}

pub fn decode_chunked_bytes(body: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut rest = body;
    while let Some(pos) = rest.windows(2).position(|w| w == b"\r\n") {
        let len_line = std::str::from_utf8(&rest[..pos]).unwrap_or("");
        let hex_part = len_line.split(';').next().unwrap_or("").trim();
        let Ok(len) = usize::from_str_radix(hex_part, 16) else {
            break;
        };
        let after = &rest[pos + 2..];
        if len == 0 || after.len() < len {
            break;
        }
        out.extend_from_slice(&after[..len]);
        let next = &after[len..];
        rest = next.strip_prefix(b"\r\n").unwrap_or(next);
    }
    out
}

fn find_header_end(buf: &[u8]) -> Option<usize> {
    buf.windows(4).position(|w| w == b"\r\n\r\n")
}

/// Fetch binary bytes (e.g. a Computer Use PNG screenshot) from the local loopback backend.
pub fn fetch_local_bytes(
    port: u16,
    auth_token: Option<&str>,
    path: &str,
) -> Result<(String, Vec<u8>), String> {
    const MAX_LOCAL_BYTES: usize = 16 * 1024 * 1024;
    if !path.starts_with('/') || path.contains(['\r', '\n']) {
        return Err("invalid local path".to_string());
    }
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(5))
        .map_err(|e| format!("connect failed: {e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(8)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));

    let auth_hdr = match auth_token.filter(|t| !t.is_empty()) {
        Some(tok) => format!("X-CCode-Token: {tok}\r\n"),
        None => String::new(),
    };
    let req = format!(
        "GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{auth_hdr}Connection: close\r\n\r\n"
    );
    stream
        .write_all(req.as_bytes())
        .map_err(|e| format!("write failed: {e}"))?;

    let mut raw = Vec::new();
    let mut limited = stream.take((MAX_LOCAL_BYTES + 64 * 1024) as u64);
    limited
        .read_to_end(&mut raw)
        .map_err(|e| format!("read failed: {e}"))?;
    let header_end = find_header_end(&raw).ok_or_else(|| "malformed HTTP response".to_string())?;
    let head = String::from_utf8_lossy(&raw[..header_end]);
    let status_line = head.lines().next().unwrap_or("");
    if !status_line.contains(" 200 ") {
        return Err(format!("HTTP error: {status_line}"));
    }
    let mut content_type = "image/png".to_string();
    let mut is_chunked = false;
    for line in head.lines().skip(1) {
        if let Some((k, v)) = line.split_once(':') {
            if k.eq_ignore_ascii_case("content-type") {
                let clean = v.split(';').next().unwrap_or("").trim();
                if !clean.is_empty() {
                    content_type = clean.to_string();
                }
            } else if k.eq_ignore_ascii_case("transfer-encoding")
                && v.to_ascii_lowercase().contains("chunked")
            {
                is_chunked = true;
            }
        }
    }
    let body_slice = &raw[header_end + 4..];
    let body = if is_chunked {
        decode_chunked_bytes(body_slice)
    } else {
        body_slice.to_vec()
    };
    if body.is_empty() || body.len() > MAX_LOCAL_BYTES {
        return Err("empty or oversized response body".to_string());
    }
    Ok((content_type, body))
}

/// Send a small JSON POST request to a local `/api/computer/*` endpoint on 127.0.0.1.
pub fn post_local_json(
    port: u16,
    auth_token: Option<&str>,
    path: &str,
    body_json: &str,
) -> Result<(), String> {
    if !path.starts_with("/api/computer/") || path.contains(['\r', '\n']) {
        return Err("invalid local endpoint".to_string());
    }
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(5))
        .map_err(|e| format!("connect failed: {e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));

    let auth_hdr = match auth_token.filter(|t| !t.is_empty()) {
        Some(tok) => format!("X-CCode-Token: {tok}\r\n"),
        None => String::new(),
    };
    let req = format!(
        "POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{auth_hdr}Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body_json}",
        body_json.len()
    );
    stream
        .write_all(req.as_bytes())
        .map_err(|e| format!("write failed: {e}"))?;

    let mut raw = Vec::new();
    let _ = stream.take(64 * 1024).read_to_end(&mut raw);
    let head = String::from_utf8_lossy(&raw);
    let status = head.lines().next().unwrap_or("");
    if status.contains(" 200 ") || status.contains(" 204 ") {
        Ok(())
    } else {
        Err(format!("HTTP error: {status}"))
    }
}

pub fn resolve_data_dir() -> PathBuf {
    for key in ["CCODE_DATA_DIR", "CYBERFOX_DATA_DIR"] {
        if let Ok(val) = std::env::var(key) {
            let trimmed = val.trim();
            if !trimmed.is_empty() {
                return PathBuf::from(trimmed);
            }
        }
    }
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        return PathBuf::from(local).join("CyberFox");
    }
    std::env::temp_dir().join("CyberFox")
}

pub fn resolve_server_dir() -> PathBuf {
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let bundled = dir.join("server");
            if bundled.join("ccode").join("web.py").is_file() {
                return bundled;
            }
        }
        // Fallback for `cargo run` directly from `win/` inside the repository.
        for ancestor in exe.ancestors().skip(1).take(6) {
            let src = ancestor.join("src");
            if src.join("ccode").join("web.py").is_file() {
                return src;
            }
        }
    }
    PathBuf::from("server")
}

fn kill_process_tree(pid: u32) {
    let _ = Command::new("taskkill.exe")
        .args(["/F", "/T", "/PID", &pid.to_string()])
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}

fn hex_lower(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut s, "{b:02x}");
    }
    s
}

fn tail_chars(s: &str, max_chars: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() <= max_chars {
        s.to_string()
    } else {
        chars[chars.len() - max_chars..].iter().collect()
    }
}

const MAX_SERVER_LOG_BYTES: u64 = 2 * 1024 * 1024;

/// Append one log line to `path`, rotating to `<path>.1` once size exceeds `max_bytes`.
fn append_rotated_log(path: &Path, line: &str, max_bytes: u64) {
    use std::fs::OpenOptions;
    if let Ok(meta) = fs::metadata(path) {
        if meta.len() >= max_bytes {
            let backup = path.with_extension("log.1");
            let _ = fs::remove_file(&backup);
            let _ = fs::rename(path, &backup);
        }
    }
    if let Ok(mut fh) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(fh, "{line}");
    }
}

fn should_auto_recover(restarts: u8, since_last_secs: Option<u64>) -> Option<(u8, Duration)> {
    const MAX_AUTO_RESTARTS: u8 = 3;
    const COOLDOWN_SECS: u64 = 120;
    let effective = match since_last_secs {
        Some(secs) if secs >= COOLDOWN_SECS => 0,
        _ => restarts,
    };
    if effective >= MAX_AUTO_RESTARTS {
        return None;
    }
    let next = effective + 1;
    let delay_ms = match next {
        1 => 600,
        2 => 1500,
        _ => 3000,
    };
    Some((next, Duration::from_millis(delay_ms)))
}

fn format_hms() -> String {
    local_hms()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_uvicorn_bound_port_banner() {
        assert_eq!(
            parse_uvicorn_port("INFO:     Uvicorn running on http://127.0.0.1:8765 (Press CTRL+C to quit)"),
            Some(8765)
        );
        assert_eq!(
            parse_uvicorn_port("INFO: Uvicorn running on http://127.0.0.1:54321"),
            Some(54321)
        );
        assert_eq!(parse_uvicorn_port("INFO: Started server process"), None);
    }

    #[test]
    fn decodes_chunked_http_body() {
        let raw = "d\r\n{\"ok\": true}\n\r\n0\r\n\r\n";
        assert_eq!(decode_chunked(raw), "{\"ok\": true}\n");
    }

    #[test]
    fn decodes_chunked_binary_bytes() {
        let mut raw = Vec::new();
        raw.extend_from_slice(b"4\r\n\x89PNG\r\n2\r\n\r\n\r\n0\r\n\r\n");
        assert_eq!(decode_chunked_bytes(&raw), b"\x89PNG\r\n");
    }

    #[test]
    fn generates_unique_256bit_hex_tokens() {
        let a = generate_auth_token();
        let b = generate_auth_token();
        assert_eq!(a.len(), 64);
        assert_eq!(b.len(), 64);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
        assert_ne!(a, b);
    }

    #[test]
    fn rotates_server_log_when_over_limit() {
        let dir = std::env::temp_dir().join(format!("ccode_log_rot_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let log = dir.join("server.log");
        let bak = dir.join("server.log.1");
        let _ = fs::remove_file(&log);
        let _ = fs::remove_file(&bak);

        append_rotated_log(&log, "first-line-1234567890", 16);
        append_rotated_log(&log, "second-line-after-rotate", 16);

        assert!(bak.is_file());
        assert!(fs::read_to_string(&bak).unwrap().contains("first-line"));
        assert!(fs::read_to_string(&log).unwrap().contains("second-line"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn auto_recovery_policy_backs_off_and_resets_after_cooldown() {
        assert_eq!(should_auto_recover(0, None), Some((1, Duration::from_millis(600))));
        assert_eq!(should_auto_recover(1, Some(10)), Some((2, Duration::from_millis(1500))));
        assert_eq!(should_auto_recover(2, Some(20)), Some((3, Duration::from_millis(3000))));
        assert_eq!(should_auto_recover(3, Some(30)), None);
        // After 120s of healthy operation, counter resets cleanly
        assert_eq!(should_auto_recover(3, Some(180)), Some((1, Duration::from_millis(600))));
    }
}
