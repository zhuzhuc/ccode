/* Conversation rail owns preview visibility, navigation and pointer animation. */
(function (root) {
  let railMotionFrame = 0;
// Pin the message-nav rail to the right edge of the *content area*: when the
// agent panel is docked the rail sits just left of it, and when the panel is
// hidden it slides to the far right — so it never covers the panel or the chat.
function positionChatRail() {
  const rail = $('chatRail');
  const bar = $('rightbar');
  if (!rail) return;
  const viewport = $('chatScroll')?.getBoundingClientRect();
  if (viewport) {
    rail.style.top = (viewport.top + viewport.height / 2) + 'px';
    rail.style.maxHeight = Math.max(0, Math.min(330, viewport.height - 24)) + 'px';
  }
  const gap = 14;
  const docked = bar && bar.classList.contains('open') && window.innerWidth > 1100;
  if (docked) {
    // Just left of the docked panel's left edge.
    const left = bar.getBoundingClientRect().left;
    rail.style.right = Math.round(window.innerWidth - left + gap) + 'px';
  } else {
    // Near the window's right edge.
    rail.style.right = gap + 'px';
  }
}

// Scroll the chat to centre a given message, then flash it so the jump is
// obvious. Uses the known `.chat` scroller directly (snappier and more reliable
// than scrollIntoView across the fixed rail / smart-scroll interplay).
function navigateToMessage(el) {
  if (!el) return;
  const chat = $('chatScroll');
  if (!chat) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); return; }
  const cRect = chat.getBoundingClientRect();
  const eRect = el.getBoundingClientRect();
  const top = chat.scrollTop + (eRect.top - cRect.top) - (cRect.height / 2) + (eRect.height / 2);
  chat.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
  el.classList.remove('nav-flash');
  void el.offsetWidth;             // restart the CSS animation
  el.classList.add('nav-flash');
}

function closeChatRailCards() {
  document.querySelectorAll('#chatRail .rail-mark.card-open').forEach(mark => {
    mark.classList.remove('card-open');
    mark.setAttribute('aria-expanded', 'false');
  });
}
document.addEventListener('pointerdown', event => {
  if (!event.target.closest?.('#chatRail .rail-mark')) closeChatRailCards();
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') closeChatRailCards();
});

