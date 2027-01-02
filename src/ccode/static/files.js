// ---- File Upload & Multimodal Media Pipeline ----
// Single public entry (uploadFile) plus enqueueUploads for batches from the
// picker, drag-drop, native desktop drop, screenshot, or clipboard paste.
let uploadQueue = [];
let uploadPumping = false;
let selectedMediaIds = [];
let uploadingMedia = [];
let ollamaVisionMap = {};
let customVisionEffective = null;
let composerMediaDetail = 'auto';
try {
  const savedDetail = typeof localStorage !== 'undefined' ? localStorage.getItem('ccode.media_detail') : null;
  if (savedDetail && ['low', 'auto', 'high'].includes(savedDetail)) composerMediaDetail = savedDetail;
} catch {}

const OLLAMA_VISION_MODEL_RE = /(?:llava|vision|qwen2\.?5?-?vl|qwen3-?vl|qwen-?vl|minicpm-v|llama3\.2-vision|llama4|gemma3|pixtral|moondream|bakllava|cogvlm|internvl|glm-?4\.?\d*v|kimi-?vl|mistral-small3\.1)/i;

function fmtMediaDuration(sec) {
  const n = Math.max(0, Math.round(Number(sec || 0)));
  if (!n) return '';
  const m = Math.floor(n / 60);
  const s = n % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

function getMediaDetail() {
  return ['low', 'auto', 'high'].includes(composerMediaDetail) ? composerMediaDetail : 'auto';
}

function setMediaDetail(next) {
  if (!['low', 'auto', 'high'].includes(next)) return;
  composerMediaDetail = next;
  try { if (typeof localStorage !== 'undefined') localStorage.setItem('ccode.media_detail', next); } catch {}
  renderComposerMediaTray();
}

function estimateClientImageTokens(width, height, detail) {
  const d = detail || getMediaDetail();
  if (d === 'low') return 85;
  let w = Math.max(1, Number(width || 0));
  let h = Math.max(1, Number(height || 0));
  if (w === 1 && h === 1) return 255;
  const cap = d === 'high' ? 2048 : 1600;
  if (Math.max(w, h) > cap) {
    const s = cap / Math.max(w, h);
    w = Math.max(1, Math.floor(w * s));
    h = Math.max(1, Math.floor(h * s));
  }
  const shortSide = Math.min(w, h);
  if (shortSide > 768) {
    const s = 768 / shortSide;
    w = Math.max(1, Math.floor(w * s));
    h = Math.max(1, Math.floor(h * s));
  }
  const tiles = Math.ceil(w / 512) * Math.ceil(h / 512);
  return 85 + 170 * Math.max(1, tiles);
}

function isCurrentModelVisionCapable() {
  const prov = typeof selectedProvider !== 'undefined' ? String(selectedProvider || 'ollama').toLowerCase() : 'ollama';
  const mod = typeof getModel === 'function' ? String(getModel() || '') : '';
  if (prov === 'gemini' || prov === 'openai' || prov === 'codex' || prov === 'claude') return true;
  if (prov === 'custom') {
    if (typeof customVisionEffective === 'boolean') return customVisionEffective;
    return true;
  }
  if (prov === 'ollama') {
    if (mod && Object.prototype.hasOwnProperty.call(ollamaVisionMap, mod)) return Boolean(ollamaVisionMap[mod]);
    return OLLAMA_VISION_MODEL_RE.test(mod);
  }
  return false;
}

function composerMediaCapabilityInfo(items) {
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const prov = typeof selectedProvider !== 'undefined' ? String(selectedProvider || 'ollama').toLowerCase() : 'ollama';
  const hasVideo = (items || []).some(it => it.kind === 'video');
  const hasAudio = (items || []).some(it => it.kind === 'audio');
  const hasImage = (items || []).some(it => it.kind === 'image');
  const visionOk = isCurrentModelVisionCapable();
  if (hasAudio && !hasImage && !hasVideo) {
    if (prov === 'gemini') {
      return { ok: true, text: zh ? 'Gemini 原生音频理解' : 'Gemini native audio' };
    }
    return {
      ok: false,
      text: zh ? '当前模型不支持原生听音频（切换 Google Gemini API 可直接理解语音）' : 'Native audio requires Google Gemini API',
    };
  }
  if (!visionOk) {
    return {
      ok: false,
      text: zh
        ? '纯文本模型 · 将自动本地 OCR（仍可直接发送，建议切 Gemini / Codex / Claude / 视觉 API）'
        : 'Text-only model · local OCR fallback (switch to Gemini / Codex / Claude / Vision API)',
    };
  }
  if (prov === 'gemini') {
    return {
      ok: true,
      text: hasVideo || hasAudio
        ? (zh ? 'Gemini 原生视频 + 音频理解（>16MB 自动 Files API）' : 'Gemini native video + audio')
        : (zh ? 'Gemini 原生视觉识图' : 'Gemini native vision'),
    };
  }
  if (hasVideo) {
    return {
      ok: true,
      text: zh ? '视频将自动按场景变化 + 时间轴抽帧送入视觉模型' : 'Scene-aware keyframes -> vision model',
    };
  }
  if (prov === 'custom') {
    return {
      ok: true,
      text: zh ? 'API Key 视觉直传 (image_url · 不支持时自动记住并回退 OCR)' : 'API Key vision (image_url · auto OCR fallback)',
    };
  }
  if (prov === 'ollama') {
    return { ok: true, text: zh ? 'Ollama 本地视觉模型直传' : 'Ollama local vision' };
  }
  return {
    ok: true,
    text: zh ? '原生多模态视觉识图' : 'Native multimodal vision',
  };
}

function getComposerMediaItems() {
  const out = [];
  const store = typeof uploadedFiles !== 'undefined' ? uploadedFiles : {};
  const detail = getMediaDetail();
  for (const id of selectedMediaIds) {
    const d = store[id];
    if (!d) continue;
    const kind = fileKind(d);
    if (kind !== 'image' && kind !== 'video' && kind !== 'audio') continue;
    const rawUrl = '/api/files/' + encodeURIComponent(id) + '/raw';
    const needsCompat = Boolean(d.compat_preview) || /\.(heic|heif|tif|tiff|bmp)$/i.test(d.filename || '');
    const compatUrl = needsCompat ? (rawUrl + '?compat=1') : rawUrl;
    const w = Number(d.width || 0);
    const h = Number(d.height || 0);
    out.push({
      file_id: id,
      filename: d.filename || id,
      kind,
      url: rawUrl,
      compat_url: compatUrl,
      thumb_url: kind === 'image' ? (d.thumb_url || ('/api/files/' + encodeURIComponent(id) + '/thumb')) : '',
      poster_url: kind === 'video' ? (d.poster_url || ('/api/files/' + encodeURIComponent(id) + '/poster')) : '',
      duration_s: Number(d.duration_s || 0),
      width: w,
      height: h,
      size: Number(d.size || 0),
      est_tokens: kind === 'image' ? (w && h ? estimateClientImageTokens(w, h, detail) : Number(d.est_tokens || 0)) : 0,
      animated: Boolean(d.animated),
    });
  }
  return out;
}

function addComposerMedia(id) {
  if (!id) return;
  if (!selectedMediaIds.includes(id)) {
    if (selectedMediaIds.length >= 8) selectedMediaIds.shift();
    selectedMediaIds.push(id);
  }
  renderComposerMediaTray();
  if (typeof updateComposerStatus === 'function') updateComposerStatus();
}

function replaceComposerMedia(oldId, newId) {
  if (!oldId || !newId) return;
  const idx = selectedMediaIds.indexOf(oldId);
  if (idx >= 0) {
    selectedMediaIds[idx] = newId;
  } else if (!selectedMediaIds.includes(newId)) {
    selectedMediaIds.push(newId);
  }
  if (typeof selectedFileId !== 'undefined' && selectedFileId === oldId) {
    selectedFileId = newId;
  }
  renderComposerMediaTray();
  if (typeof updateComposerStatus === 'function') updateComposerStatus();
}

function removeComposerMedia(id) {
  selectedMediaIds = selectedMediaIds.filter(x => x !== id);
  if (typeof selectedFileId !== 'undefined' && selectedFileId === id) {
    selectedFileId = selectedMediaIds[selectedMediaIds.length - 1] || null;
  }
  renderComposerMediaTray();
  if (typeof updateComposerStatus === 'function') updateComposerStatus();
}

function clearComposerMedia() {
  const mediaSet = new Set(selectedMediaIds);
  selectedMediaIds = [];
  if (typeof selectedFileId !== 'undefined' && selectedFileId && mediaSet.has(selectedFileId)) {
    clearSelectedFile();
  } else {
    renderComposerMediaTray();
  }
  if (typeof updateComposerStatus === 'function') updateComposerStatus();
}

function syncComposerMediaPlaceholder(items) {
  const inp = typeof $ === 'function' ? $('userInput') : (typeof document !== 'undefined' ? document.getElementById('userInput') : null);
  if (!inp || !inp.dataset) return;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  if (items && items.length) {
    if (inp.dataset.mediaPrevPlaceholder === undefined) {
      inp.dataset.mediaPrevPlaceholder = inp.placeholder || '';
    }
    const hasVideo = items.some(it => it.kind === 'video');
    const hasAudio = items.some(it => it.kind === 'audio');
    const hasImage = items.some(it => it.kind === 'image');
    inp.placeholder = hasAudio && !hasVideo && !hasImage
      ? (zh ? '直接按 Enter 发送音频，或补充提问…' : 'Press Enter to send audio, or add a prompt…')
      : hasVideo
        ? (zh ? '直接按 Enter 发送视频，或补充提问…' : 'Press Enter to send video, or add a prompt…')
        : (zh ? '直接按 Enter 发送图片，或补充提问…' : 'Press Enter to send image, or add a prompt…');
  } else if (inp.dataset.mediaPrevPlaceholder !== undefined) {
    inp.placeholder = inp.dataset.mediaPrevPlaceholder;
    delete inp.dataset.mediaPrevPlaceholder;
  }
}

function renderComposerMediaTray() {
  const tray = typeof $ === 'function' ? $('composerMediaTray') : (typeof document !== 'undefined' ? document.getElementById('composerMediaTray') : null);
  const items = getComposerMediaItems();
  syncComposerMediaPlaceholder(items);
  if (!tray) return;
  if (!items.length && !uploadingMedia.length) {
    tray.hidden = true;
    tray.innerHTML = '';
    return;
  }
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const escFn = typeof esc === 'function' ? esc : (s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])));
  const cap = composerMediaCapabilityInfo(items);
  const detail = getMediaDetail();
  const hasImages = items.some(it => it.kind === 'image');

  const progressHtml = uploadingMedia.map(u => {
    const pct = Math.max(0, Math.min(100, Math.round(Number(u.pct || 0))));
    return `<div class="cm-card is-uploading" title="${escFn(u.name)}">
      <div class="cm-up-inner">
        <span class="cm-up-pct">${pct}%</span>
        <span class="cm-up-name">${escFn(u.name)}</span>
        <span class="cm-up-bar"><i style="width:${pct}%"></i></span>
      </div>
    </div>`;
  }).join('');

  const cardsHtml = items.map(it => {
    const tipParts = [it.filename];
    if (it.width && it.height) tipParts.push(`${it.width}×${it.height}`);
    if (it.duration_s) tipParts.push(fmtMediaDuration(it.duration_s));
    if (it.size && typeof fmtSize === 'function') tipParts.push(fmtSize(it.size));
    if (it.est_tokens) tipParts.push(`≈${it.est_tokens} tok`);
    const tip = escFn(tipParts.join(' · '));
    const fid = escFn(it.file_id);
    if (it.kind === 'video') {
      const durBadge = fmtMediaDuration(it.duration_s) || 'VIDEO';
      return `<div class="cm-card is-video" data-cm-id="${fid}" title="${tip}">
        <button type="button" class="cm-preview-btn" data-cm-video="${escFn(it.url)}" data-cm-cap="${escFn(it.filename)}">
          <img class="cm-thumb" src="${escFn(it.poster_url)}" alt="${escFn(it.filename)}" onerror="this.style.display='none'">
          <span class="cm-play-badge" aria-hidden="true">▶</span>
          <span class="cm-dur-pill">${escFn(durBadge)}</span>
        </button>
        <button type="button" class="cm-remove" data-cm-remove="${fid}" aria-label="${zh ? '移除视频' : 'Remove video'}">&times;</button>
      </div>`;
    }
    if (it.kind === 'audio') {
      const durBadge = fmtMediaDuration(it.duration_s) || 'AUDIO';
      return `<div class="cm-card is-audio" data-cm-id="${fid}" title="${tip}">
        <button type="button" class="cm-preview-btn cm-audio-btn" data-cm-audio="${escFn(it.url)}" data-cm-cap="${escFn(it.filename)}">
          <span class="cm-audio-wave" aria-hidden="true">♪</span>
          <span class="cm-audio-label">${escFn(it.filename)}</span>
          <span class="cm-dur-pill">${escFn(durBadge)}</span>
        </button>
        <button type="button" class="cm-remove" data-cm-remove="${fid}" aria-label="${zh ? '移除音频' : 'Remove audio'}">&times;</button>
      </div>`;
    }
    const thumbSrc = it.thumb_url || it.compat_url || it.url;
    const tokBadge = it.animated ? 'GIF' : (it.est_tokens ? `≈${it.est_tokens}t` : '');
    return `<div class="cm-card is-image" data-cm-id="${fid}" title="${tip}">
      <button type="button" class="cm-preview-btn" data-cm-img="${escFn(it.compat_url || it.url)}" data-cm-raw="${escFn(it.url)}" data-cm-fid="${fid}" data-cm-cap="${escFn(it.filename)}">
        <img class="cm-thumb" src="${escFn(thumbSrc)}" alt="${escFn(it.filename)}" onerror="if(!this.dataset.fb){this.dataset.fb=1;this.src='${escFn(it.compat_url || it.url)}';}">
        ${tokBadge ? `<span class="cm-tok-pill">${escFn(tokBadge)}</span>` : ''}
      </button>
      <button type="button" class="cm-remove" data-cm-remove="${fid}" aria-label="${zh ? '移除图片' : 'Remove image'}">&times;</button>
    </div>`;
  }).join('');

  const detailControls = hasImages
    ? `<div class="cm-detail-seg" role="group" aria-label="${zh ? '图片清晰度' : 'Image detail'}">` +
        [['low', zh ? '低清' : 'Low'], ['auto', zh ? '自动' : 'Auto'], ['high', zh ? '高清' : 'HD']].map(([val, lbl]) =>
          `<button type="button" class="cm-detail-btn${detail === val ? ' is-on' : ''}" data-cm-detail="${val}">${lbl}</button>`
        ).join('') +
      `</div>`
    : '';

  const capRow = items.length
    ? `<div class="cm-meta-row"><div class="cm-cap-hint ${cap.ok ? 'is-ok' : 'is-warn'}" title="${escFn(cap.text)}">${cap.ok ? '✓' : '⚠'} ${escFn(cap.text)}</div>${detailControls}</div>`
    : '';

  tray.innerHTML = `<div class="cm-cards">${cardsHtml}${progressHtml}</div>${capRow}`;
  tray.hidden = false;

  if (!tray.dataset?.bound && typeof tray.addEventListener === 'function') {
    if (tray.dataset) tray.dataset.bound = '1';
    tray.addEventListener('click', (e) => {
      const detBtn = e.target.closest('[data-cm-detail]');
      if (detBtn) {
        e.preventDefault();
        e.stopPropagation();
        setMediaDetail(detBtn.dataset.cmDetail);
        return;
      }
      const rm = e.target.closest('[data-cm-remove]');
      if (rm) {
        e.preventDefault();
        e.stopPropagation();
        removeComposerMedia(rm.dataset.cmRemove);
        return;
      }
      const imgBtn = e.target.closest('[data-cm-img]');
      if (imgBtn) {
        const allImgBtns = Array.from(tray.querySelectorAll('[data-cm-img]'));
        const gallery = allImgBtns.map(b => ({
          src: b.dataset.cmImg,
          rawSrc: b.dataset.cmRaw || b.dataset.cmImg,
          caption: b.dataset.cmCap || '',
          composerFileId: b.dataset.cmFid || '',
        }));
        const startIdx = Math.max(0, allImgBtns.indexOf(imgBtn));
        openImageLightbox(imgBtn.dataset.cmImg, imgBtn.dataset.cmCap || '', {
          items: gallery,
          index: startIdx,
          composerFileId: imgBtn.dataset.cmFid || '',
        });
        return;
      }
      const vidBtn = e.target.closest('[data-cm-video]');
      if (vidBtn) {
        openVideoLightbox(vidBtn.dataset.cmVideo, vidBtn.dataset.cmCap || '');
        return;
      }
      const audBtn = e.target.closest('[data-cm-audio]');
      if (audBtn) {
        openAudioLightbox(audBtn.dataset.cmAudio, audBtn.dataset.cmCap || '');
      }
    });
  }
  const chip = typeof $ === 'function' ? $('fileChip') : null;
  if (chip && typeof selectedFileId !== 'undefined' && selectedMediaIds.includes(selectedFileId)) {
    chip.style.display = 'none';
  }
}

