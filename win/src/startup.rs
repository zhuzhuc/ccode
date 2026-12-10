//! Self-contained native boot / diagnostic screen rendered inside WebView2
//! while the local Python backend initializes (mirrors macOS `StartupView.swift`).

use serde::Serialize;

#[derive(Clone, Debug, Serialize)]
pub struct StartupPayload {
    pub dark: bool,
    pub caption: String,
    pub failure: Option<String>,
    pub retries_page: bool,
    pub logs: Vec<String>,
}

/// Returns the initial HTML document for the boot screen, matching the saved
/// theme background immediately with zero white flash.
pub fn render_html(dark: bool) -> String {
    let bg = if dark { "#0f0f11" } else { "#ffffff" };
    let fg = if dark { "#ececf0" } else { "#18181b" };
    let muted = if dark { "#8b8b93" } else { "#6b7280" };
    let surface = if dark { "#18181b" } else { "#f5f5f7" };
    let border = if dark {
        "rgba(255, 255, 255, 0.08)"
    } else {
        "rgba(15, 23, 42, 0.08)"
    };
    let soft = if dark {
        "rgba(255, 255, 255, 0.06)"
    } else {
        "rgba(15, 23, 42, 0.05)"
    };
    let halo = if dark {
        "rgba(255, 255, 255, 0.045)"
    } else {
        "rgba(15, 23, 42, 0.04)"
    };
    let err_bg = if dark {
        "rgba(248, 81, 73, 0.10)"
    } else {
        "rgba(239, 68, 68, 0.07)"
    };
    let err_border = "rgba(248, 81, 73, 0.28)";

    format!(
        r##"<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ccode</title>
<style>
  :root {{
    --bg: {bg};
    --fg: {fg};
    --muted: {muted};
    --surface: {surface};
    --border: {border};
    --soft: {soft};
    --halo: {halo};
    --err-bg: {err_bg};
    --err-border: {err_border};
    --accent: #4d6bfe;
    --accent-2: #6366f1;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    background: var(--bg);
    color: var(--fg);
    font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", sans-serif;
    -webkit-font-smoothing: antialiased;
    user-select: none;
    overflow: hidden;
  }}
  .boot-win-bar {{
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    height: 36px;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    z-index: 5;
  }}
  .boot-win-close {{
    width: 44px;
    height: 36px;
    border-radius: 0;
    padding: 0;
    background: transparent;
    color: var(--muted);
    display: grid;
    place-items: center;
  }}
  .boot-win-close:hover {{
    background: #e81123;
    color: #fff;
  }}
  .wrap {{
    position: relative;
    min-height: 100vh;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 28px;
  }}
  .wrap::before {{
    content: "";
    position: absolute;
    width: 460px;
    height: 280px;
    border-radius: 999px;
    background: radial-gradient(ellipse at center, var(--halo) 0%, transparent 72%);
    pointer-events: none;
  }}
  .card {{
    position: relative;
    z-index: 1;
    width: 100%;
    max-width: 468px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 16px;
  }}
  .brand {{
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 12px;
  }}
  .emblem {{
    width: 56px;
    height: 56px;
    border-radius: 16px;
    display: grid;
    place-items: center;
    background: linear-gradient(135deg, var(--accent), var(--accent-2));
    color: #fff;
    box-shadow: 0 12px 32px rgba(77, 107, 254, 0.32), inset 0 1px 0 rgba(255,255,255,0.22);
  }}
  .brand-name {{
    font-size: 20px;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: var(--fg);
  }}
  .status-pill {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 7px 14px;
    border-radius: 999px;
    background: var(--surface);
    border: 1px solid var(--border);
  }}
  .spinner {{
    width: 15px;
    height: 15px;
    border: 2px solid var(--soft);
    border-top-color: var(--accent);
    border-right-color: var(--accent-2);
    border-radius: 50%;
    animation: spin 0.78s cubic-bezier(0.5, 0.15, 0.5, 0.85) infinite;
    flex: none;
  }}
  .spinner.hidden {{ display: none; }}
  @keyframes spin {{ to {{ transform: rotate(360deg); }} }}
  .boot-progress {{
    width: 220px;
    height: 3px;
    border-radius: 999px;
    background: var(--soft);
    overflow: hidden;
  }}
  .boot-progress.hidden {{ display: none; }}
  .boot-progress::after {{
    content: "";
    display: block;
    width: 42%;
    height: 100%;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--accent), var(--accent-2));
    animation: bootSlide 1.35s cubic-bezier(0.4, 0, 0.2, 1) infinite;
  }}
  @keyframes bootSlide {{
    0% {{ transform: translateX(-110%); }}
    100% {{ transform: translateX(260%); }}
  }}
  .caption {{
    font-size: 13px;
    font-weight: 500;
    color: var(--muted);
    text-align: center;
  }}
  .error-box {{
    width: 100%;
    padding: 18px;
    border-radius: 14px;
    background: var(--err-bg);
    border: 1px solid var(--err-border);
    display: none;
    flex-direction: column;
    gap: 14px;
    user-select: text;
  }}
  .error-box.show {{ display: flex; }}
  .error-msg {{
    font-size: 12.5px;
    line-height: 1.65;
    color: var(--fg);
    white-space: pre-wrap;
    word-break: break-word;
  }}
  .actions {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }}
  button {{
    font: 550 12px/1 "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", sans-serif;
    border-radius: 8px;
    padding: 8px 14px;
    cursor: pointer;
    border: 1px solid transparent;
    transition: opacity .15s, background .15s, border-color .15s, transform .12s;
  }}
  button:active {{ transform: scale(0.98); }}
  .btn-primary {{
    background: linear-gradient(135deg, var(--accent), var(--accent-2));
    color: #fff;
    box-shadow: 0 4px 12px rgba(77, 107, 254, 0.28);
  }}
  .btn-primary:hover {{ opacity: 0.92; }}
  .btn-secondary {{
    background: var(--surface);
    border-color: var(--border);
    color: var(--fg);
  }}
  .btn-secondary:hover {{ border-color: rgba(77, 107, 254, 0.42); }}
  .diag {{
    width: 100%;
    display: none;
    flex-direction: column;
    align-items: center;
    gap: 8px;
  }}
  .diag.show {{ display: flex; }}
  .diag-toggle {{
    background: transparent;
    color: var(--muted);
    font-size: 11.5px;
    padding: 5px 10px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border-radius: 999px;
  }}
  .diag-toggle:hover {{
    background: var(--soft);
    color: var(--fg);
  }}
  .diag-toggle .arrow {{
    display: inline-block;
    font-size: 9px;
    transition: transform .15s;
  }}
  .diag.open .diag-toggle .arrow {{ transform: rotate(90deg); }}
  .diag-logs {{
    display: none;
    width: 100%;
    max-height: 168px;
    overflow: auto;
    padding: 12px 14px;
    border-radius: 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--muted);
    font: 11px/1.58 "Cascadia Mono", Consolas, ui-monospace, monospace;
    white-space: pre-wrap;
    word-break: break-all;
    user-select: text;
    margin: 0;
  }}
  .diag.open .diag-logs {{ display: block; }}
