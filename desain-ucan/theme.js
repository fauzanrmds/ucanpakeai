// Mode terang/gelap dan pindah bahasa. Dimuat di <head> sebelum halaman digambar, biar nggak kedip putih dulu.
// Awalnya ikut setelan HP/laptop. Begitu tombolnya dipencet, pilihan itu yang diinget.
(() => {
  const root = document.documentElement;
  const key = "ucan-theme";
  const system = matchMedia("(prefers-color-scheme: dark)");
  let saved = null;
  try { saved = localStorage.getItem(key); } catch { /* penyimpanan diblokir: ikut setelan perangkat */ }
  if (saved !== "dark" && saved !== "light") saved = null;

  const bar = document.createElement("meta");
  bar.name = "theme-color";
  document.head.append(bar);
  let button = null;

  function show(theme) {
    root.dataset.theme = theme;
    bar.content = theme === "dark" ? "#151a24" : "#ffffff";
    if (!button) return;
    const toDark = theme === "light";
    button.setAttribute("aria-label", root.lang === "en"
      ? (toDark ? "Switch to dark mode" : "Switch to light mode")
      : (toDark ? "Ganti ke mode gelap" : "Ganti ke mode terang"));
  }
  const fromSystem = () => (system.matches ? "dark" : "light");
  show(saved || fromSystem());
  system.addEventListener("change", () => { if (!saved) show(fromSystem()); });

  // Pindah bahasa tanpa geser. Susunan halaman ID dan EN sama (EN dibikin dari ID), jadi yang dicatat itu "blok keberapa,
  // sejauh apa dari atas layar". Begitu halaman satunya kebuka, blok yang sama ditaruh lagi di tempat yang sama.
  const placeKey = "ucan-tempat";
  const block = "h1, h2, h3, p, li, summary, figcaption, img, video, pre, tr, textarea";
  const oneSided = "[data-en-only], .checkout-bar, .prompt-actions, #sql-result, #v3-result"; // cuma ada di salah satu halaman
  const blocks = () => [...document.querySelectorAll("main *, footer *")]
    .filter(el => el.matches(block) && !el.querySelector(block) && !el.closest(oneSided));

  let kept = null; // acuan dari pergantian bahasa terakhir, dipakai lagi kalau pengunjung belum scroll ke mana-mana

  function findPlace() {
    if (kept && Math.abs(scrollY - kept.y) < 3) return kept;
    const line = Math.max(0, document.querySelector(".site-head").getBoundingClientRect().bottom);
    let below = null; // blok pertama yang utuh di bawah header
    let cut = null; // blok yang lagi kepotong header (paragraf atau gambar tinggi)
    if (scrollY > 2) blocks().forEach((el, index) => {
      const box = el.getBoundingClientRect();
      if (!box.height || box.bottom <= line || box.top >= innerHeight || getComputedStyle(el).position === "sticky") return;
      if (box.top >= line) {
        if (!below || box.top < below.top) below = { index, top: box.top };
      } else if (!cut || box.top > cut.top) {
        cut = { index, top: box.top, part: (line - box.top) / box.height };
      }
    });
    return { line, spot: cut && (!below || below.top > innerHeight * 0.75) ? cut : below };
  }

  function rememberPlace(path) {
    const { line, spot } = findPlace();
    const open = Array.from(document.querySelectorAll("main details"), box => box.open);
    const rail = document.querySelector("#shorts")?.scrollLeft || 0;
    try {
      sessionStorage.setItem(placeKey, JSON.stringify({ path, at: Date.now(), line, spot, open, rail }));
      return true;
    } catch {
      return false;
    }
  }

  let place = null;
  try {
    place = JSON.parse(sessionStorage.getItem(placeKey));
    sessionStorage.removeItem(placeKey);
  } catch { /* penyimpanan diblokir: halaman kebuka biasa */ }
  if (place?.path === location.pathname && Date.now() - place.at < 20000) {
    const settle = () => {
      const el = place.spot && blocks()[place.spot.index];
      if (!el) return;
      const box = el.getBoundingClientRect();
      const top = place.spot.part === undefined ? box.top - place.spot.top : box.top + place.spot.part * box.height - place.line;
      scrollBy({ top, behavior: "instant" });
      kept = { line: place.line, spot: place.spot, y: scrollY };
    };
    const release = () => root.classList.remove("hold");
    const after = ms => new Promise(done => setTimeout(done, ms));
    let touched = false; // pengunjung udah scroll sendiri: jangan digeser-geser lagi
    for (const type of ["wheel", "touchstart", "keydown", "pointerdown"]) {
      addEventListener(type, () => { touched = true; }, { once: true, passive: true });
    }
    root.classList.add("hold");
    after(1500).then(release); // jaga-jaga, jangan sampai halaman ketahan terus
    document.addEventListener("readystatechange", () => {
      if (document.readyState !== "interactive") return;
      document.querySelectorAll("main details").forEach((box, i) => { box.open = place.open[i] ?? box.open; });
      const rail = document.querySelector("#shorts");
      if (rail) rail.scrollLeft = place.rail;
      settle();
      // Dipasin sekali lagi setelah font kebaca, baru halamannya ditampilin. Di footer tunggu skrip lain juga, soalnya
      // bar checkout nambah tinggi halaman di atasnya. Di bagian lain skrip nggak ngubah posisi, jadi nggak usah ditunggu.
      const again = () => { if (!touched) settle(); };
      const fontsDone = document.fonts.ready.then(again);
      const scriptsDone = new Promise(done => document.addEventListener("DOMContentLoaded", done, { once: true })).then(again);
      const inFooter = place.spot && blocks()[place.spot.index]?.closest("footer");
      Promise.race([inFooter ? Promise.all([fontsDone, scriptsDone]) : fontsDone, after(700)])
        .then(() => requestAnimationFrame(() => requestAnimationFrame(release)));
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    button = document.querySelector(".theme");
    show(root.dataset.theme);
    button?.addEventListener("click", () => {
      saved = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem(key, saved); } catch { /* tetap ganti buat halaman ini */ }
      show(saved);
    });
    for (const link of document.querySelectorAll(".lang a")) {
      link.addEventListener("click", event => {
        if (link.hasAttribute("aria-current")) { // udah di bahasa ini
          event.preventDefault();
          return;
        }
        const url = new URL(link.href);
        url.search = location.search;
        const newTab = event.ctrlKey || event.metaKey || event.shiftKey;
        // Posisinya udah dicatat, jadi #bagian di alamat dilepas biar browser nggak loncat ke sana.
        if (newTab || !rememberPlace(url.pathname)) url.hash = location.hash;
        link.href = url.href;
      });
    }
  });
})();
