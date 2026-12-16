// ---- File Upload ----
// ---- Uploads: queue, pending rows, thumbnails, multi-file ----
// A single public entry (uploadFile) plus enqueueUploads for batches from the
// picker, drag-drop, or clipboard paste. Files go up one at a time so the
// local server is never hammered, and each row shows its own pending state.
let uploadQueue = [];
let uploadPumping = false;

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
  // Prefer the complete FileList when available. Some clipboard providers
  // expose the same screenshot in both lists, others only expose items.
  const files = data.files?.length ? Array.from(data.files) :
    Array.from(data.items || []).filter(item => item.kind === 'file')
      .map(item => item.getAsFile()).filter(Boolean);
  if (files.length) {
    if (!data.getData('text/plain')) event.preventDefault();
    enqueueUploads(files);
    return;
  }
  // Auto-convert giant plain-text pastes (>=8,000 chars or >=120 lines) into a .txt attachment
  // so massive logs or full source files keep the composer clean and searchable.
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

async function uploadOne(file) {
  const named = file.name ? file : new File([file], clipboardName(file), { type: file.type });
  const pendingEl = addPendingFileItem(named);
  const fd = new FormData();
  fd.append('file', named);
  try {
    const r = await fetch('/api/upload', { method: 'POST', body: fd });
    const d = await readResponseJson(r);
    if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
    if (pendingEl.parentNode) pendingEl.remove();
    addFileToList(d);
    persistThreadSnapshot();
    addChat('user', d.filename);
    const fileHint = window.ccodeOffice?.supports(d)
      ? (lang === 'zh' ? '已自动关联当前对话，直接提问即可读取文档内容（默认最高提取 96,000 字符）；也可点击附件旁的「预览」分页面查看。' : 'Attached to this chat. Ask directly to read the document (up to 96,000 chars), or click Preview.')
      : fileKind(d) === 'image' ? (lang === 'zh' ? '可分析图像元数据或提取 LSB。' : 'Image metadata and LSB extraction are available.') : (lang === 'zh' ? '可分析文件内容或提取字符串。' : 'Content analysis and string extraction are available.');
    addChat('agent', (lang === 'zh' ? '收到 **' : 'Received **') + d.filename + '** (' + d.file_type + ', ' + fmtSize(d.size) + ')。' + fileHint);
    // Codex-parity: an upload is a first-class Outputs card, like a tool result.
    appendRunLog('file_upload', d.filename + '  ·  ' + d.file_type + '  ·  ' + fmtSize(d.size), 'result');
    toast(t('file_uploaded') + d.filename, 'ok');
  } catch(e) {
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
  if (type.includes('image') || /\.(png|jpe?g|gif|webp|bmp|svg|heic|heif|ico)$/.test(name)) return 'image';
  if (name.endsWith('.http') || name.endsWith('.req') || name.includes('burp') || type.includes('http')) return 'http';
  if (/\.(zip|tar|gz|tgz|7z|rar|jar)$/.test(name) || type.includes('zip') || type.includes('archive') || type.includes('compress')) return 'archive';
  if (/\.(pdf|docx?|xlsx?|pptx?|txt|md|json|xml|ya?ml|csv|log|html?|js|py|css)$/.test(name) || type.includes('text') || type.includes('pdf')) return 'doc';
  return 'binary';
}

const FI_GLYPH_LABEL = { image: 'IMG', http: 'HTTP', archive: 'ZIP', doc: 'DOC', binary: 'BIN' };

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

// Row-only rendering (no chat/toast side effects) — shared by fresh uploads
// and the startup restore so the Sources list survives an app restart.
function createFileRow(d) {
  const kind = fileKind(d);
  // Rough UTF-8 size heuristic for plain text only, never billed usage.
  const estimate = /\.(txt|md|json|xml|ya?ml|csv|log|html?|js|ts|py|css|go|rs|swift)$/i.test(d.filename) && d.size > 0
    ? ' · ≈' + Math.ceil(d.size / 3).toLocaleString() + ' tokens' : '';
  const el = document.createElement('div');
  el.className = 'file-item fi-' + kind;
  if (isBurpLikeFile(d)) el.classList.add('is-http');
  el.id = 'source-file-' + d.file_id;
  el.dataset.fileId = d.file_id;
  const thumb = kind === 'image'
    ? '<span class="fi-thumb fi-image"><span class="fi-glyph" data-kind="image">' + FI_GLYPH_LABEL.image + '</span><img src="/api/files/' + esc(d.file_id) + '/raw" alt="" loading="lazy" onerror="this.remove()"></span>'
    : '<span class="fi-thumb fi-glyph" data-kind="' + kind + '">' + FI_GLYPH_LABEL[kind] + '</span>';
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

// Restore the Sources list from the server so uploads outlive a restart.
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
        md5: f.md5, sha256: f.sha256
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
  const thumb = $('fileChipThumb');
  if (thumb) { thumb.hidden = true; thumb.removeAttribute('src'); }
  for (const id of ['fileChip', 'fileActions']) if ($(id)) $(id).style.display = 'none';
}

function openImageLightbox(src, caption) {
  if (!src || typeof document === 'undefined') return;
  let ov = document.getElementById('imgLightbox');
  if (!ov) {
    ov = document.createElement('div');
    ov.id = 'imgLightbox';
    ov.className = 'img-lightbox';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-modal', 'true');
    ov.addEventListener('click', e => {
      if (e.target === ov || e.target.closest('.img-lightbox-close')) ov.hidden = true;
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && ov && !ov.hidden) { e.stopPropagation(); ov.hidden = true; }
    });
    document.body.appendChild(ov);
  }
  ov.innerHTML =
    '<div class="img-lightbox-card">' +
      '<div class="img-lightbox-head"><span>' + esc(caption || '') + '</span><button type="button" class="img-lightbox-close" aria-label="关闭">&times;</button></div>' +
      '<img src="' + esc(src) + '" alt="' + esc(caption || '') + '">' +
    '</div>';
  ov.hidden = false;
}
globalThis.ccodeOpenImageLightbox = openImageLightbox;

