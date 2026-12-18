/* Shared DOM, escaping, formatting, and debounce utilities. */
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function $(id) {
  return typeof document !== 'undefined' ? document.getElementById(id) : null;
}

function esc(s) {
  if (s == null) return '';
  return String(s).replace(/[&<>"']/g, ch => ESC_MAP[ch]);
}

function debounce(fn, wait = 200) {
  let timer = 0;
  let lastArgs = null;
  let lastThis = null;
  const run = () => {
    timer = 0;
    const args = lastArgs;
    const ctx = lastThis;
    lastArgs = lastThis = null;
    fn.apply(ctx, args || []);
  };
  const wrapped = function (...args) {
    lastArgs = args;
    lastThis = this;
    if (timer) clearTimeout(timer);
    timer = setTimeout(run, wait);
  };
  wrapped.flush = () => {
    if (!timer) return;
    clearTimeout(timer);
    run();
  };
  wrapped.cancel = () => {
    if (!timer) return;
    clearTimeout(timer);
    timer = 0;
    lastArgs = lastThis = null;
  };
  return wrapped;
}

async function copyText(text) {
  const value = String(text || '');
  if (typeof navigator !== 'undefined' && navigator.clipboard && typeof window !== 'undefined' && window.isSecureContext) {
    await navigator.clipboard.writeText(value);
    return;
  }
  if (typeof document === 'undefined') return;
  const area = document.createElement('textarea');
  area.value = value;
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  document.execCommand('copy');
  area.remove();
}

async function readResponseJson(response) {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text };
  }
}

function fmtRunTime(value) {
  const isZh = (typeof lang === 'undefined' ? 'zh' : lang) === 'zh';
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return isZh ? '刚刚' : 'just now';
  const delta = Date.now() - date.getTime();
  const minute = 60000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (delta < minute) return isZh ? '刚刚' : 'just now';
  if (delta < hour) return Math.floor(delta / minute) + (isZh ? ' 分钟前' : 'm ago');
  if (delta < day) return Math.floor(delta / hour) + (isZh ? ' 小时前' : 'h ago');
  return date.toLocaleDateString(isZh ? 'zh-CN' : 'en-US', { month: 'short', day: 'numeric' });
}

function shortTargetName(raw) {
  const clean = String(raw || '').trim().replace(/[\\/]+$/, '');
  if (!clean) return '';
  const parts = clean.split(/[\\/]/);
  return parts.length > 2 ? parts.slice(-1)[0] : clean;
}

function shortDirPath(raw) {
  const clean = String(raw || '').trim().replace(/[\\/]+$/, '');
  if (!clean) return '';
  const winHomeMatch = clean.match(/^[A-Za-z]:[\\/]Users[\\/][^\\/]+([\\/].*)?$/i);
  if (winHomeMatch) return '~' + (winHomeMatch[1] || '');
  const homeMatch = clean.match(/^\/Users\/[^/]+(\/.*)?$/);
  if (homeMatch) return '~' + (homeMatch[1] || '');
  const tmpMatch = clean.match(/^\/(?:private\/)?var\/folders\/[^/]+\/[^/]+\/T\/([^/]+)(.*)$/);
  if (tmpMatch) return tmpMatch[1] + (tmpMatch[2] || '');
  return clean;
}

globalThis.CCodeUtils = {
  $,
  esc,
  debounce,
  copyText,
  readResponseJson,
  fmtRunTime,
  shortTargetName,
  shortDirPath,
};