</style>
</head>
<body>
  <div class="boot-win-bar" id="bootDragBar">
    <button class="boot-win-close" id="bootCloseBtn" type="button" title="关闭" aria-label="关闭">
      <svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.35"><line x1="2" y1="2" x2="10" y2="10"/><line x1="10" y1="2" x2="2" y2="10"/></svg>
    </button>
  </div>
  <div class="wrap">
    <div class="card">
      <div class="brand">
        <div class="emblem" aria-hidden="true">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="8 7 3 12 8 17"/><polyline points="16 7 21 12 16 17"/><line x1="14" y1="4" x2="10" y2="20"/></svg>
        </div>
        <div class="brand-name">ccode</div>
      </div>
      <div class="status-pill">
        <div class="spinner" id="spinner"></div>
        <div class="caption" id="caption">准备工作区</div>
      </div>
      <div class="boot-progress" id="bootProgress" aria-hidden="true"></div>
      <div class="error-box" id="errorBox">
        <div class="error-msg" id="errorMsg"></div>
        <div class="actions">
          <button class="btn-primary" id="retryBtn" type="button">重新启动</button>
          <button class="btn-secondary" id="safeRenderBtn" type="button">安全渲染模式</button>
          <button class="btn-secondary" id="copyBtn" type="button">复制诊断信息</button>
        </div>
      </div>
      <div class="diag" id="diagWrap">
        <button class="diag-toggle" id="diagToggle" type="button">
          <span class="arrow">▶</span><span>启动详情</span>
        </button>
        <pre class="diag-logs" id="diagLogs"></pre>
      </div>
    </div>
  </div>
