// Keep the provider select as the source of truth, including async catalog updates.
(() => {
  const select = document.getElementById('modelSelect');
  if (!select) return;
  const line = select.parentElement;
  const trigger = document.createElement('button');
  trigger.id = 'modelPicker';
  trigger.type = 'button';
  trigger.setAttribute('aria-labelledby', 'settingsModelLabel modelPicker');
  trigger.setAttribute('aria-controls', 'modelChoices');
  trigger.setAttribute('aria-expanded', 'false');
  const panel = document.createElement('div');
  panel.id = 'modelChoices';
  panel.hidden = true;
  const search = document.createElement('input');
  search.type = 'search';
  const list = document.createElement('div');
  list.className = 'model-results';
  panel.append(search, list);
  select.before(trigger);
  line.after(panel);
  select.hidden = true;

  function close() {
    panel.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
  }
  function render() {
    const query = search.value.trim().toLowerCase();
    const focused = list.contains(document.activeElement) ? document.activeElement.value : null;
    let restoreFocus;
    const fragment = document.createDocumentFragment();
    for (const option of select.options) {
      if (!option.value || ![option.text, option.value].some(s => s.toLowerCase().includes(query))) continue;
      const item = document.createElement('button');
      item.type = 'button';
      item.disabled = option.disabled;
      item.value = option.value;
      if (!item.disabled && item.value === focused) restoreFocus = item;
      item.setAttribute('aria-pressed', String(option.selected));
      item.textContent = option.text;
      if (option.text !== option.value) {
        const id = document.createElement('small');
        id.textContent = option.value;
        item.append(id);
      }
      item.onclick = () => {
        if (option.parentElement !== select || select.disabled) return;
        close();
        select.value = option.value;
        select.dispatchEvent(new Event('change', {bubbles:true}));
        trigger.focus();
      };
      fragment.append(item);
    }
    if (!fragment.childNodes.length) fragment.append(lang === 'zh' ? '没有匹配的模型' : 'No matching models');
    list.replaceChildren(fragment);
    if (focused !== null) (restoreFocus || search).focus();
    else if (document.activeElement === search) list.scrollTop = 0;
  }
  function sync() {
    trigger.hidden = select.style.display === 'none';
    trigger.disabled = select.disabled || !Array.from(select.options).some(o => o.value && !o.disabled);
    const option = select.selectedOptions[0];
    trigger.textContent = option?.text || (lang === 'zh' ? '暂无可选模型' : 'No models available');
    trigger.title = option?.value || '';
    if (trigger.hidden || trigger.disabled) close();
    else if (!panel.hidden) render();
  }
  trigger.onclick = () => {
    if (!panel.hidden) return close();
    panel.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    search.value = '';
    search.placeholder = lang === 'zh' ? '搜索模型名称或 ID' : 'Search by model name or ID';
    search.setAttribute('aria-label', search.placeholder);
    render();
    search.focus();
    list.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
  };
  search.oninput = render;
  panel.onkeydown = event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (!['Escape', 'ArrowDown', 'ArrowUp', 'Enter'].includes(event.key)) return;
    const items = [...list.querySelectorAll('button:enabled')];
    const index = items.indexOf(event.target);
    if (event.key === 'Escape') { close(); trigger.focus(); }
    else if (event.key === 'ArrowDown') items[index+1]?.focus();
    else if (event.key === 'ArrowUp') (index < 0 ? items.at(-1) : items[index-1] || search)?.focus();
    else if (event.key === 'Enter' && event.target === search) items[0]?.click();
    else return;
    event.preventDefault();
    event.stopPropagation();
  };
  document.addEventListener('click', event => {
    if (!panel.hidden && !panel.contains(event.target) && event.target !== trigger) close();
  });
  new MutationObserver(sync).observe(select, {childList:true, subtree:true, characterData:true, attributes:true, attributeFilter:['style','disabled','selected','value','label']});
  select.addEventListener('change', sync);
  window.ccodeSyncSettingsModel = sync;
  sync();
})();
