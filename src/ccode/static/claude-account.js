let claudeAccountData = null;
let claudeBusy = '';
let claudeCheckedAt = 0;

function claudeModelLabel(id) {
  const found = claudeAccountData?.models?.find(m => m.name === id);
  if (found?.label) return found.label;
  return String(id || '').replace(/-\d{8}$/, '').replace(/^claude-/, 'Claude ').replace(/-/g, ' ');
}

function claudeEfforts(id) {
  return claudeAccountData?.models?.find(m => m.name === id)?.efforts || [];
}

function claudeEffort(id) {
  const allowed = claudeEfforts(id);
  if (!allowed.length) return '';
  let saved = '';
  try { saved = localStorage.getItem('ccode.claude.effort') || ''; } catch {}
  if (allowed.includes(saved)) return saved;
  const def = claudeAccountData?.models?.find(m => m.name === id)?.defaultEffort;
  return allowed.includes(def) ? def : allowed[0];
}

function claudeEffortLabel(effort) {
  return {
    low: codexText('极速', 'Low'),
    medium: codexText('均衡', 'Medium'),
    high: codexText('深度', 'High'),
    max: codexText('极限', 'Max'),
  }[effort] || effort;
}

function claudeWindowLabel(win) {
  if (!win) return 'Claude';
  const key = String(win.key || '');
  if (key === 'five_hour') return codexText('5小时', '5h');
  if (key === 'seven_day') return codexText('本周', 'Weekly');
  if (key === 'seven_day_sonnet') return codexText('本周 Sonnet', 'Weekly Sonnet');
  if (key === 'seven_day_opus') return codexText('本周 Opus', 'Weekly Opus');
  if (key === 'seven_day_cowork') return codexText('本周 Cowork', 'Weekly Cowork');
  return lang === 'zh' ? (win.label || win.name || 'Claude') : (win.name || win.label || 'Claude');
}

