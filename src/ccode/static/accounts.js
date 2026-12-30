let agyData = null;
let agyBusy = '';
const agyLabel = id => agyData?.models.find(m => m.name === id)?.label || id;

function compactQuotaLabel(label) {
  const name = label.trim();
  if (/^weekly(?: limit)?(?: remaining)?(?:\s*·\s*weekly)?$/i.test(name)) return codexText('本周','Weekly');
  if (/^daily(?: limit)?(?: remaining)?(?:\s*·\s*daily)?$/i.test(name)) return codexText('今日','Daily');
  if (/^(?:5[ -]?hours?|five[ -]hour|5h)(?: limit)?(?: remaining)?(?:\s*·\s*5h)?$/i.test(name)) return codexText('5小时','5h');
  return name;
}

window.renderAccountQuota = function () {
  const button = $('accountQuota');
  const agy = selectedProvider === 'antigravity';
  const claude = selectedProvider === 'claude';
  const codex = selectedProvider === 'codex';
  button.hidden = !agy && !codex && !claude;
  document.body.classList.toggle('account-provider', !button.hidden);
  button.replaceChildren();
  button.title = '';
  button.removeAttribute('aria-label');
  if (button.hidden) return;
  const data = agy ? agyData : claude ? (typeof claudeAccountData !== 'undefined' ? claudeAccountData : null) : codexAccountData;
  const provider = agy ? 'Antigravity' : claude ? 'Claude' : 'Codex';
  updateProfileLabels(selectedProvider, data);
  if (!data?.limits?.length) {
    const state = !data || data.pending ? codexText('正在查询…','Checking…') :
      data.loggedIn === false && !data.error ? codexText('登录查看额度','Sign in for limits') :
      codexText('暂无额度数据','Limits unavailable');
    button.title = provider + ' · ' + state;
    button.textContent = state;
    return;
  }
  const rows = data.limits.map(w => {
    const label = agy ? w.label : claude ? (typeof claudeWindowLabel === 'function' ? claudeWindowLabel(w) : (w.label || w.name || 'Claude')) : codexWindowLabel(w.minutes);
    const percent = agy ? w.remaining : claude
      ? (Number.isFinite(Number(w.remaining)) ? Number(w.remaining) : Math.max(0, Math.min(100, 100 - Number(w.used || 0))))
      : Math.max(0, Math.min(100, 100 - w.used));
    const reset = w.resetsAt ? new Date(w.resetsAt * 1000).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',
      {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : '';
    return {label, minutes: w.minutes, percent: Math.round(percent * 10) / 10, reset};
  });
  button.setAttribute('aria-label', rows.map(r => r.label + ' ' + r.percent + '%').join(', '));
  for (const row of rows.slice(0,2)) {
    const item = document.createElement('span');
    const number = document.createElement('b');
    number.textContent = row.percent + '%';
    if (row.percent <= 10) number.className = 'quota-low';
    const label = document.createElement('span');
    const short = compactQuotaLabel(row.label);
    label.textContent = codex && row.minutes === 300 ? '5h' : short;
    item.append(label, number);
    button.append(item);
  }
  if (rows.length > 2) button.append('+' + (rows.length-2));
  button.title = provider + ' · #' + accountSlot(selectedProvider) + (data.email ? ' · ' + data.email : '') + '\n' + rows.map(r => r.label + ' ' + r.percent + '%' +
    (r.reset ? codexText(' · 重置于 ',' · Resets ') + r.reset : '')).join('\n');
};

function agySignedInText(data) {
  const parts = [codexText('Antigravity 已登录', 'Signed in to Antigravity')];
  if (data?.plan && data.plan !== 'Google') parts.push(data.plan);
  if (data?.email) parts.push(data.email);
  return parts.join(' · ');
}

function renderAgyLimits() {
  $('agyQuota').replaceChildren(...(agyData?.limits || []).map(row => {
    const line = document.createElement('div');
    const left = document.createElement('span');
    const value = document.createElement('strong');
    value.textContent = row.remaining + '%';
    const baseLabel = compactQuotaLabel(String(row.label || '')) + codexText('剩余', ' remaining');
    const reset = row.resetsAt
      ? new Date(row.resetsAt * 1000).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',
        { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
      : '';
    left.textContent = reset ? baseLabel + codexText(' · 刷新 ', ' · resets ') + reset : baseLabel;
    const bar = document.createElement('progress');
    bar.max = 100;
    bar.value = row.remaining;
    bar.setAttribute('aria-label', baseLabel);
    line.append(left, value, bar);
    return line;
  }));
  window.ccodeRenderUsage?.();
}

async function refreshAgyUsage() {
  const account = agyData;
  if (!account?.loggedIn || agyBusy || account.refreshing) return;
  account.refreshing = true;
  const result = await apiJson('/api/antigravity/limits').catch(() => null);
  account.refreshing = false;
  if (account !== agyData || selectedProvider !== 'antigravity') return;
  account.pending = false;
  if (result && Array.isArray(result.limits)) {
    account.limits = result.limits;
    account.stale = false;
    if (result.email) account.email = result.email;
    if (result.plan) account.plan = result.plan;
    if (result.notice && !account.notice) account.notice = result.notice;
  } else {
    // SWR fallback: retain last valid limits instead of wiping them on transient error.
    account.stale = true;
  }
  if (account.loggedIn && selectedModel && !account.error && !agyBusy && $('agyStatus')) {
    $('agyStatus').textContent = agySignedInText(account) + (account.stale ? codexText('（缓存）', ' (cached)') : '');
  }
  renderAgyLimits();
}

function refreshAgyLabels() {
  const login = $('agyLogin');
  const logout = $('agyLogout');
  const refresh = $('agyRefresh');
  refresh.textContent = codexText('刷新','Refresh');
  logout.textContent = codexText('退出登录','Sign out');
  $('agyHint').textContent = codexText('每个账号在 ccode 中单独登录，不共用本机 Antigravity 的登录凭据。向模型发送目录名称列表或硬件概览前会逐次询问。历史最多 16 条、24,000 字符，超出后使用早期消息摘录，仅限本地的内容不发送。','Each ccode slot signs in separately from your local Antigravity app. Agent asks before sharing file names or hardware summaries. Up to 16 messages and 24,000 characters including excerpts. Local-only content stays on device.');
  if (!agyBusy) login.textContent = codexText('使用 Google 登录','Sign in with Google');
  if (agyData?.loggedIn && selectedModel && !agyData.error && !agyBusy)
    $('agyStatus').textContent = agySignedInText(agyData);
}

async function loadAgyAccount(current) {
  const select = $('modelSelect');
  const preferred = selectedModel || providerModels.antigravity;
  const status = $('agyStatus');
  const login = $('agyLogin');
  const logout = $('agyLogout');
  const refresh = $('agyRefresh');
  refreshAgyLabels();
  const prevData = agyData;
  const prevModel = selectedModel || preferred || '';
  const cachedModels = cachedCatalog('antigravity');
  const warmModels = (prevData?.loggedIn && Array.isArray(prevData.models) && prevData.models.length)
    ? prevData.models
    : cachedModels;
  const hasWarm = !agyBusy && warmModels.length > 0 && Boolean(prevModel || warmModels[0]?.name);

  if (hasWarm) {
    // Stale-While-Revalidate: keep existing selection & controls interactive while refreshing in background.
    if (!agyData?.loggedIn) {
      agyData = { ...(prevData || {}), loggedIn: true, models: warmModels, pending: false, stale: true, refreshing: true };
    } else {
      agyData = { ...prevData, refreshing: true };
    }
    const chosenWarm = warmModels.find(m => m.name === prevModel) || warmModels[0];
    if (!select.options.length || !Array.from(select.options).some(o => o.value === chosenWarm.name)) {
      select.replaceChildren(...warmModels.map(m => new Option(m.label || m.name, m.name)));
    }
    selectedModel = select.value = chosenWarm.name;
    select.disabled = false;
    refresh.disabled = false;
    login.hidden = true;
    logout.hidden = false;
    status.textContent = agySignedInText(agyData) + codexText(' · 后台刷新中…', ' · Refreshing…');
    renderAgyLimits();
    updateModelBadge();
    window.ccodeSyncCodexPicker?.();
  } else {
    selectedModel = '';
    select.disabled = refresh.disabled = logout.hidden = login.hidden = true;
    select.replaceChildren(new Option(pendingModelLabel('antigravity', preferred),''));
    agyData = null;
    renderAgyLimits();
  }
  if (agyBusy) {
    login.hidden = agyBusy !== 'login';
    login.textContent = codexText('取消登录','Cancel sign-in');
    status.textContent = login.hidden ? codexText('正在退出…','Signing out…') : codexText('请在浏览器中完成 Google 登录','Finish Google sign-in in your browser');
    return;
  }
  login.textContent = codexText('使用 Google 登录','Sign in with Google');
  if (!hasWarm) status.textContent = codexText('正在检查登录…','Checking sign-in…');
  try {
    const data = await accountBootstrap('antigravity', (stage,info) => {
      if (!current() || stage !== 'identity') return;
      status.textContent = codexText('Antigravity 已登录 · 正在更新模型…','Signed in · Updating models…');
      logout.hidden = false;
      if (!hasWarm) showCatalog('antigravity',info,preferred,true);
      else if (agyData) {
        if (info?.email) agyData.email = info.email;
        if (info?.plan) agyData.plan = info.plan;
        bootstraps.get('antigravity')?.markReady();
      }
      refreshAgyUsage();
    });
    if (!current()) return;
    if (data.loggedIn && !data.models.length && selectedModel && !data.notice) throw Error('Empty catalog');
    rememberCatalog('antigravity',data);
    if (data.loggedIn && agyData?.loggedIn) {
      agyData = { ...agyData, ...data, limits: data.limits?.length ? data.limits : (agyData.limits || []), stale: false, refreshing: false };
    } else agyData = { ...data, stale: false, refreshing: false };
    login.hidden = data.loggedIn;
    logout.hidden = !data.loggedIn;
    select.replaceChildren(...data.models.map(m => new Option(m.label,m.name)));
    selectedModel = select.value = data.models.find(m => m.name === (selectedModel || preferred))?.name || data.models[0]?.name || '';
    select.disabled = !selectedModel;
    status.textContent = !data.loggedIn ? codexText('请在 ccode 中单独登录 Google','Sign in to Google separately in ccode') :
      selectedModel ? agySignedInText(agyData) :
      data.notice ? agySignedInText(agyData) + ' · ' + data.notice :
      codexText('已登录，未获取到模型，请刷新','Signed in. Refresh to retry loading models.');
    status.title = data.notice || '';
    if (data.loggedIn && !selectedModel && data.notice) {
      select.replaceChildren(new Option(codexText('无可用模型（账号不符合条件）','No models available'),''));
    }
    if (selectedModel) {
      providerModels.antigravity = selectedModel;
      saveSettings();
    }
  } catch (error) {
    if (!current()) return;
    if (agyData?.loggedIn && selectedModel) {
      agyData.stale = true;
      agyData.refreshing = false;
      status.textContent = codexText('已登录 · 模型更新失败，沿用上次列表（缓存）','Signed in · Using cached catalog');
      return;
    }
    select.replaceChildren(new Option(codexText('加载失败，请刷新','Load failed. Refresh to retry.'),''));
    agyData = {error:true, models:[]};
    status.textContent = error.message;
  } finally {
    if (current()) {
      refresh.disabled = false;
      renderAgyLimits();
      updateModelBadge();
      window.ccodeSyncCodexPicker?.();
    }
  }
}

async function agyAction(action) {
  if (agyBusy) {
    if (agyBusy === 'login') await apiJson('/api/antigravity/cancel',{method:'POST'}).catch(e => toast(e.message,'err'));
    return;
  }
  invalidateBootstrap('antigravity');
  agyBusy = action;
  loadModels();
  try {
    const res = await apiJson('/api/antigravity/' + action,{method:'POST'});
    if (res?.warning) toast(res.warning, 'inf');
    else if (action === 'login') toast(codexText('Google Antigravity 登录成功','Signed in to Antigravity'), 'ok');
  } catch (err) { toast(err.message,'err'); }
  finally {
    agyBusy = '';
    if (selectedProvider === 'antigravity') loadModels();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  $('accountQuota').onclick = () => {
    openSettings();
    if (typeof selectSettingsSection === 'function') selectSettingsSection('usage');
  };
  $('agyRefresh').onclick = () => loadModels();
  $('agyLogin').onclick = () => agyAction('login');
  $('agyLogout').onclick = () => agyAction('logout');
});

// One in-flight bootstrap per provider. Cache model metadata only, never login or quota.
const bootstraps = new Map();
function invalidateBootstrap(provider) {
  bootstraps.get(provider)?.controller.abort();
  bootstraps.delete(provider);
  slotLimits.delete(catalogKey(provider));
  try { localStorage.removeItem(catalogKey(provider)+'.model'); } catch {}
  delete providerModels[provider];
  selectedModel = '';
  $('modelSelect').replaceChildren();
  saveSettings();
  try { localStorage.removeItem(catalogKey(provider)); } catch {}
}
function accountBootstrap(provider, onStage) {
  let job = bootstraps.get(provider);
  if (!job) {
    job = {controller:new AbortController(), stages:[], listeners:new Set()};
    job.ready = new Promise(resolve => { job.markReady = resolve; });
    bootstraps.set(provider, job);
    let expired = false;
    const deadline = setTimeout(() => {
      expired = true;
      job.controller.abort();
    }, 45000);
    job.promise = (async () => {
      const response = await fetch('/api/accounts/' + provider + '/bootstrap', {
        cache:'no-store',headers:profileHeaders(provider),signal:job.controller.signal
      });
      if (!response.ok) throw Error('HTTP ' + response.status);
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const {done,value} = await reader.read();
        if (done) throw Error(codexText('账号连接已断开','Account connection closed'));
        buffer += decoder.decode(value,{stream:true});
        let newline;
        while ((newline = buffer.indexOf('\n')) >= 0) {
          const {stage,data} = JSON.parse(buffer.slice(0,newline));
          buffer = buffer.slice(newline+1);
          if (stage === 'error') throw Error(data);
          if (stage === 'done') return data;
          job.stages.push([stage,data]);
          for (const fn of job.listeners) fn(stage,data);
        }
      }
    })().catch(error => {
      if (expired) throw Error(codexText('账号连接超时，请检查网络后刷新','Account connection timed out. Check your network and refresh.'));
      throw error;
    }).finally(() => {
      clearTimeout(deadline);
      job.listeners.clear();
      if (bootstraps.get(provider) === job) bootstraps.delete(provider);
    });
  }
  for (const args of job.stages) onStage(...args);
  job.listeners.add(onStage);
  return job.promise;
}

function rememberCatalog(provider, data) {
  try {
    const key = catalogKey(provider);
    if (!data.loggedIn) localStorage.removeItem(key);
    else if (data.models?.length) localStorage.setItem(key, JSON.stringify({at:Date.now(), models:data.models}));
  } catch {}
}

function cachedCatalog(provider) {
  try {
    const cached = JSON.parse(localStorage.getItem(catalogKey(provider)));
    if (cached && cached.at <= Date.now() && Date.now()-cached.at < 86400000 && Array.isArray(cached.models))
      return cached.models.filter(m => typeof m?.name === 'string' && typeof m.label === 'string');
  } catch {}
  return [];
}

function pendingModelLabel(provider, preferred) {
  const last = cachedCatalog(provider).find(m => m.name === preferred);
  if (!last) return '…';
  return codexText('上次使用 · ', 'Last used · ') + last.label + codexText('（核验中）', ' (checking)');
}

let _lastPrewarmKey = '';
let _lastPrewarmAt = 0;
window.ccodePrewarmProvider = function (provider, model) {
  if (!['antigravity', 'codex'].includes(provider)) return;
  if (provider === 'antigravity' && !model) return;
  const effort = String(window.ccodeModelTier || '').toLowerCase();
  const key = `${provider}:${model || ''}:${effort}:${typeof accountSlot === 'function' ? accountSlot(provider) : '1'}`;
  const now = Date.now();
  if (key === _lastPrewarmKey && now - _lastPrewarmAt < 25000) return;
  _lastPrewarmKey = key;
  _lastPrewarmAt = now;
  const url = provider === 'antigravity' ? '/api/antigravity/prewarm' : '/api/codex/prewarm';
  try {
    fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(typeof profileHeaders === 'function' ? profileHeaders(provider) : {}),
      },
      body: JSON.stringify({ model: model || '', effort }),
    }).catch(() => {});
  } catch {}
};