async function reattachMediaToComposer(fileId) {
  if (!fileId) return false;
  if (!uploadedFiles[fileId] && typeof loadFiles === 'function') {
    await loadFiles();
  }
  const d = uploadedFiles[fileId];
  if (!d) {
    if (typeof toast === 'function') toast((typeof lang === 'undefined' || lang === 'zh') ? '原附件已不存在或被清理' : 'Attachment no longer exists', 'err');
    return false;
  }
  selectFile(fileId);
  addComposerMedia(fileId);
  const inp = typeof $ === 'function' ? $('userInput') : null;
  if (inp && typeof inp.focus === 'function') inp.focus();
  if (typeof toast === 'function') {
    toast(((typeof lang === 'undefined' || lang === 'zh') ? '已重新引用到输入框：' : 'Re-attached to composer: ') + (d.filename || fileId), 'ok');
  }
  return true;
}

async function convertPdfToVisualPages(fileId) {
  if (!fileId) return;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const btn = typeof $ === 'function' ? $('pdfVisualBtn') : null;
  if (btn) { btn.disabled = true; btn.textContent = zh ? '渲染中…' : 'Rendering…'; }
  try {
    const r = await fetch('/api/files/' + encodeURIComponent(fileId) + '/pdf-visual', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ start_page: 0, max_pages: 4, dpi: 160 }),
    });
    const d = await readResponseJson(r);
    if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
    const pages = Array.isArray(d.pages) ? d.pages : [];
    for (const p of pages) {
      handleUploadedFile(p, { source: 'pdf_visual', quietToast: true });
    }
    if (typeof toast === 'function') {
      toast(zh ? `已将 PDF 前 ${pages.length} 页转为视觉图片并加入输入框` : `Rendered ${pages.length} PDF pages into composer`, 'ok');
    }
  } catch (err) {
    if (typeof toast === 'function') toast((zh ? 'PDF 视觉渲染失败：' : 'PDF render failed: ') + (err?.message || ''), 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = zh ? '转视觉页' : 'To Vision'; }
  }
}

