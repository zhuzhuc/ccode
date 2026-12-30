/* Quotio-inspired Account Quota & Token Usage Analytics Dashboard (Settings -> Usage). */
(function setupUsageDashboard() {
  if (typeof document === 'undefined') return;

  const esc = s => String(s ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));

  const state = {
    usage: null,
    quotas: null,
    loadingQuotas: false,
    range: '365d',   // '7d' | '14d' | '30d' | '365d'
    trend: 'daily',  // 'daily' | 'weekly' | 'cumulative'
    provider: 'all', // 'all' | 'antigravity' | 'codex'
  };

  function isZh() {
    return typeof lang === 'undefined' ? true : lang === 'zh';
  }

  function fmtTokens(n) {
    const v = Math.max(0, Number(n || 0));
    if (v === 0) return '0';
    if (v >= 1e9) return (v / 1e9).toFixed(1) + 'B';
    if (v >= 1e6) return (v / 1e6).toFixed(1) + 'M';
    if (v >= 1e3) return (v / 1e3).toFixed(1) + 'K';
    return String(Math.round(v));
  }

  function fmtTokensWithUnit(n) {
    const v = Math.max(0, Number(n || 0));
    if (v === 0) return isZh() ? '暂无数据' : 'No data';
    return fmtTokens(v) + ' tokens';
  }

  function fmtDuration(ms) {
    const totalSec = Math.max(0, Math.round(Number(ms || 0) / 1000));
    if (totalSec === 0) return '0s';
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    if (h > 0) return `${h}h ${m}m`;
    if (m > 0) return `${m}m ${s}s`;
    return `${s}s`;
  }

  function fmtCountdown(resetsAt) {
    const ts = Number(resetsAt || 0);
    if (!ts) return '';
    const diffSec = Math.max(0, Math.round(ts - Date.now() / 1000));
    if (diffSec <= 0) return isZh() ? '即将刷新' : 'Resetting';
    const d = Math.floor(diffSec / 86400);
    const h = Math.floor((diffSec % 86400) / 3600);
    const m = Math.floor((diffSec % 3600) / 60);
    if (d > 0) return `${d}d ${h}h`;
    if (h > 0) return `${h}h ${m}m`;
    return `${Math.max(1, m)}m`;
  }

  function fmtResetDetail(resetsAt) {
    const ts = Number(resetsAt || 0);
    if (!ts) return '';
    const zh = isZh();
    const date = new Date(ts * 1000);
    const sameDay = date.toDateString() === new Date().toDateString();
    const clock = date.toLocaleString(zh ? 'zh-CN' : 'en-US', sameDay
      ? { hour: '2-digit', minute: '2-digit' }
      : { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    const cd = fmtCountdown(ts);
    return zh ? `${clock} 刷新 · ${cd}` : `Resets ${clock} · ${cd}`;
  }

  function formatWindowTitle(w) {
    const zh = isZh();
    const raw = String(w?.name || '').trim();
    const key = String(w?.key || '').trim();
    const mins = Number(w?.minutes || 0);
    if (key === 'five_hour' || mins === 300 || /^(?:session\s*\(5h\)|5h|5\s*hours?|five[ -]hour|5小时)$/i.test(raw)) {
      return zh ? '5小时额度' : '5-Hour Limit';
    }
    if (key === 'seven_day' || (mins === 10080 && !key) || /^(?:weekly|7d|7\s*days?|本周|每周)$/i.test(raw)) {
      return zh ? '周额度' : 'Weekly Limit';
    }
    if (key === 'seven_day_sonnet' || /weekly.*sonnet|本周\s*sonnet/i.test(raw)) {
      return zh ? 'Sonnet 周额度' : 'Weekly (Sonnet)';
    }
    if (key === 'seven_day_opus' || /weekly.*opus|本周\s*opus/i.test(raw)) {
      return zh ? 'Opus 周额度' : 'Weekly (Opus)';
    }
    if (/^daily/i.test(raw)) return zh ? '日额度' : 'Daily Limit';
    if (zh) {
      return raw
        .replace(/\bSession\s*\(5h\)\b/gi, '5小时额度')
        .replace(/\bWeekly\b/gi, '周额度')
        .replace(/\bDaily\b/gi, '日额度');
    }
    return raw || 'Quota';
  }

  function fmtUpdatedAgo(ts) {
    const t = Number(ts || 0);
    if (!t) return '';
    const sec = Math.max(0, Math.round(Date.now() / 1000 - t));
    if (sec < 60) return isZh() ? '刚刚更新' : 'Just now';
    const min = Math.floor(sec / 60);
    if (min < 60) return isZh() ? `${min} 分钟前` : `${min}m ago`;
    const hr = Math.floor(min / 60);
    return isZh() ? `${hr} 小时前` : `${hr}h ago`;
  }

  function seedQuotasFromMemory() {
    const accounts = [];
    if (typeof agyData !== 'undefined' && agyData?.loggedIn) {
      const slot = typeof accountSlot === 'function' ? accountSlot('antigravity') : '1';
      accounts.push({
        provider: 'antigravity',
        slot,
        label: `Antigravity · #${slot}`,
        email: agyData.email || null,
        plan: agyData.plan || 'Google',
        loggedIn: true,
        notice: agyData.notice || null,
        windows: (agyData.limits || []).map(w => ({
          name: String(w.label || 'Antigravity'),
          remaining: Number(w.remaining ?? 0),
          resetsAt: w.resetsAt || null,
        })),
        updatedAt: Date.now() / 1000,
      });
    }
    if (typeof codexAccountData !== 'undefined' && codexAccountData?.loggedIn) {
      const slot = typeof accountSlot === 'function' ? accountSlot('codex') : '1';
      const rawPlan = codexAccountData.plan ? String(codexAccountData.plan) : 'ChatGPT';
      const plan = /^(plus|pro|team|enterprise|free|go)$/i.test(rawPlan)
        ? 'ChatGPT ' + rawPlan.charAt(0).toUpperCase() + rawPlan.slice(1).toLowerCase()
        : rawPlan;
      accounts.push({
        provider: 'codex',
        slot,
        label: `Codex · #${slot}`,
        email: codexAccountData.email || null,
        plan,
        loggedIn: true,
        blocked: Boolean(codexAccountData.blocked),
        windows: (codexAccountData.limits || []).map(w => {
          const mins = Number(w.minutes || 0);
          const name = mins === 10080 ? 'Weekly' : mins === 300 ? 'Session (5h)' : mins >= 60 ? `${Math.round(mins / 60)}h` : 'Codex';
          return {
            name,
            minutes: mins || null,
            remaining: Math.max(0, Math.min(100, Math.round((100 - Number(w.used || 0)) * 10) / 10)),
            resetsAt: w.resetsAt || null,
          };
        }),
        updatedAt: Date.now() / 1000,
      });
    }
    if (typeof claudeAccountData !== 'undefined' && claudeAccountData?.loggedIn) {
      const slot = typeof accountSlot === 'function' ? accountSlot('claude') : '1';
      accounts.push({
        provider: 'claude',
        slot,
        label: `Claude · #${slot}`,
        email: claudeAccountData.email || null,
        plan: claudeAccountData.plan ? String(claudeAccountData.plan) : 'Claude',
        loggedIn: true,
        blocked: Boolean(claudeAccountData.blocked),
        notice: claudeAccountData.notice || null,
        windows: (claudeAccountData.limits || []).map(w => ({
          name: String(w.name || w.label || 'Claude'),
          key: w.key || null,
          minutes: w.minutes || null,
          remaining: Number.isFinite(Number(w.remaining))
            ? Number(w.remaining)
            : Math.max(0, Math.min(100, Math.round((100 - Number(w.used || 0)) * 10) / 10)),
          resetsAt: w.resetsAt || null,
        })),
        updatedAt: Date.now() / 1000,
      });
    }
    return accounts;
  }

  function sliceDaily(daily, range) {
    const rows = Array.isArray(daily) ? daily : [];
    if (range === '7d') return rows.slice(-7);
    if (range === '14d') return rows.slice(-14);
    if (range === '30d') return rows.slice(-30);
    return rows.slice(-364);
  }

  function renderHeatmap(dailyRows) {
    const zh = isZh();
    const rows = sliceDaily(dailyRows, state.range);
    if (!rows.length) {
      return `<div class="qd-chart-empty">${zh ? '开始对话后将自动记录每日 Token 活跃热力图' : 'Daily token activity heatmap appears after your first turn.'}</div>`;
    }
    const maxTok = Math.max(1, ...rows.map(r => Number(r.tokens || 0)));

    if (state.trend === 'weekly') {
      const weeks = [];
      for (let i = 0; i < rows.length; i += 7) {
        const chunk = rows.slice(i, i + 7);
        const sum = chunk.reduce((acc, r) => acc + Number(r.tokens || 0), 0);
        const turns = chunk.reduce((acc, r) => acc + Number(r.turns || 0), 0);
        weeks.push({ start: chunk[0].date, end: chunk[chunk.length - 1].date, tokens: sum, turns });
      }
      const shown = weeks.slice(-16);
      const maxW = Math.max(1, ...shown.map(w => w.tokens));
      const bars = shown.map(w => {
        const pct = w.tokens > 0 ? Math.max(6, Math.round((w.tokens / maxW) * 100)) : 2;
        const label = w.start.slice(5);
        const tip = `${w.start} ~ ${w.end} · ${fmtTokens(w.tokens)} tokens · ${w.turns} ${zh ? '次' : 'turns'}`;
        return `<div class="qd-bar-col" title="${esc(tip)}"><div class="qd-bar-track"><div class="qd-bar-fill${w.tokens > 0 ? ' is-lit' : ''}" style="height:${pct}%"></div></div><span class="qd-bar-lbl">${esc(label)}</span></div>`;
      }).join('');
      return `<div class="qd-bars">${bars}</div>`;
    }

    if (state.trend === 'cumulative') {
      let running = 0;
      const pts = rows.map(r => {
        running += Number(r.tokens || 0);
        return { date: r.date, total: running };
      });
      const maxC = Math.max(1, running);
      const W = 540, H = 98, padX = 6, padY = 8;
      const coords = pts.map((p, idx) => {
        const x = padX + (pts.length > 1 ? (idx / (pts.length - 1)) * (W - padX * 2) : (W - padX * 2) / 2);
        const y = H - padY - (p.total / maxC) * (H - padY * 2);
        return [x.toFixed(1), y.toFixed(1)];
      });
      const linePath = coords.map((c, i) => (i === 0 ? 'M' : 'L') + c[0] + ',' + c[1]).join(' ');
      const areaPath = `${linePath} L${coords[coords.length - 1][0]},${H - padY} L${coords[0][0]},${H - padY} Z`;
      const startLbl = pts[0]?.date?.slice(5) || '';
      const endLbl = pts[pts.length - 1]?.date?.slice(5) || '';
      return (
        `<div class="qd-cum-wrap">` +
          `<svg class="qd-cum-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="${zh ? '累计 Token 曲线' : 'Cumulative tokens'}">` +
            `<defs><linearGradient id="qdCumGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--link)" stop-opacity="0.32"/><stop offset="100%" stop-color="var(--link)" stop-opacity="0.02"/></linearGradient></defs>` +
            `<path d="${areaPath}" fill="url(#qdCumGrad)"/>` +
            `<path d="${linePath}" fill="none" stroke="var(--link)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>` +
          `</svg>` +
          `<div class="qd-cum-axis"><span>${esc(startLbl)}</span><span>${zh ? '区间累计 ' : 'Total '}${esc(fmtTokens(running))} tokens</span><span>${esc(endLbl)}</span></div>` +
        `</div>`
      );
    }

    // Daily: Quotio / GitHub 7-row contribution grid with month markers
    const monthsEn = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const weeks = [];
    for (let i = 0; i < rows.length; i += 7) {
      weeks.push(rows.slice(i, i + 7));
    }
    const monthLabels = [];
    let lastMonth = -1;
    let lastPlacedCol = -4;
    weeks.forEach((wk, colIdx) => {
      const m = Number(wk[0].date.slice(5, 7)) - 1;
      if (m !== lastMonth && colIdx - lastPlacedCol >= 3 && weeks.length - colIdx >= 2) {
        monthLabels.push(`<span class="qd-hm-month" style="grid-column:${colIdx + 1} / span 3">${monthsEn[m] || ''}</span>`);
        lastMonth = m;
        lastPlacedCol = colIdx;
      }
    });
    const colsHtml = weeks.map(wk => {
      const cells = wk.map(day => {
        const tok = Number(day.tokens || 0);
        let lvl = 0;
        if (tok > 0) {
          const ratio = tok / maxTok;
          lvl = ratio > 0.72 ? 4 : ratio > 0.42 ? 3 : ratio > 0.16 ? 2 : 1;
        }
        const tip = `${day.date} · ${tok > 0 ? fmtTokens(tok) + ' tokens' : (zh ? '无调用' : 'No usage')}${day.turns ? ` · ${day.turns} ${zh ? '轮' : 'turns'}` : ''}`;
        return `<span class="qd-hm-cell lvl-${lvl}" title="${esc(tip)}" aria-label="${esc(tip)}"></span>`;
      }).join('');
      return `<div class="qd-hm-col">${cells}</div>`;
    }).join('');
    return (
      `<div class="qd-hm-scroll">` +
        `<div class="qd-hm-months" style="grid-template-columns:repeat(${weeks.length}, minmax(0, 1fr))">${monthLabels.join('')}</div>` +
        `<div class="qd-hm-grid" style="grid-template-columns:repeat(${weeks.length}, minmax(0, 1fr))">${colsHtml}</div>` +
      `</div>`
    );
  }

  function renderQuotaCards(accounts) {
    const zh = isZh();
    const filtered = state.provider === 'all'
      ? accounts
      : accounts.filter(a => a.provider === state.provider);

    if (!filtered.length) {
      return (
        `<div class="qd-quota-empty">` +
          `<span>${state.loadingQuotas
            ? (zh ? '正在同步已登录账号额度…' : 'Syncing connected account quotas…')
            : (zh ? '暂未连接 Antigravity、Codex 或 Claude 账号，登录后可实时查看各窗口剩余额度与重置倒计时。' : 'No connected Antigravity, Codex, or Claude accounts yet. Sign in to track live quota windows and reset timers.')}</span>` +
          `<button type="button" class="btn btn-s" id="qdGoLoginBtn">${zh ? '前往模型配置登录' : 'Sign in under Models'}</button>` +
        `</div>`
      );
    }

    return filtered.map(acct => {
      const badgeCls = acct.provider === 'codex' ? 'is-codex' : acct.provider === 'claude' ? 'is-claude' : 'is-agy';
      const iconSvg = acct.provider === 'codex'
        ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="12" cy="12" r="9"/><path d="M9 9.5c1-1.5 5-1.5 6 0s-1 4-3 4.5-3 2-3 2"/><circle cx="12" cy="17.5" r="0.7" fill="currentColor"/></svg>'
        : acct.provider === 'claude'
          ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><line x1="12" y1="3" x2="12" y2="21"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="5.6" y1="5.6" x2="18.4" y2="18.4"/><line x1="18.4" y1="5.6" x2="5.6" y2="18.4"/></svg>'
          : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 4 20h4.5l1.7-4h3.6l1.7 4H20L12 3Z"/></svg>';
      const windows = Array.isArray(acct.windows) ? acct.windows : [];
      const tilesHtml = windows.length
        ? windows.map(w => {
            const pct = Math.max(0, Math.min(100, Number(w.remaining ?? 0)));
            const pctText = Number.isInteger(pct) ? `${pct}%` : `${pct.toFixed(1)}%`;
            const tone = pct >= 50 ? 'is-good' : pct >= 20 ? 'is-warn' : 'is-low';
            const title = formatWindowTitle(w);
            const resetDetail = fmtResetDetail(w.resetsAt);
            return (
              `<div class="qd-win-tile">` +
                `<div class="qd-win-top">` +
                  `<span class="qd-win-name" title="${esc(title)}">${esc(title)}</span>` +
                  `<strong class="qd-win-pct ${tone}">${esc(pctText)}</strong>` +
                `</div>` +
                `<div class="qd-win-track"><div class="qd-win-bar ${tone}" style="width:${pct}%"></div></div>` +
                (resetDetail ? `<div class="qd-win-sub">${esc(resetDetail)}</div>` : '') +
              `</div>`
            );
          }).join('')
        : `<div class="qd-win-empty">${esc(acct.notice || (zh ? '该账号暂无公开额度窗口数据' : 'No quota windows reported yet'))}</div>`;

      const emailHtml = acct.email
        ? `<span class="qd-acct-email" title="${esc(acct.email)}">${esc(acct.email)}</span>`
        : '';

      return (
        `<div class="qd-acct-card">` +
          `<div class="qd-acct-head">` +
            `<span class="qd-acct-ico ${badgeCls}" aria-hidden="true">${iconSvg}</span>` +
            `<div class="qd-acct-id">` +
              `<span class="qd-acct-name">${esc(acct.label)}</span>` +
              emailHtml +
            `</div>` +
            `<span class="qd-acct-plan ${badgeCls}">${esc(acct.plan || (acct.provider === 'codex' ? 'ChatGPT' : acct.provider === 'claude' ? 'Claude' : 'Google'))}</span>` +
          `</div>` +
          `<div class="qd-win-grid">${tilesHtml}</div>` +
          `<div class="qd-acct-foot"><span>${esc(fmtUpdatedAgo(acct.updatedAt))}</span></div>` +
        `</div>`
      );
    }).join('');
  }

  let renderCount = 0;

  function render() {
    const root = document.getElementById('usageDashboardRoot');
    if (!root) return;
    renderCount++;
    const zh = isZh();
    const u = state.usage || {};
    const lifetime = u.lifetime || u.month || {};
    const today = u.today || {};
    const yesterday = u.yesterday || {};
    const last30 = u.last_30d || u.month || {};
    const accounts = state.quotas || seedQuotasFromMemory();
    const totalWindows = accounts.reduce((acc, a) => acc + (a.windows?.length || 0), 0);

    const streakUnit = zh ? ' 天' : ' days';
    const rangePills = [
      { id: '7d', lbl: '7d' },
      { id: '14d', lbl: '14d' },
      { id: '30d', lbl: '30d' },
      { id: '365d', lbl: zh ? '全年' : '1Y' },
    ];
    const trendTabs = [
      { id: 'daily', lbl: zh ? '日视图' : 'Daily' },
      { id: 'weekly', lbl: zh ? '周视图' : 'Weekly' },
      { id: 'cumulative', lbl: zh ? '累计' : 'Cumulative' },
    ];
    const provTabs = [
      { id: 'all', lbl: zh ? '全部' : 'All' },
      { id: 'antigravity', lbl: 'Antigravity' },
      { id: 'codex', lbl: 'Codex' },
      { id: 'claude', lbl: 'Claude' },
    ];

    const estTurns = Number(lifetime.estimated_turns ?? u.estimated_turns ?? 0);
    const totalTurns = Number(lifetime.turns || 0);
    const hasEstimated = Boolean(lifetime.has_estimated || u.has_estimated || estTurns > 0);
    const usageSourceBadge = hasEstimated
      ? `<span class="qd-est-badge is-estimated" data-usage-source="estimated">${zh ? `含估算 (${estTurns}/${totalTurns || estTurns})` : `Est. (${estTurns}/${totalTurns || estTurns})`}</span>`
      : (totalTurns > 0 ? `<span class="qd-est-badge is-provider" data-usage-source="provider">${zh ? '服务商上报' : 'Provider'}</span>` : '');

    // Updates replace the controls. Keep the active control reachable after a refresh.
    const active = typeof root.contains === 'function' && root.contains(document.activeElement) ? document.activeElement : null;
    const restore = ['data-qd-trend', 'data-qd-prov', 'data-qd-range'].find(key => active?.hasAttribute(key));
    root.innerHTML =
      `<div class="qd-shell">` +
        `<section class="qd-panel qd-token-panel" aria-label="${zh ? 'Token 使用统计' : 'Token Usage Statistics'}">` +
          `<div class="qd-metrics"><div class="qd-kpi-row qd-kpi-5">` +
            `<div class="qd-kpi"><strong>${esc(fmtTokens(lifetime.total_tokens || 0))}</strong><span>${zh ? '累计 Token' : 'Lifetime Tokens'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(fmtTokens(u.peak_daily_tokens || 0))}</strong><span>${zh ? '单日峰值' : 'Peak Daily'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(fmtDuration(u.longest_task_ms || 0))}</strong><span>${zh ? '最长任务' : 'Longest Task'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(String(u.current_streak || 0))}${streakUnit}</strong><span>${zh ? '当前连续' : 'Current Streak'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(String(u.longest_streak || 0))}${streakUnit}</strong><span>${zh ? '最长连续' : 'Longest Streak'}</span></div>` +
          `</div>` +
          `<div class="qd-kpi-row qd-kpi-4">` +
            `<div class="qd-kpi"><strong>${esc(String(lifetime.cache_hit_rate || 0))}% · ${esc(String(lifetime.turns || 0))}${zh ? '次' : ''}</strong><span>${zh ? '缓存命中 / 对话数' : 'Cache Hit / Turns'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(fmtTokensWithUnit(today.total_tokens || 0))}</strong><span>${zh ? '今日用量' : 'Today'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(fmtTokensWithUnit(yesterday.total_tokens || 0))}</strong><span>${zh ? '昨日用量' : 'Yesterday'}</span></div>` +
            `<div class="qd-kpi"><strong>${esc(fmtTokensWithUnit(last30.total_tokens || 0))}</strong><span>${zh ? '近 30 天' : 'Last 30 Days'}</span></div>` +
          `</div>` +
          `</div><div class="qd-mid-bar">` +
            `<span class="qd-mid-info">` +
              `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13"/><path d="M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5A4.8 8 0 0 1 12 8a4.8 8 0 0 1 4.5-5 2.5 2.5 0 0 1 0 5"/></svg>` +
              `<span>${totalWindows > 0
                ? (zh ? `${totalWindows} 个活跃额度窗口已追踪` : `${totalWindows} quota windows tracked`)
                : (zh ? `共记录 ${lifetime.turns || 0} 次本地模型调用` : `${lifetime.turns || 0} local turns recorded`)}</span>` +
              usageSourceBadge +
            `</span>` +
            `<div class="qd-range-pills" role="group" aria-label="${zh ? '时间范围' : 'Time range'}">` +
              rangePills.map(p => `<button type="button" aria-pressed="${state.range === p.id}" class="qd-pill${state.range === p.id ? ' is-on' : ''}" data-qd-range="${p.id}">${p.lbl}</button>`).join('') +
            `</div>` +
          `</div>` +
          `<div class="qd-trend-box">` +
            `<div class="qd-trend-head">` +
              `<span class="qd-trend-title">${zh ? '使用趋势' : 'Usage Trend'}</span>` +
              `<div class="qd-trend-tabs" role="tablist" aria-label="${zh ? '统计视图' : 'Trend view'}">` +
                trendTabs.map(t => `<button type="button" role="tab" aria-selected="${state.trend === t.id}" class="qd-ttab${state.trend === t.id ? ' is-on' : ''}" data-qd-trend="${t.id}">${t.lbl}</button>`).join('') +
              `</div>` +
            `</div>` +
            renderHeatmap(u.daily || []) +
          `</div>` +
        `</section>` +
        `<section class="qd-panel qd-quota-panel" aria-label="${zh ? '账号额度监控' : 'Account Quotas'}">` +
          `<div class="qd-quota-head">` +
            `<div class="qd-prov-tabs" role="tablist" aria-label="${zh ? '额度提供商' : 'Quota provider'}">` +
              provTabs.map(p => `<button type="button" role="tab" aria-selected="${state.provider === p.id}" class="qd-ptab${state.provider === p.id ? ' is-on' : ''}" data-qd-prov="${p.id}">${p.lbl}</button>`).join('') +
            `</div>` +
            `<button type="button" class="btn btn-s qd-refresh-btn" id="qdRefreshBtn" ${state.loadingQuotas ? 'disabled' : ''}>` +
              `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>` +
              `<span>${state.loadingQuotas ? (zh ? '刷新中…' : 'Refreshing…') : (zh ? '刷新额度' : 'Refresh')}</span>` +
            `</button>` +
          `</div>` +
          `<div class="qd-acct-list">${renderQuotaCards(accounts)}</div>` +
        `</section>` +
      `</div>`;

    root.querySelectorAll('[data-qd-range]').forEach(btn => {
      btn.addEventListener('click', () => { state.range = btn.dataset.qdRange; render(); });
    });
    root.querySelectorAll('[data-qd-trend]').forEach(btn => {
      btn.addEventListener('click', () => { state.trend = btn.dataset.qdTrend; render(); });
    });
    root.querySelectorAll('[data-qd-prov]').forEach(btn => {
      btn.addEventListener('click', () => { state.provider = btn.dataset.qdProv; render(); });
    });
    if (typeof setupViewTabs === 'function') root.querySelectorAll('[role="tablist"]').forEach(setupViewTabs);
    if (restore) {
      const match = [...root.querySelectorAll('[' + restore + ']')].find(btn =>
        btn.getAttribute(restore) === active.getAttribute(restore));
      match?.focus({preventScroll: true});
    }
    root.querySelector('#qdRefreshBtn')?.addEventListener('click', () => loadDashboard({ refresh: true }));
    root.querySelector('#qdGoLoginBtn')?.addEventListener('click', () => {
      if (typeof selectSettingsSection === 'function') selectSettingsSection('model');
    });
  }

  let loadInflight = null;
  async function loadDashboard({ refresh = false } = {}) {
    const root = document.getElementById('usageDashboardRoot');
    if (loadInflight) return loadInflight;
    const hadContent = Boolean(root && root.childElementCount > 0);
    state.loadingQuotas = true;
    // Stale-While-Revalidate: keep existing dashboard interactive without wiping or multi-rendering;
    // update refresh button label in place if already mounted.
    if (hadContent) {
      const btn = root.querySelector('#qdRefreshBtn');
      if (btn) {
        const span = btn.querySelector('span');
        if (span) span.textContent = isZh() ? '刷新中…' : 'Refreshing…';
      }
    }
    loadInflight = (async () => {
      try {
        const [usageRes, quotasRes] = await Promise.allSettled([
          fetch('/api/usage').then(r => (r.ok ? r.json() : null)),
          fetch('/api/accounts/quotas' + (refresh ? '?refresh=1' : '')).then(r => (r.ok ? r.json() : null)),
        ]);
        if (usageRes.status === 'fulfilled' && usageRes.value) {
          state.usage = usageRes.value;
        }
        if (quotasRes.status === 'fulfilled' && quotasRes.value && Array.isArray(quotasRes.value.accounts)) {
          state.quotas = quotasRes.value.accounts;
        }
      } catch {} finally {
        state.loadingQuotas = false;
        loadInflight = null;
        // Single batched render per refresh instead of 3-4 redundant DOM rebuilds.
        render();
      }
    })();
    return loadInflight;
  }

  window.ccodeRenderUsageDashboard = loadDashboard;
  window.ccodeUsageDashboardHelpers = {
    fmtTokens, fmtDuration, fmtCountdown, sliceDaily,
    getRenderCount: () => renderCount,
    resetRenderCount: () => { renderCount = 0; },
  };
})();
