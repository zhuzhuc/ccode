// Local, explicitly saved text only. Loading a prompt never submits a message.
(() => {
  const key = 'ccode.prompts.v1';
  const tr = (zh,en) => lang === 'zh' ? zh : en;
  function validate(items) {
    if (!Array.isArray(items) || items.some(item => typeof item !== 'string' || !item.trim())) throw Error();
    const result = [...new Set(items)];
    if (new Blob([JSON.stringify(result)]).size > 1024 * 1024) throw Error();
    return result;
  }
  function open() {
    let prompts;
    try { prompts = validate(JSON.parse(localStorage.getItem(key) || '[]')); }
    catch { toast(tr('无法读取提示词收藏','Cannot read saved prompts'),'err'); return; }
    const dialog = document.createElement('dialog');
    dialog.id = 'promptLibrary';
    dialog.setAttribute('aria-labelledby','promptTitle');
    dialog.innerHTML = '<header><strong id="promptTitle"></strong><button type="button">×</button></header><input type="search"><div class="prompt-list"></div><footer></footer><small role="status"></small>';
    const find = selector => dialog.querySelector(selector);
    find('strong').textContent = tr('常用提示词','Saved prompts');
    find('button').setAttribute('aria-label',tr('关闭','Close'));
    find('button').onclick = () => dialog.close();
    const search = find('input'), list = find('.prompt-list'), status = find('small');
    search.placeholder = tr('搜索提示词','Search prompts');
    search.setAttribute('aria-label',search.placeholder);
    const hint = tr('仅保存在本机。插入后可编辑，不会自动发送。','Saved locally. Insert to edit before sending.');
    function button(host,label,fn) {
      const el = document.createElement('button');
      el.type = 'button';
      el.textContent = label;
      el.onclick = fn;
      host.append(el);
      return el;
    }
    function save(items) {
      try {
        const next = validate(items);
        localStorage.setItem(key,JSON.stringify(next));
        prompts = next;
        search.value = '';
        render();
      } catch { status.textContent = tr('请检查格式和存储空间，收藏上限为 1 MB。','Check format and storage. Library limit is 1 MB.'); }
    }
    function render() {
      status.textContent = hint;
      list.replaceChildren();
      const query = search.value.trim().toLowerCase();
      for (const prompt of prompts) {
        if (!prompt.toLowerCase().includes(query)) continue;
        const row = document.createElement('div');
        list.append(row);
        const insert = button(row,prompt,()=>{
          const draft = $('userInput').value;
          setComposerValue(draft ? draft + '\n\n' + prompt : prompt);
          dialog.close();
          $('userInput').focus();
        });
        insert.title = prompt;
        const remove = button(row,tr('删除','Remove'),()=>{
          remove.textContent = tr('确认删除','Confirm');
          remove.onclick = () => save(prompts.filter(value => value !== prompt));
        });
      }
      if (!list.childElementCount) list.textContent = prompts.length ? tr('没有匹配结果','No matches') : tr('在输入框写好提示词，然后点击下方收藏。','Write a prompt in the composer and save it below.');
    }
    const footer = find('footer');
    button(footer,tr('收藏当前草稿','Save current draft'),()=>{
      const draft = $('userInput').value.trim();
      if (!draft) { status.textContent = tr('输入框为空','The composer is empty'); return; }
      save([draft,...prompts]);
    });
    button(footer,tr('导出','Export'),()=>{
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([JSON.stringify(prompts)],{type:'application/json'}));
      a.download = 'ccode-prompts.json';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
    });
    button(footer,tr('合并导入','Import and merge'),()=>{
      const file = document.createElement('input');
      file.type = 'file';
      file.accept = '.json';
      file.onchange = async () => {
        try {
          if (file.files[0].size > 1024 * 1024) throw Error();
          const imported = validate(JSON.parse(await file.files[0].text()));
          if (dialog.open) save([...prompts,...imported]);
        } catch { status.textContent = tr('请选择 1 MB 以内的提示词 JSON 文件','Select a prompt JSON file up to 1 MB'); }
      };
      file.click();
    });
    search.oninput = render;
    dialog.onclose = () => dialog.remove();
    document.body.append(dialog);
    render();
    dialog.showModal();
    search.focus();
  }
  window.ccodeOpenPrompts = open;
})();