globalThis.ccodeRenderComposerMediaTray = renderComposerMediaTray;
globalThis.ccodeGetComposerMediaItems = getComposerMediaItems;
globalThis.ccodeClearComposerMedia = clearComposerMedia;
globalThis.ccodeIsVisionCapable = isCurrentModelVisionCapable;
globalThis.ccodeGetMediaDetail = getMediaDetail;
globalThis.ccodeSetMediaDetail = setMediaDetail;
globalThis.ccodeSetOllamaVisionMap = function(map) { ollamaVisionMap = map && typeof map === 'object' ? { ...map } : {}; };
globalThis.ccodeSetCustomVisionEffective = function(v) { customVisionEffective = typeof v === 'boolean' ? v : null; };
globalThis.ccodeReattachMedia = reattachMediaToComposer;
globalThis.ccodeConvertPdfToVisual = convertPdfToVisualPages;

function clipboardName(file) {
  if (file.name) return file.name;
  const ext = (file.type || '').split('/')[1] || 'bin';
  return 'clipboard-' + Date.now() + '.' + ext;
}

function showLargePasteUndoToast(name, chars, lines, rawText) {
  const container = typeof document !== 'undefined' ? document.getElementById('toastContainer') : null;
  const label = (typeof lang === 'undefined' || lang === 'zh')
    ? `已将超长文本（${chars.toLocaleString()} 字 · ${lines} 行）转为附件 ${name}`
    : `Converted large paste (${chars.toLocaleString()} chars · ${lines} lines) to ${name}`;
  if (!container) {
    if (typeof toast === 'function') toast(label, 'ok');
    return;
  }
  const el = document.createElement('div');
  el.className = 'toast ok toast-with-action';
  const msg = document.createElement('span');
  msg.textContent = label;
  const undo = document.createElement('button');
  undo.type = 'button';
  undo.className = 'toast-act-btn';
  undo.textContent = (typeof lang === 'undefined' || lang === 'zh') ? '改为纯文本粘贴' : 'Paste as text';
  undo.addEventListener('click', () => {
    const inp = document.getElementById('userInput');
    if (inp) {
      const start = inp.selectionStart ?? inp.value.length;
      const end = inp.selectionEnd ?? inp.value.length;
      inp.value = inp.value.slice(0, start) + rawText + inp.value.slice(end);
      if (typeof autosizeComposer === 'function') autosizeComposer();
      if (typeof updateComposerStatus === 'function') updateComposerStatus();
      inp.focus();
    }
    el.remove();
  });
  el.append(msg, undo);
  container.appendChild(el);
  setTimeout(() => { if (el.isConnected) el.remove(); }, 7000);
}

function pasteComposerAttachments(event) {
  const data = event.clipboardData;
  if (!data) return;
  const files = data.files?.length ? Array.from(data.files) :
    Array.from(data.items || []).filter(item => item.kind === 'file')
      .map(item => item.getAsFile()).filter(Boolean);
  if (files.length) {
    if (!data.getData('text/plain')) event.preventDefault();
    enqueueUploads(files);
    return;
  }
  if (typeof File === 'function') {
    const plain = String(data.getData?.('text/plain') || '');
    const lineCount = plain ? plain.split(/\r?\n/).length : 0;
    if (plain.length >= 8000 || lineCount >= 120) {
      event.preventDefault();
      const d = new Date();
      const pad = n => String(n).padStart(2, '0');
      const name = `pasted-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}.txt`;
      const file = new File([plain], name, { type: 'text/plain;charset=utf-8' });
      enqueueUploads([file]);
      showLargePasteUndoToast(name, plain.length, lineCount, plain);
    }
  }
}

function enqueueUploads(fileList) {
  if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
  const arr = [];
  for (const file of fileList || []) {
    if (!file) continue;
    if (file.size > 50 * 1024 * 1024) {
      const name = clipboardName(file);
      toast(lang === 'zh' ? name + ' 超过 50 MiB 附件上限' : name + ' exceeds the 50 MiB attachment limit', 'err');
      continue;
    }
    arr.push(file);
  }
  if (!arr.length) return;
  ensureConversationId();
  uploadQueue.push(...arr);
  if (!uploadPumping) pumpUploadQueue();
}

async function pumpUploadQueue() {
  uploadPumping = true;
  try {
    while (uploadQueue.length) {
      try {
        await uploadOne(uploadQueue.shift());
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || (lang === 'zh' ? '文件上传失败' : 'Upload failed'), 'err');
      }
    }
  } finally {
    uploadPumping = false;
    updateComposerStatus();
  }
}

async function uploadFile(file) {
  enqueueUploads([file]);
}

