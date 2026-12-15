// Papan demo di beranda: AI jawab dulu, terus angkanya dicek. HTML-nya sudah berisi hasil akhir,
// jadi tanpa JavaScript (atau kalau animasi dimatiin) isinya tetap lengkap.
(() => {
  const board = document.querySelector(".papan");
  const button = board?.querySelector("button");
  if (!button) return;
  const english = document.documentElement.lang === "en";
  const labels = english ? { check: "Check it", again: "Replay" } : { check: "Cek angkanya", again: "Ulangi" };
  let timer;

  function show(state) {
    clearTimeout(timer);
    board.dataset.state = state;
    button.textContent = state === "jawab" ? labels.check : labels.again;
  }
  button.hidden = false;
  button.addEventListener("click", () => show(board.dataset.state === "jawab" ? "cek" : "jawab"));

  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    show("cek");
    return;
  }
  show("jawab");
  new IntersectionObserver((entries, observer) => {
    if (!entries[0].isIntersecting) return;
    observer.disconnect();
    if (board.dataset.state === "jawab") timer = setTimeout(() => show("cek"), 2600);
  }, { threshold: 0.6 }).observe(board);
})();
