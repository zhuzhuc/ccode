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
    label.textContent = rows.length > 1 ? short : short + codexText('剩余',' remaining');
    item.append(label, number);
    button.append(item);
  }
  if (rows.length > 2) button.append('+' + (rows.length-2));
  button.title = rows.map(r => r.label + ' ' + r.percent + '%' +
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
  $('agyHint').textContent = codexText('独立登录 · 自动模式支持本机只读查询。向模型发送目录名称列表或硬件概览前会逐次询问。对话最多携带最近 16 条非本机消息。','Separate sign-in. Agent asks before sharing file names or hardware summaries. Up to 16 recent nonlocal messages.');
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
  select.replaceChildren(new Option('…',''));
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
  $('accountQuota').onclick = () => openSettings('providerSelect');
  $('agyRefresh').onclick = () => loadModels();
  $('agyLogin').onclick = () => agyAction('login');
  $('agyLogout').onclick = () => agyAction('logout');
});

// One in-flight bootstrap per provider. Cache model metadata only, never login or quota.
const bootstraps = new Map();
function invalidateBootstrap(provider) {
  bootstraps.get(provider)?.controller.abort();
  bootstraps.delete(provider);
  delete providerModels[provider];
  selectedModel = '';
  $('modelSelect').replaceChildren();
  saveSettings();
  try { localStorage.removeItem('ccode.catalog.' + provider); } catch {}
}
function accountBootstrap(provider, onStage) {
  let job = bootstraps.get(provider);
  if (!job) {
    job = {controller:new AbortController(), stages:[], listeners:new Set()};
    job.ready = new Promise(resolve => { job.markReady = resolve; });
    bootstraps.set(provider, job);
    job.promise = (async () => {
      const response = await fetch('/api/accounts/' + provider + '/bootstrap', {
        cache:'no-store',signal:job.controller.signal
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
    })().finally(() => {
      if (bootstraps.get(provider) === job) bootstraps.delete(provider);
    });
  }
  for (const args of job.stages) onStage(...args);
  job.listeners.add(onStage);
  return job.promise;
}

function rememberCatalog(provider, data) {
  try {
    const key = 'ccode.catalog.' + provider;
    if (!data.loggedIn) localStorage.removeItem(key);
    else if (data.models?.length) localStorage.setItem(key, JSON.stringify({at:Date.now(), models:data.models}));
  } catch {}
}

function cachedCatalog(provider) {
  try {
    const cached = JSON.parse(localStorage.getItem('ccode.catalog.' + provider));
    if (cached && Date.now()-cached.at < 86400000 && Array.isArray(cached.models))
      return cached.models.filter(m => typeof m?.name === 'string' && typeof m.label === 'string');
  } catch {}
  return [];
}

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
  selectedModel = select.value = chosen?.name || '';
  if (selectedModel) bootstraps.get(provider)?.markReady();
  select.disabled = !selectedModel;
  updateModelBadge();
  window.ccodeSyncCodexPicker?.();
  window.ccodeRenderUsage?.();
}