function handleUploadedFile(payload, opts = {}) {
  let d = payload;
  if (typeof d === 'string') {
    try { d = JSON.parse(d); } catch { d = null; }
  }
  if (!d || typeof d !== 'object' || !d.file_id) {
    if (typeof loadFiles === 'function') void loadFiles();
    return false;
  }
  if (opts.expectedCid && typeof conversationId !== 'undefined' && conversationId && conversationId !== opts.expectedCid) {
    if (typeof loadFiles === 'function') void loadFiles();
    return false;
  }
  if (typeof ensureConversationId === 'function') ensureConversationId();
  addFileToList(d);
  if (typeof persistThreadSnapshot === 'function') persistThreadSnapshot();
  const kind = fileKind(d);
  const source = String(opts.source || 'web');
  const isZh = typeof lang === 'undefined' || lang === 'zh';
  const fileLabel = d.filename || d.file_id;
  if (kind === 'image' || kind === 'video' || kind === 'audio') {
    if (opts.replaceFileId) {
      replaceComposerMedia(opts.replaceFileId, d.file_id);
    } else {
      addComposerMedia(d.file_id);
    }
    if (typeof appendRunLog === 'function') {
      appendRunLog('file_upload', fileLabel + '  ·  ' + (d.file_type || kind) + '  ·  ' + fmtSize(d.size || 0), 'result');
    }
    if (!opts.quietToast && typeof toast === 'function') {
      const mediaMsg = source === 'screenshot'
        ? (isZh ? `已添加截屏 ${fileLabel} 到输入框，直接按 Enter 即可发送` : `Attached screenshot ${fileLabel} to composer`)
        : kind === 'video'
          ? (isZh ? `已添加视频 ${fileLabel} 到输入框，直接按 Enter 即可发送` : `Attached video ${fileLabel} to composer`)
          : kind === 'audio'
            ? (isZh ? `已添加音频 ${fileLabel} 到输入框，直接按 Enter 即可发送` : `Attached audio ${fileLabel} to composer`)
            : (isZh ? `已添加图片 ${fileLabel} 到输入框，直接按 Enter 即可发送` : `Attached image ${fileLabel} to composer`);
      toast(mediaMsg, 'ok');
    }
    const inp = typeof $ === 'function' ? $('userInput') : null;
    if (inp && typeof inp.focus === 'function') inp.focus();
    if (typeof updateComposerStatus === 'function') updateComposerStatus();
    return true;
  }
  if (source === 'web') {
    if (typeof addChat === 'function') {
      addChat('user', fileLabel);
      const fileHint = window.ccodeOffice?.supports(d)
        ? (isZh ? '已自动关联当前对话，直接提问即可读取文档内容（默认最高提取 96,000 字符）；也可点击附件旁的「预览」分页面查看。' : 'Attached to this chat. Ask directly to read the document (up to 96,000 chars), or click Preview.')
        : (isZh ? '可分析文件内容或提取字符串。' : 'Content analysis and string extraction are available.');
      addChat('agent', (isZh ? '收到 **' : 'Received **') + fileLabel + '** (' + (d.file_type || 'file') + ', ' + fmtSize(d.size || 0) + ')。' + fileHint);
    }
  } else {
    const inp = typeof $ === 'function' ? $('userInput') : null;
    if (inp && typeof inp.focus === 'function') inp.focus();
  }
  if (typeof appendRunLog === 'function') {
    appendRunLog('file_upload', fileLabel + '  ·  ' + (d.file_type || 'file') + '  ·  ' + fmtSize(d.size || 0), 'result');
  }
  if (!opts.quietToast && typeof toast === 'function') toast((typeof t === 'function' ? t('file_uploaded') : '文件已上传: ') + fileLabel, 'ok');
  if (typeof updateComposerStatus === 'function') updateComposerStatus();
  return true;
}

globalThis.ccodeHandleUploadedFile = handleUploadedFile;
globalThis.ccodeOnNativeUpload = handleUploadedFile;

function postUploadWithProgress(fd, onProgress) {
  if (typeof XMLHttpRequest !== 'function') {
    return fetch('/api/upload', { method: 'POST', body: fd }).then(async r => {
      const d = await readResponseJson(r);
      if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
      return d;
    });
  }
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload', true);
    if (xhr.upload && typeof onProgress === 'function') {
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && ev.total > 0) {
          onProgress(Math.min(99, Math.round((ev.loaded / ev.total) * 100)));
        }
      };
    }
    xhr.onload = () => {
      let d = {};
      try { d = JSON.parse(xhr.responseText || '{}'); } catch {}
      if (xhr.status >= 200 && xhr.status < 300) resolve(d);
      else reject(new Error(d.detail || ('HTTP ' + xhr.status)));
    };
    xhr.onerror = () => reject(new Error('Network error'));
    xhr.send(fd);
  });
}

