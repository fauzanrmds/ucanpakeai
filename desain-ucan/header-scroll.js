// Header ngumpet pas scroll ke bawah, muncul lagi begitu pengunjung scroll ke atas.
(() => {
  const header = document.querySelector('header');
  if (!header) return;
  let lastY = scrollY;
  let ticking = false;
  const update = () => {
    const y = scrollY;
    const delta = y - lastY;
    const pastHeader = y > header.offsetHeight + 40;
    header.classList.toggle('is-floating', y > 4);
    // Lagi pindah bahasa (theme.js): halaman digeser otomatis, bukan sama pengunjung, jadi header jangan ngumpet.
    if (document.documentElement.classList.contains('hold')) lastY = y;
    else if (!pastHeader || delta < -6) header.classList.remove('is-hidden');
    else if (delta > 6) header.classList.add('is-hidden');
    if (Math.abs(delta) > 6 || !pastHeader) lastY = y;
    ticking = false;
  };
  addEventListener('scroll', () => {
    if (!ticking) { ticking = true; requestAnimationFrame(update); }
  }, { passive: true });
  // Fokus keyboard ke menu selalu nampilin header.
  header.addEventListener('focusin', () => header.classList.remove('is-hidden'));
})();
