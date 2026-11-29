// Pemuat diorama 3D halaman "cara bikin video pakai AI" (pola sama kayak hero-3d.js di beranda).
// three.js baru diunduh setelah halaman selesai dimuat, dan cuma kalau perangkatnya kuat.
// Kalau gagal atau dilewati, gambar render 3D-nya (img di dalam .studio) tetap tampil.
const stage = document.querySelector(".studio");

function canRun() {
  if (!stage) return false;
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
  import("./video-ai-3d-scene.js")
    .then(({ mountStudio }) => mountStudio(stage))
    .catch(() => {});
}

if (canRun()) {
  const later = () => ("requestIdleCallback" in window ? requestIdleCallback(start, { timeout: 2500 }) : setTimeout(start, 300));
  if (document.readyState === "complete") later();
  else addEventListener("load", later, { once: true });
}