function showCatalog(provider, data, preferred, identityOnly=false) {
  const select = $('modelSelect');
  const prev = provider === 'codex'
    ? (typeof codexAccountData !== 'undefined' ? codexAccountData : null)
    : provider === 'claude'
      ? (typeof claudeAccountData !== 'undefined' ? claudeAccountData : null)
      : agyData;
  const keepWarm = identityOnly && Boolean(prev?.loggedIn && Array.isArray(prev.models) && prev.models.length && (selectedModel || preferred));
  if (keepWarm) {
    const merged = { ...prev, ...data, models: prev.models, limits: data.limits?.length ? data.limits : prev.limits, pending: false };
    if (provider === 'codex') codexAccountData = merged;
    else if (provider === 'claude') claudeAccountData = merged;
    else agyData = merged;
    bootstraps.get(provider)?.markReady();
    window.ccodeRenderUsage?.();
    return;
  }
  // An identity response alone does not establish model access.
  if (identityOnly) data = {...data, models:[]};
  else rememberCatalog(provider,data);
  if (provider === 'codex') codexAccountData = {...data,pending:true};
  else if (provider === 'claude') claudeAccountData = {...data,pending:true};
  else agyData = {...data,pending:true};
  const models = data.models || [];
  const chosen = models.find(m => m.name === (selectedModel || preferred)) || models.find(m => m.default) || models[0];
  select.replaceChildren(...models.map(m => new Option(provider === 'codex' ? codexModelLabel(m.name) : (m.label || m.name),m.name)));
  if (identityOnly) select.replaceChildren(new Option(pendingModelLabel(provider, preferred), ''));
  selectedModel = select.value = chosen?.name || '';
  if (selectedModel) {
    bootstraps.get(provider)?.markReady();
    if (!identityOnly) window.ccodePrewarmProvider?.(provider, selectedModel);
  }
  select.disabled = !selectedModel;
  updateModelBadge();
  window.ccodeSyncCodexPicker?.();
  window.ccodeRenderUsage?.();
}

