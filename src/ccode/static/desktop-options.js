// Desktop preferences never serialize provider settings, login state or API keys.
(() => {
  const key = 'ccode.extra-shortcuts.v1';
  const auto = 'ccode.check-release';
  const last = 'ccode.release-checked';
  const tr = (zh,en) => lang === 'zh' ? zh : en;
  const actions = {
    search: ['对话内搜索','Find in chat',()=>window.CcodeLongform.toggleSearch(true)],
    prompts: ['常用提示词','Saved prompts',()=>window.ccodeOpenPrompts()],
    palette: ['命令面板','Command palette',()=>togglePalette()],
    settings: ['设置','Settings',()=>openSettings()],
    chat: ['新建对话','New chat',()=>$('newThreadBtn').click()]
  };
  function bindings() {
    try {
      const source = JSON.parse(localStorage.getItem(key) || '{}');
      return Object.fromEntries(Object.entries(source).filter(([id,k])=>Object.hasOwn(actions,id) && /^[A-Z]$/.test(k)));
    } catch { return {}; }
  }
  document.addEventListener('keydown',event=>{
    if (event.defaultPrevented || event.isComposing || event.repeat || !event.altKey || event.shiftKey ||
        event.getModifierState('AltGraph') || document.querySelector('dialog[open],#settingsPanel.open,#cmdkOverlay:not([hidden])')) return;
    const mac = window.CCodeShortcuts?.mac;
    if (mac ? !event.metaKey || event.ctrlKey : !event.ctrlKey || event.metaKey) return;
    const found = Object.entries(bindings()).find(([,letter])=>event.code === 'Key'+letter);
    if (!found) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    actions[found[0]][2]();
  },true);

  let checking;
  async function checkRelease(manual) {
    if (checking) return checking;
    checking = (async()=>{
      try {
        const data = await apiJson('/api/desktop/release',{cache:'no-store'});
        localStorage.setItem(last,String(Date.now()));
        const label = !data.latest ? tr('暂无正式发布','No published releases') :
          data.newer ? tr('发现新版本 ','Update available ')+data.latest : tr('已是最新正式版','Up to date');
        if (manual || data.newer) toast(label+' · '+tr('当前 ','Current ')+data.current,'inf');
      } catch (error) { if (manual) toast(error.message,'err'); }
      finally { checking = null; }
    })();
    return checking;
  }
  function scheduledCheck() {
    if (document.hidden || !navigator.onLine || localStorage.getItem(auto) !== '1') return;
    if (Date.now()-Number(localStorage.getItem(last)||0) >= 86400000) checkRelease(false);
  }
  setInterval(scheduledCheck,3600000);
  window.addEventListener('online',scheduledCheck);
  document.addEventListener('visibilitychange',scheduledCheck);
  window.addEventListener('load',()=>setTimeout(scheduledCheck,3000));

  async function backup() {
    flushComposerDraft();
    const data = await apiJson('/api/chats/backup',{cache:'no-store'});
    const threads = readThreads();
    // Include local-only chats that have not reached the model yet.
    for (const thread of threads) {
      const cid = thread.conv_id || thread.id;
      if (Object.hasOwn(data.chats,cid)) continue;
      const messages = (thread.messages || []).filter(m=>['user','agent'].includes(m.type || m.t) && (m.text || m.x))
        .map(m=>({role:(m.type || m.t)==='user'?'user':'assistant',content:m.text || m.x}));
      if (messages.length) data.chats[cid] = messages;
    }
    data.preferences = {shortcuts:bindings(), prompts:JSON.parse(localStorage.getItem('ccode.prompts.v1') || '[]'),
      appearance:JSON.parse(localStorage.getItem('ccode_appearance_v1') || '{}')};
    data.labels = [];
    for (const cid of Object.keys(data.chats)) {
      const thread = threads.find(item=>(item.conv_id || item.id)===cid);
      const draftKey = 'cyberfox_draft_'+cid;
      data.labels.push({cid,title:thread?.title,pinned:!!thread?.pinned,archived:!!thread?.archived,
        draft:temporaryDrafts.get(draftKey) ?? localStorage.getItem(draftKey) ?? ''});
    }
    const a = document.createElement('a');
    a.download = 'ccode-history-'+new Date().toISOString().slice(0,10)+'.json';
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}));
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }

  function chooseBackup(applyStyle, file) {
    file.value = '';
    file.onchange = async()=>{
      const chosen = file.files[0];
      if (!chosen) return;
      try {
        const data = JSON.parse(await chosen.text());
        if (data.version !== 1 || !data.chats || !Array.isArray(data.labels)) throw Error(tr('备份格式不正确','Invalid backup'));
        const count = Object.keys(data.chats).length;
        if (Array.isArray(data.chats) || data.labels.some(entry=>!entry || typeof entry.cid !== 'string')) throw Error(tr('备份格式不正确','Invalid backup'));
        const dialog = document.createElement('dialog');
        dialog.id = 'restoreConfirm';
        dialog.innerHTML = '<p></p><label><input type="checkbox"> </label><footer><button type="button"></button><button type="button"></button></footer>';
        dialog.querySelector('p').textContent = tr('将新增 '+count+' 个独立对话，不覆盖已有历史。','Import '+count+' separate conversations without replacing history.');
        const label = dialog.querySelector('label');
        label.append(tr('同时替换本机外观、快捷键和提示词','Also replace style, shortcuts and saved prompts'));
        const [cancel,ok] = dialog.querySelectorAll('button');
        cancel.textContent = tr('取消','Cancel');
        ok.textContent = tr('确认恢复','Restore');
        cancel.onclick = ()=>dialog.close();
        dialog.onclose = ()=>dialog.remove();
        document.body.append(dialog);
        dialog.showModal();
        ok.onclick = async()=>{
          ok.disabled = cancel.disabled = true;
          dialog.oncancel = e=>e.preventDefault();
          let imported = false;
          try {
            const prefs = data.preferences;
            const include = label.querySelector('input').checked;
            if (include && (!prefs || !Array.isArray(prefs.prompts) || !prefs.prompts.every(p=>typeof p==='string' && p.trim()) ||
                new Blob([JSON.stringify(prefs.prompts)]).size>1048576)) throw Error(tr('偏好格式不正确','Invalid preferences'));
            if (!count && !include) throw Error(tr('没有可恢复的对话','No chats to restore'));
            const {mapping} = count ? await apiJson('/api/chats/restore',{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({version:1,chats:data.chats})}) : {mapping:{}};
            imported = count > 0;
            const titles = new Map(data.labels.map(entry=>[entry.cid,entry]));
            const restored = [];
            for (const [old,cid] of Object.entries(mapping)) {
              const meta = titles.get(old);
              const messages = data.chats[old].slice(-10).map(m=>({type:m.role==='user'?'user':'agent',text:m.content}));
              const title = typeof meta?.title === 'string' && meta.title ? meta.title.slice(0,120) : threadTitle(messages);
              restored.push({id:'thread_'+crypto.randomUUID(),conv_id:cid,title,custom_title:true,
                messages,updated_at:Date.now(),pinned:!!meta?.pinned,archived:!!meta?.archived});
              if (typeof meta?.draft === 'string' && meta.draft) localStorage.setItem('cyberfox_draft_'+cid,meta.draft);
            }
            if (restored.length) {
              // Never evict an existing local snapshot just to display an import.
              const existing = readThreads();
              const room = Math.max(0,40-existing.length);
              const merged = [...existing,...restored.slice(0,room)];
              const overflow = restored.slice(room).map(({conv_id,title})=>({conv_id,title}));
              if (overflow.length) {
                const saved = JSON.parse(localStorage.getItem('ccode.restore-index') || '[]');
                localStorage.setItem('ccode.restore-index',JSON.stringify([...overflow,...saved]));
              }
              localStorage.setItem('cyberfox_threads',JSON.stringify(merged));
              threadTitles = null;
              renderThreadList(merged);
            }
            if (include) {
              applyStyle(prefs.appearance);
              localStorage.setItem(key,JSON.stringify(prefs.shortcuts || {}));
              localStorage.setItem('ccode.prompts.v1',JSON.stringify(prefs.prompts));
            }
            window.ccodeRefreshAppearance();
            toast(tr('恢复完成，完整历史可通过命令面板搜索','Restored. Search full history via the command palette.'),'ok');
          } catch(error) {
            toast(imported ? tr('对话已导入，部分本地偏好或列表未恢复，请勿重复导入','Chats imported. Some local settings were not restored. Do not import again.') : error.message,'err');
          } finally { dialog.close(); }
        };
      } catch(error) { toast(error.message,'err'); }
    };
    file.click();
  }
  window.ccodeDesktopOptions = (host,group,row,applyStyle)=>{
    group(tr('附加快捷键','Additional shortcuts'));
    const values = bindings();
    for (const [id,[zh,en]] of Object.entries(actions)) {
      const select = document.createElement('select');
      select.add(new Option(tr('未设置','None'),''));
      for (const letter of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') {
        if (letter==='C') continue;
        select.add(new Option((window.CCodeShortcuts?.mac?'⌘⌥':'Ctrl+Alt+')+letter,letter));
      }
      select.value = values[id] || '';
      select.onchange = ()=>{
        if (select.value && Object.values(values).includes(select.value)) {
          select.value = values[id] || '';
          toast(tr('该键已被使用','Shortcut in use'),'inf');
          return;
        }
        if (select.value) values[id] = select.value;
        else delete values[id];
        localStorage.setItem(key,JSON.stringify(values));
      };
      row(tr(zh,en),select);
    }
    group(tr('对话备份与版本','Chat backup and releases'));
    const note = document.createElement('p');
    note.textContent = tr('明文备份包含已保存的对话正文、对应草稿、提示词、外观及快捷键。请妥善保管。附件、账号、密钥配置及工具日志不包含在内。','Plain text backup includes saved messages, related drafts, prompts, style and shortcuts. Excludes attachments, account settings, keys and tool logs.');
    host.append(note);
    const controls = document.createElement('div');
    controls.className = 'appearance-actions';
    host.append(controls);
    function action(text,fn) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-s';
      button.textContent = text;
      button.onclick = async()=>{
        button.disabled = true;
        try { await fn(); } catch(error) { toast(error.message,'err'); }
        finally { button.disabled=false; }
      };
      controls.append(button);
    }
    action(tr('备份对话','Back up'),backup);
    const file = document.createElement('input');
    file.type = 'file';
    file.hidden = true;
    file.id = 'restoreBackupFile';
    file.accept = '.json';
    controls.append(file);
    action(tr('导入备份','Restore'),()=>chooseBackup(applyStyle,file));
    const overflow = JSON.parse(localStorage.getItem('ccode.restore-index') || '[]');
    if (overflow.length) {
      const pick = document.createElement('select');
      pick.add(new Option(tr('选择已恢复对话','Select a restored chat'),''));
      for (const item of overflow) pick.add(new Option(item.title,item.conv_id));
      pick.onchange = ()=>{
        if (!pick.value) return;
        closeSettings();
        openGlobalSearchHit(pick.value,'');
      };
      row(tr('其他恢复记录','More imported chats'),pick);
    }
    action(tr('检查更新','Check for updates'),()=>checkRelease(true));
    const enabled = document.createElement('input');
    enabled.type = 'checkbox';
    enabled.checked = localStorage.getItem(auto)==='1';
    enabled.onchange = ()=>{localStorage.setItem(auto,enabled.checked?'1':'0'); scheduledCheck();};
    row(tr('自动检查 GitHub 正式版（每天）','Check GitHub releases daily'),enabled);
    group(tr('办公附件与图片','Documents and images'));
    const summary = document.createElement('p');
    summary.textContent = tr('单独导出当前文件库的办公附件和图片。ZIP 未加密，最多 512 MB。导入会跳过重复内容，不自动发送。','Export documents and images separately. Unencrypted ZIP up to 512 MB. Import skips duplicates and never sends attachments.');
    host.append(summary);
    const docs = document.createElement('div');
    docs.className = 'appearance-actions';
    host.append(docs);
    const download = document.createElement('button');
    const upload = document.createElement('button');
    const zip = document.createElement('input');
    zip.type = 'file';
    zip.accept = '.zip';
    zip.hidden = true;
    zip.id = 'restoreDocumentsFile';
    download.className = upload.className = 'btn btn-s';
    download.type = upload.type = 'button';
    download.textContent = tr('导出附件 ZIP','Export documents');
    upload.textContent = tr('导入附件 ZIP','Import documents');
    download.onclick = async()=>{
      download.disabled = true;
      try {
        const response = await fetch('/api/desktop/documents.zip',{cache:'no-store'});
        if (!response.ok) throw Error((await response.json()).detail);
        const a = document.createElement('a');
        a.href = URL.createObjectURL(await response.blob());
        a.download = 'ccode-documents.zip';
        a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      } catch(error) { toast(error.message,'err'); }
      finally { download.disabled = false; }
    };
    upload.onclick = ()=>{zip.value=''; zip.click();};
    zip.onchange = async()=>{
      if (!zip.files[0]) return;
      const form = new FormData();
      form.append('file',zip.files[0]);
      upload.disabled = true;
      try {
        const result = await apiJson('/api/desktop/documents/restore',{method:'POST',body:form});
        await loadFiles();
        toast(tr('已导入 '+result.imported+' 份，跳过 '+result.skipped+' 份重复文件',result.imported+' imported, '+result.skipped+' duplicates skipped'),'ok');
      } catch(error) { toast(error.message,'err'); }
      finally { upload.disabled = false; }
    };
    docs.append(download,upload,zip);

  };
})();