async function uploadOne(file) {
  const named = file.name ? file : new File([file], clipboardName(file), { type: file.type });
  const pendingEl = addPendingFileItem(named);
  const guessKind = fileKind({ filename: named.name, file_type: named.type || '' });
  const isMedia = guessKind === 'image' || guessKind === 'video' || guessKind === 'audio';
  let upSlot = null;
  if (isMedia) {
    upSlot = { id: 'up_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6), name: named.name, pct: 4 };
    uploadingMedia.push(upSlot);
    renderComposerMediaTray();
  }
  const fd = new FormData();
  fd.append('file', named);
  try {
    const d = await postUploadWithProgress(fd, (pct) => {
      if (upSlot) {
        upSlot.pct = pct;
        renderComposerMediaTray();
      }
    });
    if (upSlot) {
      uploadingMedia = uploadingMedia.filter(x => x !== upSlot);
    }
    if (pendingEl.parentNode) pendingEl.remove();
    handleUploadedFile(d, { source: 'web' });
  } catch (e) {
    if (upSlot) {
      uploadingMedia = uploadingMedia.filter(x => x !== upSlot);
      renderComposerMediaTray();
    }
    if (pendingEl.parentNode) {
      pendingEl.classList.add('is-error');
      const meta = pendingEl.querySelector('.fi-meta');
      if (meta) meta.textContent = lang === 'zh' ? '上传失败' : 'Upload failed';
      setTimeout(() => { if (pendingEl.parentNode) pendingEl.remove(); }, 2400);
    }
    toast(t('upload_failed') + ': ' + named.name + ' · ' + e.message, 'err');
  }
}

// Skeleton row shown while the bytes are still going up.
function addPendingFileItem(file) {
  const listEl = $('fileList');
  const el = document.createElement('div');
  el.className = 'file-item is-pending';
  el.innerHTML = '<span class="fi-thumb fi-glyph" data-kind="binary">···</span>' +
    '<span class="fi-body"><span class="fn">' + esc(file.name) + '</span>' +
    '<span class="fi-meta">' + (lang === 'zh' ? '上传中…' : 'Uploading…') + '</span></span>' +
    '<span class="fs">' + fmtSize(file.size || 0) + '</span>';
  if (listEl) {
    listEl.appendChild(el);
    updateRightbarCounts();
  }
  return el;
}

// Coarse kind used for the glyph / thumbnail decision.
function fileKind(d) {
  const name = String((d && d.filename) || '').toLowerCase();
  const type = String((d && d.file_type) || '').toLowerCase();
  const mk = String((d && d.media_kind) || '').toLowerCase();
  if (mk === 'image' || type.includes('image') || /\.(png|jpe?g|gif|webp|bmp|svg|heic|heif|avif|ico|tiff?)$/.test(name)) return 'image';
  if (mk === 'video' || type.includes('video') || /\.(mp4|mov|webm|mkv|avi|m4v|flv|wmv)$/.test(name)) return 'video';
  if (mk === 'audio' || type.includes('audio') || /\.(mp3|wav|m4a|ogg|flac|aac|opus)$/.test(name)) return 'audio';
  if (name.endsWith('.http') || name.endsWith('.req') || name.includes('burp') || type.includes('http')) return 'http';
  if (/\.(zip|tar|gz|tgz|7z|rar|jar)$/.test(name) || type.includes('zip') || type.includes('archive') || type.includes('compress')) return 'archive';
  if (/\.(pdf|docx?|xlsx?|pptx?|txt|md|json|xml|ya?ml|csv|log|html?|js|py|css)$/.test(name) || type.includes('text') || type.includes('pdf')) return 'doc';
  return 'binary';
}

const FI_GLYPH_LABEL = { image: 'IMG', video: 'VID', audio: 'AUD', http: 'HTTP', archive: 'ZIP', doc: 'DOC', binary: 'BIN' };

function isBurpLikeFile(d) {
  const name = String((d && d.filename) || '').toLowerCase();
  const type = String((d && d.file_type) || '').toLowerCase();
  return name.endsWith('.http') || name.endsWith('.req') || name.includes('burp') || type.includes('http');
}

function addFileToList(d) {
  const alreadyListed = !!uploadedFiles[d.file_id];
  uploadedFiles[d.file_id] = d;
  if (!alreadyListed) $('fileList')?.appendChild(createFileRow(d));
  updateRightbarCounts();
  selectFile(d.file_id);
}

function createFileRow(d) {
  const kind = fileKind(d);
  const estimate = /\.(txt|md|json|xml|ya?ml|csv|log|html?|js|ts|py|css|go|rs|swift)$/i.test(d.filename) && d.size > 0
    ? ' · ≈' + Math.ceil(d.size / 3).toLocaleString() + ' tokens' : '';
  const el = document.createElement('div');
  el.className = 'file-item fi-' + kind;
  if (isBurpLikeFile(d)) el.classList.add('is-http');
  el.id = 'source-file-' + d.file_id;
  el.dataset.fileId = d.file_id;
  const imgThumb = d.thumb_url || ('/api/files/' + encodeURIComponent(d.file_id) + '/thumb');
  const thumb = kind === 'image'
    ? '<span class="fi-thumb fi-image"><span class="fi-glyph" data-kind="image">' + FI_GLYPH_LABEL.image + '</span><img src="' + esc(imgThumb) + '" alt="" loading="lazy" onerror="this.remove()"></span>'
    : kind === 'video'
      ? '<span class="fi-thumb fi-image fi-video"><span class="fi-glyph" data-kind="video">' + FI_GLYPH_LABEL.video + '</span><img src="' + esc(d.poster_url || ('/api/files/' + d.file_id + '/poster')) + '" alt="" loading="lazy" onerror="this.remove()"></span>'
      : '<span class="fi-thumb fi-glyph" data-kind="' + kind + '">' + (FI_GLYPH_LABEL[kind] || 'BIN') + '</span>';
  el.innerHTML = thumb +
    '<span class="fi-body"><span class="fn">' + esc(d.filename) + (isBurpLikeFile(d) ? '<em>HTTP</em>' : '') + '</span>' +
    '<span class="fi-meta">' + esc(d.file_type || '') + ' · ' + esc(fmtRunTime(d.uploaded_at)) + estimate + '</span></span>' +
    '<span class="fs">' + fmtSize(d.size) + '</span><span class="fd" data-action="del">&times;</span>';
  el.addEventListener('click', function(e) {
    if (e.target.dataset.action === 'del') { removeFile(d.file_id); return; }
    selectFile(d.file_id);
    if (window.ccodeOffice?.supports(d)) window.ccodeOffice.open(d);
    else window.CcodeArtifacts?.previewSource(uploadedFiles[d.file_id]);
  });
  return el;
}

async function loadFiles() {
  try {
    const r = await fetch('/api/files');
    if (!r.ok) return;
    const d = await r.json();
    const list = $('fileList');
    const rows = document.createDocumentFragment();
    (d.files || []).forEach(function(f) {
      if (uploadedFiles[f.id]) return;
      uploadedFiles[f.id] = {
        file_id: f.id, filename: f.filename, size: f.size,
        file_type: f.file_type, uploaded_at: f.uploaded_at,
        md5: f.md5, sha256: f.sha256,
        media_kind: f.media_kind || '', poster_url: f.poster_url || '',
        thumb_url: f.thumb_url || '', compat_preview: Boolean(f.compat_preview),
      };
      if (list) rows.appendChild(createFileRow(uploadedFiles[f.id]));
    });
    if (rows.childElementCount) list.appendChild(rows);
    if (selectedFileId && uploadedFiles[selectedFileId]) selectFile(selectedFileId);
    else if (selectedFileId) {
      clearSelectedFile();
      persistThreadSnapshot();
    }
    updateRightbarCounts();
  } catch (e) {}
}

function clearSelectedFile() {
  globalThis.ccodeOffice?.reset();
  if (selectedFileId) $('source-file-' + selectedFileId)?.classList.remove('on');
  selectedFileId = null;
  selectedMediaIds = [];
  renderComposerMediaTray();
  const thumb = $('fileChipThumb');
  if (thumb) { thumb.hidden = true; thumb.removeAttribute('src'); }
  for (const id of ['fileChip', 'fileActions']) if ($(id)) $(id).style.display = 'none';
  if ($('pdfVisualBtn')) $('pdfVisualBtn').hidden = true;
}

function ensureLightboxOverlay() {
  let ov = document.getElementById('imgLightbox');
  if (!ov) {
    ov = document.createElement('div');
    ov.id = 'imgLightbox';
    ov.className = 'img-lightbox';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-modal', 'true');
    ov.addEventListener('click', e => {
      if (e.target === ov || e.target.closest('.img-lightbox-close')) {
        ov.querySelector('video')?.pause?.();
        ov.querySelector('audio')?.pause?.();
        ov.hidden = true;
      }
    });
    document.addEventListener('keydown', e => {
      if (!ov || ov.hidden) return;
      if (e.key === 'Escape') {
        e.stopPropagation();
        ov.querySelector('video')?.pause?.();
        ov.querySelector('audio')?.pause?.();
        ov.hidden = true;
      } else if (e.key === 'ArrowLeft' && typeof ov._nav === 'function') {
        e.preventDefault();
        ov._nav(-1);
      } else if (e.key === 'ArrowRight' && typeof ov._nav === 'function') {
        e.preventDefault();
        ov._nav(1);
      }
    });
    document.body.appendChild(ov);
  }
  ov._nav = null;
  return ov;
}

function openVideoLightbox(src, caption) {
  if (!src || typeof document === 'undefined') return;
  const ov = ensureLightboxOverlay();
  ov.innerHTML =
    '<div class="img-lightbox-card video-lightbox-card">' +
      '<div class="img-lightbox-head"><span>' + esc(caption || '') + '</span><button type="button" class="img-lightbox-close" aria-label="关闭">&times;</button></div>' +
      '<video controls autoplay playsinline src="' + esc(src) + '"></video>' +
    '</div>';
  ov.hidden = false;
}
globalThis.ccodeOpenVideoLightbox = openVideoLightbox;

function openAudioLightbox(src, caption) {
  if (!src || typeof document === 'undefined') return;
  const ov = ensureLightboxOverlay();
  ov.innerHTML =
    '<div class="img-lightbox-card audio-lightbox-card">' +
      '<div class="img-lightbox-head"><span>♪ ' + esc(caption || '') + '</span><button type="button" class="img-lightbox-close" aria-label="关闭">&times;</button></div>' +
      '<div class="audio-lightbox-body"><audio controls autoplay src="' + esc(src) + '"></audio></div>' +
    '</div>';
  ov.hidden = false;
}
globalThis.ccodeOpenAudioLightbox = openAudioLightbox;

function openImageLightbox(src, caption, opts = {}) {
  if (!src || typeof document === 'undefined') return;
  const ov = ensureLightboxOverlay();
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const items = Array.isArray(opts.items) && opts.items.length
    ? opts.items
    : [{ src, rawSrc: opts.rawSrc || src, caption: caption || '', composerFileId: opts.composerFileId || '' }];
  let idx = Math.max(0, Math.min(Number(opts.index || 0), items.length - 1));
  let zoom = 1;
  let rotation = 0;
  let annotating = false;
  let tool = 'rect'; // rect | arrow | mosaic
  let ops = [];

  function drawOverlay(canvas, imgEl) {
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(imgEl, 0, 0, canvas.width, canvas.height);
    for (const op of ops) {
      const x1 = op.x1 * canvas.width, y1 = op.y1 * canvas.height;
      const x2 = op.x2 * canvas.width, y2 = op.y2 * canvas.height;
      if (op.tool === 'mosaic') {
        const rx = Math.max(0, Math.min(x1, x2)), ry = Math.max(0, Math.min(y1, y2));
        const rw = Math.max(8, Math.abs(x2 - x1)), rh = Math.max(8, Math.abs(y2 - y1));
        const block = Math.max(10, Math.round(Math.min(canvas.width, canvas.height) / 36));
        const imgData = ctx.getImageData(rx, ry, Math.min(rw, canvas.width - rx), Math.min(rh, canvas.height - ry));
        const d = imgData.data;
        const w = imgData.width, h = imgData.height;
        for (let by = 0; by < h; by += block) {
          for (let bx = 0; bx < w; bx += block) {
            const p = (by * w + bx) * 4;
            const r = d[p], g = d[p + 1], b = d[p + 2];
            ctx.fillStyle = `rgb(${r},${g},${b})`;
            ctx.fillRect(rx + bx, ry + by, Math.min(block, w - bx), Math.min(block, h - by));
          }
        }
      } else if (op.tool === 'rect') {
        ctx.strokeStyle = '#ef4444';
        ctx.lineWidth = Math.max(3, Math.round(canvas.width / 260));
        ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1));
      } else if (op.tool === 'arrow') {
        const lw = Math.max(3, Math.round(canvas.width / 260));
        ctx.strokeStyle = '#ef4444';
        ctx.fillStyle = '#ef4444';
        ctx.lineWidth = lw;
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
        const ang = Math.atan2(y2 - y1, x2 - x1);
        const head = lw * 4.5;
        ctx.beginPath();
        ctx.moveTo(x2, y2);
        ctx.lineTo(x2 - head * Math.cos(ang - Math.PI / 6), y2 - head * Math.sin(ang - Math.PI / 6));
        ctx.lineTo(x2 - head * Math.cos(ang + Math.PI / 6), y2 - head * Math.sin(ang + Math.PI / 6));
        ctx.closePath();
        ctx.fill();
      }
    }
  }

  function renderSlide() {
    const cur = items[idx] || items[0];
    const multi = items.length > 1;
    const counter = multi ? `<span class="lb-counter">${idx + 1} / ${items.length}</span>` : '';
    const navBtns = multi
      ? `<button type="button" class="lb-nav lb-prev" aria-label="${zh ? '上一张' : 'Previous'}">‹</button>` +
        `<button type="button" class="lb-nav lb-next" aria-label="${zh ? '下一张' : 'Next'}">›</button>`
      : '';
    const annotateBar = annotating
      ? `<div class="lb-anno-bar">
          <button type="button" class="lb-btn${tool === 'rect' ? ' is-on' : ''}" data-lb-tool="rect">${zh ? '红框' : 'Box'}</button>
          <button type="button" class="lb-btn${tool === 'arrow' ? ' is-on' : ''}" data-lb-tool="arrow">${zh ? '箭头' : 'Arrow'}</button>
          <button type="button" class="lb-btn${tool === 'mosaic' ? ' is-on' : ''}" data-lb-tool="mosaic">${zh ? '马赛克' : 'Blur'}</button>
          <button type="button" class="lb-btn" data-lb-undo="1">${zh ? '撤销' : 'Undo'}</button>
          <button type="button" class="lb-btn is-primary" data-lb-save-anno="1">${cur.composerFileId ? (zh ? '保存并替换待发图' : 'Save & Replace') : (zh ? '保存并加入输入框' : 'Save to Composer')}</button>
          <button type="button" class="lb-btn" data-lb-cancel-anno="1">${zh ? '取消' : 'Cancel'}</button>
        </div>`
      : '';

    ov.innerHTML =
      `<div class="img-lightbox-card">
        <div class="img-lightbox-head">
          <div class="lb-title-wrap"><span class="lb-cap">${esc(cur.caption || '')}</span>${counter}</div>
          <div class="lb-toolbar">
            <button type="button" class="lb-btn" data-lb-zoom="-0.25" title="${zh ? '缩小' : 'Zoom out'}">−</button>
            <button type="button" class="lb-btn" data-lb-zoom="reset" title="${zh ? '重置缩放' : 'Reset zoom'}">${Math.round(zoom * 100)}%</button>
            <button type="button" class="lb-btn" data-lb-zoom="0.25" title="${zh ? '放大' : 'Zoom in'}">+</button>
            <button type="button" class="lb-btn" data-lb-rotate="-90" title="${zh ? '逆时针旋转 90°' : 'Rotate left (-90°)'}">↺</button>
            <button type="button" class="lb-btn" data-lb-rotate="reset" title="${zh ? '重置旋转 0°' : 'Reset rotation (0°)'}">${rotation}°</button>
            <button type="button" class="lb-btn" data-lb-rotate="90" title="${zh ? '顺时针旋转 90°' : 'Rotate right (+90°)'}">↻</button>
            <button type="button" class="lb-btn${annotating ? ' is-on' : ''}" data-lb-annotate="1">${zh ? '标注' : 'Annotate'}</button>
            <button type="button" class="lb-btn" data-lb-copy="1">${zh ? '复制' : 'Copy'}</button>
            <a class="lb-btn" href="${esc(cur.rawSrc || cur.src)}" download="${esc(cur.caption || 'image.png')}">${zh ? '下载' : 'Download'}</a>
            <button type="button" class="img-lightbox-close" aria-label="${zh ? '关闭' : 'Close'}">&times;</button>
          </div>
        </div>
        ${annotateBar}
        <div class="lb-stage">
          ${navBtns}
          <img class="lb-img" src="${esc(cur.src)}" alt="${esc(cur.caption || '')}" style="transform:scale(${zoom}) rotate(${rotation}deg)"${annotating ? ' hidden' : ''}>
          ${annotating ? '<canvas class="lb-anno-canvas"></canvas>' : ''}
        </div>
      </div>`;

    const imgEl = ov.querySelector('.lb-img');
    const stage = ov.querySelector('.lb-stage');
    const applyLbTransform = () => {
      if (imgEl) imgEl.style.transform = `scale(${zoom}) rotate(${rotation}deg)`;
      const resetBtn = ov.querySelector('[data-lb-zoom="reset"]');
      if (resetBtn) resetBtn.textContent = `${Math.round(zoom * 100)}%`;
      const rotResetBtn = ov.querySelector('[data-lb-rotate="reset"]');
      if (rotResetBtn) rotResetBtn.textContent = `${rotation}°`;
    };
    if (stage && !annotating) {
      stage.addEventListener('wheel', (we) => {
        we.preventDefault();
        zoom = Math.max(0.5, Math.min(3.0, zoom + (we.deltaY < 0 ? 0.15 : -0.15)));
        applyLbTransform();
      }, { passive: false });
    }

    if (annotating) {
      const canvas = ov.querySelector('.lb-anno-canvas');
      const setupCanvas = () => {
        if (!canvas || !imgEl || !imgEl.naturalWidth) return;
        const maxW = 1400;
        const scale = Math.min(1, maxW / Math.max(imgEl.naturalWidth, imgEl.naturalHeight));
        canvas.width = Math.max(1, Math.round(imgEl.naturalWidth * scale));
        canvas.height = Math.max(1, Math.round(imgEl.naturalHeight * scale));
        drawOverlay(canvas, imgEl);
      };
      if (imgEl && imgEl.complete && imgEl.naturalWidth) setupCanvas();
      else if (imgEl) imgEl.addEventListener('load', setupCanvas, { once: true });

      if (canvas) {
        let drawing = null;
        const pt = (ev) => {
          const rect = canvas.getBoundingClientRect();
          return {
            x: Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width))),
            y: Math.max(0, Math.min(1, (ev.clientY - rect.top) / Math.max(1, rect.height))),
          };
        };
        canvas.addEventListener('pointerdown', (ev) => {
          const p = pt(ev);
          drawing = { tool, x1: p.x, y1: p.y, x2: p.x, y2: p.y };
          ops.push(drawing);
          canvas.setPointerCapture?.(ev.pointerId);
        });
        canvas.addEventListener('pointermove', (ev) => {
          if (!drawing) return;
          const p = pt(ev);
          drawing.x2 = p.x;
          drawing.y2 = p.y;
          drawOverlay(canvas, imgEl);
        });
        const endDraw = () => { drawing = null; };
        canvas.addEventListener('pointerup', endDraw);
        canvas.addEventListener('pointercancel', endDraw);
      }
    }

    ov.querySelector('.lb-prev')?.addEventListener('click', () => ov._nav(-1));
    ov.querySelector('.lb-next')?.addEventListener('click', () => ov._nav(1));
    ov.querySelectorAll('[data-lb-zoom]').forEach(btn => {
      btn.addEventListener('click', () => {
        const v = btn.dataset.lbZoom;
        zoom = v === 'reset' ? 1 : Math.max(0.5, Math.min(3.0, zoom + Number(v)));
        applyLbTransform();
      });
    });
    ov.querySelectorAll('[data-lb-rotate]').forEach(btn => {
      btn.addEventListener('click', () => {
        const v = btn.dataset.lbRotate;
        rotation = v === 'reset' ? 0 : ((rotation + Number(v)) % 360 + 360) % 360;
        applyLbTransform();
      });
    });
    ov.querySelector('[data-lb-annotate]')?.addEventListener('click', () => {
      annotating = !annotating;
      zoom = 1;
      rotation = 0;
      ops = [];
      renderSlide();
    });
    ov.querySelectorAll('[data-lb-tool]').forEach(btn => {
      btn.addEventListener('click', () => {
        tool = btn.dataset.lbTool || 'rect';
        ov.querySelectorAll('[data-lb-tool]').forEach(b => b.classList.toggle('is-on', b === btn));
      });
    });
    ov.querySelector('[data-lb-undo]')?.addEventListener('click', () => {
      ops.pop();
      const canvas = ov.querySelector('.lb-anno-canvas');
      if (canvas && imgEl) drawOverlay(canvas, imgEl);
    });
    ov.querySelector('[data-lb-cancel-anno]')?.addEventListener('click', () => {
      annotating = false;
      ops = [];
      renderSlide();
    });
    ov.querySelector('[data-lb-save-anno]')?.addEventListener('click', async (ev) => {
      const canvas = ov.querySelector('.lb-anno-canvas');
      if (!canvas) return;
      const saveBtn = ev.currentTarget;
      saveBtn.disabled = true;
      try {
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error('Canvas export failed');
        const stem = String(cur.caption || 'image').replace(/\.[^.]+$/, '');
        const fd = new FormData();
        fd.append('file', new File([blob], `${stem}-annotated.png`, { type: 'image/png' }));
        const saved = await postUploadWithProgress(fd);
        handleUploadedFile(saved, {
          source: 'annotate',
          replaceFileId: cur.composerFileId || '',
          quietToast: true,
        });
        if (typeof toast === 'function') {
          toast(cur.composerFileId ? (zh ? '已保存标注并替换待发图片' : 'Saved annotated image') : (zh ? '已将标注图片加入输入框' : 'Added annotated image to composer'), 'ok');
        }
        ov.hidden = true;
      } catch (err) {
        if (typeof toast === 'function') toast((zh ? '保存标注失败：' : 'Annotation save failed: ') + (err?.message || ''), 'err');
        saveBtn.disabled = false;
      }
    });
    ov.querySelector('[data-lb-copy]')?.addEventListener('click', async () => {
      try {
        const resp = await fetch(cur.src);
        const blob = await resp.blob();
        if (navigator.clipboard && typeof ClipboardItem === 'function') {
          await navigator.clipboard.write([new ClipboardItem({ [blob.type || 'image/png']: blob })]);
          if (typeof toast === 'function') toast(zh ? '已复制图片到剪贴板' : 'Copied image', 'ok');
          return;
        }
      } catch {}
      if (typeof toast === 'function') toast(zh ? '当前环境不支持直接复制图片，请点击下载' : 'Copy unavailable; use Download', 'inf');
    });
  }

  ov._nav = (delta) => {
    if (items.length <= 1) return;
    idx = (idx + delta + items.length) % items.length;
    zoom = 1;
    rotation = 0;
    annotating = false;
    ops = [];
    renderSlide();
  };
  renderSlide();
  ov.hidden = false;
}
globalThis.ccodeOpenImageLightbox = openImageLightbox;

