// Meja kerja 3D: grafik batang dari kertas, lembar spreadsheet, kaca pembesar yang "ngecek" angka,
// dan cangkir kopi. Gaya kertas tempel: warna datar, garis tinta, bayangan tegas.
import * as THREE from "./vendor/three-desk.min.js";

const C = {
  bench: "#dce8e1", grid: "#c3d4ca", ink: "#2b3a55", paper: "#fffdf7", teal: "#2f5d62",
  orange: "#e4572e", shadow: "#6f8b7c", cup: "#f4ecdc", coffee: "#5b3b2b",
};
const BARS = [
  { h: 1.0, color: "#a9c9b8" },
  { h: 1.55, color: "#6f9c88" },
  { h: 1.25, color: "#3f6f6a" },
  { h: 2.3, color: C.orange },
];
// Titik yang dicek kaca pembesar, dalam piksel tekstur spreadsheet (512 x 384). Yang terakhir sel oranye.
const STOPS = [[100, 137], [420, 245], [100, 299], [250, 191]];
const WRONG = { col: 1, row: 2 }; // sel oranye: kolom 2, baris 3
const SHEET = { w: 2.4, h: 1.8, px: 512, py: 384 };

const ease = {
  outBack: (t) => 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2,
  inOut: (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2),
};
const clamp01 = (t) => Math.min(1, Math.max(0, t));

