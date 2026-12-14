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
  button.hidden = !agy && selectedProvider !== 'codex';
  document.body.classList.toggle('account-provider', !button.hidden);
  button.replaceChildren();
  button.title = '';
  if (button.hidden) return;
  const data = agy ? agyData : codexAccountData;
  const provider = agy ? 'Antigravity' : 'Codex';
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
    const label = agy ? w.label : codexWindowLabel(w.minutes);
    const percent = agy ? w.remaining : Math.max(0, Math.min(100, 100 - w.used));
    const reset = w.resetsAt ? new Date(w.resetsAt * 1000).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US',
      {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : '';
    return {label, percent, reset};
  });
  if (rows.length > 1) button.append(codexText('剩余','Remaining'));
  for (const row of rows.slice(0,2)) {
    const item = document.createElement('span');
    const number = document.createElement('b');
    number.textContent = row.percent + '%';
    if (row.percent <= 10) number.className = 'quota-low';
    const label = document.createElement('span');
    const short = compactQuotaLabel(row.label);
    label.textContent = short;
    item.append(label, number);
    button.append(item);
  }
  if (rows.length > 2) button.append('+' + (rows.length-2));
  button.title = provider + ' · #' + accountSlot(selectedProvider) + '\n' + rows.map(r => r.label + ' ' + r.percent + '%' +
    (r.reset ? codexText(' · 重置于 ',' · Resets ') + r.reset : '')).join('\n');
};

function renderAgyLimits() {
  $('agyQuota').replaceChildren(...(agyData?.limits || []).map(row => {
    const line = document.createElement('div');
    const value = document.createElement('strong');
    value.textContent = row.remaining + '%';
    const label = compactQuotaLabel(String(row.label || '')) + codexText('剩余', ' remaining');
    const bar = document.createElement('progress');
    bar.max = 100;
    bar.value = row.remaining;
    bar.setAttribute('aria-label', label);
    line.append(label, value, bar);
    return line;
  }));
  window.ccodeRenderUsage?.();
}

async function refreshAgyUsage() {
  const account = agyData;
  if (!account?.loggedIn || agyBusy || account.refreshing) return;
  account.refreshing = true;
  const result = await apiJson('/api/antigravity/limits').catch(() => ({limits:[]}));
  account.refreshing = false;
  if (account !== agyData || selectedProvider !== 'antigravity') return;
  account.pending = false;
  account.limits = result.limits;
  renderAgyLimits();
}

function refreshAgyLabels() {
  const login = $('agyLogin');
  const logout = $('agyLogout');
  const refresh = $('agyRefresh');
  refresh.textContent = codexText('刷新','Refresh');
  logout.textContent = codexText('退出登录','Sign out');
  $('agyHint').textContent = codexText('独立登录 · 自动模式支持本机只读查询。向模型发送目录名称列表或硬件概览前会逐次询问。历史最多 16 条、24,000 字符，超出后使用早期消息摘录，仅限本地的内容不发送。','Separate sign-in. Agent asks before sharing file names or hardware summaries. Up to 16 messages and 24,000 characters including excerpts. Local-only content stays on device.');
  if (!agyBusy) login.textContent = codexText('使用 Google 登录','Sign in with Google');
  if (agyData?.loggedIn && selectedModel && !agyData.error && !agyBusy)
    $('agyStatus').textContent = codexText('Antigravity 已登录','Signed in to Antigravity');
}

