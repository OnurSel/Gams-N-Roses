// Background theme shared by every page; keeps position and on/off state across page loads.
(() => {
  const audio = document.getElementById('bg-audio');
  const btn = document.getElementById('musicBtn');
  if (!audio || !btn) return;

  const note = btn.textContent.trim().charAt(0);
  let playing = false;
  audio.volume = 0.35;

  const setPlaying = on => {
    playing = on;
    btn.textContent = `${note} ${on ? 'MUSIC ON' : 'PLAY THEME'}`;
    sessionStorage.setItem('musicPlaying', String(on));
  };

  const savedTime = parseFloat(sessionStorage.getItem('musicTime') || '0');
  if (savedTime > 0) audio.currentTime = savedTime;
  if (sessionStorage.getItem('musicPlaying') === 'true') {
    audio.play().then(() => setPlaying(true)).catch(() => {});
  }

  btn.addEventListener('click', () => {
    if (playing) {
      audio.pause();
      setPlaying(false);
    } else {
      audio.play().catch(() => {});
      setPlaying(true);
    }
  });

  window.addEventListener('beforeunload', () => {
    sessionStorage.setItem('musicTime', String(audio.currentTime));
    sessionStorage.setItem('musicPlaying', String(playing));
  });
})();
