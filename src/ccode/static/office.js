(() => {
  const supports = file => /\.(docx|pdf|xlsx?|pptx|csv|tsv)$/i.test(file?.filename || '');
  const dialog = document.createElement('dialog');
  dialog.id = 'officeReader';
  dialog.setAttribute('aria-labelledby','officeTitle');
  dialog.innerHTML = `<header><strong id="officeTitle"></strong><a download>下载</a><button data-close aria-label="关闭">×</button></header>
    <nav><select aria-label="工作表" hidden></select><button data-prev>上一页</button><span data-page></span><input data-jump type="number" min="1" aria-label="跳转页码，按回车确认" hidden><button data-next>下一页</button>
      <input type="search" data-filter placeholder="筛选内容" aria-label="筛选内容" hidden>
      <select data-filter-cond aria-label="筛选条件" hidden><option value="contains">包含</option><option value="eq">等于</option><option value="gt">大于</option><option value="lt">小于</option></select>
      <input type="text" data-filter-col placeholder="列(A/列名)" aria-label="筛选列" hidden style="width:74px">
      <select data-sort-dir aria-label="排序方向" hidden><option value="">不排序</option><option value="asc">升序 ↑</option><option value="desc">降序 ↓</option></select>
      <button type="button" data-filter-apply hidden>全表筛选</button>
      <button type="button" data-filter-reset hidden>重置</button>
      <output data-count hidden></output>
      <span class="office-pdf-search" data-pdf-search hidden><input type="search" data-pdf-q placeholder="全文搜索 PDF…" aria-label="PDF 全文搜索"><button type="button" data-pdf-find>搜索</button><output data-pdf-hits></output><button type="button" data-pdf-prev-hit disabled title="上一个匹配">↑</button><button type="button" data-pdf-next-hit disabled title="下一个匹配">↓</button></span>
      <select data-zoom aria-label="PDF 缩放" hidden><option value="fit">适应宽度</option><option>100%</option><option>125%</option><option>150%</option><option>200%</option></select>
      <button data-tables hidden>表格转 Excel 和 Word 摘要</button><button data-ocr hidden>本页 OCR</button><button data-text hidden>查看文字</button></nav>
    <details data-related><summary>联合分析 · 可再选 4 份附件</summary><div></div><small>发送时将所选文件文本交给当前模型，合计最多 24,000 字符，按文件均分。页码或工作表范围只作用于主文件。</small></details>
    <details data-chart hidden><summary>工作表图表 · 另存 XLSX</summary>
      <select aria-label="图表类型"><option value="bar">新建柱状图</option><option value="line">新建折线图</option><option value="pie">新建饼图</option><option value="rename">修改图表标题</option></select>
      <input data-range placeholder="范围 A1:B10" aria-label="数据范围">
      <input data-index type="number" value="1" min="1" aria-label="图表序号，从 1 开始" hidden>
      <input data-title placeholder="图表标题" maxlength="120" aria-label="图表标题"><button type="button">另存副本</button>
      <small>首行是标题，首列是标签。修改标题按工作表中的图表序号选择。请在 Excel 核对副本，复杂格式可能变化。</small>
    </details>
    <section tabindex="0"></section>
    <div data-edit hidden><select aria-label="修改方式"><option value="highlight">高亮本页文字</option><option value="note">添加批注</option><option value="rotate">顺时针旋转 90°</option><option value="extract">提取本页</option><option value="delete">删除本页</option></select><input maxlength="1500" aria-label="修改内容"><button data-save>另存为副本</button></div>
    <div data-replace hidden><input aria-label="查找原文" maxlength="1000" placeholder="查找原文"><input aria-label="替换为" maxlength="1500" placeholder="替换为"><button type="button">全文替换并另存</button></div>
    <footer><span role="status"></span><button data-full>默认范围</button><button data-sheet hidden>仅此工作表</button><button data-use>仅此页问答</button></footer>`;
  dialog.querySelector('header').prepend(window.CCodeUI.symbol('file'));
  dialog.querySelector('[data-close]').innerHTML = window.CCodeUI.icon('close');
  dialog.querySelector('a[download]').insertAdjacentHTML('afterbegin', window.CCodeUI.icon('download'));
  document.body.append(dialog);
  const find = selector => dialog.querySelector(selector);
  const sheet = find('nav select'), area = find('section'), status = find('[role=status]');
  const action = find('[data-edit] select'), input = find('[data-edit] input');
  let current, page, previewRequest, version = 0;
  const jump = find('[data-jump]');
  let selection;
  function reset() {
    selection = null;
    document.getElementById('officeOpen').textContent = '预览';
  }
  function scope(id) {
    return selection && id === selection.id ? selection.params : {};
  }
  function restore(id, params) {
    reset();
    if (!id || !params) return;
    const {office_sheet, office_page} = params;
    const label = [];
    const saved = {};
    if (typeof office_sheet === 'string' && office_sheet) {
      saved.office_sheet = office_sheet;
      label.push(office_sheet);
    }
    if (Number.isInteger(office_page) && office_page >= 0) {
      saved.office_page = office_page;
      label.push('第 '+(office_page+1)+' 页');
    }
    if (Array.isArray(params.office_files)) {
      const extras = [...new Set(params.office_files.filter(k => typeof k === 'string' && k && k !== id))].slice(0,4);
      if (extras.length) {
        saved.office_files = extras;
        label.unshift('联合 ' + (extras.length + 1) + ' 份');
      }
    }
    if (!label.length) return;
    selection = {id, params:saved};
    document.getElementById('officeOpen').textContent = label.join(' · ');
  }
  function updateScopeLabels() {
    const multi = !!find('[data-related] input:checked');
    find('[data-sheet]').textContent = multi ? '本表与所选文件' : '仅此工作表';
    find('[data-use]').textContent = multi ? '本页与所选文件' : '仅此页问答';
    find('[data-full]').textContent = multi ? '应用联合分析' : '默认范围';
  }
  function choose(mode) {
    if (current.file_id !== selectedFileId) return;
    const params = {office_files:[...find('[data-related]').querySelectorAll('input:checked')].map(el=>el.value)};
    if (mode !== 'default' && !sheet.hidden) params.office_sheet = sheet.value;
    if (mode === 'page') params.office_page = page;
    restore(current.file_id, params);
    persistThreadSnapshot();
    dialog.close();
    document.getElementById('userInput').focus();
  }
  find('[data-full]').onclick = () => choose('default');
  find('[data-sheet]').onclick = () => choose('sheet');
  find('[data-use]').onclick = () => choose('page');
  jump.onkeydown = event => {
    if (event.key !== 'Enter' || event.isComposing) return;
    event.preventDefault();
    if (jump.value && jump.reportValidity()) load(jump.valueAsNumber-1, sheet.hidden ? null : sheet.value);
  };
  const endpoint = () => '/api/files/' + encodeURIComponent(current.file_id);
  function configure() {
    input.hidden = !['highlight','note'].includes(action.value);
    input.placeholder = action.value === 'note' ? '输入批注内容' : '输入本页要高亮的原文';
  }
  action.onchange = configure;
  const filter = find('[data-filter]'), count = find('[data-count]');
  const filterCond = find('[data-filter-cond]'), filterCol = find('[data-filter-col]');
  const sortDir = find('[data-sort-dir]'), filterApply = find('[data-filter-apply]'), filterReset = find('[data-filter-reset]');
  const pdfSearchWrap = find('[data-pdf-search]'), pdfSearchInput = find('[data-pdf-q]');
  const pdfSearchBtn = find('[data-pdf-find]'), pdfHitsOut = find('[data-pdf-hits]');
  const pdfPrevHit = find('[data-pdf-prev-hit]'), pdfNextHit = find('[data-pdf-next-hit]');
  const zoom = find('[data-zoom]'), textMode = find('[data-text]');
  let pdfSearchHits = [], pdfSearchIdx = -1, excelFilterActive = false;

  function resetPdfSearch() {
    pdfSearchHits = [];
    pdfSearchIdx = -1;
    if (pdfSearchInput) pdfSearchInput.value = '';
    if (pdfHitsOut) pdfHitsOut.textContent = '';
    if (pdfPrevHit) pdfPrevHit.disabled = true;
    if (pdfNextHit) pdfNextHit.disabled = true;
  }

  async function runPdfSearch() {
    if (!current || !pdfSearchInput) return;
    const q = pdfSearchInput.value.trim();
    if (!q) { resetPdfSearch(); return; }
    const token = version;
    status.textContent = '正在全文搜索 PDF…';
    try {
      const data = await apiJson(endpoint() + '/pdf-search?' + new URLSearchParams({ q }));
      if (token !== version) return;
      pdfSearchHits = Array.isArray(data.matches) ? data.matches : [];
      pdfSearchIdx = pdfSearchHits.length ? 0 : -1;
      if (pdfPrevHit) pdfPrevHit.disabled = pdfSearchHits.length <= 1;
      if (pdfNextHit) pdfNextHit.disabled = pdfSearchHits.length <= 1;
      if (pdfHitsOut) {
        pdfHitsOut.textContent = pdfSearchHits.length
          ? `${pdfSearchIdx + 1}/${pdfSearchHits.length} (共${data.total_hits || pdfSearchHits.length}处)`
          : '0/0';
      }
      if (pdfSearchHits.length) {
        const hit = pdfSearchHits[0];
        status.textContent = `找到 ${data.total_hits} 处匹配 · 第 ${hit.page + 1} 页：${hit.snippet || ''}`;
        if (hit.page !== page) load(hit.page, null);
      } else {
        status.textContent = '全文未找到匹配文字。';
      }
    } catch (err) {
      if (token === version) status.textContent = err.message;
    }
  }

  function stepPdfSearch(delta) {
    if (!pdfSearchHits.length) return;
    pdfSearchIdx = (pdfSearchIdx + delta + pdfSearchHits.length) % pdfSearchHits.length;
    const hit = pdfSearchHits[pdfSearchIdx];
    if (pdfHitsOut) pdfHitsOut.textContent = `${pdfSearchIdx + 1}/${pdfSearchHits.length}`;
    status.textContent = `第 ${hit.page + 1} 页：${hit.snippet || ''}`;
    if (hit.page !== page) load(hit.page, null);
  }

  if (pdfSearchBtn) pdfSearchBtn.onclick = runPdfSearch;
  if (pdfSearchInput) pdfSearchInput.onkeydown = ev => {
    if (ev.key === 'Enter' && !ev.isComposing) { ev.preventDefault(); runPdfSearch(); }
  };
  if (pdfPrevHit) pdfPrevHit.onclick = () => stepPdfSearch(-1);
  if (pdfNextHit) pdfNextHit.onclick = () => stepPdfSearch(1);

  async function runExcelBackendFilter(targetPage = 0) {
    if (!current) return;
    const token = version;
    const params = new URLSearchParams({
      page: String(Math.max(0, targetPage)),
      page_size: '100',
      q: filter.value.trim(),
      column: filterCol ? filterCol.value.trim() : '',
      condition: filterCond ? filterCond.value : 'contains',
      sort_col: (sortDir?.value && filterCol?.value.trim()) ? filterCol.value.trim() : (sortDir?.value ? 'A' : ''),
      sort_dir: sortDir?.value || 'asc',
    });
    if (!sheet.hidden && sheet.value) params.set('sheet', sheet.value);
    status.textContent = '正在跨页筛选全表数据…';
    try {
      const data = await apiJson(endpoint() + '/excel-filter?' + params.toString());
      if (token !== version) return;
      excelFilterActive = true;
      page = data.page || 0;
      area.replaceChildren();
      const displayRows = data.header && data.header.length ? [data.header, ...(data.rows || [])] : (data.rows || []);
      grid({ ...data, rows: displayRows, offset: data.offset || 0 }, { fromBackend: true });
      count.hidden = false;
      count.textContent = `${data.filtered_rows} / ${data.total_rows} 行`;
      find('[data-page]').textContent = `筛选第 ${page + 1} 页`;
      find('[data-prev]').disabled = page <= 0;
      find('[data-next]').disabled = !data.more;
      status.textContent = `全表共 ${data.total_rows} 行，匹配 ${data.filtered_rows} 行。`;
    } catch (err) {
      if (token === version) status.textContent = err.message;
    }
  }

  if (filterApply) filterApply.onclick = () => runExcelBackendFilter(0);
  if (filterReset) filterReset.onclick = () => {
    excelFilterActive = false;
    filter.value = '';
    if (filterCol) filterCol.value = '';
    if (filterCond) filterCond.value = 'contains';
    if (sortDir) sortDir.value = '';
    load(0, sheet.hidden ? null : sheet.value);
  };

  function resetPreview() {
    find('[data-ocr]').hidden = true;
    filter.hidden = count.hidden = zoom.hidden = textMode.hidden = true;
    if (filterCond) filterCond.hidden = true;
    if (filterCol) filterCol.hidden = true;
    if (sortDir) sortDir.hidden = true;
    if (filterApply) filterApply.hidden = true;
    if (filterReset) filterReset.hidden = true;
    if (pdfSearchWrap) pdfSearchWrap.hidden = true;
    if (!excelFilterActive) {
      filter.value = count.textContent = '';
    }
    filter.oninput = zoom.onchange = textMode.onclick = null;
    area.replaceChildren();
  }
  function pdfControls(image, text) {
    find('[data-ocr]').hidden = false;
    if (pdfSearchWrap) pdfSearchWrap.hidden = false;
    zoom.hidden = false;
    zoom.onchange = () => { image.style.width = zoom.value === 'fit' ? '' : zoom.value; };
    zoom.onchange();
    if (!text.trim()) return;
    const plain = document.createElement('pre');
    plain.textContent = text;
    plain.hidden = true;
    image.after(plain);
    textMode.hidden = false;
    textMode.textContent = '查看文字';
    textMode.onclick = () => {
      image.hidden = !image.hidden;
      zoom.hidden = image.hidden;
      plain.hidden = !image.hidden;
      textMode.textContent = image.hidden ? '查看原页' : '查看文字';
      area.scrollTop = area.scrollLeft = 0;
    };
  }
  function grid(data, opts = {}) {
    const table = document.createElement('table');
    const spreadsheet = /\.(xlsx?|csv|tsv)$/i.test(current.filename);
    const width = data.rows.reduce((max,row) => Math.max(max,row.length), 0);
    if (spreadsheet) {
      const header = table.insertRow();
      header.insertCell().textContent = '#';
      for (let i=1; i<=width; i++) {
        let label = '';
        for (let n=i; n>0; n=Math.floor((n-1)/26)) label=String.fromCharCode(65+(n-1)%26)+label;
        header.insertCell().textContent = label;
      }
      table.className = 'sheet';
    }
    const entries = data.rows.map((row,i) => {
      const tr = table.insertRow();
      if (spreadsheet) tr.insertCell().textContent = data.offset+i+1;
      for (const cell of row) tr.insertCell().textContent = cell;
      if (!spreadsheet && row.length===1) tr.cells[0].colSpan = width;
      return {tr,row};

    });
    area.append(table);
    filter.hidden = !entries.length && !opts.fromBackend;
    if (spreadsheet) {
      if (filterCond) filterCond.hidden = false;
      if (filterCol) filterCol.hidden = false;
      if (sortDir) sortDir.hidden = false;
      if (filterApply) filterApply.hidden = false;
      if (filterReset) filterReset.hidden = false;
    }
    filter.oninput = () => {
      if (excelFilterActive) return;
      const query = filter.value.trim().toLowerCase();
      let visible = 0;
      for (const entry of entries) {
        entry.tr.hidden = !!query && !entry.row.some(cell => cell.toLowerCase().includes(query));
        if (!entry.tr.hidden) visible++;
      }
      count.hidden = !query;
      count.textContent = visible + ' / ' + entries.length;
      area.scrollTop = 0;
      status.textContent = query ? '筛选仅影响预览，点击「全表筛选」可跨页筛选全部数据。' : '选择问答范围后再发送消息。默认从文档开头读取，每次最多 24,000 字符。';
    };
  }
  async function load(index, tab) {
    const token = ++version;
    previewRequest?.abort();
    previewRequest = new AbortController();
    find('[data-page]').textContent = '';
    sheet.disabled = true;
    resetPreview();
    find('[data-use]').disabled = find('[data-sheet]').disabled = true;
    jump.hidden = true;
    status.textContent = '正在本机读取…';
    find('[data-chart]').hidden = true;
    find('[data-replace]').hidden = true;
    find('[data-edit]').hidden = true;
    find('[data-prev]').disabled = find('[data-next]').disabled = true;
    try {
      const params = new URLSearchParams({page:index});
      if (tab) params.set('sheet', tab);
      const data = await apiJson(endpoint()+'/office?'+params, {signal:previewRequest.signal});
      if (token !== version) return;
      page = index;
      find('[data-sheet]').hidden = !data.sheets;
      find('[data-sheet]').disabled = false;
      find('[data-use]').disabled = data.image ? !data.text.trim() : !data.rows.length;
      if (data.total) {
        jump.hidden = false;
        jump.max = data.total;
        jump.value = page+1;
      }
      sheet.hidden = !data.sheets;
      if (data.sheets) {
        sheet.replaceChildren(...data.sheets.map(name=>new Option(name,name)));
        sheet.value = data.title;
        find('[data-chart]').hidden = !/\.xlsx$/i.test(current.filename);
        find('[data-chart]').open = false;
        find('[data-range]').value = find('[data-title]').value = '';
        find('[data-index]').value = 1;
      }
      find('[data-page]').textContent = data.total ? (page+1)+' / '+data.total : '第 '+(page+1)+' 页';
      find('[data-prev]').disabled = !page;
      find('[data-next]').disabled = !data.more;
      if (data.image) {
        const image = new Image();
        image.alt = data.title;
        image.src = 'data:image/png;base64,' + data.image;
        area.append(image);
        pdfControls(image, data.text);
        for (const note of data.notes || []) {
          const description = document.createElement('p');
          description.textContent = '批注 · ' + note;
          area.append(description);
        }
        find('[data-edit]').hidden = false;
        action.querySelector('[value=delete]').disabled = data.total===1;
        if (data.total===1 && action.value==='delete') action.value='highlight';
        configure();
      } else {
        grid(data);
        find('[data-replace]').hidden = !/\.(docx|pptx)$/i.test(current.filename);
      }
      area.scrollTop = area.scrollLeft = 0;
      status.textContent = data.image && !data.text.trim() ? '本页没有可提取的文字，扫描件需先做 OCR。' :
        '选择问答范围后再发送消息。默认从文档开头读取，每次最多 24,000 字符。';
    } catch(error) {
      if (token !== version) return;
      status.textContent = error.message;
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.textContent = '重新读取';
      retry.onclick = () => load(index, tab);
      area.replaceChildren(retry);
    } finally {
      if (token === version) {
        sheet.disabled = false;
        previewRequest = null;
      }
    }
  }
  function open(file, index=0) {
    current = file;
    excelFilterActive = false;
    resetPdfSearch();
    find('[data-tables]').hidden = !/\.pdf$/i.test(file.filename);
    for (const field of find('[data-replace]').querySelectorAll('input')) field.value = '';
    zoom.value = 'fit';
    input.value = '';
    sheet.hidden = true;
    find('[data-sheet]').hidden = true;
    action.value = 'highlight';
    find('strong').textContent = file.filename;
    const dlLink = find('a');
    dlLink.href = endpoint()+'/raw';
    dlLink.download = file.filename;
    dlLink.onclick = async ev => {
      if (typeof window.ccodeExportFile !== 'function') return;
      ev.preventDefault();
      try {
        const r = await fetch(dlLink.href);
        if (!r.ok) throw Error('HTTP ' + r.status);
        await window.ccodeExportFile({ filename: file.filename, blob: await r.blob() });
      } catch (err) {
        toast('导出失败：' + (err?.message || ''), 'err');
      }
    };
    if (!dialog.open) dialog.showModal();
    const saved = scope(file.file_id);
    const related = find('[data-related] div');
    related.replaceChildren();
    const choices = Object.values(uploadedFiles).filter(f=>supports(f) && f.file_id !== current.file_id);
    for (const f of choices) {
      const box = document.createElement('input'), label = document.createElement('label');
      box.type = 'checkbox';
      box.value = f.file_id;
      box.checked = !!saved.office_files?.includes(f.file_id);
      box.onchange = () => {
        if (related.querySelectorAll(':checked').length > 4) {
          box.checked = false;
          status.textContent = '最多可同时分析 5 份文件。';
        }
        updateScopeLabels();
      };
      label.append(box, document.createTextNode(f.filename));
      related.append(label);
    }
    updateScopeLabels();
    related.parentElement.hidden = !choices.length;
    related.parentElement.open = !!saved.office_files?.length;
    load(saved.office_page ?? index, saved.office_sheet);
  }
  find('[data-tables]').onclick = async event => {
    const button = event.currentTarget, token = version;
    button.disabled = true;
    status.textContent = '正在本地提取表格…';
    try {
      const copies = await apiJson(endpoint() + '/table-copies', {method:'POST'});
      copies.forEach(copy => addFileToList(copy));
      if (token === version) status.textContent = '已生成表格和摘要，可在附件列表中打开。';
    } catch (error) {
      if (token === version) status.textContent = error.message;
    } finally { button.disabled = false; }
  };
  const chartKind = find('[data-chart] select');
  chartKind.onchange = () => {
    find('[data-range]').hidden = chartKind.value === 'rename';
    find('[data-index]').hidden = chartKind.value !== 'rename';
  };
  find('[data-chart] button').onclick = async event => {
    const title = find('[data-title]').value.trim(), region = find('[data-range]').value.trim();
    const rename = chartKind.value === 'rename';
    if (!title || (!rename && !/^[a-z]+[1-9]\d*:[a-z]+[1-9]\d*$/i.test(region))) {
      status.textContent = '请填写标题和有效范围，例如 A1:B10。';
      return;
    }
    if (rename && (!find('[data-index]').value || !find('[data-index]').reportValidity())) return;
    const button = event.currentTarget, token = version;
    const body = {title, sheet:sheet.value, ...(rename ? {index:Number(find('[data-index]').value)-1} : {region,kind:chartKind.value})};
    button.disabled = true;
    status.textContent = '正在生成图表副本…';
    try {
      const copy = await apiJson(endpoint()+'/chart-copy',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      if (token !== version) { loadFiles(); return; }
      addFileToList(copy);
      restore(copy.file_id,{office_sheet:body.sheet});
      open(copy);
      if (typeof window.ccodeNotifyExportSaved === 'function') {
        window.ccodeNotifyExportSaved({ filename: copy.filename, path: copy.saved_path || '', label: '已生成图表副本 ' + copy.filename });
      } else {
        toast('已保存图表副本，可下载后在 Excel 查看。','ok');
      }
    } catch (error) { if (token === version) status.textContent = error.message; }
    finally { button.disabled = false; }
  };
  find('[data-replace] button').onclick = async event => {
    const button = event.currentTarget;
    const [original,replacement] = find('[data-replace]').querySelectorAll('input');
    if (!original.value.trim()) { original.focus(); return; }
    if (!replacement.value) { replacement.focus(); return; }
    const token = version;
    button.disabled = true;
    status.textContent = '正在生成副本…';
    try {
      const copy = await apiJson(endpoint()+'/replace-copy',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({original:original.value,replacement:replacement.value})});
      if (token !== version) { loadFiles(); return; }
      addFileToList(copy);
      open(copy, page);
      if (typeof window.ccodeNotifyExportSaved === 'function') {
        window.ccodeNotifyExportSaved({ filename: copy.filename, path: copy.saved_path || '', label: '已替换 ' + copy.replacements + ' 处文字并生成副本' });
      } else {
        toast('已替换 ' + copy.replacements + ' 处同一格式片段内的文字，原件已保留。','ok');
      }
    } catch(error) { if (token === version) status.textContent = error.message; }
    finally { button.disabled = false; }
  };
  find('[data-save]').onclick = async () => {
    if (!input.hidden && !input.value.trim()) { input.focus(); return; }
    const token = version;
    const target = action.value==='extract' ? 0 : action.value==='delete' ? Math.max(0,page-1) : page;
    find('[data-save]').disabled = true;
    status.textContent = '正在生成副本…';
    try {
      const copy = await apiJson(endpoint()+'/pdf-copy',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({page, action:action.value, text:input.value})});
      if (token !== version) { loadFiles(); return; }
      addFileToList(copy);
      open(copy,target);
      if (typeof window.ccodeNotifyExportSaved === 'function') {
        window.ccodeNotifyExportSaved({ filename: copy.filename, path: copy.saved_path || '', label: '已生成 PDF 修改副本 ' + copy.filename });
      } else {
        toast('已选择修改后的副本，原件已保留','ok');
      }
    } catch(error) { if (token===version) status.textContent = error.message; }
    finally { find('[data-save]').disabled = false; }
  };
  sheet.onchange = () => { excelFilterActive = false; load(0,sheet.value); };
  find('[data-prev]').onclick = () => excelFilterActive ? runExcelBackendFilter(page - 1) : load(page-1,sheet.hidden?null:sheet.value);
  find('[data-next]').onclick = () => excelFilterActive ? runExcelBackendFilter(page + 1) : load(page+1,sheet.hidden?null:sheet.value);
  find('[data-close]').onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    version++;
    previewRequest?.abort();
    previewRequest = null;
    resetPreview();
  };
  function recognize(file, index=0) {
    const panel = document.createElement('dialog');
    panel.id = 'ocrResult';
    panel.setAttribute('aria-label', '本地文字识别');
    panel.innerHTML = '<strong>本地文字识别</strong><p role="status">正在本机识别…</p><textarea readonly hidden aria-label="识别结果"></textarea><button type="button">关闭</button>';
    const message = panel.querySelector('p'), result = panel.querySelector('textarea');
    const controller = new AbortController();
    panel.querySelector('button').onclick = () => panel.close();
    panel.onclose = () => { controller.abort(); panel.remove(); };
    document.body.append(panel);
    panel.showModal();
    apiJson('/api/files/' + encodeURIComponent(file.file_id) + '/ocr?page=' + index,
      {method:'POST',signal:controller.signal}).then(data => {
        if (!panel.open) return;
        const labels = {chi_sim:'简体中文',chi_tra:'繁体中文',eng:'英文'};
        message.textContent = data.languages.map(k=>labels[k] || k).join('、') + ' · 请核对后复制，结果不会自动发送。';
        result.hidden = false;
        result.value = data.text;
        result.focus();
        result.select();
      }).catch(error => { if (panel.open) message.textContent = error.message; });
  }
  find('[data-ocr]').onclick = () => recognize(current,page);
  window.ccodeOffice = {supports,open,scope,reset,restore,recognize};
})();