async function loadAgyAccount(current) {
  const select = $('modelSelect');
  const preferred = selectedModel || providerModels.antigravity;
  const status = $('agyStatus');
  const login = $('agyLogin');
  const logout = $('agyLogout');
  const refresh = $('agyRefresh');
  refreshAgyLabels();
  selectedModel = '';
  select.disabled = refresh.disabled = logout.hidden = login.hidden = true;
  select.replaceChildren(new Option(pendingModelLabel('antigravity', preferred),''));
  agyData = null;
  renderAgyLimits();
  if (agyBusy) {
    login.hidden = agyBusy !== 'login';
    login.textContent = codexText('取消登录','Cancel sign-in');
    status.textContent = login.hidden ? codexText('正在退出…','Signing out…') : codexText('请在浏览器中完成 Google 登录','Finish Google sign-in in your browser');
    return;
  }
  login.textContent = codexText('使用 Google 登录','Sign in with Google');
  status.textContent = codexText('正在检查登录…','Checking sign-in…');
  try {
    const data = await accountBootstrap('antigravity', (stage,info) => {
      if (!current() || stage !== 'identity') return;
      status.textContent = codexText('Antigravity 已登录 · 正在更新模型…','Signed in · Updating models…');
      logout.hidden = false;
      showCatalog('antigravity',info,preferred,true);
      refreshAgyUsage();
    });
    if (!current()) return;
    if (data.loggedIn && !data.models.length && selectedModel) throw Error('Empty catalog');
    rememberCatalog('antigravity',data);
    if (data.loggedIn && agyData?.loggedIn) agyData.models = data.models;
    else agyData = data;
    login.hidden = data.loggedIn;
    logout.hidden = !data.loggedIn;
    select.replaceChildren(...data.models.map(m => new Option(m.label,m.name)));
    selectedModel = select.value = data.models.find(m => m.name === (selectedModel || preferred))?.name || data.models[0]?.name || '';
    select.disabled = !selectedModel;
    status.textContent = !data.loggedIn ? codexText('尚未登录 Google','Signed out') :
      selectedModel ? codexText('Antigravity 已登录','Signed in to Antigravity') : codexText('已登录，未获取到模型，请刷新','Signed in. Refresh to retry loading models.');
    if (selectedModel) {
      providerModels.antigravity = selectedModel;
      saveSettings();
    }
  } catch (error) {
    if (!current()) return;
    if (agyData?.loggedIn && selectedModel) {
      status.textContent = codexText('已登录 · 模型更新失败，使用上次列表','Signed in · Using previous catalog');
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
    await apiJson('/api/antigravity/' + action,{method:'POST'});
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
  // An identity response alone does not establish model access.
  if (identityOnly) data = {...data, models:[]};
  else rememberCatalog(provider,data);
  if (provider === 'codex') codexAccountData = {...data,pending:true};
  else agyData = {...data,pending:true};
  const models = data.models || [];
  const chosen = models.find(m => m.name === (selectedModel || preferred)) || models.find(m => m.default) || models[0];
  select.replaceChildren(...models.map(m => new Option(provider === 'codex' ? codexModelLabel(m.name) : m.label,m.name)));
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

// Recover after sleep or network changes without automatically replaying a message.
document.addEventListener('DOMContentLoaded', () => {
  let lastRefresh = 0;
  function resume() {
    if (document.hidden || !navigator.onLine || typeof selectedProvider === 'undefined') return;
    if (!['codex','antigravity'].includes(selectedProvider) || bootstraps.has(selectedProvider)) return;
    if (Date.now() - lastRefresh < 30000 || isChatBusy() || agyBusy || codexSigningIn) return;
    lastRefresh = Date.now();
    const account = selectedProvider === 'codex' ? codexAccountData : agyData;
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
      const value = provider === 'codex' ? 100 - w.used : w.remaining;
      const label = provider === 'codex' ? codexWindowLabel(w.minutes) : w.label;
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
  return ['codex','antigravity'].includes(provider) ? {'X-Ccode-Profile':accountSlot(provider)} : {};
}
window.syncProfilePicker = provider => {
  const field = $('profileField'), picker = $('profilePicker');
  if (!field || !picker) return;
  field.hidden = !['codex','antigravity'].includes(provider);
  if (field.hidden) return;
  field.querySelector('label').textContent = codexText('独立账号','Separate account');
  updateProfileLabels(provider);
  picker.value = accountSlot(provider);
  picker.onchange = () => {
    if (isChatBusy() || agyBusy || codexSigningIn || $('codexLogout').disabled) {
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
    } else agyData = null;
    $('modelSelect').replaceChildren();
    window.ccodeRenderUsage?.();
    loadModels();
  };
};
