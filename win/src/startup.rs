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
    let bg = if dark { "#181818" } else { "#fcfcfd" };
    let fg = if dark { "#f3f3f3" } else { "#18212f" };
    let muted = if dark { "#b7b7b7" } else { "#536174" };
    let surface = if dark { "#272727" } else { "#ffffff" };
    let border = if dark {
        "rgba(241, 244, 250, 0.15)"
    } else {
        "rgba(24, 33, 47, 0.15)"
    };
    let soft = if dark {
        "rgba(241, 244, 250, 0.08)"
    } else {
        "rgba(24, 33, 47, 0.06)"
    };
    let halo = if dark {
        "rgba(70, 95, 219, 0.12)"
    } else {
        "rgba(54, 85, 214, 0.07)"
    };
    let err_bg = if dark {
        "rgba(248, 81, 73, 0.10)"
    } else {
        "rgba(239, 68, 68, 0.07)"
    };
    let err_border = "rgba(248, 81, 73, 0.28)";
    let brand_a = if dark { "#5e9aff" } else { "#3a62a5" };
    let brand_b = if dark { "#d1dbff" } else { "#878da5" };

    format!(
        r##"<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ccode</title>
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
    --brand-a: {brand_a};
    --brand-b: {brand_b};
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
    width: 58px;
    height: 58px;
    border-radius: 16px;
    display: grid;
    place-items: center;
    background: linear-gradient(180deg, #141824 0%, #050609 100%);
    color: #fff;
    box-shadow: 0 12px 32px rgba(79, 143, 255, 0.24), inset 0 1px 0 rgba(255,255,255,0.14);
    border: 1px solid rgba(255, 255, 255, 0.12);
  }}
  .brand-name {{
    font-size: 21px;
    font-weight: 700;
    letter-spacing: -0.025em;
    background: linear-gradient(90deg, var(--brand-a), var(--brand-b));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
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
          <svg width="40" height="40" viewBox="0 0 32 32" fill="none">
            <defs>
              <linearGradient id="ccodeMark" x1="0.18" y1="0.5" x2="0.82" y2="0.5">
                <stop offset="0%" stop-color="#4f8fff"/>
                <stop offset="100%" stop-color="#bad4ff"/>
              </linearGradient>
            </defs>
            <polygon points="7.01,13.78 10.03,11.63 14.32,17.67 17.50,15.41 19.64,18.43 13.44,22.84" fill="url(#ccodeMark)"/>
            <polygon points="24.99,18.22 21.97,20.37 17.68,14.33 14.50,16.59 12.36,13.57 18.56,9.16" fill="url(#ccodeMark)"/>
          </svg>
        </div>
        <div class="brand-name">Ccode</div>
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
        root.setProperty('--bg', state.dark ? '#181818' : '#fcfcfd');
        root.setProperty('--fg', state.dark ? '#f3f3f3' : '#18212f');
        root.setProperty('--muted', state.dark ? '#b7b7b7' : '#536174');
        root.setProperty('--surface', state.dark ? '#272727' : '#ffffff');
        root.setProperty('--border', state.dark ? 'rgba(241, 244, 250, 0.15)' : 'rgba(24, 33, 47, 0.15)');
        root.setProperty('--soft', state.dark ? 'rgba(241, 244, 250, 0.08)' : 'rgba(24, 33, 47, 0.06)');
        root.setProperty('--halo', state.dark ? 'rgba(70, 95, 219, 0.12)' : 'rgba(54, 85, 214, 0.07)');
        root.setProperty('--brand-a', state.dark ? '#5e9aff' : '#3a62a5');
        root.setProperty('--brand-b', state.dark ? '#d1dbff' : '#878da5');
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