<script>
(function() {{
  let latestState = {{ caption: '准备工作区', failure: null, retries_page: false, logs: [] }};
  const spinner = document.getElementById('spinner');
  const bootProgress = document.getElementById('bootProgress');
  const caption = document.getElementById('caption');
  const errorBox = document.getElementById('errorBox');
  const errorMsg = document.getElementById('errorMsg');
  const retryBtn = document.getElementById('retryBtn');
  const safeRenderBtn = document.getElementById('safeRenderBtn');
  const copyBtn = document.getElementById('copyBtn');
  const diagWrap = document.getElementById('diagWrap');
  const diagToggle = document.getElementById('diagToggle');
  const diagLogs = document.getElementById('diagLogs');
  const bootDragBar = document.getElementById('bootDragBar');
  const bootCloseBtn = document.getElementById('bootCloseBtn');

  bootDragBar.addEventListener('mousedown', (e) => {{
    if (e.button !== 0 || e.target.closest('button')) return;
    if (window.ipc) window.ipc.postMessage(JSON.stringify({{ type: 'windowDrag' }}));
  }});
  bootCloseBtn.addEventListener('click', () => {{
    if (window.ipc) window.ipc.postMessage(JSON.stringify({{ type: 'quitApp' }}));
  }});

  diagToggle.addEventListener('click', () => {{
    diagWrap.classList.toggle('open');
  }});

  retryBtn.addEventListener('click', () => {{
    if (window.ipc) {{
      window.ipc.postMessage(JSON.stringify({{
        type: latestState.retries_page ? 'retryPage' : 'retryServer'
      }}));
    }}
  }});

  safeRenderBtn.addEventListener('click', () => {{
    if (window.ipc) {{
      window.ipc.postMessage(JSON.stringify({{ type: 'toggleSafeRender' }}));
    }}
  }});

  copyBtn.addEventListener('click', () => {{
    const lines = [];
    if (latestState.failure) lines.push(latestState.failure);
    if (Array.isArray(latestState.logs)) lines.push(...latestState.logs);
    const text = lines.join('\n');
    if (window.ipc) {{
      window.ipc.postMessage(JSON.stringify({{ type: 'copyText', text }}));
    }}
    copyBtn.textContent = '已复制';
    setTimeout(() => {{ copyBtn.textContent = '复制诊断信息'; }}, 1400);
  }});

  window.__ccodeBoot = {{
    update(state) {{
      latestState = state || latestState;
      if (typeof state.dark === 'boolean') {{
        const root = document.documentElement.style;
        root.setProperty('--bg', state.dark ? '#0f0f11' : '#ffffff');
        root.setProperty('--fg', state.dark ? '#ececf0' : '#18181b');
        root.setProperty('--muted', state.dark ? '#8b8b93' : '#6b7280');
        root.setProperty('--surface', state.dark ? '#18181b' : '#f5f5f7');
        root.setProperty('--border', state.dark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(15, 23, 42, 0.08)');
        root.setProperty('--soft', state.dark ? 'rgba(255, 255, 255, 0.06)' : 'rgba(15, 23, 42, 0.05)');
        root.setProperty('--halo', state.dark ? 'rgba(255, 255, 255, 0.045)' : 'rgba(15, 23, 42, 0.04)');
      }}
      caption.textContent = state.caption || '准备工作区';
      const hasFailure = Boolean(state.failure);
      spinner.classList.toggle('hidden', hasFailure);
      if (bootProgress) bootProgress.classList.toggle('hidden', hasFailure);
      errorBox.classList.toggle('show', hasFailure);
      if (hasFailure) {{
        errorMsg.textContent = state.failure;
        retryBtn.textContent = state.retries_page ? '重新载入页面' : '重新启动';
      }}
      const logs = Array.isArray(state.logs) ? state.logs : [];
      diagWrap.classList.toggle('show', logs.length > 0);
      diagLogs.textContent = logs.slice(-24).join('\n');
      diagLogs.scrollTop = diagLogs.scrollHeight;
    }}
  }};

  if (window.ipc) {{
    window.ipc.postMessage(JSON.stringify({{ type: 'bootScreenReady' }}));
  }}
}})();
</script>
</body>
</html>
"##
    )
}