const inactiveQuotaCache = new Map();
let bgAccountRefreshing = false;
async function refreshInactiveAccountProviders() {
  if (bgAccountRefreshing) return;
  if (typeof document !== 'undefined' && document.hidden) return;
  if (globalThis.CCodeIdleManager?.isSuspended?.()) return;
  const activeProv = typeof selectedProvider === 'string' ? selectedProvider : '';
  const candidates = ['codex', 'antigravity', 'claude'].filter(p => p !== activeProv && !bootstraps.has(p));
  const configured = candidates.filter(p => {
    if (p === 'codex') return Boolean(typeof codexAccountData !== 'undefined' && codexAccountData?.loggedIn) || cachedCatalog('codex').length > 0;
    if (p === 'claude') return Boolean(typeof claudeAccountData !== 'undefined' && claudeAccountData?.loggedIn) || cachedCatalog('claude').length > 0;
    return Boolean(agyData?.loggedIn) || cachedCatalog('antigravity').length > 0;
  });
  if (!configured.length || typeof fetch !== 'function') return;
  bgAccountRefreshing = true;
  try {
    const r = await fetch('/api/accounts/quotas', { cache: 'no-store' });
    if (!r.ok) return;
    const payload = await r.json().catch(() => null);
    const list = Array.isArray(payload?.accounts) ? payload.accounts : [];
    for (const acct of list) {
      const prov = String(acct?.provider || '');
      if (!configured.includes(prov) || prov === (typeof selectedProvider === 'string' ? selectedProvider : '')) continue;
      if (String(acct.slot || '1') !== accountSlot(prov)) continue;
      inactiveQuotaCache.set(prov, { ...acct, fetchedAt: Date.now() });
      const windows = Array.isArray(acct.windows) ? acct.windows : [];
      if (prov === 'antigravity' && agyData?.loggedIn && windows.length) {
        agyData = { ...agyData, limits: windows.map(w => ({ label: w.name || 'Antigravity', remaining: w.remaining, resetsAt: w.resetsAt })), stale: false };
      } else if (prov === 'codex' && typeof codexAccountData !== 'undefined' && codexAccountData?.loggedIn && windows.length) {
        codexAccountData = { ...codexAccountData, limits: windows.map(w => ({ minutes: w.minutes || 300, used: Math.max(0, 100 - Number(w.remaining ?? 0)), resetsAt: w.resetsAt })), stale: false };
      } else if (prov === 'claude' && typeof claudeAccountData !== 'undefined' && claudeAccountData?.loggedIn && windows.length) {
        claudeAccountData = { ...claudeAccountData, limits: windows.map(w => ({ key: w.key, name: w.name, label: w.name, remaining: w.remaining, resetsAt: w.resetsAt })), stale: false };
      }
    }
  } catch {} finally {
    bgAccountRefreshing = false;
  }
}
window.ccodeBackgroundRefreshAccounts = refreshInactiveAccountProviders;

