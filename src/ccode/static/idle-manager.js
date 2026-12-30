/* Centralized Page Visibility & Idle Resource Release Manager (v2.8). */
(() => {
  const g = typeof window === 'undefined' ? globalThis : window;

  function createIdleManager(options = {}) {
    let idleTimeoutMs = Math.max(1000, Number(options.idleTimeoutMs) || 60000);
    let hidden = typeof document !== 'undefined' ? Boolean(document.hidden) : false;
    let idle = false;
    let lastActivityAt = Date.now();
    let idleTimer = null;
    let destroyed = false;
    let lastMoveStamp = 0;

    const idleListeners = new Set();
    const activeListeners = new Set();
    const caches = new Map();

    const isSuspended = () => hidden || idle;

    function notifyIdle(reason) {
      const info = { reason, hidden, idle, suspended: isSuspended() };
      for (const cb of [...idleListeners]) {
        try { cb(info); } catch {}
      }
      evictAll(reason);
    }

    function notifyActive(reason) {
      const info = { reason, hidden, idle, suspended: isSuspended() };
      for (const cb of [...activeListeners]) {
        try { cb(info); } catch {}
      }
    }

    function evictAll(reason = 'idle') {
      const report = {};
      for (const [name, fn] of [...caches.entries()]) {
        try {
          report[name] = fn(reason);
        } catch {
          report[name] = null;
        }
      }
      return report;
    }

    function clearIdleTimer() {
      if (idleTimer && typeof clearTimeout === 'function') {
        clearTimeout(idleTimer);
      }
      idleTimer = null;
    }

    function armIdleTimer() {
      clearIdleTimer();
      if (destroyed || hidden || typeof setTimeout !== 'function') return;
      idleTimer = setTimeout(() => {
        idleTimer = null;
        if (destroyed || hidden || idle) return;
        const wasSuspended = isSuspended();
        idle = true;
        if (!wasSuspended) notifyIdle('idle');
      }, idleTimeoutMs);
    }

    function recordActivity(reason = 'activity') {
      if (destroyed) return;
      lastActivityAt = Date.now();
      const wasSuspended = isSuspended();
      const wasIdle = idle;
      idle = false;
      if (!hidden) armIdleTimer();
      if (wasSuspended && !isSuspended()) {
        notifyActive(wasIdle ? reason : 'visible');
      }
    }

    function markIdle(reason = 'manual') {
      if (destroyed) return;
      clearIdleTimer();
      const wasSuspended = isSuspended();
      idle = true;
      if (!wasSuspended) notifyIdle(reason);
      else evictAll(reason);
    }

    function syncVisibility() {
      if (destroyed) return;
      const nextHidden = typeof document !== 'undefined' ? Boolean(document.hidden) : false;
      if (nextHidden === hidden) return;
      const wasSuspended = isSuspended();
      hidden = nextHidden;
      if (hidden) {
        clearIdleTimer();
        if (!wasSuspended) notifyIdle('hidden');
      } else {
        idle = false;
        lastActivityAt = Date.now();
        armIdleTimer();
        if (wasSuspended && !isSuspended()) notifyActive('visible');
      }
    }

    const onVisibility = () => syncVisibility();
    const onUserInput = () => recordActivity('activity');
    const onPointerMove = () => {
      const now = Date.now();
      if (now - lastMoveStamp < 1000) return;
      lastMoveStamp = now;
      recordActivity('activity');
    };

    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', onVisibility);
      document.addEventListener('pointerdown', onUserInput, { passive: true });
      document.addEventListener('keydown', onUserInput, { passive: true });
      document.addEventListener('wheel', onUserInput, { passive: true });
      document.addEventListener('touchstart', onUserInput, { passive: true });
      document.addEventListener('mousemove', onPointerMove, { passive: true });
    }
    if (typeof g.addEventListener === 'function') {
      g.addEventListener('focus', onUserInput, { passive: true });
    }
    if (!hidden) armIdleTimer();

    return {
      isHidden: () => (typeof document !== 'undefined' ? Boolean(document.hidden) : hidden),
      isIdle: () => idle,
      isSuspended: () => (typeof document !== 'undefined' && document.hidden) || hidden || idle,
      onIdle(cb) {
        if (typeof cb !== 'function') return () => {};
        idleListeners.add(cb);
        return () => idleListeners.delete(cb);
      },
      onActive(cb) {
        if (typeof cb !== 'function') return () => {};
        activeListeners.add(cb);
        return () => activeListeners.delete(cb);
      },
      registerCache(name, evictFn) {
        if (!name || typeof evictFn !== 'function') return () => {};
        caches.set(String(name), evictFn);
        return () => caches.delete(String(name));
      },
      unregisterCache(name) {
        caches.delete(String(name));
      },
      evictAll,
      recordActivity,
      markIdle,
      syncVisibility,
      configure(next = {}) {
        if (Number.isFinite(next.idleTimeoutMs) && next.idleTimeoutMs >= 100) {
          idleTimeoutMs = Math.floor(next.idleTimeoutMs);
          if (!hidden && !idle) armIdleTimer();
        }
      },
      getState() {
        return {
          hidden: typeof document !== 'undefined' ? Boolean(document.hidden) : hidden,
          idle,
          suspended: (typeof document !== 'undefined' && document.hidden) || hidden || idle,
          idleTimeoutMs,
          lastActivityAt,
          caches: [...caches.keys()],
        };
      },
      destroy() {
        if (destroyed) return;
        destroyed = true;
        clearIdleTimer();
        if (typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
          document.removeEventListener('visibilitychange', onVisibility);
          document.removeEventListener('pointerdown', onUserInput);
          document.removeEventListener('keydown', onUserInput);
          document.removeEventListener('wheel', onUserInput);
          document.removeEventListener('touchstart', onUserInput);
          document.removeEventListener('mousemove', onPointerMove);
        }
        if (typeof g.removeEventListener === 'function') {
          g.removeEventListener('focus', onUserInput);
        }
        idleListeners.clear();
        activeListeners.clear();
        caches.clear();
      },
    };
  }

  const instance = createIdleManager({ idleTimeoutMs: 60000 });
  instance.create = createIdleManager;
  g.CCodeIdleManager = instance;
})();
