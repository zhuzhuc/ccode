(() => {
  const supports = file => /\.(docx|pdf|xlsx?|pptx|csv|tsv)$/i.test(file?.filename || '');
  const dialog = document.createElement('dialog');
  dialog.id = 'officeReader';
  dialog.setAttribute('aria-labelledby','officeTitle');
  dialog.innerHTML = `<header><strong id="officeTitle"></strong><a download>下载</a><button data-close aria-label="关闭">×</button></header>
    <nav><select aria-label="工作表" hidden></select><button data-prev>上一页</button><span data-page></span><input data-jump type="number" min="1" aria-label="跳转页码，按回车确认" hidden><button data-next>下一页</button></nav>
    <section tabindex="0"></section>
    <div data-edit hidden><select aria-label="修改方式"><option value="highlight">高亮本页文字</option><option value="note">添加批注</option><option value="rotate">顺时针旋转 90°</option><option value="delete">删除本页</option></select><input maxlength="1500" aria-label="修改内容"><button data-save>另存为副本</button></div>
    <footer><span role="status"></span><button data-full>默认范围</button><button data-sheet hidden>仅此工作表</button><button data-use>仅此页问答</button></footer>`;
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
    if (!label.length) return;
    selection = {id, params:saved};
    document.getElementById('officeOpen').textContent = label.join(' · ');
  }
  function choose(mode) {
    if (current.file_id !== selectedFileId) return;
    const params = {};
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
  function grid(data) {
    const table = document.createElement('table');
    const spreadsheet = /\.(xlsx?|csv|tsv)$/i.test(current.filename);
    if (spreadsheet) {
      const header = table.insertRow();
      header.insertCell().textContent = '#';
      const width = Math.max(0,...data.rows.map(row => row.length));
      for (let i=1; i<=width; i++) {
        let label = '';
        for (let n=i; n>0; n=Math.floor((n-1)/26)) label=String.fromCharCode(65+(n-1)%26)+label;
        header.insertCell().textContent = label;
      }
      table.className = 'sheet';
    }
    data.rows.forEach((row,i) => {
      const tr = table.insertRow();
      if (spreadsheet) tr.insertCell().textContent = data.offset+i+1;
      for (const cell of row) tr.insertCell().textContent = cell;
      if (!spreadsheet && row.length===1) tr.cells[0].colSpan = Math.max(1,...data.rows.map(r=>r.length));
    });
    area.append(table);
  }
  async function load(index, tab) {
    const token = ++version;
    previewRequest?.abort();
    previewRequest = new AbortController();
    find('[data-page]').textContent = '';
    sheet.disabled = true;
    area.replaceChildren();
    find('[data-use]').disabled = find('[data-sheet]').disabled = true;
    jump.hidden = true;
    status.textContent = '正在本机读取…';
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
      }
      find('[data-page]').textContent = data.total ? (page+1)+' / '+data.total : '第 '+(page+1)+' 页';
      find('[data-prev]').disabled = !page;
      find('[data-next]').disabled = !data.more;
      if (data.image) {
        const image = new Image();
        image.alt = data.title;
        image.src = 'data:image/png;base64,' + data.image;
        area.append(image);
        for (const note of data.notes || []) {
          const description = document.createElement('p');
          description.textContent = '批注 · ' + note;
          area.append(description);
        }
        find('[data-edit]').hidden = false;
        action.querySelector('[value=delete]').disabled = data.total===1;
        if (data.total===1 && action.value==='delete') action.value='highlight';
        configure();
      } else grid(data);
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
    input.value = '';
    sheet.hidden = true;
    find('[data-sheet]').hidden = true;
    action.value = 'highlight';
    find('strong').textContent = file.filename;
    find('a').href = endpoint()+'/raw';
    find('a').download = file.filename;
    if (!dialog.open) dialog.showModal();
    const saved = scope(file.file_id);
    load(saved.office_page ?? index, saved.office_sheet);
  }
  find('[data-save]').onclick = async () => {
    if (!input.hidden && !input.value.trim()) { input.focus(); return; }
    const token = version;
    const target = action.value==='delete' ? Math.max(0,page-1) : page;
    find('[data-save]').disabled = true;
    status.textContent = '正在生成副本…';
    try {
      const copy = await apiJson(endpoint()+'/pdf-copy',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({page, action:action.value, text:input.value})});
      if (token !== version) { loadFiles(); return; }
      addFileToList(copy);
      open(copy,target);
      toast('已选择修改后的副本，原件已保留','ok');
    } catch(error) { if (token===version) status.textContent = error.message; }
    finally { find('[data-save]').disabled = false; }
  };
  sheet.onchange = () => load(0,sheet.value);
  find('[data-prev]').onclick = () => load(page-1,sheet.hidden?null:sheet.value);
  find('[data-next]').onclick = () => load(page+1,sheet.hidden?null:sheet.value);
  find('[data-close]').onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    version++;
    previewRequest?.abort();
    previewRequest = null;
    area.replaceChildren();
  };
  window.ccodeOffice = {supports,open,scope,reset,restore};
})();
