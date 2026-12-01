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
    if (!pastHeader || delta < -6) header.classList.remove('is-hidden');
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
