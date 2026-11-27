// Pemuat meja kerja 3D di hero. File ini kecil; three.js baru diunduh setelah halaman selesai dimuat,
// dan cuma kalau perangkatnya kuat. Kalau gagal atau dilewati, grafik kertas 2D tetap tampil.
const bench = document.querySelector(".workbench");

function canRun() {
  if (!bench) return false;
  const net = navigator.connection;
  if (net && (net.saveData || /(^|-)2g$/.test(net.effectiveType || ""))) return false;
  if (navigator.deviceMemory && navigator.deviceMemory <= 2) return false;
  try {
    const probe = document.createElement("canvas");
    return !!(probe.getContext("webgl2") || probe.getContext("webgl"));
  } catch {
    return false;
  }
}

function start() {
  import("./hero-3d-scene.js")
    .then(({ mountDesk }) => mountDesk(bench))
    .catch(() => {});
}

if (canRun()) {
  const later = () => ("requestIdleCallback" in window ? requestIdleCallback(start, { timeout: 2500 }) : setTimeout(start, 300));
  if (document.readyState === "complete") later();
  else addEventListener("load", later, { once: true });
}