export function mountDesk(bench) {
  const canvas = document.createElement("canvas");
  canvas.className = "desk-3d";
  canvas.setAttribute("aria-hidden", "true");
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
  } catch {
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(C.bench, 1); // latar penuh biar grid CSS ketutup pas kanvas fade in
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  bench.prepend(canvas);

  const animated = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(C.bench, 13, 24);
  const camera = new THREE.PerspectiveCamera(27, 1, 0.1, 60);
  const target = new THREE.Vector3(0.3, 0.5, 0);

  scene.add(new THREE.HemisphereLight("#fffdf7", "#9fb5a8", 2.3));
  const sun = new THREE.DirectionalLight("#fff4e2", 2.2);
  sun.position.set(-5, 9, -3.5);
  sun.target.position.copy(target);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 1, far: 26 });
  sun.shadow.bias = -0.0006;
  sun.shadow.normalBias = 0.02;
  scene.add(sun, sun.target);

  // Permukaan meja: garis kotak-kotak yang memudar ke belakang + bayangan.
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), new THREE.ShadowMaterial({ color: C.shadow, opacity: 0.42 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  const grid = new THREE.GridHelper(60, 60, C.grid, C.grid);
  grid.position.y = 0.002;
  scene.add(floor, grid);

  const inkLine = new THREE.LineBasicMaterial({ color: C.ink, transparent: true, opacity: 0.85 });
  const cutout = (geometry, color, edges = true) => {
    const mesh = new THREE.Mesh(geometry, new THREE.MeshLambertMaterial({ color }));
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    if (edges) mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geometry, 25), inkLine));
    return mesh;
  };

  // Grafik batang di atas alas kertas.
  const chart = new THREE.Group();
  chart.position.set(0.3, 0, -0.55);
  chart.rotation.y = -0.08;
  const base = cutout(new THREE.BoxGeometry(3.3, 0.05, 1.05), C.paper);
  base.position.y = 0.025;
  chart.add(base);
  const bars = BARS.map((b, i) => {
    const geometry = new THREE.BoxGeometry(0.52, b.h, 0.52);
    geometry.translate(0, b.h / 2, 0);
    const bar = cutout(geometry, b.color);
    bar.position.set((i - 1.5) * 0.74, 0.05, 0);
    bar.scale.y = 0.001;
    chart.add(bar);
    return bar;
  });
  scene.add(chart);

  // Tumpukan kertas: lembar polos di bawah, spreadsheet di atas.
  const desk = new THREE.Group();
  desk.position.set(0.85, 0, 0.95);
  desk.rotation.y = -0.18;
  const under = cutout(new THREE.PlaneGeometry(SHEET.w, SHEET.h), "#f1ece0");
  under.rotation.set(-Math.PI / 2, 0, -0.12);
  under.position.set(0.12, 0.006, -0.06);
  under.castShadow = false;
  const sheetMaterial = new THREE.MeshLambertMaterial({ map: sheetTexture(renderer) });
  const sheet = new THREE.Mesh(new THREE.PlaneGeometry(SHEET.w, SHEET.h), sheetMaterial);
  sheet.rotation.x = -Math.PI / 2;
  sheet.position.y = 0.012;
  sheet.receiveShadow = true;
  sheet.add(new THREE.LineSegments(new THREE.EdgesGeometry(sheet.geometry), inkLine));
  desk.add(under, sheet);
  scene.add(desk);

  // Cangkir kopi.
  const cup = new THREE.Group();
  cup.position.set(2.55, 0, 0);
  const body = cutout(new THREE.CylinderGeometry(0.36, 0.3, 0.66, 32), C.cup);
  body.position.y = 0.33;
  const band = cutout(new THREE.CylinderGeometry(0.352, 0.335, 0.16, 32, 1, true), C.teal, false);
  band.position.y = 0.36;
  const coffee = new THREE.Mesh(new THREE.CircleGeometry(0.33, 32), new THREE.MeshLambertMaterial({ color: C.coffee }));
  coffee.rotation.x = -Math.PI / 2;
  coffee.position.y = 0.6;
  const handle = cutout(new THREE.TorusGeometry(0.15, 0.04, 10, 24), C.cup, false);
  handle.position.set(0.38, 0.35, 0);
  cup.add(body, band, coffee, handle);
  scene.add(cup);

  // Kaca pembesar.
  const lens = new THREE.Group();
  const ring = cutout(new THREE.TorusGeometry(0.36, 0.055, 12, 48), C.ink, false);
  const glass = new THREE.Mesh(
    new THREE.CircleGeometry(0.34, 48),
    new THREE.MeshBasicMaterial({ color: "#f1fbf7", transparent: true, opacity: 0.38, depthWrite: false }),
  );
  const dir = new THREE.Vector3(Math.cos(-0.85), Math.sin(-0.85), 0);
  const grip = cutout(new THREE.CylinderGeometry(0.06, 0.075, 0.72, 14), C.teal, false);
  grip.position.copy(dir).multiplyScalar(0.36 + 0.38);
  grip.rotation.z = Math.atan2(-dir.x, dir.y);
  lens.add(ring, glass, grip);
  lens.rotation.set(-1.12, 0.1, 0);
  scene.add(lens);

  scene.updateMatrixWorld(true);
  const stops = STOPS.map(([px, py]) =>
    sheet.localToWorld(new THREE.Vector3((px / SHEET.px - 0.5) * SHEET.w, (0.5 - py / SHEET.py) * SHEET.h, 0)),
  );
  // Jadwal: pindah 1,1 detik, berhenti 0,6 detik; di sel oranye berhenti lebih lama.
  const MOVE = 1.1;
  const holds = stops.map((_, i) => (i === stops.length - 1 ? 2.0 : 0.6));
  const cycle = holds.reduce((sum, h) => sum + MOVE + h, 0);
  const lensPos = new THREE.Vector3();
  // Kaca diangkat searah garis pandang kamera, jadi sel yang dicek keliatan pas di dalam lingkarannya.
  const ORBIT = { r: 11.5, phi: 0.98, theta: -0.3, yaw: 0.16, pitch: 0.07 };
  const lensLift = new THREE.Vector3(
    Math.sin(ORBIT.phi) * Math.sin(ORBIT.theta), Math.cos(ORBIT.phi), Math.sin(ORBIT.phi) * Math.cos(ORBIT.theta),
  );
  lensLift.multiplyScalar(0.55 / lensLift.y);

  function placeLens(time) {
    let t = time % cycle;
    let pulse = 0;
    for (let i = 0; i < stops.length; i++) {
      const from = stops[(i + stops.length - 1) % stops.length];
      const to = stops[i];
      if (t < MOVE) {
        lensPos.lerpVectors(from, to, ease.inOut(t / MOVE));
        break;
      }
      t -= MOVE;
      if (t < holds[i]) {
        lensPos.copy(to);
        if (i === stops.length - 1) pulse = Math.sin(Math.PI * clamp01(t / 0.7));
        break;
      }
      t -= holds[i];
    }
    lens.position.copy(lensPos).add(lensLift);
    lens.position.y += Math.sin(time * 2.4) * 0.04;
    return pulse;
  }

  function pose(time) {
    bars.forEach((bar, i) => {
      bar.scale.y = Math.max(0.001, ease.outBack(clamp01((time - 0.2 - i * 0.14) / 0.9)));
    });
    const lensIn = ease.outBack(clamp01((time - 0.5) / 0.7));
    lens.scale.setScalar(Math.max(0.001, lensIn));
    const pulse = placeLens(Math.max(0, time - 0.5));
    if (time > 0.2 + 3 * 0.14 + 0.9) bars[3].scale.y = 1 + 0.07 * pulse; // setelah batang oranye selesai tumbuh
  }

  // Kamera mengorbit tipis mengikuti kursor (atau goyang pelan di layar sentuh).
  const view = { x: 0, y: 0, tx: 0, ty: 0 };
  const hoverable = matchMedia("(hover: hover) and (pointer: fine)").matches;
  const zone = bench.closest(".hero") || bench;
  if (animated && hoverable) {
    zone.addEventListener("pointermove", (e) => {
      const r = bench.getBoundingClientRect();
      view.tx = Math.max(-1, Math.min(1, (e.clientX - (r.left + r.width / 2)) / (r.width * 0.75)));
      view.ty = Math.max(-1, Math.min(1, (e.clientY - (r.top + r.height / 2)) / (r.height * 0.75)));
      kick();
    });
    zone.addEventListener("pointerleave", () => { view.tx = 0; view.ty = 0; });
  }

  function placeCamera() {
    const phi = ORBIT.phi + view.y * ORBIT.pitch;
    const theta = ORBIT.theta + view.x * ORBIT.yaw;
    camera.position.set(
      target.x + ORBIT.r * Math.sin(phi) * Math.sin(theta),
      target.y + ORBIT.r * Math.cos(phi),
      target.z + ORBIT.r * Math.sin(phi) * Math.cos(theta),
    );
    camera.lookAt(target);
    bench.style.setProperty("--mx", view.x.toFixed(3));
    bench.style.setProperty("--my", view.y.toFixed(3));
  }

  // Posisi grafik di kartu diatur lewat CSS (--stage-x, --stage-y, --stage-zoom) biar gampang disetel per layar.
  function resize() {
    const w = bench.clientWidth;
    const h = bench.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    const css = getComputedStyle(bench);
    const sx = parseFloat(css.getPropertyValue("--stage-x")) || 0.5;
    const sy = parseFloat(css.getPropertyValue("--stage-y")) || 0.5;
    camera.aspect = w / h;
    camera.zoom = (parseFloat(css.getPropertyValue("--stage-zoom")) || 1) * Math.min(1, w / 520);
    camera.setViewOffset(w, h, (0.5 - sx) * w, (0.5 - sy) * h, w, h);
    camera.updateProjectionMatrix();
    if (!raf) draw();
  }

  let clock = 0;
  let last = 0;
  let raf = 0;
  let onScreen = true;
  const draw = () => {
    placeCamera();
    renderer.render(scene, camera);
  };
  function frame(now) {
    raf = 0;
    if (!onScreen || document.hidden) return;
    const dt = Math.min((now - last) / 1000, 0.05);
    last = now;
    clock += dt;
    if (!hoverable) view.tx = Math.sin(clock * 0.35) * 0.55;
    const k = 1 - Math.exp(-dt * 5);
    view.x += (view.tx - view.x) * k;
    view.y += (view.ty - view.y) * k;
    pose(clock);
    draw();
    raf = requestAnimationFrame(frame);
  }
  function kick() {
    if (animated && !raf && onScreen && !document.hidden) {
      last = performance.now();
      raf = requestAnimationFrame(frame);
    }
  }

  new IntersectionObserver(([entry]) => {
    onScreen = entry.isIntersecting;
    kick();
  }).observe(bench);
  document.addEventListener("visibilitychange", kick);
  new ResizeObserver(resize).observe(bench);
  canvas.addEventListener("webglcontextlost", () => {
    cancelAnimationFrame(raf);
    raf = 0;
    onScreen = false;
    bench.classList.remove("is-3d");
    canvas.remove();
  });

  // Tanpa animasi: satu frame diam dengan kaca pembesar lagi ngecek sel oranye.
  if (!animated) pose(0.5 + cycle - holds[holds.length - 1] / 2);
  resize();
  draw();
  requestAnimationFrame(() => bench.classList.add("is-3d"));
  kick();
}

