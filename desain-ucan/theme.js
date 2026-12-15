// Mode terang/gelap. Dimuat di <head> sebelum halaman digambar, biar nggak kedip putih dulu.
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

  document.addEventListener("DOMContentLoaded", () => {
    button = document.querySelector(".theme");
    show(root.dataset.theme);
    button?.addEventListener("click", () => {
      saved = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem(key, saved); } catch { /* tetap ganti buat halaman ini */ }
      show(saved);
    });
    // Pindah bahasa tetap di bagian halaman dan parameter link yang sama.
    for (const link of document.querySelectorAll(".lang a")) {
      link.addEventListener("click", () => {
        const url = new URL(link.href);
        url.search = location.search;
        url.hash = location.hash;
        link.href = url.href;
      });
    }
  });
})();
