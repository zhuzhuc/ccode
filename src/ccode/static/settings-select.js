// Modern custom dropdown UI for <select> controls across the entire app
// (Settings, Code Viewer, Terminal, MCP/Skill dialogs, Office & Artifact viewers).
// Keeps every native <select> as the single source of truth so all existing
// event listeners, i18n updates, dynamic option population, and settings search
// keep working transparently.
(() => {
  const PANEL_ID = 'settingsPanel';
  const SKIP_IDS = new Set(['modelSelect']);
  const SEARCH_THRESHOLD = 8;

  const CHECK_SVG =
    '<svg class="csel-check" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';
  const CHEVRON_SVG =
    '<svg class="csel-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>';
  const SEARCH_SVG =
    '<svg class="csel-search-ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>';

  const PROVIDER_META = {
    ollama: {
      tone: 'ollama',
      zh: '本地模型运行 · 无需 API Key',
      en: 'Local runtime · no API key needed',
      icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><circle cx="7.5" cy="7.5" r="1" fill="currentColor" stroke="none"/><circle cx="7.5" cy="16.5" r="1" fill="currentColor" stroke="none"/></svg>',
    },
    antigravity: {
      tone: 'antigravity',
      zh: 'Google 账号直连 · Gemini / Claude',
      en: 'Google sign-in · Gemini / Claude',
      icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l2.2 6.2L20.5 11l-6.3 1.8L12 19l-2.2-6.2L3.5 11l6.3-1.8L12 3z"/></svg>',
    },
    codex: {
      tone: 'codex',
      zh: 'ChatGPT 账号直连 · GPT / Codex',
      en: 'ChatGPT sign-in · GPT / Codex',
      icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="8 9 11 12 8 15"/><line x1="13" y1="15" x2="16" y2="15"/><rect x="3" y="4" width="18" height="16" rx="3"/></svg>',
    },
    claude: {
      tone: 'claude',
      zh: 'Anthropic 账号直连 · Claude Opus / Sonnet',
      en: 'Anthropic sign-in · Claude Opus / Sonnet',
      icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><line x1="12" y1="3" x2="12" y2="21"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="5.6" y1="5.6" x2="18.4" y2="18.4"/><line x1="18.4" y1="5.6" x2="5.6" y2="18.4"/></svg>',
    },
    deepseek: {
      tone: 'deepseek',
      zh: 'DeepSeek 官方 API 接口',
      en: 'DeepSeek official API',
      icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><polygon points="15.8 8.2 13.8 13.8 8.2 15.8 10.2 10.2 15.8 8.2"/></svg>',
    },
    custom: {
      tone: 'custom',
      zh: 'OpenAI 兼容接口 · 自定义地址与模型',
      en: 'OpenAI-compatible · custom base URL',
      icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="7" x2="20" y2="7"/><circle cx="9" cy="7" r="2.3" fill="currentColor" stroke="none"/><line x1="4" y1="17" x2="20" y2="17"/><circle cx="15" cy="17" r="2.3" fill="currentColor" stroke="none"/></svg>',
    },
  };

  function isZh() {
    if (typeof lang === 'string') return lang !== 'en';
    try {
      return localStorage.getItem('cyberfox_lang') !== 'en';
    } catch {
      return true;
    }
  }

  const valueDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  const indexDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'selectedIndex');

  const instances = new Map();
  let activeInstance = null;
  let uid = 0;

  function closeActive(restoreFocus) {
    if (!activeInstance) return;
    const inst = activeInstance;
    activeInstance = null;
    inst.close(restoreFocus);
  }

  function isCompactSelect(select) {
    if (select.classList.contains('cv-sb-theme') || select.classList.contains('wcc-select') || select.classList.contains('wcc-live-preset') || select.classList.contains('cv-doc-sheet')) return true;
    if (['cvSbThemeSelect', 'termShell', 'termPolicy'].includes(select.id)) return true;
    return Boolean(select.closest('.cv-statusbar, .cv-doc-bar, .term-bar, .term-hdr, .office-bar, .office-viewer, .artifact-preview-head, .usage-widget, .wcc-toolbar, .wcc-live-group, .wcc-hdr'));
  }

  function enhanceSelect(select) {
    if (!(select instanceof HTMLSelectElement)) return;
    if (instances.has(select)) return;
    if (SKIP_IDS.has(select.id) || select.hasAttribute('data-native-select')) return;
    if (!select.isConnected) return;

    const idNum = ++uid;
    const isProvider = select.id === 'providerSelect';
    const isCompact = !isProvider && isCompactSelect(select);
    const menuId = `cselMenu-${select.id || idNum}`;

    select.classList.add('csel-native');
    select.setAttribute('aria-hidden', 'true');
    select.tabIndex = -1;

    const trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'csel-trigger' + (isProvider ? ' is-provider' : '') + (isCompact ? ' is-compact' : '');
    if (select.id) trigger.dataset.for = select.id;
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-controls', menuId);

    const triggerContent = document.createElement('span');
    triggerContent.className = 'csel-trigger-main';
    const chevronWrap = document.createElement('span');
    chevronWrap.className = 'csel-chevron-wrap';
    chevronWrap.innerHTML = CHEVRON_SVG;
    trigger.append(triggerContent, chevronWrap);

    select.before(trigger);
    select._ccodeTrigger = trigger;

    const menu = document.createElement('div');
    menu.id = menuId;
    menu.className = 'csel-menu' + (isProvider ? ' is-provider' : '') + (isCompact ? ' is-compact' : '');
    menu.setAttribute('role', 'listbox');
    menu.hidden = true;

    const searchWrap = document.createElement('div');
    searchWrap.className = 'csel-search-wrap';
    searchWrap.hidden = true;
    searchWrap.innerHTML = SEARCH_SVG;
    const searchInput = document.createElement('input');
    searchInput.type = 'search';
    searchInput.className = 'csel-search';
    searchInput.autocomplete = 'off';
    searchInput.spellcheck = false;
    searchWrap.append(searchInput);

    const list = document.createElement('div');
    list.className = 'csel-list';
    menu.append(searchWrap, list);
    document.body.append(menu);

    let isOpen = false;
    let activeIndex = -1;
    let typeahead = '';
    let typeaheadTimer = 0;
    let syncQueued = false;

    function syncAria() {
      const labelledBy = select.getAttribute('aria-labelledby');
      const ariaLabel = select.getAttribute('aria-label');
      if (labelledBy) {
        trigger.setAttribute('aria-labelledby', labelledBy);
        menu.setAttribute('aria-labelledby', labelledBy);
        trigger.removeAttribute('aria-label');
      } else if (ariaLabel) {
        trigger.setAttribute('aria-label', ariaLabel);
        menu.setAttribute('aria-label', ariaLabel);
        trigger.removeAttribute('aria-labelledby');
      } else if (select.id) {
        const lbl = document.querySelector(`label[for="${CSS.escape(select.id)}"]`);
        if (lbl) {
          if (!lbl.id) lbl.id = `cselLbl-${select.id}`;
          trigger.setAttribute('aria-labelledby', lbl.id);
          menu.setAttribute('aria-labelledby', lbl.id);
        }
      }
    }

    function getSelectedOption() {
      if (select.selectedOptions && select.selectedOptions.length) {
        return select.selectedOptions[0];
      }
      if (select.selectedIndex >= 0 && select.options[select.selectedIndex]) {
        return select.options[select.selectedIndex];
      }
      return select.options[0] || null;
    }

    function renderTrigger() {
      const opt = getSelectedOption();
      const label = opt ? opt.text : '';
      const val = opt ? opt.value : '';
      trigger.hidden = select.hidden || select.style.display === 'none';
      trigger.disabled = select.disabled || select.options.length === 0;
      trigger.classList.toggle('is-placeholder', !val && select.options.length > 1 && select.selectedIndex === 0);
      trigger.title = select.title || label;

      triggerContent.replaceChildren();
      if (isProvider && PROVIDER_META[val]) {
        const meta = PROVIDER_META[val];
        const badge = document.createElement('span');
        badge.className = `csel-ico is-${meta.tone}`;
        badge.setAttribute('aria-hidden', 'true');
        badge.innerHTML = meta.icon;
        triggerContent.append(badge);
      }
      const textEl = document.createElement('span');
      textEl.className = 'csel-trigger-text';
      textEl.textContent = label;
      triggerContent.append(textEl);

      if ((trigger.hidden || trigger.disabled) && isOpen) {
        closeActive(false);
      }
    }

    function ensureMenuHost() {
      // Mount inside an open <dialog> so the menu renders inside its top layer above ::backdrop.
      const host = select.closest('dialog[open]') || document.body;
      if (menu.parentElement !== host) host.append(menu);
    }

    function positionMenu() {
      if (!isOpen) return;
      ensureMenuHost();
      const trigRect = trigger.getBoundingClientRect();
      if (!trigRect.width || !trigRect.height) {
        closeActive(false);
        return;
      }
      const panel = select.closest(`#${PANEL_ID}`);
      const bodyEl = panel?.querySelector('.settings-body');
      if (bodyEl) {
        const bodyRect = bodyEl.getBoundingClientRect();
        if (trigRect.bottom < bodyRect.top + 4 || trigRect.top > bodyRect.bottom - 4) {
          closeActive(false);
          return;
        }
      }

      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const gap = 6;
      const edgePad = 10;
      const minW = isCompact ? 176 : 196;
      const width = Math.min(Math.max(trigRect.width, minW), vw - edgePad * 2);
      const maxLeft = Math.max(edgePad, vw - width - edgePad);
      const left = Math.min(Math.max(edgePad, trigRect.left), maxLeft);

      const spaceBelow = vh - trigRect.bottom - gap - edgePad;
      const spaceAbove = trigRect.top - gap - edgePad;

      menu.style.left = `${Math.round(left)}px`;
      menu.style.width = `${Math.round(width)}px`;

      const prevMaxH = list.style.maxHeight;
      list.style.maxHeight = 'none';
      const searchH = searchWrap.hidden ? 0 : searchWrap.offsetHeight + 6;
      const naturalListH = list.scrollHeight;
      list.style.maxHeight = prevMaxH;

      const capH = isCompact ? 300 : 340;
      const desiredTotal = Math.min(naturalListH + searchH + 14, capH);
      const openUp = spaceBelow < Math.min(desiredTotal, 220) && spaceAbove > spaceBelow;
      const avail = Math.max(110, Math.min(capH, openUp ? spaceAbove : spaceBelow));

      menu.classList.toggle('is-up', openUp);
      if (openUp) {
        menu.style.top = 'auto';
        menu.style.bottom = `${Math.round(vh - trigRect.top + gap)}px`;
      } else {
        menu.style.bottom = 'auto';
        menu.style.top = `${Math.round(trigRect.bottom + gap)}px`;
      }
      list.style.maxHeight = `${Math.max(84, avail - searchH - 14)}px`;
    }

    function setActiveOption(idx, scroll = true) {
      const items = [...list.querySelectorAll('.csel-option:not(:disabled)')];
      if (!items.length) {
        activeIndex = -1;
        return;
      }
      const clamped = ((idx % items.length) + items.length) % items.length;
      activeIndex = clamped;
      items.forEach((btn, i) => {
        btn.classList.toggle('is-active', i === clamped);
      });
      if (scroll) {
        items[clamped].scrollIntoView({ block: 'nearest' });
      }
    }

    function selectOptionIndex(optIndex) {
      if (optIndex < 0 || optIndex >= select.options.length) return;
      const opt = select.options[optIndex];
      if (!opt || opt.disabled || select.disabled) return;
      const changed = select.selectedIndex !== optIndex;
      indexDesc.set.call(select, optIndex);
      renderTrigger();
      closeActive(true);
      if (changed) {
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }

    function renderMenu() {
      const query = searchWrap.hidden ? '' : searchInput.value.trim().toLowerCase();
      const zh = isZh();
      const frag = document.createDocumentFragment();
      let selectedVisibleIdx = -1;
      let visibleCount = 0;

      const skipEmptyPlaceholder = select.id === 'cloudModelSelect' || select.id === 'favoriteModels';
      Array.from(select.options).forEach((opt, optIndex) => {
        const text = opt.text || '';
        const val = opt.value || '';
        if (skipEmptyPlaceholder && !val && optIndex === 0) return;
        const meta = isProvider ? PROVIDER_META[val] : null;
        const sub = meta ? (zh ? meta.zh : meta.en) : '';

        if (query) {
          const hay = `${text} ${val} ${sub}`.toLowerCase();
          if (!hay.includes(query)) return;
        }

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'csel-option' + (isProvider ? ' is-provider' : '');
        btn.setAttribute('role', 'option');
        const isSel = optIndex === select.selectedIndex;
        btn.setAttribute('aria-selected', String(isSel));
        btn.disabled = opt.disabled;
        btn.dataset.optIndex = String(optIndex);

        if (meta) {
          const ico = document.createElement('span');
          ico.className = `csel-ico is-${meta.tone}`;
          ico.setAttribute('aria-hidden', 'true');
          ico.innerHTML = meta.icon;
          btn.append(ico);

          const body = document.createElement('span');
          body.className = 'csel-opt-body';
          const title = document.createElement('span');
          title.className = 'csel-opt-title';
          title.textContent = text;
          const desc = document.createElement('span');
          desc.className = 'csel-opt-desc';
          desc.textContent = sub;
          body.append(title, desc);
          btn.append(body);
        } else {
          const title = document.createElement('span');
          title.className = 'csel-opt-title';
          title.textContent = text;
          btn.append(title);
        }

        const checkSlot = document.createElement('span');
        checkSlot.className = 'csel-check-slot';
        checkSlot.setAttribute('aria-hidden', 'true');
        if (isSel) checkSlot.innerHTML = CHECK_SVG;
        btn.append(checkSlot);

        const currentVisibleIdx = visibleCount;
        if (!btn.disabled) {
          if (isSel) selectedVisibleIdx = currentVisibleIdx;
          visibleCount++;
          btn.addEventListener('pointerenter', () => setActiveOption(currentVisibleIdx, false));
          btn.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            selectOptionIndex(optIndex);
          });
        }

        frag.append(btn);
      });

      if (!frag.childNodes.length) {
        const empty = document.createElement('div');
        empty.className = 'csel-empty';
        empty.textContent = zh ? '没有匹配的选项' : 'No matching options';
        frag.append(empty);
      }

      list.replaceChildren(frag);
      activeIndex = -1;
      positionMenu();
      if (isOpen && visibleCount > 0) {
        setActiveOption(selectedVisibleIdx >= 0 ? selectedVisibleIdx : 0, true);
      }
    }

    function open() {
      if (isOpen || trigger.disabled || trigger.hidden) return;
      closeActive(false);

      // Close #modelChoices if open so two popups never overlap.
      const modelChoices = document.getElementById('modelChoices');
      const modelPicker = document.getElementById('modelPicker');
      if (modelChoices && !modelChoices.hidden) {
        modelChoices.hidden = true;
        modelPicker?.setAttribute('aria-expanded', 'false');
      }

      isOpen = true;
      activeInstance = api;
      syncAria();

      const useSearch = !isProvider && select.options.length >= SEARCH_THRESHOLD;
      searchWrap.hidden = !useSearch;
      if (useSearch) {
        searchInput.value = '';
        searchInput.placeholder = isZh() ? '搜索选项…' : 'Filter options…';
        searchInput.setAttribute('aria-label', searchInput.placeholder);
      }

      menu.hidden = false;
      menu.classList.remove('is-open');
      trigger.setAttribute('aria-expanded', 'true');
      renderMenu();

      requestAnimationFrame(() => {
        if (!isOpen) return;
        menu.classList.add('is-open');
        if (useSearch) {
          searchInput.focus({ preventScroll: true });
        } else {
          const activeBtn = list.querySelector('.csel-option.is-active');
          activeBtn?.focus({ preventScroll: true });
        }
      });
    }

    function close(restoreFocus = false) {
      if (!isOpen) return;
      isOpen = false;
      menu.classList.remove('is-open');
      menu.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
      if (restoreFocus && !trigger.disabled && !trigger.hidden) {
        trigger.focus({ preventScroll: true });
      }
    }

    function sync() {
      syncQueued = false;
      if (!select.isConnected) {
        destroy();
        return;
      }
      syncAria();
      renderTrigger();
      if (isOpen) renderMenu();
    }

    function scheduleSync() {
      if (syncQueued) return;
      syncQueued = true;
      queueMicrotask(sync);
    }

    function destroy() {
      if (activeInstance === api) activeInstance = null;
      mo.disconnect();
      menu.remove();
      trigger.remove();
      delete select._ccodeTrigger;
      instances.delete(select);
    }

    // Intercept programmatic select.value / select.selectedIndex writes.
    if (valueDesc && valueDesc.configurable) {
      Object.defineProperty(select, 'value', {
        configurable: true,
        get() { return valueDesc.get.call(this); },
        set(v) {
          valueDesc.set.call(this, v);
          renderTrigger();
          if (isOpen) scheduleSync();
        },
      });
    }
    if (indexDesc && indexDesc.configurable) {
      Object.defineProperty(select, 'selectedIndex', {
        configurable: true,
        get() { return indexDesc.get.call(this); },
        set(v) {
          indexDesc.set.call(this, v);
          renderTrigger();
          if (isOpen) scheduleSync();
        },
      });
    }

    trigger.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (isOpen) closeActive(false);
      else open();
    });

    trigger.addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
        e.preventDefault();
        e.stopPropagation();
        if (!isOpen) open();
      }
    });

    searchInput.addEventListener('input', () => {
      renderMenu();
    });

    menu.addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      const items = [...list.querySelectorAll('.csel-option:not(:disabled)')];

      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        closeActive(true);
        return;
      }
      if (e.key === 'Tab') {
        closeActive(false);
        return;
      }
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        e.stopPropagation();
        if (items.length) {
          setActiveOption(activeIndex < 0 ? 0 : activeIndex + 1, true);
          if (searchWrap.hidden) items[activeIndex]?.focus({ preventScroll: true });
        }
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        e.stopPropagation();
        if (items.length) {
          setActiveOption(activeIndex <= 0 ? items.length - 1 : activeIndex - 1, true);
          if (searchWrap.hidden) items[activeIndex]?.focus({ preventScroll: true });
        }
        return;
      }
      if (e.key === 'Home' && searchWrap.hidden) {
        e.preventDefault();
        setActiveOption(0, true);
        items[0]?.focus({ preventScroll: true });
        return;
      }
      if (e.key === 'End' && searchWrap.hidden) {
        e.preventDefault();
        setActiveOption(items.length - 1, true);
        items[items.length - 1]?.focus({ preventScroll: true });
        return;
      }
      if (e.key === 'Enter' || (e.key === ' ' && searchWrap.hidden)) {
        if (items.length && activeIndex >= 0 && items[activeIndex]) {
          e.preventDefault();
          e.stopPropagation();
          selectOptionIndex(Number(items[activeIndex].dataset.optIndex));
        }
        return;
      }
      // Type-ahead when search box is not active
      if (searchWrap.hidden && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
        typeahead += e.key.toLowerCase();
        clearTimeout(typeaheadTimer);
        typeaheadTimer = setTimeout(() => { typeahead = ''; }, 550);
        const matchIdx = items.findIndex(btn => btn.textContent.trim().toLowerCase().includes(typeahead));
        if (matchIdx >= 0) {
          setActiveOption(matchIdx, true);
          items[matchIdx].focus({ preventScroll: true });
        }
      }
    });

    select.addEventListener('change', scheduleSync);

    const mo = new MutationObserver(scheduleSync);
    mo.observe(select, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['hidden', 'style', 'disabled', 'selected', 'value', 'label', 'aria-label', 'aria-labelledby'],
    });

    const api = {
      select,
      trigger,
      menu,
      open,
      close,
      positionMenu,
      sync,
      destroy,
    };

    instances.set(select, api);
    sync();
  }

  function init() {
    const panel = document.getElementById(PANEL_ID);
    let scanQueued = false;

    function scan() {
      scanQueued = false;
      document.querySelectorAll('select').forEach(sel => enhanceSelect(sel));
      for (const [sel, inst] of instances.entries()) {
        if (!sel.isConnected) inst.destroy();
      }
    }

    function scheduleScan() {
      if (scanQueued) return;
      scanQueued = true;
      queueMicrotask(scan);
    }

    scan();

    // Watch the whole document for dynamically added/removed selects (Code Viewer,
    // MCP/Skill dialogs, Appearance, Windows Desktop, Office/Artifact viewers).
    new MutationObserver((records) => {
      let needsScan = false;
      for (const rec of records) {
        if (rec.target.closest?.('.harness-answer, #termLog, #termPtyScreen')) continue;
        if (rec.type === 'childList') {
          for (const node of rec.addedNodes) {
            if (node.nodeType !== 1) continue;
            if (node.tagName === 'SELECT' || node.querySelector?.('select')) {
              needsScan = true;
              break;
            }
          }
          if (!needsScan) {
            for (const node of rec.removedNodes) {
              if (node.nodeType !== 1) continue;
              if (node.tagName === 'SELECT' || node.querySelector?.('select')) {
                needsScan = true;
                break;
              }
            }
          }
        }
        if (needsScan) break;
      }
      if (needsScan) scheduleScan();
    }).observe(document.body, { childList: true, subtree: true });

    if (panel) {
      new MutationObserver(() => {
        if (!panel.classList.contains('open')) closeActive(false);
      }).observe(panel, { attributes: true, attributeFilter: ['class'] });
      panel.querySelectorAll('[data-settings-section]').forEach(btn => {
        btn.addEventListener('click', () => closeActive(false));
      });
    }

    // Delegate label[for] and wrapping <label> clicks to open/focus the custom trigger
    document.addEventListener('click', (e) => {
      const label = e.target.closest?.('label');
      if (!label) return;
      if (e.target.closest?.('.csel-trigger, .csel-menu')) return;
      let sel = null;
      const targetId = label.getAttribute('for');
      if (targetId) sel = document.getElementById(targetId);
      else sel = label.querySelector('select.csel-native');
      if (sel && sel._ccodeTrigger && !sel._ccodeTrigger.disabled && !sel._ccodeTrigger.hidden) {
        e.preventDefault();
        sel._ccodeTrigger.focus();
        sel._ccodeTrigger.click();
      }
    });

    // Close active dropdown when clicking outside
    document.addEventListener('pointerdown', (e) => {
      if (!activeInstance) return;
      if (activeInstance.menu.contains(e.target) || activeInstance.trigger.contains(e.target)) return;
      const label = e.target.closest?.('label');
      if (label && (label.getAttribute('for') === activeInstance.select.id || label.contains(activeInstance.trigger))) return;
      closeActive(false);
    }, true);

    // Reposition on scroll inside containers (ignoring scroll inside the dropdown list itself)
    document.addEventListener('scroll', (e) => {
      if (!activeInstance) return;
      if (activeInstance.menu.contains(e.target)) return;
      activeInstance.positionMenu();
    }, { capture: true, passive: true });

    window.addEventListener('resize', () => {
      if (activeInstance) activeInstance.positionMenu();
    }, { passive: true });

    window.ccodeSyncSettingsSelects = () => {
      scan();
      for (const inst of instances.values()) inst.sync();
    };
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