function sheetTexture(renderer) {
  const c = document.createElement("canvas");
  c.width = SHEET.px;
  c.height = SHEET.py;
  const g = c.getContext("2d");
  const pill = (x, y, w, h) => {
    g.beginPath();
    g.roundRect(x, y, w, h, h / 2);
    g.fill();
  };
  g.fillStyle = C.paper;
  g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = C.teal;
  g.fillRect(0, 0, c.width, 56);
  g.fillStyle = "#d9e7e1";
  for (const x of [30, 200, 360]) pill(x, 21, 92, 15);

  const cols = [172, 328];
  const rowH = 54;
  const wrongY = 56 + WRONG.row * rowH;
  g.fillStyle = "#fbd8ca";
  g.fillRect(cols[0], wrongY, cols[1] - cols[0], rowH);
  g.strokeStyle = "#d8dfd5";
  g.lineWidth = 3;
  for (let r = 1; r <= 6; r++) {
    g.beginPath();
    g.moveTo(0, 56 + r * rowH);
    g.lineTo(c.width, 56 + r * rowH);
    g.stroke();
  }
  for (const x of cols) {
    g.beginPath();
    g.moveTo(x, 56);
    g.lineTo(x, c.height);
    g.stroke();
  }
  for (let r = 0; r < 6; r++) {
    const y = 56 + r * rowH + 20;
    g.fillStyle = "#b5c2ba";
    pill(30, y, 64 + ((r * 37) % 50), 14);
    if (r !== WRONG.row) pill(200, y, 58 + ((r * 53) % 56), 14);
    pill(360, y, 76 + ((r * 29) % 44), 14);
  }
  g.fillStyle = C.orange;
  pill(200, wrongY + 20, 104, 14);
  g.strokeStyle = C.orange;
  g.lineWidth = 6;
  g.strokeRect(cols[0] + 3, wrongY + 3, cols[1] - cols[0] - 6, rowH - 6);

  const texture = new THREE.CanvasTexture(c);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  return texture;
}