function selectFile(id) {
  const changed = selectedFileId !== id;
  if (changed) globalThis.ccodeOffice?.reset();
  if (changed && selectedFileId) $('source-file-' + selectedFileId)?.classList.remove('on');
  selectedFileId = id;
  const info = uploadedFiles[id];
  const fname = info?.filename || '';
  const isPdf = /\.pdf$/i.test(fname);
  if ($('officeOpen')) {
    const image = /\.(png|jpe?g|bmp|webp)$/i.test(fname);
    const isMd = /\.(md|markdown|mdx)$/i.test(fname);
    $('officeOpen').hidden = !image && !isMd && !window.ccodeOffice?.supports(info);
    if (image) $('officeOpen').textContent = 'OCR';
    else if (isMd) $('officeOpen').textContent = (typeof lang === 'undefined' || lang === 'zh') ? '预览' : 'Preview';
    $('officeOpen').onclick = () => {
      if (image) window.ccodeOffice.recognize(info);
      else if (isMd) window.ccodeOpenMarkdownAttachment?.(info);
      else window.ccodeOffice.open(info);
    };
  }
  if ($('pdfVisualBtn')) {
    $('pdfVisualBtn').hidden = !isPdf;
    $('pdfVisualBtn').onclick = () => convertPdfToVisualPages(id);
  }
  if (info && $('fileChipName')) $('fileChipName').textContent = info.filename;
  const thumb = $('fileChipThumb');
  if (thumb) {
    if (info && fileKind(info) === 'image') {
      const compatUrl = '/api/files/' + encodeURIComponent(id) + '/raw?compat=1';
      thumb.src = info.thumb_url || ('/api/files/' + encodeURIComponent(id) + '/thumb');
      thumb.alt = info.filename || '';
      thumb.title = lang === 'zh' ? '点击预览大图' : 'Click to preview image';
      thumb.hidden = false;
      thumb.onclick = () => openImageLightbox(compatUrl, info.filename, { composerFileId: id });
    } else {
      thumb.hidden = true;
      thumb.removeAttribute('src');
      thumb.onclick = null;
    }
  }
  const kind = info ? fileKind(info) : null;
  if (kind === 'image' || kind === 'video' || kind === 'audio') {
    addComposerMedia(id);
  } else {
    if ($('fileChip')) $('fileChip').style.display = 'inline-flex';
  }
  $('source-file-' + id)?.classList.add('on');
  if ($('fileActions')) $('fileActions').style.display = 'flex';
  for (const button of ['fileImageBtn', 'fileLsbBtn']) {
    if ($(button)) $(button).style.display = info && kind === 'image' ? 'inline-flex' : 'none';
  }
  const replay = $('fileBurpReplayBtn');
  if (replay) replay.style.display = info && isBurpLikeFile(info) ? 'inline-flex' : 'none';
  if (changed) persistThreadSnapshot();
}

