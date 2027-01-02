// Desktop clients play an OS alert even when the WebView is minimized.
// In a browser, unlock audio on a user gesture before an asynchronous task ends.
(() => {
  let audio;
  const enabled = () => document.body.dataset.taskSound !== '0';
  function unlock() {
    if (!enabled() || window.ccodeNative?.taskCompleteSound || !window.AudioContext) return;
    try {
      audio ??= new AudioContext();
      if (audio.state === 'suspended') audio.resume().catch(() => {});
    } catch { /* Audio may be unavailable in a restricted browser. */ }
  }
  document.addEventListener('pointerdown', unlock, {passive:true, capture:true});
  document.addEventListener('keydown', unlock, true);

  window.ccodeTaskComplete = (status = 'completed') => {
    if (!enabled() || status !== 'completed') return;
    try {
      if (window.ccodeNative?.taskCompleteSound) {
        window.ccodeNative.taskCompleteSound();
        return;
      }
      if (audio?.state !== 'running') return;
      const tone = audio.createOscillator();
      const gain = audio.createGain();
      const now = audio.currentTime;
      tone.frequency.value = 830;
      gain.gain.setValueAtTime(0, now);
      gain.gain.linearRampToValueAtTime(0.13, now + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.38);
      tone.connect(gain).connect(audio.destination);
      tone.start(now);
      tone.stop(now + 0.4);
    } catch { /* Never interrupt the completion handler. */ }
  };
})();
