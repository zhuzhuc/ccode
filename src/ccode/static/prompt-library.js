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
    find('header').prepend(window.CCodeUI.symbol('star'));
    find('button').innerHTML = window.CCodeUI.icon('close');
    find('button').dataset.close = '';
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
    // Bind the editor to the selection at open time, never to another tab's profile.
    const scope = () => JSON.stringify([selectedProvider,
      typeof accountSlot === 'function' && ['codex','antigravity','claude'].includes(selectedProvider)
        ? accountSlot(selectedProvider) : '', getModel()]);
    const identity = scope();
    const [provider, slot, model] = JSON.parse(identity);
    const storageKey = 'ccode.prompt-profile.v1.' + identity;
    const section = document.createElement('details');
    const heading = document.createElement('summary');
    heading.style.cssText = 'cursor:pointer;overflow-wrap:anywhere;font-weight:600';
    const edit = document.createElement('textarea');
    edit.rows = 4;
    edit.maxLength = 4000;
    edit.placeholder = tr('输入回复风格或任务要求，最多 4000 字','Enter style or instructions, up to 4000 characters');
    edit.setAttribute('aria-label',tr('预设内容','Preset text'));
    edit.style.cssText = 'box-sizing:border-box;width:100%;background:var(--field);color:var(--ink);border:1px solid var(--h-line);border-radius:10px;padding:10px;font:inherit;margin:10px 0;resize:vertical';
    const presets = document.createElement('footer');
    const controls = document.createElement('footer');
    const feedback = document.createElement('small');
    feedback.setAttribute('role','status');
    section.append(heading);
    find('header').after(section);
    if (!model) {
      heading.textContent = tr('选择模型后可配置预设','Select a model to configure presets');
    } else {
      let saved = '';
      const title = tr('模型预设 · ','Model preset · ') + provider + (slot ? ' #' + slot : '') + ' / ' + model;
      function update() {
        heading.textContent = title + (edit.value !== saved ? tr(' · 未保存',' · Unsaved') :
          saved ? tr(' · 已保存',' · Saved') : '');
      }
      try { saved = localStorage.getItem(storageKey) || ''; }
      catch { feedback.textContent = tr('无法读取本机设置','Local storage unavailable'); }
      edit.value = saved;
      update();
      section.open = true;
      presets.style.marginTop = '10px';
      section.append(presets,edit,controls,feedback);
      const choices = [
        [tr('简洁','Concise'),tr('先给结论，再列出关键依据。','Lead with the conclusion, then list the key reasons.')],
        [tr('教学','Tutor'),tr('用通俗语言分步说明，附一个小例子。','Explain step by step in plain language with a small example.')],
        [tr('办公','Office'),tr('整理摘要、待办、负责人和期限。原文未说明的信息标为待确认。','Summarize decisions, actions, owners and deadlines. Mark missing details as unconfirmed.')]
      ];
      for (const [label,text] of choices) button(presets,label,()=>{
        edit.value=text; edit.oninput(); edit.focus();
      });
      const valid = () => {
        if (scope() !== identity) {
          feedback.textContent = tr('模型或账号已变化，请重新打开面板','Selection changed. Reopen the panel.');
          return false;
        }
        if (!edit.value.trim()) {
          feedback.textContent = tr('请先填写预设','Enter a preset first');
          return false;
        }
        return true;
      };
      function store(value) {
        try {
          if (value) localStorage.setItem(storageKey,value);
          else localStorage.removeItem(storageKey);
          edit.value = saved = value;
          update();
          feedback.textContent = value ? tr('已保存到本机，点击插入后再发送。','Saved locally. Insert before sending.') :
            tr('已清除此模型的预设','Preset cleared for this model');
        } catch { feedback.textContent = tr('保存失败，请检查存储空间','Could not save. Check storage.'); }
      }
      button(controls,tr('保存预设','Save preset'),()=>{ if(valid()) store(edit.value.trim()); });
      button(controls,tr('插入草稿','Insert into draft'),()=>{
        if (!valid()) return;
        const draft = $('userInput').value;
        setComposerValue((draft ? draft + '\n\n' : '') + edit.value.trim());
        dialog.close();
        $('userInput').focus();
      });
      const resetLabel = tr('恢复默认','Reset');
      const reset = button(controls,resetLabel,()=>{
        if (reset.textContent === resetLabel) { reset.textContent = tr('确认恢复','Confirm reset'); return; }
        reset.textContent = resetLabel;
        if (scope() === identity) store('');
      });
      edit.oninput = () => { reset.textContent = resetLabel; feedback.textContent=''; update(); };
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

// Built-in preference. Only the boolean is sent; saved drafts stay local.
(() => {
  const toggle = document.getElementById('clearReplies');
  if (!toggle) return;
  const key = 'ccode.clear-replies.v1';
  try { toggle.checked = localStorage.getItem(key) !== 'off'; } catch {}
  window.ccodeClearReplies = () => toggle.checked;
  toggle.onchange = () => {
    try { localStorage.setItem(key, toggle.checked ? 'on' : 'off'); }
    catch { toast(lang === 'zh' ? '设置仅本次生效' : 'Preference active for this session only','inf'); }
  };
})();