async function removeFile(id) {
  if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
  try { await apiJson('/api/files/' + id, { method: 'DELETE' }); }
  catch (e) { toast(e.message, 'err'); return; }
  delete uploadedFiles[id];
  selectedMediaIds = selectedMediaIds.filter(x => x !== id);
  renderComposerMediaTray();
  if (selectedFileId === id) {
    clearSelectedFile();
    persistThreadSnapshot();
  }
  $('source-file-' + id)?.remove();
  updateRightbarCounts();
}

function fmtSize(b) { return b < 1024 ? b+' B' : b < 1048576 ? (b/1024).toFixed(1)+' KB' : (b/1048576).toFixed(1)+' MB'; }

async function runFileAction(action) {
  if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
  ensureConversationId();
  dispatchBusy = true;
  beginTurn();
  updateComposerStatus();
  try { await action(); }
  finally { dispatchBusy = false; endTurn(); updateComposerStatus(); }
}

// ---- File Analysis ----
async function analyzeFile(recordMessage = true) {
  if (!selectedFileId) return;
  if (recordMessage !== false) addChat('user', lang==='zh'?'分析文件':'Analyze file');
  try {
    const d = await apiJson('/api/files/' + selectedFileId + '/analyze', { method: 'POST' });
    if (d.analysis) window.ccodeTaskComplete?.();
    if (d.analysis?.document_report) { addChat('agent', d.analysis.document_report); return; }
    if (d.analysis) {
      const fi = d.analysis.file_info || {};
      addChat('result', '=== File Analysis ===\nType: ' + (fi.type || 'unknown') + '\nSize: ' + (d.analysis.size || '?') + ' bytes\nFirst bytes: ' + ((fi.first_bytes || '').substring(0, 40)));
      addChat('agent', (lang==='zh'?'文件类型: **' + (fi.type || 'unknown') + '**。使用 *字符串提取* 获取可读数据，或 *图像分析* 检查隐写。':'File type: **' + (fi.type || 'unknown') + '**. Use *Strings* to extract readable data or *Image* to check for steganography.'));
    }
  } catch(e) { addChat('system', t('analysis_failed') + ': ' + e.message); }
}

