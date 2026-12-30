// Account credentials and browser callbacks belong to the official CLI.
let codexSigningIn = false;
const codexText = (zh, en) => lang === 'zh' ? zh : en;

let codexAccountData = null;
let codexStatusPending = null;
let codexCheckedAt = 0;
function codexModelLabel(id) {
  const label = codexAccountData?.models?.find(m => m.name === id)?.label || id;
  return label === id ? id.replace(/^gpt-(\d+(?:\.\d+)?)(?:-|$)/i, 'GPT-$1 ').trim()
    .replace(/\b(codex|sol|astra|terra|luna)\b/gi, word => word[0].toUpperCase()+word.slice(1)) : label;
}

function codexEfforts(id) {
  return (codexAccountData?.models?.find(m => m.name === id)?.efforts || [])
    .filter(e => /^[a-z]{1,24}$/.test(e));
}
function codexEffort(id) {
  const options = codexEfforts(id);
  const chosen = localStorage.getItem('ccode.codex.effort');
  const fallback = codexAccountData?.models?.find(m => m.name === id)?.defaultEffort;
  return options.includes(chosen) ? chosen : options.includes(fallback) ? fallback : options[0] || '';
}
function codexEffortLabel(name) {
  const zh = {none:'无',minimal:'最低',low:'低',medium:'中',high:'高',xhigh:'超高',max:'最高',ultra:'极高'};
  return (lang === 'zh' && zh[name]) || (name === 'xhigh' ? 'Extra high' : name.charAt(0).toUpperCase()+name.slice(1));
}
function codexLimitNotice() {
  const resets = (codexAccountData?.limits || []).filter(w => w.used >= 100 && w.resetsAt).map(w => w.resetsAt);
  const text = codexText('Codex 额度已用完','Codex limit reached');
  if (!resets.length) return text;
  const when = new Date(Math.max(...resets)*1000);
  return text + codexText('，预计重置于 ','. Resets ') + when.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',
    {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
}
function updateCodexNotice() {
  const notice = $('codexLimitNotice');
  if (!notice) return;
  notice.hidden = selectedProvider !== 'codex' || !codexAccountData?.blocked;
  if (!notice.hidden) notice.textContent = codexLimitNotice();
}

function codexWindowLabel(m) {
  return m === 10080 ? codexText('每周','Weekly') : !m ? 'Codex' :
      m % 1440 === 0 ? m/1440 + codexText(' 天',' days') :
      m % 60 === 0 ? m/60 + codexText(' 小时',' hours') : m + codexText(' 分钟',' min');
}

function codexQuotaView(el) {
  const data = codexAccountData;
  el.replaceChildren();
  const root = document.createElement('div');
  root.className = 'cx-limits';
  el.append(root);
  const line = (left,right) => {
    const row = document.createElement('div');
    const value = document.createElement('strong');
    value.textContent = right;
    row.append(left,value);
    root.append(row);
    return row;
  };
  line(codexText('剩余额度','Rate limits'), (data?.plan || 'Codex').toUpperCase());
  if (!data?.limits?.length) {
    const info = document.createElement('small');
    info.textContent = !data ? codexText('正在检查登录…','Checking account…') :
      data.error || (data.loggedIn ? codexText('暂无额度数据','Limits unavailable') : codexText('登录 ChatGPT 后查看','Sign in to see limits'));
    root.append(info);
    return;
  }
  for (const w of data.limits) {
    const label = codexWindowLabel(w.minutes);
    const remaining = Math.max(0, Math.min(100, 100 - w.used));
    line(label, remaining + '%');
    const bar = document.createElement('progress');
    bar.max = 100;
    bar.value = remaining;
    bar.setAttribute('aria-label', label + codexText('剩余额度',' remaining'));
    root.append(bar);
    if (w.resetsAt) {
      const date = new Date(w.resetsAt * 1000);
      const reset = document.createElement('small');
      const options = {hour:'2-digit',minute:'2-digit'};
      if (date.toDateString() !== new Date().toDateString()) Object.assign(options,{month:'short',day:'numeric'});
      reset.textContent = codexText('重置于 ','Resets ') + date.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',options);
      root.append(reset);
    }
  }
}

function codexStatus() {
  if (codexStatusPending) return codexStatusPending;
  const request = codexStatusPending = apiJson('/api/codex/status',{cache:'no-store'})
    .then(data => { if (request === codexStatusPending) codexCheckedAt = Date.now(); return data; })
    .finally(() => {if (request === codexStatusPending) codexStatusPending = null;});
  return codexStatusPending;
}

// The CLI can send only one window even when the account has several.
function mergeCodexLimits(account, updates) {
  if (!account?.loggedIn || account !== codexAccountData || !updates?.length || account.blocked) return false;
  const limits = (account.limits || []).map(w => ({...w}));
  for (const update of updates) {
    const current = limits.find(w => w.minutes === update.minutes);
    // At the limit, fetch a full snapshot to check for additional credits.
    if (!current || !update.minutes || !Number.isFinite(update.used) || update.used >= 100) return false;
    current.used = update.used;
    current.resetsAt = update.resetsAt ?? current.resetsAt;
  }
  codexAccountData = {...account, limits};
  codexQuotaView($('codexQuota'));
  window.ccodeRenderUsage?.();
  return true;
}

async function refreshCodexLimits() {
  const previous = codexAccountData;
  if (!previous?.loggedIn || selectedProvider !== 'codex') return;
  try {
    const data = await codexStatus();
    if (selectedProvider !== 'codex' || previous !== codexAccountData) return;
    if (!data.loggedIn || JSON.stringify(data.models) !== JSON.stringify(previous.models)) return loadModels();
    codexAccountData = { ...data, stale: false };
    updateCodexNotice();
    updateConnectionStatus();
    codexQuotaView($('codexQuota'));
    window.ccodeRenderUsage?.();
  } catch {
    if (previous === codexAccountData && selectedProvider === 'codex') {
      if (previous.blocked) return;
      // SWR silent error fallback: retain last valid cached limits and mark stale.
      codexAccountData = { ...previous, stale: true };
      updateCodexNotice();
      codexQuotaView($('codexQuota'));
      window.ccodeRenderUsage?.();
    }
  }
}

function refreshCodexLabels() {
  const login = $('codexLogin');
  const logout = $('codexLogout');
  const refresh = $('codexRefresh');
  refresh.textContent = codexText('刷新', 'Refresh');
  login.textContent = codexText('使用 ChatGPT 登录', 'Sign in with ChatGPT');
  logout.textContent = codexText('退出登录', 'Sign out');
  $('codexHint').textContent = codexText(
    'ccode 独立登录，不使用外部 Codex 的登录凭证。自动模式支持本机只读查询。向模型发送目录名称列表或硬件概览前会逐次询问。历史最多 16 条、24,000 字符，超出后使用早期消息摘录，仅限本地的内容不发送。',
    'Sign in separately for ccode. External Codex credentials are not used. Agent asks before sharing file names or hardware summaries. Up to 16 messages and 24,000 characters including excerpts. Local-only content stays on device.');
  if (codexSigningIn) login.textContent = codexText('取消登录','Cancel sign-in');
  if (codexAccountData?.loggedIn && !codexSigningIn) {
    $('codexStatus').textContent = ['ChatGPT',codexAccountData.plan,codexAccountData.email,codexText('已登录','Signed in')].filter(Boolean).join(' · ');
    codexQuotaView($('codexQuota'));
  }
}

async function loadCodexAccount(current) {
  const select = $('modelSelect');
  const preferred = selectedModel || providerModels.codex;
  const status = $('codexStatus');
  const refresh = $('codexRefresh');
  const login = $('codexLogin');
  const logout = $('codexLogout');
  refreshCodexLabels();
  if (codexSigningIn) {
    login.textContent = codexText('取消登录','Cancel sign-in');
    return;
  }
  const prevData = codexAccountData;
  const prevModel = selectedModel || preferred || '';
  const cachedModels = typeof cachedCatalog === 'function' ? cachedCatalog('codex') : [];
  const warmModels = (prevData?.loggedIn && Array.isArray(prevData.models) && prevData.models.length)
    ? prevData.models
    : cachedModels;
  const hasWarm = warmModels.length > 0 && Boolean(prevModel || warmModels[0]?.name);

  if (hasWarm) {
    // Stale-While-Revalidate: keep cached model & controls interactive while refreshing in background.
    if (!prevData?.loggedIn) {
      codexAccountData = { ...(prevData || {}), loggedIn: true, models: warmModels, pending: false, stale: true, refreshing: true };
    } else {
      codexAccountData = { ...prevData, refreshing: true };
    }
    const chosenWarm = warmModels.find(m => m.name === prevModel) || warmModels.find(m => m.default) || warmModels[0];
    if (!select.options.length || !Array.from(select.options).some(o => o.value === chosenWarm.name)) {
      select.replaceChildren(...warmModels.map(m => new Option(codexModelLabel(m.name), m.name)));
    }
    selectedModel = select.value = chosenWarm.name;
    select.disabled = false;
    refresh.disabled = false;
    login.hidden = true;
    logout.hidden = false;
    status.textContent = ['ChatGPT', codexAccountData.plan, codexAccountData.email, codexText('已登录 · 后台刷新中…', 'Signed in · Refreshing…')].filter(Boolean).join(' · ');
    codexQuotaView($('codexQuota'));
    updateCodexNotice();
    updateModelBadge();
    window.ccodeSyncCodexPicker?.();
    window.ccodeRenderUsage?.();
  } else {
    status.textContent = codexText('正在检查 ccode 登录状态…', 'Checking ccode sign-in…');
    codexAccountData = null;
    window.ccodeRenderUsage?.();
    $('codexQuota').textContent = '';
    login.hidden = logout.hidden = refresh.disabled = select.disabled = true;
    selectedModel = '';
    updateCodexNotice();
    select.replaceChildren(new Option(pendingModelLabel('codex', preferred), ''));
  }
  try {
    const data = await accountBootstrap('codex', (stage,info) => {
      if (!current()) return;
      logout.hidden = false;
      status.textContent = stage === 'identity' ? codexText('ChatGPT 已登录 · 正在更新模型…','Signed in · Updating models…') :
        codexText('ChatGPT 已登录 · 正在刷新额度…','Signed in · Updating limits…');
      if (stage === 'identity' && hasWarm) {
        if (codexAccountData && info) codexAccountData = { ...codexAccountData, ...info, models: codexAccountData.models, limits: codexAccountData.limits };
        bootstraps.get('codex')?.markReady();
      } else {
        showCatalog('codex', info, preferred, stage === 'identity');
      }
      if (stage === 'models') codexCheckedAt = Date.now();
    });
    if (!current()) return;
    codexCheckedAt = Date.now();
    rememberCatalog('codex',data);
    codexAccountData = { ...data, stale: false, refreshing: false };
    login.hidden = data.loggedIn;
    logout.hidden = !data.loggedIn;
    const models = data.models || [];
    select.replaceChildren(...models.map(m => new Option(codexModelLabel(m.name), m.name)));
    const best = models.find(m => m.name === (selectedModel || preferred)) || models.find(m => m.default) || models[0];
    selectedModel = select.value = best?.name || '';
    select.disabled = !selectedModel;
    status.textContent = data.loggedIn
      ? ['ChatGPT',data.plan,data.email,codexText('已登录','Signed in')].filter(Boolean).join(' · ')
      : codexText('请先登录 ChatGPT','Sign in to ChatGPT');
    if (data.loggedIn) codexQuotaView($('codexQuota'));
    if (!best) select.replaceChildren(new Option(data.loggedIn ? codexText('没有可用模型','No models available') : codexText('请先登录','Sign in first'), ''));
    if (selectedModel) {
      providerModels.codex = selectedModel;
      saveSettings();
    }
  } catch (error) {
    if (!current()) return;
    if (codexAccountData?.loggedIn && selectedModel) {
      codexAccountData.pending = false;
      codexAccountData.stale = true;
      codexAccountData.refreshing = false;
      status.textContent = codexText('已登录 · 刷新失败，沿用上次列表（缓存）','Signed in · Using cached catalog');
      return;
    }
    codexAccountData = {loggedIn:false,models:[],error:error.message};
    status.textContent = error.message;
    $('codexHint').textContent = codexText('请确认本机 Codex CLI 可用，或使用包含 CLI 的安装包。', 'Check your local Codex CLI or use a bundled build.');
    select.replaceChildren();
  } finally {
    if (current()) {
      refresh.disabled = false;
      updateCodexNotice();
      updateModelBadge();
      window.ccodeSyncCodexPicker?.();
      window.ccodeRenderUsage?.();
    }
  }
}

document.addEventListener('DOMContentLoaded', () => {
  window.addEventListener('focus', () => {
    if (selectedProvider === 'codex' && !codexSigningIn && !codexStatusPending && !bootstraps.has('codex') && Date.now() - codexCheckedAt > 60000) {
      if (codexAccountData?.loggedIn) refreshCodexLimits();
      else loadModels();
    }
  });
  $('codexRefresh').onclick = () => loadModels();
  $('codexLogin').onclick = async () => {
    if (codexSigningIn) {
      try { await apiJson('/api/codex/cancel', {method:'POST'}); }
      catch (err) { toast(err.message,'err'); }
      return;
    }
    invalidateBootstrap('codex');
    codexSigningIn = true;
    $('codexRefresh').disabled = true;
    $('codexLogin').textContent = codexText('取消登录','Cancel sign-in');
    $('codexStatus').textContent = codexText('请在系统浏览器中完成授权…','Complete sign-in in your browser…');
    try { await apiJson('/api/codex/login',{method:'POST'}); }
    catch (err) { toast(err.message,'err'); }
    finally {
      codexSigningIn = false;
      if (selectedProvider === 'codex') await loadModels();
    }
  };
  $('codexLogout').onclick = async () => {
    if (!confirm(codexText('仅退出 ccode 的 ChatGPT 账号？其他客户端将保持登录。','Sign out of ChatGPT in ccode only? Other clients will stay signed in.'))) return;
    ++modelLoadVersion;
    invalidateBootstrap('codex');
    codexAccountData = null;
    window.ccodeRenderUsage?.();
    $('codexLogout').disabled = true;
    try { await apiJson('/api/codex/logout',{method:'POST'}); }
    catch (err) { toast(err.message,'err'); }
    finally {
      $('codexLogout').disabled = false;
      if (selectedProvider === 'codex') await loadModels();
    }
  };
});