function claudeLimitNotice() {
  const limits = claudeAccountData?.limits || [];
  const hit = limits.find(w => Number(w.remaining ?? (100 - Number(w.used || 0))) <= 0);
  const reset = hit?.resetsAt
    ? new Date(hit.resetsAt * 1000).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',
      { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
    : '';
  return reset
    ? codexText('Claude 当前窗口额度已用尽，将于 ' + reset + ' 重置', 'Claude limit reached. Resets ' + reset)
    : codexText('Claude 当前窗口额度已用尽，请稍后重试或切换账号', 'Claude limit reached. Retry later or switch account.');
}

function renderClaudeLimits() {
  const host = $('claudeQuota');
  if (!host) return;
  const rows = claudeAccountData?.limits || [];
  host.replaceChildren(...rows.map(row => {
    const rem = Number.isFinite(Number(row.remaining))
      ? Math.max(0, Math.min(100, Number(row.remaining)))
      : Math.max(0, Math.min(100, 100 - Number(row.used || 0)));
    const pctText = Number.isInteger(rem) ? `${rem}%` : `${rem.toFixed(1)}%`;
    const line = document.createElement('div');
    const left = document.createElement('span');
    const reset = row.resetsAt
      ? new Date(row.resetsAt * 1000).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',
        { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
      : '';
    const baseLabel = claudeWindowLabel(row) + codexText('剩余', ' remaining');
    left.textContent = reset ? baseLabel + codexText(' · 重置 ', ' · resets ') + reset : baseLabel;
    const value = document.createElement('strong');
    value.textContent = pctText;
    const bar = document.createElement('progress');
    bar.max = 100;
    bar.value = rem;
    bar.setAttribute('aria-label', baseLabel);
    line.append(left, value, bar);
    return line;
  }));
  window.ccodeRenderUsage?.();
}

function mergeClaudeLimits(account, limits) {
  if (!account || !Array.isArray(limits) || !limits.length) return false;
  account.limits = limits;
  account.pending = false;
  account.blocked = limits.some(w =>
    (w.key === 'five_hour' || w.key === 'seven_day')
    && Number(w.remaining ?? (100 - Number(w.used || 0))) <= 0
  );
  claudeCheckedAt = Date.now();
  if (account === claudeAccountData && selectedProvider === 'claude') {
    renderClaudeLimits();
    updateConnectionStatus?.();
  }
  return true;
}

async function refreshClaudeUsage() {
  const account = claudeAccountData;
  if (!account?.loggedIn || claudeBusy || account.refreshing) return;
  account.refreshing = true;
  const result = await apiJson('/api/claude/limits?refresh=1').catch(() => null);
  account.refreshing = false;
  if (account !== claudeAccountData || selectedProvider !== 'claude') return;
  claudeCheckedAt = Date.now();
  account.pending = false;
  if (result && Array.isArray(result.limits)) {
    account.limits = result.limits;
    account.blocked = Boolean(result.blocked);
    account.stale = false;
    if (result.notice) account.notice = result.notice;
  } else {
    account.stale = true;
  }
  renderClaudeLimits();
  updateConnectionStatus?.();
}

function claudeSignedInText(data) {
  const parts = [codexText('Claude 已登录', 'Signed in to Claude')];
  if (data?.plan && data.plan !== 'Claude') parts.push(data.plan);
  if (data?.email) parts.push(data.email);
  return parts.join(' · ');
}

function refreshClaudeLabels() {
  const login = $('claudeLogin');
  const logout = $('claudeLogout');
  const refresh = $('claudeRefresh');
  const importCli = $('claudeImportCli');
  const tokenToggle = $('claudeTokenToggle');
  const tokenApply = $('claudeTokenApply');
  const tokenInput = $('claudeTokenInput');
  const hint = $('claudeHint');
  if (refresh) refresh.textContent = codexText('刷新', 'Refresh');
  if (logout) logout.textContent = codexText('退出登录', 'Sign out');
  if (importCli) importCli.textContent = codexText('导入本机 CLI', 'Import CLI');
  if (tokenToggle) tokenToggle.textContent = codexText('粘贴 Token', 'Paste Token');
  if (tokenApply) tokenApply.textContent = codexText('确认导入', 'Import');
  if (tokenInput) {
    tokenInput.placeholder = codexText(
      '粘贴 claude setup-token (sk-ant-oat01-...) 或 API Key (sk-ant-api03-...)',
      'Paste claude setup-token (sk-ant-oat01-...) or API key'
    );
  }
  if (hint) {
    hint.textContent = codexText(
      '独立登录 · 支持浏览器 OAuth、导入本机 Claude Code CLI 或粘贴 Setup Token。登录后自动检测可用模型与 5 小时/周剩余额度。',
      'Isolated sign-in via browser OAuth, local Claude Code CLI import, or Setup Token. Automatically detects models and 5h/weekly quota windows.'
    );
  }
  if (login && !claudeBusy) login.textContent = codexText('使用 Claude 登录', 'Sign in with Claude');
  if (claudeAccountData?.loggedIn && selectedModel && !claudeAccountData.error && !claudeBusy && $('claudeStatus')) {
    $('claudeStatus').textContent = claudeSignedInText(claudeAccountData);
  }
}

async function loadClaudeAccount(current) {
  const select = $('modelSelect');
  const preferred = selectedModel || providerModels.claude;
  const status = $('claudeStatus');
  const login = $('claudeLogin');
  const logout = $('claudeLogout');
  const refresh = $('claudeRefresh');
  const importCli = $('claudeImportCli');
  const tokenToggle = $('claudeTokenToggle');
  const tokenRow = $('claudeTokenRow');
  refreshClaudeLabels();
  const prevData = claudeAccountData;
  const prevModel = selectedModel || preferred || '';
  const cachedModels = typeof cachedCatalog === 'function' ? cachedCatalog('claude') : [];
  const warmModels = (prevData?.loggedIn && Array.isArray(prevData.models) && prevData.models.length)
    ? prevData.models
    : cachedModels;
  const hasWarm = !claudeBusy && warmModels.length > 0 && Boolean(prevModel || warmModels[0]?.name);

  if (hasWarm) {
    // Stale-While-Revalidate: keep existing selection & controls interactive while refreshing in background.
    if (!prevData?.loggedIn) {
      claudeAccountData = { ...(prevData || {}), loggedIn: true, models: warmModels, pending: false, stale: true, refreshing: true };
    } else {
      claudeAccountData = { ...prevData, refreshing: true };
    }
    const chosenWarm = warmModels.find(m => m.name === prevModel) || warmModels.find(m => m.default) || warmModels[0];
    if (!select.options.length || !Array.from(select.options).some(o => o.value === chosenWarm.name)) {
      select.replaceChildren(...warmModels.map(m => new Option(m.label || claudeModelLabel(m.name), m.name)));
    }
    selectedModel = select.value = chosenWarm.name;
    select.disabled = false;
    refresh.disabled = false;
    login.hidden = true;
    logout.hidden = false;
    if (importCli) importCli.hidden = true;
    if (tokenToggle) tokenToggle.hidden = true;
    if (tokenRow) tokenRow.hidden = true;
    status.textContent = claudeSignedInText(claudeAccountData) + codexText(' · 后台刷新中…', ' · Refreshing…');
    renderClaudeLimits();
    updateModelBadge();
    window.ccodeSyncCodexPicker?.();
  } else {
    selectedModel = '';
    select.disabled = refresh.disabled = logout.hidden = login.hidden = true;
    if (importCli) importCli.hidden = true;
    if (tokenToggle) tokenToggle.hidden = true;
    if (tokenRow) tokenRow.hidden = true;
    select.replaceChildren(new Option(pendingModelLabel('claude', preferred), ''));
    claudeAccountData = null;
    renderClaudeLimits();
  }

  if (claudeBusy) {
    login.hidden = claudeBusy !== 'login';
    login.textContent = codexText('取消登录', 'Cancel sign-in');
    status.textContent = claudeBusy === 'logout'
      ? codexText('正在退出…', 'Signing out…')
      : claudeBusy === 'import'
        ? codexText('正在验证并导入凭证…', 'Verifying credentials…')
        : codexText('请在浏览器中完成 Claude 登录', 'Finish Claude sign-in in your browser');
    return;
  }

  login.textContent = codexText('使用 Claude 登录', 'Sign in with Claude');
  if (!hasWarm) status.textContent = codexText('正在检查 Claude 登录…', 'Checking Claude sign-in…');
  try {
    const data = await accountBootstrap('claude', (stage, info) => {
      if (!current()) return;
      if (stage === 'identity') {
        status.textContent = claudeSignedInText(info) + codexText(' · 正在检测模型与额度…', ' · Checking models & limits…');
        logout.hidden = false;
        if (!hasWarm) showCatalog('claude', info, preferred, true);
        else {
          if (claudeAccountData && info) claudeAccountData = { ...claudeAccountData, ...info, models: claudeAccountData.models, limits: claudeAccountData.limits };
          bootstraps.get('claude')?.markReady();
        }
      } else if (stage === 'models') {
        showCatalog('claude', info, preferred, false);
      }
    });
    if (!current()) return;
    rememberCatalog('claude', data);
    claudeAccountData = { ...data, stale: false, refreshing: false };
    claudeCheckedAt = Date.now();
    login.hidden = data.loggedIn;
    logout.hidden = !data.loggedIn;
    if (importCli) importCli.hidden = data.loggedIn || !data.cliImportAvailable;
    if (tokenToggle) tokenToggle.hidden = data.loggedIn;
    const models = data.models || [];
    select.replaceChildren(...models.map(m => new Option(m.label || claudeModelLabel(m.name), m.name)));
    const chosen = models.find(m => m.name === (selectedModel || preferred)) || models.find(m => m.default) || models[0];
    selectedModel = select.value = chosen?.name || '';
    select.disabled = !selectedModel;
    status.textContent = !data.loggedIn
      ? (data.notice || codexText('尚未登录 Claude', 'Signed out'))
      : selectedModel
        ? claudeSignedInText(data)
        : (data.notice ? codexText('已登录 · ', 'Signed in · ') + data.notice : codexText('已登录，未获取到模型，请刷新', 'Signed in. Refresh to retry.'));
    status.title = data.notice || '';
    if (selectedModel) {
      providerModels.claude = selectedModel;
      saveSettings();
    }
  } catch (error) {
    if (!current()) return;
    if (claudeAccountData?.loggedIn && selectedModel) {
      claudeAccountData.stale = true;
      claudeAccountData.refreshing = false;
      status.textContent = claudeSignedInText(claudeAccountData) + codexText(' · 沿用上次列表（缓存）', ' · Using cached catalog');
      return;
    }
    select.replaceChildren(new Option(codexText('加载失败，请刷新', 'Load failed. Refresh to retry.'), ''));
    claudeAccountData = { error: true, models: [], limits: [] };
    status.textContent = error.message;
    login.hidden = false;
    if (tokenToggle) tokenToggle.hidden = false;
  } finally {
    if (current()) {
      refresh.disabled = false;
      renderClaudeLimits();
      updateModelBadge();
      window.ccodeSyncCodexPicker?.();
    }
  }
}

async function claudeAction(action) {
  if (claudeBusy) {
    if (claudeBusy === 'login') {
      await apiJson('/api/claude/cancel', { method: 'POST' }).catch(e => toast(e.message, 'err'));
    }
    return;
  }
  invalidateBootstrap('claude');
  claudeBusy = action;
  loadModels();
  try {
    await apiJson('/api/claude/' + action, { method: 'POST' });
    toast(
      action === 'login'
        ? codexText('Claude 登录成功', 'Signed in to Claude')
        : codexText('已退出 Claude 登录', 'Signed out of Claude'),
      'ok'
    );
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    claudeBusy = '';
    if (selectedProvider === 'claude') loadModels();
  }
}

async function claudeImport(payload) {
  if (claudeBusy) return;
  invalidateBootstrap('claude');
  claudeBusy = 'import';
  loadModels();
  try {
    await apiJson('/api/claude/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const inp = $('claudeTokenInput');
    if (inp) inp.value = '';
    toast(codexText('Claude 凭证导入成功', 'Claude credentials imported'), 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    claudeBusy = '';
    if (selectedProvider === 'claude') loadModels();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  if ($('claudeRefresh')) $('claudeRefresh').onclick = () => {
    if (typeof bootstraps !== 'undefined') {
      bootstraps.get('claude')?.controller.abort();
      bootstraps.delete('claude');
    }
    loadModels();
  };
  if ($('claudeLogin')) $('claudeLogin').onclick = () => claudeAction('login');
  if ($('claudeLogout')) $('claudeLogout').onclick = () => claudeAction('logout');
  if ($('claudeImportCli')) $('claudeImportCli').onclick = () => claudeImport({ source: 'cli' });
  if ($('claudeTokenToggle')) {
    $('claudeTokenToggle').onclick = () => {
      const row = $('claudeTokenRow');
      if (!row) return;
      row.hidden = !row.hidden;
      if (!row.hidden) $('claudeTokenInput')?.focus();
    };
  }
  if ($('claudeTokenApply')) {
    $('claudeTokenApply').onclick = () => {
      const tok = $('claudeTokenInput')?.value.trim() || '';
      if (!tok) return toast(codexText('请先粘贴 Claude Token', 'Paste a Claude token first'), 'err');
      claudeImport({ token: tok });
    };
  }
  if ($('claudeTokenInput')) {
    $('claudeTokenInput').addEventListener('keydown', ev => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        $('claudeTokenApply')?.click();
      }
    });
  }
});