async function listStrings(recordMessage = true) {
  if (!selectedFileId) return;
  if (recordMessage !== false) addChat('user', lang==='zh'?'提取字符串':'List strings');
  try {
    const d = await apiJson('/api/files/' + selectedFileId + '/analyze', { method: 'POST' });
    if (d.analysis) window.ccodeTaskComplete?.();
    if (d.analysis && d.analysis.strings && d.analysis.strings.length) {
      const ss = d.analysis.strings.slice(0, 80);
      addChat('result', '=== Strings (' + d.analysis.strings.length + ' total) ===\n' + ss.join('\n') + (d.analysis.strings.length > 80 ? '\n... and ' + (d.analysis.strings.length - 80) + ' more' : ''));
    } else addChat('agent', lang === 'zh' ? '未发现可读字符串。' : 'No readable strings found.');
  } catch(e) { addChat('system', t('strings_failed') + ': ' + e.message); }
}

// ---- LSB Decode ----
async function decodeLSB(recordMessage = true) {
  if (!selectedFileId) return;
  const isZh = lang === 'zh';
  if (recordMessage !== false) addChat('user', isZh ? '解析 LSB 隐写数据' : 'Decode LSB steganography');
  addChat('agent', isZh ? '_正在提取 LSB 比特流..._' : '_Extracting LSB bit stream..._');
  try {
    const d = await apiJson('/api/files/' + selectedFileId + '/lsb');
    if (!d.extracted) { addChat('agent', isZh ? '无法提取 LSB：' + (d.reason||'未知错误') : 'Cannot extract LSB: ' + (d.reason||'unknown')); return; }
    const emptyLabel = d.likely_empty ? (isZh ? ' ⚠️ LSB 全是相同值，可能没有隐藏数据' : ' LSB appears uniform - likely no hidden data') : '';
    let result = (isZh ? '### LSB 解码结果' : '### LSB Decode Results') + '\n\n';
    result += (isZh ? '**提取字节数:** ' : '**Bytes extracted:** ') + d.total_bytes + emptyLabel + '\n';
    result += (isZh ? '**唯一字节值:** ' : '**Unique byte values:** ') + d.unique_bytes + (d.likely_random ? (isZh ? ' (看起来是随机/加密数据)' : ' (appears random/encrypted)') : '') + '\n\n';
    result += '**Hex Preview:**\n```\n' + (d.hex_preview||'') + '\n```\n';
    if (d.ascii_preview && d.has_printable) {
      result += '\n**' + (isZh ? 'ASCII 解码:' : 'ASCII Decode:') + '**\n```\n' + d.ascii_preview + '\n```\n';
    }
    if (d.utf8_preview && d.utf8_preview !== d.ascii_preview) {
      result += '\n**UTF-8 ' + (isZh ? '解码:' : 'Decode:') + '**\n```\n' + d.utf8_preview.substring(0,200) + '\n```\n';
    }
    if (d.embedded_files && d.embedded_files.length) {
      result += '\n**' + (isZh ? '发现嵌入文件签名:' : 'Embedded file signatures found:') + '**\n';
      d.embedded_files.forEach(f => { result += '- ' + f.signature + ' @ offset ' + f.offset + '\n'; });
    }
    result += '\n' + (isZh ? '*提示: 如果 LSB 数据是加密的或有特定编码格式，需要进一步分析。*' : '*Note: If LSB data appears encrypted, further analysis with the appropriate decoder is needed.*');
    addChat('agent', result);
    window.ccodeTaskComplete?.();
  } catch(e) { addChat('system', (lang==='zh'?'LSB 解码失败: ':'LSB decode failed: ') + e.message); }
}

async function analyzeImage(recordMessage = true) {
  if (!selectedFileId) return;
  if (recordMessage !== false) addChat('user', lang==='zh'?'分析图像元数据':'Analyze image metadata');
  try {
    const d = await apiJson('/api/files/' + selectedFileId + '/image');
    if (d.analysis) { addImageCard(d); addChat('result', d.analysis); window.ccodeTaskComplete?.(); }
  } catch(e) { addChat('system', t('image_failed') + e.message); }
}

function addImageCard(data) {
  const el = document.createElement('div');
  el.className = 'msg a';
  let body = '<div class="b"><div class="meta">Image Analysis</div><div class="text">';
  body += '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">';
  if (data.format) body += '<span style="background:var(--card);padding:3px 8px;border-radius:4px;font-size:.74rem;font-weight:600">' + esc(data.format) + '</span>';
  if (data.width && data.height) body += '<span style="background:var(--card);padding:3px 8px;border-radius:4px;font-size:.74rem">' + data.width + '&times;' + data.height + '</span>';
  if (data.camera) body += '<span style="background:var(--card);padding:3px 8px;border-radius:4px;font-size:.74rem">' + esc(data.camera) + '</span>';
  if (data.datetime) body += '<span style="background:var(--card);padding:3px 8px;border-radius:4px;font-size:.74rem">' + esc(data.datetime) + '</span>';
  body += '</div>';
  if (data.has_gps) {
    body += '<div style="background:var(--red-bg);border:1px solid var(--red-border);border-radius:6px;padding:10px;margin-bottom:8px"><strong style="color:var(--red)">' + (lang==='zh'?'发现 GPS 坐标':'GPS Found') + '</strong><br>';
    body += '<span style="font-size:.78rem">Lat: ' + data.gps_lat + ' | Lon: ' + data.gps_lon + '</span><br>';
    if (data.gps_map_url) body += '<a href="' + data.gps_map_url + '" target="_blank" style="color:var(--blue);font-size:.74rem">' + (lang==='zh'?'打开地图 &rarr;':'Open in Maps &rarr;') + '</a>';
    body += '</div>';
  }
  if (data.lsb_anomaly) {
    body += '<div style="background:var(--orange-bg);border:1px solid var(--orange-border);border-radius:6px;padding:10px;margin-bottom:8px"><strong style="color:var(--orange)">' + (lang==='zh'?'检测到 LSB 隐写':'LSB Steganography Detected') + '</strong><br>';
    body += '<span style="font-size:.78rem">' + esc(data.lsb_detail || '') + '</span></div>';
  }
  if (data.appended_data) {
    body += '<div style="background:var(--orange-bg);border:1px solid var(--orange-border);border-radius:6px;padding:10px;margin-bottom:8px"><strong style="color:var(--orange)">' + (lang==='zh'?'EOF 后隐藏数据: ':'Hidden Data After EOF: ') + data.appended_size + ' bytes</strong>';
    if (data.trailing_hex) body += '<br><span style="font-size:.7rem;font-family:var(--mono)">' + esc((data.trailing_hex || '').substring(0,64)) + '</span>';
    body += '</div>';
  }
  if (data.urls && data.urls.length) {
    body += '<div style="margin-top:8px"><strong>' + (lang==='zh'?'发现 URL:':'URLs Found:') + '</strong><br>';
    data.urls.slice(0,5).forEach(u => { body += '<span style="font-size:.74rem;color:var(--blue);word-break:break-all">' + esc(u) + '</span><br>'; });
    body += '</div>';
  }
  if (data.suspicious && data.suspicious.length) {
    body += '<div style="margin-top:8px"><strong>' + (lang==='zh'?'可疑模式:':'Suspicious Patterns:') + '</strong><br>';
    body += '<pre style="font-size:.7rem;max-height:120px">' + data.suspicious.slice(0,10).map(s=>esc(s)).join('\n') + '</pre></div>';
  }
  body += '</div></div>';
  el.innerHTML = body;
  $('chatMessages').appendChild(el);
  scrollDown();
}
