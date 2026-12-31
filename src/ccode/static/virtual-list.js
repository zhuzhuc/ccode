/* Zero-dependency reusable DOM-windowing virtual list engine (v2.8). */
(() => {
  const g = typeof window === 'undefined' ? globalThis : window;

  class VirtualList {
    constructor(options = {}) {
      this.container = options.container || null;
      this.scrollContainer = options.scrollContainer || this.container;
      this.renderItem = typeof options.renderItem === 'function' ? options.renderItem : (() => null);
      this.keyOf = typeof options.keyOf === 'function' ? options.keyOf : null;
      this.onRangeChange = typeof options.onRangeChange === 'function' ? options.onRangeChange : null;
      this.overscan = Math.max(0, Number.isFinite(options.overscan) ? Math.floor(options.overscan) : 6);
      this.threshold = Math.max(0, Number.isFinite(options.threshold) ? Math.floor(options.threshold) : 0);
      this.estimateHeightFn = typeof options.estimateHeight === 'function'
        ? options.estimateHeight
        : () => Math.max(8, Number(options.estimateHeight) || 48);

      this.items = Array.isArray(options.items) ? options.items.slice() : [];
      this._heights = new Map();
      this._nodeCache = new Map();
      this._offsets = [];
      this._totalHeight = 0;
      this._start = 0;
      this._end = 0;
      this._lastRangeSig = '';
      this._virtualized = false;
      this._destroyed = false;
      this._rafId = 0;
      this._pendingScroll = false;
      this._topSpacer = null;
      this._bottomSpacer = null;
      this._resizeObserver = null;

      this._onScroll = () => this._scheduleRender();
      this._onResize = () => this._scheduleRender();

      if (this.scrollContainer && typeof this.scrollContainer.addEventListener === 'function') {
        this.scrollContainer.addEventListener('scroll', this._onScroll, { passive: true });
      }
      if (typeof ResizeObserver === 'function' && this.scrollContainer) {
        try {
          this._resizeObserver = new ResizeObserver(this._onResize);
          this._resizeObserver.observe(this.scrollContainer);
        } catch {}
      }

      if (this.items.length || options.renderImmediately !== false) {
        this.refresh();
      }
    }

    _estimateFor(index) {
      const measured = this._heights.get(index);
      if (measured > 0) return measured;
      const est = Number(this.estimateHeightFn(this.items[index], index));
      return Number.isFinite(est) && est > 0 ? est : 48;
    }

    _rebuildOffsets() {
      const n = this.items.length;
      const offsets = new Array(n + 1);
      let acc = 0;
      for (let i = 0; i < n; i++) {
        offsets[i] = acc;
        acc += this._estimateFor(i);
      }
      offsets[n] = acc;
      this._offsets = offsets;
      this._totalHeight = acc;
    }

    _findIndexAtOffset(offset) {
      const offsets = this._offsets;
      const n = this.items.length;
      if (n <= 0) return 0;
      if (offset <= 0) return 0;
      if (offset >= this._totalHeight) return n - 1;
      let lo = 0;
      let hi = n - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (offsets[mid + 1] <= offset) lo = mid + 1;
        else hi = mid;
      }
      return lo;
    }

    _viewportMetrics() {
      const sc = this.scrollContainer;
      if (!sc) return { scrollTop: 0, viewportHeight: 600 };
      const scrollTop = Math.max(0, Number(sc.scrollTop) || 0);
      const viewportHeight = Math.max(120, Number(sc.clientHeight) || Number(g.innerHeight) || 600);
      return { scrollTop, viewportHeight };
    }

    _ensureSpacers() {
      if (!this.container || typeof document === 'undefined') return;
      if (!this._topSpacer) {
        this._topSpacer = document.createElement('div');
        this._topSpacer.className = 'vl-spacer vl-spacer-top';
        this._topSpacer.setAttribute('aria-hidden', 'true');
        this._topSpacer.style.width = '100%';
        this._topSpacer.style.pointerEvents = 'none';
      }
      if (!this._bottomSpacer) {
        this._bottomSpacer = document.createElement('div');
        this._bottomSpacer.className = 'vl-spacer vl-spacer-bottom';
        this._bottomSpacer.setAttribute('aria-hidden', 'true');
        this._bottomSpacer.style.width = '100%';
        this._bottomSpacer.style.pointerEvents = 'none';
      }
    }

    _itemKey(item, index) {
      if (this.keyOf) {
        const k = this.keyOf(item, index);
        if (k !== undefined && k !== null) return String(k);
      }
      return 'idx:' + index;
    }

    _renderNode(index) {
      const item = this.items[index];
      const key = this._itemKey(item, index);
      let node = this._nodeCache.get(key);
      if (!node) {
        node = this.renderItem(item, index);
        if (node && node.dataset) {
          node.dataset.vlIndex = String(index);
        }
        if (node) this._nodeCache.set(key, node);
      } else if (node.dataset) {
        node.dataset.vlIndex = String(index);
      }
      return node;
    }

    _measureVisibleNodes(start, end) {
      let changed = false;
      let rowGap = 0;
      if (this.container && typeof g.getComputedStyle === 'function') {
        try {
          const pcs = g.getComputedStyle(this.container);
          if (pcs && (pcs.display === 'flex' || pcs.display === 'inline-flex' || pcs.display === 'grid' || pcs.display === 'inline-grid')) {
            rowGap = parseFloat(pcs.rowGap) || 0;
          }
        } catch {}
      }
      for (let i = start; i < end; i++) {
        const key = this._itemKey(this.items[i], i);
        const node = this._nodeCache.get(key);
        if (!node) continue;
        let h = 0;
        if (typeof node.getBoundingClientRect === 'function') {
          const rect = node.getBoundingClientRect();
          if (rect && rect.height > 0) h = rect.height;
        }
        if (h <= 0 && typeof node.offsetHeight === 'number' && node.offsetHeight > 0) {
          h = node.offsetHeight;
        }
        if (h > 0) {
          let marginY = 0;
          if (typeof g.getComputedStyle === 'function') {
            try {
              const cs = g.getComputedStyle(node);
              marginY = (parseFloat(cs.marginTop) || 0) + (parseFloat(cs.marginBottom) || 0);
            } catch {}
          }
          const outer = h + marginY + rowGap;
          if (Math.abs((this._heights.get(i) || 0) - outer) > 0.5) {
            this._heights.set(i, outer);
            changed = true;
          }
        }
      }
      if (changed) {
        this._rebuildOffsets();
        if (this.container?.style && this._virtualized) this.container.style.minHeight = this._totalHeight + 'px';
        if (this._topSpacer) this._topSpacer.style.height = (this._offsets[start] || 0) + 'px';
        if (this._bottomSpacer) {
          const after = Math.max(0, this._totalHeight - (this._offsets[end] || 0));
          this._bottomSpacer.style.height = after + 'px';
        }
      }
    }

    _pruneNodeCache(activeKeys, maxIdle = 24) {
      if (this._nodeCache.size <= activeKeys.size + maxIdle) return;
      for (const key of this._nodeCache.keys()) {
        if (!activeKeys.has(key)) {
          this._nodeCache.delete(key);
          if (this._nodeCache.size <= activeKeys.size + maxIdle) break;
        }
      }
    }

    _scheduleRender() {
      if (this._destroyed || this._pendingScroll) return;
      this._pendingScroll = true;
      const run = () => {
        this._pendingScroll = false;
        this._rafId = 0;
        if (!this._destroyed) this.refresh();
      };
      if (typeof g.requestAnimationFrame === 'function') {
        this._rafId = g.requestAnimationFrame(run);
      } else {
        run();
      }
    }

    refresh(overrideOverscan) {
      if (this._destroyed || !this.container) return this.getStats();
      const total = this.items.length;
      if (total === 0) {
        this._start = 0;
        this._end = 0;
        this._virtualized = false;
        this._totalHeight = 0;
        this._offsets = [0];
        this._nodeCache.clear();
        if (typeof this.container.replaceChildren === 'function') this.container.replaceChildren();
        else this.container.innerHTML = '';
        if (this.container.style) this.container.style.minHeight = '';
        if (this.container.dataset) this.container.dataset.virtualList = '0';
        this._emitRangeChange();
        return this.getStats();
      }

      if (this.threshold > 0 && total <= this.threshold) {
        this._virtualized = false;
        this._rebuildOffsets();
        this._start = 0;
        this._end = total;
        const nodes = [];
        const activeKeys = new Set();
        for (let i = 0; i < total; i++) {
          const key = this._itemKey(this.items[i], i);
          activeKeys.add(key);
          const node = this._renderNode(i);
          if (node) nodes.push(node);
        }
        this._mountNodes(nodes);
        this._pruneNodeCache(activeKeys, 8);
        if (this.container.style) this.container.style.minHeight = '';
        if (this.container.dataset) this.container.dataset.virtualList = '0';
        this._emitRangeChange();
        return this.getStats();
      }

      this._virtualized = true;
      this._rebuildOffsets();
      this._ensureSpacers();
      if (this.container.style) this.container.style.minHeight = this._totalHeight + 'px';

      const { scrollTop, viewportHeight } = this._viewportMetrics();
      const overscan = Number.isFinite(overrideOverscan) ? Math.max(0, Math.floor(overrideOverscan)) : this.overscan;
      const firstVisible = this._findIndexAtOffset(scrollTop);
      const lastVisible = this._findIndexAtOffset(scrollTop + viewportHeight);
      const start = Math.max(0, firstVisible - overscan);
      const end = Math.min(total, lastVisible + 1 + overscan);

      this._start = start;
      this._end = end;

      const topHeight = this._offsets[start] || 0;
      const bottomHeight = Math.max(0, this._totalHeight - (this._offsets[end] || 0));
      if (this._topSpacer) this._topSpacer.style.height = topHeight + 'px';
      if (this._bottomSpacer) this._bottomSpacer.style.height = bottomHeight + 'px';

      const nodes = [];
      if (this._topSpacer) nodes.push(this._topSpacer);
      const activeKeys = new Set();
      for (let i = start; i < end; i++) {
        const key = this._itemKey(this.items[i], i);
        activeKeys.add(key);
        const node = this._renderNode(i);
        if (node) nodes.push(node);
      }
      if (this._bottomSpacer) nodes.push(this._bottomSpacer);

      this._mountNodes(nodes);
      this._measureVisibleNodes(start, end);
      this._pruneNodeCache(activeKeys, Math.max(8, overscan * 2));
      if (this.container.dataset) this.container.dataset.virtualList = '1';
      this._emitRangeChange();
      return this.getStats();
    }

    _emitRangeChange() {
      const sig = `${this._start}:${this._end}:${this._virtualized ? 1 : 0}:${this.items.length}`;
      if (sig === this._lastRangeSig) return;
      this._lastRangeSig = sig;
      this.onRangeChange?.(this.getStats());
    }

    _mountNodes(nodes) {
      if (!this.container) return;
      const existing = Array.from(this.container.children || []);
      if (existing.length === nodes.length && nodes.every((n, i) => existing[i] === n)) {
        return;
      }
      if (typeof this.container.insertBefore === 'function' && typeof this.container.removeChild === 'function') {
        const nextSet = new Set(nodes);
        for (const child of existing) {
          if (!nextSet.has(child)) {
            try { this.container.removeChild(child); } catch {}
          }
        }
        let cursor = this.container.firstElementChild || null;
        for (const node of nodes) {
          if (node === cursor) {
            cursor = cursor.nextElementSibling || null;
          } else {
            this.container.insertBefore(node, cursor);
          }
        }
        return;
      }
      if (typeof document !== 'undefined' && typeof document.createDocumentFragment === 'function' && typeof this.container.replaceChildren === 'function') {
        const frag = document.createDocumentFragment();
        for (const n of nodes) frag.appendChild(n);
        this.container.replaceChildren(frag);
        return;
      }
      if (typeof this.container.replaceChildren === 'function') {
        this.container.replaceChildren(...nodes);
        return;
      }
      this.container.innerHTML = '';
      for (const n of nodes) this.container.appendChild(n);
    }

    setItems(nextItems, options = {}) {
      if (this._destroyed) return this.getStats();
      this.items = Array.isArray(nextItems) ? nextItems.slice() : [];
      if (options.resetCache !== false) {
        this._nodeCache.clear();
        this._heights.clear();
      } else {
        for (const idx of this._heights.keys()) {
          if (idx >= this.items.length) this._heights.delete(idx);
        }
      }
      if (options.stickToBottom && this.items.length > 0) {
        this._rebuildOffsets();
        if (this.scrollContainer) {
          const vh = Math.max(120, Number(this.scrollContainer.clientHeight) || Number(g.innerHeight) || 600);
          this.scrollContainer.scrollTop = Math.max(0, this._totalHeight - vh);
        }
      }
      return this.refresh();
    }

    appendItem(item, options = {}) {
      if (this._destroyed) return this.getStats();
      this.items.push(item);
      if (options.stickToBottom) {
        this._rebuildOffsets();
        if (this.scrollContainer) {
          const vh = Math.max(120, Number(this.scrollContainer.clientHeight) || Number(g.innerHeight) || 600);
          this.scrollContainer.scrollTop = Math.max(0, this._totalHeight - vh);
        }
      }
      return this.refresh();
    }

    scrollToIndex(index, align = 'nearest') {
      if (this._destroyed || !this.items.length) return this.getStats();
      const clamped = Math.max(0, Math.min(this.items.length - 1, Math.floor(Number(index) || 0)));
      this._rebuildOffsets();
      const itemTop = this._offsets[clamped] || 0;
      const itemHeight = this._estimateFor(clamped);
      const { scrollTop, viewportHeight } = this._viewportMetrics();
      let nextTop = scrollTop;
      if (align === 'start') {
        nextTop = itemTop;
      } else if (align === 'center') {
        nextTop = Math.max(0, itemTop - Math.round((viewportHeight - itemHeight) / 2));
      } else if (align === 'end') {
        nextTop = Math.max(0, itemTop + itemHeight - viewportHeight);
      } else {
        if (itemTop < scrollTop) nextTop = itemTop;
        else if (itemTop + itemHeight > scrollTop + viewportHeight) nextTop = itemTop + itemHeight - viewportHeight;
      }
      if (this.scrollContainer) {
        if (this.container?.style && (this.threshold === 0 || this.items.length > this.threshold)) {
          this.container.style.minHeight = this._totalHeight + 'px';
        }
        this.scrollContainer.scrollTop = Math.max(0, Math.round(nextTop));
      }
      return this.refresh();
    }

    trimOffscreen(keepOverscan = 1) {
      if (this._destroyed) return 0;
      const before = this._nodeCache.size;
      const stats = this.refresh(Math.max(0, keepOverscan));
      const activeKeys = new Set();
      for (let i = stats.start; i < stats.end; i++) {
        activeKeys.add(this._itemKey(this.items[i], i));
      }
      this._pruneNodeCache(activeKeys, 0);
      return Math.max(0, before - this._nodeCache.size);
    }

    getStats() {
      return {
        total: this.items.length,
        rendered: Math.max(0, this._end - this._start),
        start: this._start,
        end: this._end,
        virtualized: this._virtualized,
        totalHeight: this._totalHeight,
        cachedNodes: this._nodeCache.size,
      };
    }

    destroy() {
      if (this._destroyed) return;
      this._destroyed = true;
      if (this._rafId && typeof g.cancelAnimationFrame === 'function') {
        g.cancelAnimationFrame(this._rafId);
      }
      this._rafId = 0;
      this._pendingScroll = false;
      if (this.scrollContainer && typeof this.scrollContainer.removeEventListener === 'function') {
        this.scrollContainer.removeEventListener('scroll', this._onScroll);
      }
      if (this._resizeObserver) {
        try { this._resizeObserver.disconnect(); } catch {}
        this._resizeObserver = null;
      }
      this._nodeCache.clear();
      this._heights.clear();
      this._topSpacer = null;
      this._bottomSpacer = null;
      if (this.container?.style) {
        this.container.style.minHeight = '';
      }
      if (this.container?.dataset) {
        delete this.container.dataset.virtualList;
      }
    }
  }

  function create(options) {
    return new VirtualList(options);
  }

  g.CCodeVirtualList = { VirtualList, create };
})();