function renderChatRail() {
  if (typeof window !== 'undefined' && window.__ccodeBulkRender) return;
  cancelAnimationFrame(railMotionFrame);
  railMotionFrame = 0;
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
  // Precompute "next user message" positions in one reverse pass. The previous
  // findIndex-per-message version was O(n^2) and stalled long sessions.
  const nextUserIndex = new Array(chatHistory.length).fill(-1);
  let nextUser = -1;
  for (let i = chatHistory.length - 1; i >= 0; i--) {
    nextUserIndex[i] = nextUser;
    if (chatHistory[i].type === 'user') nextUser = i;
  }
  chatHistory.forEach((message, index) => {
    if (message.type !== 'user') return;
    const nextUser = nextUserIndex[index];
    const replyItems = chatHistory.slice(index + 1, nextUser < 0 ? chatHistory.length : nextUser)
      .filter(item => item.type === 'agent' || item.type === 'result' || item.type === 'system');
    const rawReply = replyItems.map(item => item.text || '').join('\n');
    const replies = rawReply.replace(/[`*_#>-]/g, '').replace(/\s+/g, ' ').trim();
    userHistory.push({
      text: message.text || '',
      summary: replies,
      chars: (message.text || '').length + rawReply.length,
      hasCode: rawReply.includes('```'),
    });
  });
  const entries = userElements.map((element, index) => {
    const message = userHistory[index] || {};
    const clean = String(message.text || element.innerText || '')
      .replace(/[`*_#>-]/g, '').replace(/\s+/g, ' ').trim();
    return {
      element,
      turnNum: index + 1,
      chars: message.chars || clean.length,
      hasCode: Boolean(message.hasCode),
      title: clean.slice(0, 88) || (lang === 'zh' ? '本轮对话' : 'Conversation'),
      summary: String(message.summary || '').slice(0, 150)
    };
  });
  if (!entries.length) {
    rail.innerHTML = '';
    rail.classList.add('is-empty');
    return;
  }
  rail.classList.remove('is-empty');
  rail.style.removeProperty('height');
  positionChatRail();
  const visibleEntries = entries.slice(-36);
  rail.innerHTML = visibleEntries.map((entry, idx) => {
    const sizeText = entry.chars >= 1000 ? (entry.chars / 1000).toFixed(1) + 'k' : String(entry.chars);
    const metaExtra = (lang === 'zh' ? ` · ${sizeText} 字` : ` · ${sizeText} chars`) +
      (entry.hasCode ? (lang === 'zh' ? ' · 含代码' : ' · Code') : '');
    return '<button class="rail-mark" type="button" data-rail-index="' + idx + '" aria-label="' + esc(entry.title) + '">' +
      '<span class="rail-pop">' +
        '<strong class="rail-pop-title">' + esc(entry.title) + '</strong>' +
        '<span class="rail-pop-summary">' + esc(entry.summary || (lang === 'zh' ? '本轮对话暂无回复摘要' : 'No response summary for this turn')) + '</span>' +
        '<span class="rail-pop-meta"><span class="rail-pop-icon">#' + entry.turnNum + '</span><span>' + (lang === 'zh' ? '第 ' + entry.turnNum + ' 轮' : 'Turn ' + entry.turnNum) + esc(metaExtra) + '</span></span>' +
      '</span></button>';
  }).join('');
  rail.querySelectorAll('.rail-mark').forEach((btn, idx) => {
    const anchor = visibleEntries[idx] && visibleEntries[idx].element;
    btn.setAttribute('aria-expanded', 'false');
    btn.addEventListener('click', () => {
      const wasOpen = btn.classList.contains('card-open');
      closeChatRailCards();
      if (!wasOpen) {btn.classList.add('card-open');btn.setAttribute('aria-expanded','true');}
      navigateToMessage(anchor);
    });
  });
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
    const nearestIndex = pointerY == null ? -1 : geometry.reduce((best, item, index) =>
      item.distance < geometry[best].distance ? index : best, 0);
    geometry.forEach(({ mark, distance }, index) => {
      let target = pointerY == null ? 0 : Math.exp(-(distance * distance) / 1050);
      if (pointerY != null) target *= index === nearestIndex ? 1 : .78;
      const current = Number(mark.dataset.motion || 0);
      const next = current + (target - current) * .2;
      mark.dataset.motion = next.toFixed(4);
      mark.style.setProperty('--rail-grow', (next * 17).toFixed(2) + 'px');
      mark.style.setProperty('--rail-shift', (next * 1.8).toFixed(2) + 'px');
      mark.style.setProperty('--rail-alpha', (.4 + next * .56).toFixed(3));
      if (Math.abs(target - next) > .002) moving = true;
    });
    marks.forEach((mark, index) => mark.classList.toggle('pointer-nearest', index === nearestIndex));
    if (moving) railMotionFrame = requestAnimationFrame(animateRail);
    else railMotionFrame = 0;
  };
  const startRailAnimation = () => {
    if (!railMotionFrame) railMotionFrame = requestAnimationFrame(animateRail);
  };
  const trackRailPointer = e => {
    const box = rail.getBoundingClientRect();
    const inside = e.clientX >= box.left - 4 && e.clientX <= box.right + 24 &&
      e.clientY >= box.top - 8 && e.clientY <= box.bottom + 8;
    pointerY = inside ? e.clientY : null;
    startRailAnimation();
  };
  chat.onpointermove = trackRailPointer;
  chat.onpointerleave = () => {
    pointerY = null;
    startRailAnimation();
  };
  chat.onscroll = scheduleChatRailViewportUpdate;
}

let chatRailFrame = 0;
function scheduleChatRailViewportUpdate() {
  if (chatRailFrame) return;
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
  const entries = [...messages.querySelectorAll('.msg.u')].slice(-36);
  const viewport = chat.getBoundingClientRect();
  let nearest = -1;
  let nearestDistance = Infinity;
  entries.forEach((entry, index) => {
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
    updateViewport: updateChatRailViewport
  };
})(window);