function selectFile(id) {
  const changed = selectedFileId !== id;
  if (changed) globalThis.ccodeOffice?.reset();
  if (changed && selectedFileId) $('source-file-' + selectedFileId)?.classList.remove('on');
  selectedFileId = id;
  const info = uploadedFiles[id];
  if ($('officeOpen')) {
    const fname = info?.filename || '';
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
  if (info && $('fileChipName')) $('fileChipName').textContent = info.filename;
  const thumb = $('fileChipThumb');
  if (thumb) {
    if (info && fileKind(info) === 'image') {
      const rawUrl = '/api/files/' + encodeURIComponent(id) + '/raw';
      thumb.src = rawUrl;
      thumb.alt = info.filename || '';
      thumb.title = lang === 'zh' ? '点击预览大图' : 'Click to preview image';
      thumb.hidden = false;
      thumb.onclick = () => openImageLightbox(rawUrl, info.filename);
    } else {
      thumb.hidden = true;
      thumb.removeAttribute('src');
      thumb.onclick = null;
    }
  }
  if ($('fileChip')) $('fileChip').style.display = 'inline-flex';
  // Highlight in rightbar file list
  $('source-file-' + id)?.classList.add('on');
  if ($('fileActions')) $('fileActions').style.display = 'flex';
  for (const button of ['fileImageBtn', 'fileLsbBtn']) {
    if ($(button)) $(button).style.display = info && fileKind(info) === 'image' ? 'inline-flex' : 'none';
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
    if (d.analysis && d.analysis.strings && d.analysis.strings.length) {
      const ss = d.analysis.strings.slice(0, 80);
      addChat('result', '=== Strings (' + d.analysis.strings.length + ' total) ===\n' + ss.join('\n') + (d.analysis.strings.length > 80 ? '\n... and ' + (d.analysis.strings.length - 80) + ' more' : ''));
    } else addChat('agent', lang === 'zh' ? '未发现可读字符串。' : 'No readable strings found.');
  } catch(e) { addChat('system', t('strings_failed') + ': ' + e.message); }
}

// ---- Image Analysis ----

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
  } catch(e) { addChat('system', (lang==='zh'?'LSB 解码失败: ':'LSB decode failed: ') + e.message); }
}
async function analyzeImage(recordMessage = true) {
  if (!selectedFileId) return;
  if (recordMessage !== false) addChat('user', lang==='zh'?'分析图像元数据':'Analyze image metadata');
  try {
    const d = await apiJson('/api/files/' + selectedFileId + '/image');
    if (d.analysis) { addImageCard(d); addChat('result', d.analysis); }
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