// Recover after sleep or network changes without automatically replaying a message.
document.addEventListener('DOMContentLoaded', () => {
  let lastRefresh = 0;
  function resume() {
    if (document.hidden || !navigator.onLine || typeof selectedProvider === 'undefined') return;
    if (globalThis.CCodeIdleManager?.isSuspended?.()) return;
    if (Date.now() - lastRefresh < 30000) return;
    lastRefresh = Date.now();
    // Always refresh inactive configured providers silently in the background without blocking foreground chat.
    void refreshInactiveAccountProviders();
    if (!['codex','antigravity','claude'].includes(selectedProvider) || bootstraps.has(selectedProvider)) return;
    if (isChatBusy() || agyBusy || codexSigningIn || (typeof claudeBusy !== 'undefined' && claudeBusy)) return;
    const account = selectedProvider === 'codex' ? codexAccountData : selectedProvider === 'claude' ? (typeof claudeAccountData !== 'undefined' ? claudeAccountData : null) : agyData;
    if (account?.loggedIn && selectedModel) window.ccodeRefreshUsage?.();
    else if (!account || account.error || account.loggedIn) loadModels();
  }
  setInterval(resume, 60000);
  window.addEventListener('online', resume);
  document.addEventListener('visibilitychange', resume);
});

// Keep the active tab stable even when a second window changes its default.
const desktopSlots = new Map();
const slotLimits = new Map();
function updateProfileLabels(provider, data) {
  const picker = $('profilePicker');
  if (!picker?.options) return;
  const key = catalogKey(provider);
  if (data?.loggedIn === false || data?.error || (data && !data.pending && !data.limits?.length)) slotLimits.delete(key);
  else if (data?.limits?.length) {
    const rows = data.limits.map(w => {
      const value = provider === 'codex' ? 100 - w.used : (Number.isFinite(Number(w.remaining)) ? Number(w.remaining) : 100 - Number(w.used || 0));
      const label = provider === 'codex' ? codexWindowLabel(w.minutes) : provider === 'claude' ? (typeof claudeWindowLabel === 'function' ? claudeWindowLabel(w) : (w.label || w.name)) : w.label;
      return Number.isFinite(value) ? compactQuotaLabel(String(label || '')) + ' ' + Math.round(value*10)/10 + '%' : '';
    }).filter(Boolean);
    slotLimits.set(key, {text:rows.slice(0,2).join(' · '), time:Date.now()});
  }
  for (const option of picker.options) {
    const cached = slotLimits.get(catalogKey(provider,option.value));
    const current = option.value === accountSlot(provider);
    const stamp = cached && new Date(cached.time).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
    option.textContent = codexText('账号 ','Account ') + option.value +
      (cached?.text ? ' · ' + codexText('剩余 ','Remaining ') + cached.text + ' · ' + stamp : '') +
      (current && !data && bootstraps.has(provider) ? ' …' : '');
  }
}
function accountSlot(provider) {
  if (!desktopSlots.has(provider)) {
    let value;
    try { value = localStorage.getItem('ccode.profile.' + provider); } catch {}
    desktopSlots.set(provider, ['2','3'].includes(value) ? value : '1');
  }
  return desktopSlots.get(provider);
}
function catalogKey(provider, slot = accountSlot(provider)) {
  return 'ccode.catalog.' + provider + (slot === '1' ? '' : '.' + slot);
}
function profileHeaders(provider) {
  return ['codex','antigravity','claude'].includes(provider) ? {'X-Ccode-Profile':accountSlot(provider)} : {};
}
window.syncProfilePicker = provider => {
  const field = $('profileField'), picker = $('profilePicker');
  if (!field || !picker) return;
  field.hidden = !['codex','antigravity','claude'].includes(provider);
  if (field.hidden) return;
  field.querySelector('label').textContent = codexText('独立账号','Separate account');
  updateProfileLabels(provider);
  picker.value = accountSlot(provider);
  picker.onchange = () => {
    if (isChatBusy() || agyBusy || codexSigningIn || (typeof claudeBusy !== 'undefined' && claudeBusy) || $('codexLogout').disabled) {
      picker.value = accountSlot(provider);
      return toast(codexText('请等待当前操作完成','Wait for the current operation'));
    }
    bootstraps.get(provider)?.controller.abort();
    bootstraps.delete(provider);
    try { localStorage.setItem(catalogKey(provider)+'.model', selectedModel || providerModels[provider] || ''); } catch {}
    desktopSlots.set(provider,picker.value);
    selectedModel = '';
    try {
      localStorage.setItem('ccode.profile.'+provider,picker.value);
      selectedModel = localStorage.getItem(catalogKey(provider)+'.model') || '';
    } catch {}
    providerModels[provider] = selectedModel;
    if (provider === 'codex') {
      codexAccountData = codexStatusPending = null;
      codexCheckedAt = 0;
    } else if (provider === 'claude') {
      if (typeof claudeAccountData !== 'undefined') claudeAccountData = null;
      if (typeof claudeCheckedAt !== 'undefined') claudeCheckedAt = 0;
    } else agyData = null;
    $('modelSelect').replaceChildren();
    window.ccodeSyncSessionSwitch?.({ provider, account_slot: picker.value, model: selectedModel });
    window.ccodeRenderUsage?.();
    loadModels();
  };
};

