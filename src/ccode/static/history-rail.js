/* Conversation rail owns preview visibility, navigation and pointer animation. */
(function (root) {
  let railMotionFrame = 0;
  let railHideTimer = 0;
  let pinnedRailIndex = -1;
  let hoveredRailIndex = -1;
  let currentEntries = [];
  let chatEventsBound = false;
  let railEventsBound = false;

  let railResizeObs = null;

  function railMaxVisible() {
    const viewport = $('chatScroll')?.getBoundingClientRect?.();
    const availH = viewport && viewport.height > 0
      ? Math.max(100, Math.min(360, Math.round(viewport.height - 40)))
      : 320;
    return Math.max(6, Math.min(28, Math.floor((availH - 12) / 13)));
  }

  // Pin the message-nav rail cleanly inside the free right gutter of the chat area.
  // Automatically hides when rightbar / narrow viewport leaves < 40px gutter so it
  // NEVER overlaps code blocks, SVG previews, or the scrollbar.
  function positionChatRail() {
    const rail = $('chatRail');
    const chat = $('chatScroll');
    const msgs = $('chatMessages');
    if (!rail) return;
    const viewport = chat?.getBoundingClientRect?.();
    const msgsRect = msgs?.getBoundingClientRect?.();
    const availH = viewport && viewport.height > 0
      ? Math.max(100, Math.min(360, Math.round(viewport.height - 40)))
      : 320;
    if (viewport && viewport.height > 0) {
      rail.style.top = Math.round(viewport.top + viewport.height / 2) + 'px';
      rail.style.maxHeight = availH + 'px';
    }
    if (viewport && viewport.width > 0 && msgsRect && msgsRect.width > 0) {
      const gutterRight = viewport.right - msgsRect.right;
      const crowded = gutterRight < 40;
      rail.classList.toggle('is-crowded', crowded);
      if (crowded) {
        closeChatRailCards();
        return;
      }
      const railOffset = Math.max(16, Math.min(gutterRight - 22, Math.round(gutterRight / 2 - 12)));
      rail.style.right = Math.round(window.innerWidth - viewport.right + railOffset) + 'px';
    } else {
      rail.classList.remove('is-crowded');
      const bar = $('rightbar');
      const gap = 18;
      const docked = bar && bar.classList.contains('open') && window.innerWidth > 1100;
      if (docked) {
        const left = bar.getBoundingClientRect().left;
        rail.style.right = Math.round(window.innerWidth - left + gap) + 'px';
      } else {
        rail.style.right = gap + 'px';
      }
    }
  }

  // Scroll the chat to centre a given message, then flash it so the jump is obvious.
  function navigateToMessage(el) {
    if (!el) return;
    const chat = $('chatScroll');
    if (!chat) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); return; }
    const cRect = chat.getBoundingClientRect();
    const eRect = el.getBoundingClientRect();
    const top = chat.scrollTop + (eRect.top - cRect.top) - (cRect.height / 2) + (eRect.height / 2);
    chat.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
    el.classList.remove('nav-flash');
    void el.offsetWidth;
    el.classList.add('nav-flash');
  }

  function clearHideTimer() {
    if (railHideTimer) {
      clearTimeout(railHideTimer);
      railHideTimer = 0;
    }
  }

  function closeChatRailCards() {
    clearHideTimer();
    pinnedRailIndex = -1;
    hoveredRailIndex = -1;
    const rail = $('chatRail');
    if (!rail) return;
    rail.querySelectorAll('.rail-mark.card-open, .rail-mark.is-hovered').forEach(mark => {
      mark.classList.remove('card-open', 'is-hovered');
      mark.setAttribute('aria-expanded', 'false');
    });
    const pop = rail.querySelector('.rail-pop');
    if (pop) {
      pop.classList.remove('is-open');
      pop.hidden = true;
    }
  }

  function showRailPreview(idx, { pin = false } = {}) {
    clearHideTimer();
    const rail = $('chatRail');
    if (!rail || idx < 0 || idx >= currentEntries.length) return;
    const entry = currentEntries[idx];
    const pop = rail.querySelector('.rail-pop');
    const mark = rail.querySelector(`.rail-mark[data-rail-index="${idx}"]`);
    if (!pop || !mark) return;

    if (pin) pinnedRailIndex = idx;
    hoveredRailIndex = idx;

    rail.querySelectorAll('.rail-mark').forEach((m, i) => {
      const isPinned = i === pinnedRailIndex;
      const isHov = i === hoveredRailIndex;
      m.classList.toggle('card-open', isPinned);
      m.classList.toggle('is-hovered', isHov);
      m.setAttribute('aria-expanded', (isPinned || isHov) ? 'true' : 'false');
    });

    const sizeText = entry.chars >= 1000 ? (entry.chars / 1000).toFixed(1) + 'k' : String(entry.chars);
    const zh = typeof lang === 'undefined' || lang === 'zh';
    const metaText = (zh ? `第 ${entry.turnNum} 轮 · ${sizeText} 字` : `Turn ${entry.turnNum} · ${sizeText} chars`) +
      (entry.hasCode ? (zh ? ' · 含代码' : ' · Code') : '');

    const iconEl = pop.querySelector('.rail-pop-icon');
    const metaEl = pop.querySelector('.rail-pop-meta-text');
    const hintEl = pop.querySelector('.rail-pop-hint');
    const titleEl = pop.querySelector('.rail-pop-title');
    const sumEl = pop.querySelector('.rail-pop-summary');
    if (iconEl) iconEl.textContent = '#' + entry.turnNum;
    if (metaEl) metaEl.textContent = metaText;
    if (hintEl) hintEl.textContent = zh ? '跳转 ↵' : 'Jump ↵';
    if (titleEl) titleEl.textContent = entry.title;
    if (sumEl) sumEl.textContent = entry.summary || (zh ? '本轮对话暂无回复摘要' : 'No response summary for this turn');
    pop.dataset.railIndex = String(idx);

    pop.hidden = false;
    // Align vertically to the hovered/pinned mark while clamping cleanly inside the viewport.
    const railRect = rail.getBoundingClientRect?.();
    const markRect = mark.getBoundingClientRect?.();
    if (railRect && markRect && railRect.height > 0) {
      const relCenter = (markRect.top + markRect.height / 2) - railRect.top;
      const popH = pop.offsetHeight || 118;
      const minTop = Math.max(8, 64 - railRect.top + popH / 2);
      const maxTop = Math.min(railRect.height - 8, (window.innerHeight - 96) - railRect.top - popH / 2);
      const clamped = maxTop >= minTop ? Math.max(minTop, Math.min(maxTop, relCenter)) : relCenter;
      pop.style.top = Math.round(clamped) + 'px';
    } else {
      pop.style.top = '50%';
    }
    pop.classList.add('is-open');
  }

  function scheduleRailHide() {
    clearHideTimer();
    railHideTimer = setTimeout(() => {
      railHideTimer = 0;
      hoveredRailIndex = -1;
      if (pinnedRailIndex >= 0 && pinnedRailIndex < currentEntries.length) {
        showRailPreview(pinnedRailIndex, { pin: true });
        return;
      }
      closeChatRailCards();
    }, 150);
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('pointerdown', event => {
      if (!event.target.closest?.('#chatRail')) closeChatRailCards();
    });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape') closeChatRailCards();
    });
  }

  function renderChatRail() {
    if (typeof window !== 'undefined' && window.__ccodeBulkRender) return;
    if (typeof cancelAnimationFrame === 'function' && railMotionFrame) {
      cancelAnimationFrame(railMotionFrame);
      railMotionFrame = 0;
    }
    clearHideTimer();
    window.CcodeArtifacts?.render();
    let rail = $('chatRail');
    const messages = $('chatMessages');
    const chat = $('chatScroll');
    if (!rail && chat) {
      rail = document.createElement('div');
      rail.id = 'chatRail';
      rail.className = 'chat-rail';
      rail.setAttribute('aria-label', '当前会话消息导航');
      chat.insertBefore(rail, messages || chat.firstChild);
    }
    if (!rail || !messages || !chat) return;

    const userElements = [...messages.querySelectorAll('.msg.u')];
    const userHistory = [];
    const nextUserIndex = new Array(chatHistory.length).fill(-1);
    let nextUser = -1;
    for (let i = chatHistory.length - 1; i >= 0; i--) {
      nextUserIndex[i] = nextUser;
      if (chatHistory[i].type === 'user') nextUser = i;
    }
    chatHistory.forEach((message, index) => {
      if (message.type !== 'user') return;
      const nextU = nextUserIndex[index];
      const replyItems = chatHistory.slice(index + 1, nextU < 0 ? chatHistory.length : nextU)
        .filter(item => item.type === 'agent' || item.type === 'result' || item.type === 'system');
      const rawReply = replyItems.map(item => item.text || '').join('\n');
      const replies = rawReply.replace(/[`*_#>-]/g, '').replace(/\s+/g, ' ').trim();
      userHistory.push({
        text: message.text || '',
        summary: replies,
        chars: (message.text || '').length + rawReply.length,
        hasCode: rawReply.includes('```') || /<svg\b/i.test(rawReply),
      });
    });

    const alignedHistory = userHistory.length > userElements.length
      ? userHistory.slice(-userElements.length)
      : userHistory;
    const baseTurnOffset = Math.max(0, userHistory.length - userElements.length);
    const entries = userElements.map((element, index) => {
      const message = alignedHistory[index] || {};
      const clean = String(message.text || element.innerText || element.textContent || '')
        .replace(/[`*_#>-]/g, '').replace(/\s+/g, ' ').trim();
      return {
        element,
        turnNum: baseTurnOffset + index + 1,
        chars: message.chars || clean.length,
        hasCode: Boolean(message.hasCode),
        title: clean.slice(0, 88) || ((typeof lang === 'undefined' || lang === 'zh') ? '本轮对话' : 'Conversation'),
        summary: String(message.summary || '').slice(0, 160),
      };
    });

    if (!entries.length) {
      currentEntries = [];
      pinnedRailIndex = -1;
      hoveredRailIndex = -1;
      rail.innerHTML = '';
      rail.classList.add('is-empty');
      return;
    }

    rail.classList.remove('is-empty');
    rail.style.removeProperty('height');
    positionChatRail();
    const visibleEntries = entries.slice(-railMaxVisible());
    currentEntries = visibleEntries;
    if (pinnedRailIndex >= visibleEntries.length) pinnedRailIndex = -1;

    const marksHtml = visibleEntries.map((entry, idx) =>
      '<button class="rail-mark" type="button" data-rail-index="' + idx + '" aria-expanded="false" aria-label="' + esc(entry.title) + '"></button>'
    ).join('');
    const popHtml =
      '<div class="rail-pop" role="tooltip" hidden>' +
        '<div class="rail-pop-head">' +
          '<span class="rail-pop-meta">' +
            '<span class="rail-pop-icon"></span>' +
            '<span class="rail-pop-meta-text"></span>' +
          '</span>' +
          '<span class="rail-pop-hint"></span>' +
        '</div>' +
        '<strong class="rail-pop-title"></strong>' +
        '<span class="rail-pop-summary"></span>' +
      '</div>';
    rail.innerHTML = '<div class="rail-track">' + marksHtml + '</div>' + popHtml;

    const pop = rail.querySelector('.rail-pop');
    if (pop) {
      pop.addEventListener('pointerenter', clearHideTimer);
      pop.addEventListener('mouseenter', clearHideTimer);
      pop.addEventListener('pointerleave', scheduleRailHide);
      pop.addEventListener('mouseleave', scheduleRailHide);
      pop.addEventListener('click', () => {
        const idx = Number(pop.dataset.railIndex);
        const entry = currentEntries[idx];
        if (entry?.element) navigateToMessage(entry.element);
      });
    }

    rail.querySelectorAll('.rail-mark').forEach((btn, idx) => {
      const anchor = visibleEntries[idx]?.element;
      const openHover = () => showRailPreview(idx, { pin: false });
      btn.addEventListener('pointerenter', openHover);
      btn.addEventListener('mouseenter', openHover);
      btn.addEventListener('focus', openHover);
      btn.addEventListener('pointerleave', scheduleRailHide);
      btn.addEventListener('mouseleave', scheduleRailHide);
      btn.addEventListener('blur', scheduleRailHide);
      btn.addEventListener('click', ev => {
        ev.stopPropagation();
        const wasPinned = pinnedRailIndex === idx;
        if (wasPinned) {
          pinnedRailIndex = -1;
          showRailPreview(idx, { pin: false });
        } else {
          showRailPreview(idx, { pin: true });
        }
        navigateToMessage(anchor);
      });
    });

    if (!railEventsBound) {
      railEventsBound = true;
      rail.addEventListener('pointerleave', scheduleRailHide);
      rail.addEventListener('mouseleave', scheduleRailHide);
    }

    updateChatRailViewport();

    let pointerY = null;
    const animateRail = () => {
      const marks = [...rail.querySelectorAll('.rail-mark')];
      let moving = false;
      const geometry = marks.map(mark => {
        const box = mark.getBoundingClientRect();
        const distance = pointerY == null ? Infinity : Math.abs(pointerY - (box.top + box.height / 2));
        return { mark, distance };
      });
      const nearestIndex = pointerY == null || !geometry.length ? -1 : geometry.reduce((best, item, index) =>
        item.distance < geometry[best].distance ? index : best, 0);
      geometry.forEach(({ mark, distance }, index) => {
        let target = pointerY == null ? 0 : Math.exp(-(distance * distance) / 900);
        if (pointerY != null) target *= index === nearestIndex ? 1 : .68;
        const current = Number(mark.dataset.motion || 0);
        const next = current + (target - current) * .22;
        mark.dataset.motion = next.toFixed(4);
        mark.style.setProperty('--rail-grow', (next * 11).toFixed(2) + 'px');
        if (Math.abs(target - next) > .003) moving = true;
      });
      marks.forEach((mark, index) => mark.classList.toggle('pointer-nearest', index === nearestIndex));
      if (moving && typeof requestAnimationFrame === 'function') railMotionFrame = requestAnimationFrame(animateRail);
      else railMotionFrame = 0;
    };
    const startRailAnimation = () => {
      if (!railMotionFrame && typeof requestAnimationFrame === 'function') {
        railMotionFrame = requestAnimationFrame(animateRail);
      }
    };
    const trackRailPointer = e => {
      const box = rail.getBoundingClientRect();
      const inside = e.clientX >= box.left - 8 && e.clientX <= box.right + 16 &&
        e.clientY >= box.top - 10 && e.clientY <= box.bottom + 10;
      pointerY = inside ? e.clientY : null;
      startRailAnimation();
    };
    if (!chatEventsBound) {
      chatEventsBound = true;
      chat.addEventListener('pointermove', trackRailPointer);
      chat.addEventListener('pointerleave', () => {
        pointerY = null;
        startRailAnimation();
      });
      chat.addEventListener('scroll', scheduleChatRailViewportUpdate, { passive: true });
      if (typeof ResizeObserver === 'function' && !railResizeObs) {
        railResizeObs = new ResizeObserver(() => positionChatRail());
        try {
          railResizeObs.observe(chat);
          railResizeObs.observe(messages);
        } catch {}
      }
    }
  }

  let chatRailFrame = 0;
  function scheduleChatRailViewportUpdate() {
    if (chatRailFrame || typeof requestAnimationFrame !== 'function') return;
    chatRailFrame = requestAnimationFrame(() => {
      chatRailFrame = 0;
      updateChatRailViewport();
    });
  }

  function updateChatRailViewport() {
    const rail = $('chatRail');
    const chat = $('chatScroll');
    const messages = $('chatMessages');
    if (!rail || !chat || !messages) return;
    const marks = [...rail.querySelectorAll('.rail-mark')];
    const entries = currentEntries.length
      ? currentEntries.map(e => e.element)
      : [...messages.querySelectorAll('.msg.u')].slice(-railMaxVisible());
    const viewport = chat.getBoundingClientRect();
    let nearest = -1;
    let nearestDistance = Infinity;
    entries.forEach((entry, index) => {
      if (!entry || typeof entry.getBoundingClientRect !== 'function') return;
      const box = entry.getBoundingClientRect();
      const center = box.top + box.height / 2;
      const distance = Math.abs(center - (viewport.top + viewport.height / 2));
      if (distance < nearestDistance) {
        nearest = index;
        nearestDistance = distance;
      }
    });
    marks.forEach((mark, index) => mark.classList.toggle('active', index === nearest));
  }

  root.CcodeHistoryRail = {
    position: positionChatRail,
    navigate: navigateToMessage,
    close: closeChatRailCards,
    render: renderChatRail,
    scheduleUpdate: scheduleChatRailViewportUpdate,
    updateViewport: updateChatRailViewport,
    showPreview: showRailPreview,
  };
})(window);
