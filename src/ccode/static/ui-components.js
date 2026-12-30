// Shared, local artwork. Only predefined paths are inserted into the SVG.
(() => {
  'use strict';
  const icons = {
    branch: '<circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M6 8v8m12-7c0 6-12 2-12 7"/>',
    database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>',
    layers: '<path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/>',
    puzzle: '<path d="M9 3H4v6a3 3 0 1 1 0 6v5h6a3 3 0 1 1 6 0h4v-6a3 3 0 1 0 0-6V3h-5a3 3 0 1 0-6 0Z"/>',
    sparkles: '<path d="m12 3 2.6 6.4L21 12l-6.4 2.6L12 21l-2.6-6.4L3 12l6.4-2.6L12 3Z"/><path d="m20 2 .6 1.4L22 4l-1.4.6L20 6l-.6-1.4L18 4l1.4-.6L20 2Z"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    file: '<path d="M6 3h8l4 4v14H6ZM14 3v5h4M9 13h6m-6 4h6"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    arrow: '<path d="m9 5 7 7-7 7"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    settings: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2" fill="currentColor"/><circle cx="16" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="18" r="2" fill="currentColor"/>',
    model: '<rect x="6" y="6" width="12" height="12" rx="3"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/><rect x="10" y="10" width="4" height="4" rx="1"/>',
    display: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    moon: '<path d="M20.8 15a9 9 0 0 1-11.9-11.8A9.1 9.1 0 1 0 20.8 15Z"/>',
    upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',
    terminal: '<path d="m5 6 6 6-6 6m9 0h6"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a18 18 0 0 1 0 18 18 18 0 0 1 0-18Z"/>',
    chat: '<path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 3V6a2 2 0 0 1 2-2Z"/><path d="M8 9h8m-8 4h5"/>',
    board: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M8 8v7m4-7v4m4-4v9"/>',
    tasks: '<rect x="4" y="4" width="16" height="17" rx="3"/><rect x="9" y="2" width="6" height="4" rx="1" fill="var(--canvas)"/><path d="m8 13 3 3 5-6"/>',
    activity: '<path d="M2 12h5l3-9 4 18 3-9h5"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    chart: '<path d="M4 20V9m8 11V4m8 16v-7"/>',
    key: '<circle cx="8" cy="15" r="5"/><path d="m12 11 8-8m-3 3 2 2m-5 1 2 2"/>',
    cursor: '<path d="m4 3 6 18 3-7 7-3Z"/>',
    refresh: '<path d="M20 5v5h-5m5 0a8 8 0 1 0-2 8"/>',
    star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2-5.5-2.9-5.5 2.9 1-6.2L3 9.6l6.2-.9Z"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
    keyboard: '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M6 12h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M9 15h6"/>',
    code: '<path d="m7 7-5 5 5 5m10-10 5 5-5 5m-4-13-2 16"/>',
    tools: '<path d="M14 4a6 6 0 0 0-3 7l-7 7a2 2 0 0 0 3 3l7-7a6 6 0 0 0 7-7l-4 4-4-4 4-4Z"/>',
  };

  function icon(name) {
    const paths = Object.hasOwn(icons, name) ? icons[name] : icons.puzzle;
    return `<svg class="ui-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  }

  function symbol(name) {
    const node = document.createElement('span');
    node.className = 'ui-symbol';
    node.innerHTML = icon(name);
    return node;
  }

  function emptyState(name, title, detail) {
    const box = document.createElement('div');
    box.className = 'ui-empty';
    const heading = document.createElement('strong');
    heading.textContent = title;
    const hint = document.createElement('p');
    hint.textContent = detail;
    box.append(symbol(name), heading, hint);
    return box;
  }

  window.CCodeUI = {icon, symbol, emptyState};
})();