// Dedicated Antigravity / Codex account proxy (syncs local Clash / v2rayN / system proxy)
let accountProxyLoaded = false;
let accountProxyState = null;

function renderAccountProxyState(data) {
  accountProxyState = data;
  const modeEl = $('accountProxyMode');
  const customRow = $('accountProxyCustomRow');
  const urlEl = $('accountProxyUrl');
  const statusEl = $('accountProxyStatus');
  const syncBtn = $('accountProxySyncBtn');
  const saveBtn = $('accountProxySaveBtn');
  const labelEl = $('accountProxyLabel');
  if (!modeEl || !statusEl) return;
  if (labelEl) labelEl.textContent = codexText('账号网络代理（Antigravity / Codex / Claude）', 'Account proxy (Antigravity / Codex / Claude)');
  if (syncBtn) syncBtn.textContent = codexText('同步本机代理', 'Sync local proxy');
  if (saveBtn) saveBtn.textContent = codexText('应用', 'Apply');
  const opts = modeEl.options;
  if (opts.length >= 3) {
    opts[0].textContent = codexText('自动同步本机代理（Clash / v2rayN / 系统代理）', 'Sync local proxy (Clash / v2rayN / System)');
    opts[1].textContent = codexText('自定义代理地址', 'Custom proxy URL');
    opts[2].textContent = codexText('直连（不使用代理）', 'Direct (no proxy)');
  }
  const mode = data?.mode || 'system';
  modeEl.value = mode;
  if (customRow) customRow.hidden = mode !== 'custom';
  if (urlEl && data?.url && document.activeElement !== urlEl) urlEl.value = data.url;
  const detectedUrl = data?.detected?.url || '';
  const detectedSrc = data?.detected?.source || '';
  if (mode === 'direct') {
    statusEl.textContent = codexText('当前模式：直连（不走本地代理，不影响系统浏览器）', 'Active: Direct connection (proxy disabled for CLI)');
  } else if (mode === 'custom') {
    statusEl.textContent = data?.effective
      ? codexText('当前生效：', 'Active: ') + data.effective + (data.source ? '（' + data.source + '）' : '')
      : codexText('请输入代理地址并点击应用（如 http://127.0.0.1:7897）', 'Enter a proxy URL and click Apply');
  } else if (data?.effective) {
    statusEl.textContent = codexText('已同步本机代理：', 'Synced local proxy: ') + data.effective + (data.source ? '（' + data.source + '）' : '');
  } else {
    statusEl.textContent = detectedUrl
      ? codexText('检测到：', 'Detected: ') + detectedUrl + (detectedSrc ? '（' + detectedSrc + '）' : '')
      : codexText('未检测到运行中的系统代理 / Clash / v2rayN，将直连访问（开启代理软件后点击“同步本机代理”即可）', 'No local system proxy / Clash / v2rayN detected; connecting directly.');
  }
}

async function loadAccountProxy(force = false) {
  if (accountProxyLoaded && !force && accountProxyState) {
    renderAccountProxyState(accountProxyState);
    return accountProxyState;
  }
  const statusEl = $('accountProxyStatus');
  if (statusEl) statusEl.textContent = codexText('正在检测本机代理…', 'Detecting local proxy…');
  try {
    const data = await apiJson('/api/accounts/proxy');
    accountProxyLoaded = true;
    renderAccountProxyState(data);
    return data;
  } catch (err) {
    if (statusEl) statusEl.textContent = err?.message || codexText('代理状态读取失败', 'Failed to read proxy settings');
    return null;
  }
}

async function saveAccountProxy(mode, url = '') {
  const syncBtn = $('accountProxySyncBtn');
  const saveBtn = $('accountProxySaveBtn');
  if (syncBtn) syncBtn.disabled = true;
  if (saveBtn) saveBtn.disabled = true;
  try {
    const data = await apiJson('/api/accounts/proxy', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({mode, url}),
    });
    accountProxyLoaded = true;
    renderAccountProxyState(data);
    invalidateBootstrap('antigravity');
    invalidateBootstrap('codex');
    invalidateBootstrap('claude');
    toast(
      data.effective
        ? codexText('账号代理已生效：', 'Account proxy active: ') + data.effective
        : codexText('账号网络已切换为直连', 'Account proxy set to direct'),
      'ok'
    );
    if (['antigravity', 'codex', 'claude'].includes(selectedProvider)) loadModels();
    return data;
  } catch (err) {
    toast(err?.message || codexText('代理保存失败', 'Failed to save proxy'), 'err');
    return null;
  } finally {
    if (syncBtn) syncBtn.disabled = false;
    if (saveBtn) saveBtn.disabled = false;
  }
}

window.syncAccountProxy = provider => {
  const group = $('accountProxyGroup');
  if (!group) return;
  const visible = ['antigravity', 'codex', 'claude'].includes(provider);
  group.hidden = !visible;
  if (visible) loadAccountProxy(false);
};

document.addEventListener('DOMContentLoaded', () => {
  const modeEl = $('accountProxyMode');
  const urlEl = $('accountProxyUrl');
  const syncBtn = $('accountProxySyncBtn');
  const saveBtn = $('accountProxySaveBtn');
  if (modeEl) {
    modeEl.addEventListener('change', () => {
      const mode = modeEl.value;
      const customRow = $('accountProxyCustomRow');
      if (customRow) customRow.hidden = mode !== 'custom';
      if (mode === 'custom') {
        if (urlEl && !urlEl.value.trim() && accountProxyState?.detected?.url) {
          urlEl.value = accountProxyState.detected.url;
        }
        urlEl?.focus();
        renderAccountProxyState({...accountProxyState, mode: 'custom'});
      } else {
        saveAccountProxy(mode, urlEl?.value || '');
      }
    });
  }
  if (saveBtn) {
    saveBtn.addEventListener('click', () => saveAccountProxy('custom', urlEl?.value || ''));
  }
  if (urlEl) {
    urlEl.addEventListener('keydown', e => {
      if (e.key === 'Enter') {
        e.preventDefault();
        saveAccountProxy('custom', urlEl.value || '');
      }
    });
  }
  if (syncBtn) {
    syncBtn.addEventListener('click', async () => {
      const data = await loadAccountProxy(true);
      if (!data) return;
      if (modeEl?.value === 'custom' && data.detected?.url) {
        if (urlEl) urlEl.value = data.detected.url;
        await saveAccountProxy('custom', data.detected.url);
      } else {
        await saveAccountProxy('system', data.url || '');
      }
    });
  }
});
