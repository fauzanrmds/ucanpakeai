// Diorama 3D halaman "cara bikin video pakai AI": 6 kartu kertas alur produksi berdiri di meja,
// token film jalan dari kartu ke kartu, tiap kartu ngangguk pas dilewatin, terus kaca pembesar ngecek
// kartu terakhir dan stempel centang muncul. Gaya sama kayak meja kerja di beranda (hero-3d-scene.js).
import * as THREE from "./vendor/three-desk.min.js";

const C = {
  bench: "#e9e1cf", grid: "#d6ccb6", ink: "#2b3a55", paper: "#fffdf7", teal: "#2f5d62",
  orange: "#e4572e", yellow: "#f2c94c", green: "#3f8f5f", shadow: "#8b7d63",
};
const english = document.documentElement.lang === "en";
const t = (id, en) => (english ? en : id);
const STEPS = [
  { label: t("naskah", "script"), sub: t("cerita kerjaan gue", "a story from my job"), icon: "lines", color: C.paper },
  { label: t("suara", "voice"), sub: t("VO dari AI", "AI voice-over"), icon: "wave", color: C.paper },
  { label: t("timing kata", "word timing"), sub: t("kata · mulai · selesai", "word · start · end"), icon: "table", color: C.paper },
  { label: t("adegan 3D", "3D scene"), sub: t("kode three.js", "three.js code"), icon: "code", color: "#22304a" },
  { label: "render", sub: t("30 gambar/detik", "30 frames/second"), icon: "film", color: C.paper },
  { label: t("cek", "check"), sub: t("tetep gue", "still me"), icon: "check", color: "#e8f2ea" },
];
const TEX = { w: 512, h: 384 };
const CARD = { w: 1.5, h: 1.13, d: 0.04 };

const ease = {
  outBack: (t) => 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2,
  inOut: (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2),
};
const clamp01 = (t) => Math.min(1, Math.max(0, t));

export function mountStudio(stage) {
  const canvas = document.createElement("canvas");
  canvas.className = "studio-3d";
  canvas.setAttribute("aria-hidden", "true");
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
  } catch {
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(C.bench, 1);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  stage.prepend(canvas);

  const animated = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(C.bench, 16, 30);
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 80);
  const target = new THREE.Vector3(0, 0.5, 0.25);

  scene.add(new THREE.HemisphereLight("#fffdf7", "#b9ab90", 2.2));
  const sun = new THREE.DirectionalLight("#fff4e2", 2.3);
  sun.position.set(-5, 9, 4.5);
  sun.target.position.copy(target);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -8, right: 8, top: 6, bottom: -6, near: 1, far: 28 });
  sun.shadow.bias = -0.0006;
  sun.shadow.normalBias = 0.02;
  scene.add(sun, sun.target);

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(70, 70), new THREE.ShadowMaterial({ color: C.shadow, opacity: 0.38 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  const grid = new THREE.GridHelper(70, 70, C.grid, C.grid);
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

  // Kartu-kartu berdiri agak miring ke belakang, jejer melengkung tipis.
  const N = STEPS.length;
  const cards = STEPS.map((s, i) => {
    const u = i / (N - 1) - 0.5;
    const g = new THREE.Group();
    g.position.set(u * 9.2, 0, -Math.abs(u) * 1.1 + 0.2);
    g.rotation.y = -u * 0.45;
    const tilt = new THREE.Group();
    tilt.rotation.x = -0.16;
    const back = cutout(new THREE.BoxGeometry(CARD.w, CARD.h, CARD.d), "#efe7d6");
    back.position.y = CARD.h / 2 + 0.02;
    const face = new THREE.Mesh(
      new THREE.PlaneGeometry(CARD.w * 0.97, CARD.h * 0.97),
      new THREE.MeshLambertMaterial({ map: cardTexture(renderer, s, i) }),
    );
    face.position.set(0, CARD.h / 2 + 0.02, CARD.d / 2 + 0.002);
    face.receiveShadow = true;
    // penyangga kertas di belakang kartu
    const prop = cutout(new THREE.BoxGeometry(0.06, 0.7, 0.36), "#d9ccb2", false);
    prop.position.set(0, 0.32, -0.22);
    prop.rotation.x = 0.55;
    tilt.add(back, face, prop);
    g.add(tilt);
    scene.add(g);
    return { g, tilt };
  });

  // Panah oranye di meja antar kartu.
  const arrowShape = new THREE.BoxGeometry(0.42, 0.03, 0.16);
  const tipShape = new THREE.CylinderGeometry(0, 0.17, 0.03, 3);
  for (let i = 0; i < N - 1; i++) {
    const a = cards[i].g.position, b = cards[i + 1].g.position;
    const arrow = new THREE.Group();
    const shaft = cutout(arrowShape, C.orange, false);
    const tip = cutout(tipShape, C.orange, false);
    tip.position.x = 0.3;
    tip.rotation.y = -Math.PI / 2;
    arrow.add(shaft, tip);
    arrow.position.set((a.x + b.x) / 2, 0.02, (a.z + b.z) / 2 + 0.75);
    arrow.rotation.y = -Math.atan2(b.z - a.z, b.x - a.x);
    scene.add(arrow);
  }

  // Token yang jalan: potongan film kecil.
  const token = new THREE.Group();
  const filmBody = cutout(new THREE.BoxGeometry(0.62, 0.1, 0.4), C.ink);
  token.add(filmBody);
  for (let k = 0; k < 4; k++) {
    const frame = cutout(new THREE.BoxGeometry(0.11, 0.012, 0.22), [C.yellow, "#96bdb3", "#f6c6b4", "#c8d2e6"][k], false);
    frame.position.set(-0.2 + k * 0.135, 0.056, 0);
    token.add(frame);
  }
  scene.add(token);
  const path = cards.map((c) => new THREE.Vector3(c.g.position.x, 0.06, c.g.position.z + 0.75));

  // Kaca pembesar + stempel centang di kartu terakhir.
  const lens = new THREE.Group();
  const ring = cutout(new THREE.TorusGeometry(0.36, 0.055, 12, 48), C.ink, false);
  const glass = new THREE.Mesh(
    new THREE.CircleGeometry(0.34, 48),
    new THREE.MeshBasicMaterial({ color: "#f1fbf7", transparent: true, opacity: 0.35, depthWrite: false }),
  );
  const dir = new THREE.Vector3(Math.cos(-0.85), Math.sin(-0.85), 0);
  const grip = cutout(new THREE.CylinderGeometry(0.06, 0.075, 0.72, 14), C.teal, false);
  grip.position.copy(dir).multiplyScalar(0.74);
  grip.rotation.z = Math.atan2(-dir.x, dir.y);
  lens.add(ring, glass, grip);
  scene.add(lens);

  const stamp = cutout(new THREE.CylinderGeometry(0.3, 0.3, 0.05, 32), C.green);
  const tickA = cutout(new THREE.BoxGeometry(0.09, 0.03, 0.2), C.paper, false);
  const tickB = cutout(new THREE.BoxGeometry(0.09, 0.03, 0.36), C.paper, false);
  tickA.position.set(-0.07, 0.03, 0.04);
  tickA.rotation.y = 0.8;
  tickB.position.set(0.06, 0.03, -0.02);
  tickB.rotation.y = -0.6;
  stamp.add(tickA, tickB);
  stamp.rotation.x = Math.PI / 2 - 0.16;
  const last = cards[N - 1].g;
  stamp.position.set(last.position.x + 0.45, CARD.h + 0.25, last.position.z + 0.12);
  scene.add(stamp);

  // Jadwal satu putaran: token jalan (0,9 dtk per kartu), tahan 0,35 dtk; terus cek 2,2 dtk.
  const HOP = 0.9, HOLD = 0.35, CHECK = 2.2;
  const cycle = N * (HOP + HOLD) + CHECK;
  const tmp = new THREE.Vector3();

  function pose(time) {
    const intro = (i) => ease.outBack(clamp01((time - 0.1 - i * 0.12) / 0.7));
    cards.forEach((c, i) => c.g.scale.setScalar(Math.max(0.001, intro(i))));
    const t0 = Math.max(0, time - 0.9);
    let t = t0 % cycle;
    let at = 0, nod = -1, nodK = 0, checking = 0;
    for (let i = 0; i < N; i++) {
      if (t < HOP) {
        const from = path[(i + N - 1) % N], to = path[i];
        tmp.lerpVectors(from, to, ease.inOut(t / HOP));
        token.position.copy(tmp);
        token.position.y += Math.sin(Math.PI * (t / HOP)) * (i === 0 ? 0.9 : 0.35);
        at = -1;
        break;
      }
      t -= HOP;
      if (t < HOLD) {
        token.position.copy(path[i]);
        nod = i;
        nodK = Math.sin(Math.PI * (t / HOLD));
        at = i;
        break;
      }
      t -= HOLD;
      if (i === N - 1) {
        token.position.copy(path[i]);
        checking = t / CHECK;
      }
    }
    cards.forEach((c, i) => {
      c.tilt.rotation.x = -0.16 - (i === nod ? 0.12 * nodK : 0);
    });
    token.rotation.y = Math.sin(time * 1.3) * 0.15;
    void at;

    // kaca pembesar: muter tipis di atas kartu terakhir, nyelonong pas fase cek
    const k = checking > 0 ? ease.inOut(clamp01(checking * 2.2)) : 0;
    const lx = last.position.x - 0.15 + Math.sin(time * 1.7) * 0.06;
    lens.position.set(lx, CARD.h * 0.62 + (1 - k) * 0.9 + Math.sin(time * 2.4) * 0.04, last.position.z + 0.55 - k * 0.25);
    lens.rotation.set(-0.05, -0.35, 0.15 + Math.sin(time * 1.1) * 0.05);
    lens.scale.setScalar(Math.max(0.001, ease.outBack(clamp01((time - 0.8) / 0.6))));
    const s = checking > 0.35 ? ease.outBack(clamp01((checking - 0.35) / 0.25)) : 0;
    stamp.scale.setScalar(Math.max(0.001, s));
  }

  // Kamera mengorbit tipis ngikutin kursor (atau goyang pelan di layar sentuh), sama kayak beranda.
  const ORBIT = { r: 10.6, phi: 1.2, theta: 0.0, yaw: 0.2, pitch: 0.06 };
  const view = { x: 0, y: 0, tx: 0, ty: 0 };
  const hoverable = matchMedia("(hover: hover) and (pointer: fine)").matches;
  if (animated && hoverable) {
    stage.addEventListener("pointermove", (e) => {
      const r = stage.getBoundingClientRect();
      view.tx = Math.max(-1, Math.min(1, (e.clientX - (r.left + r.width / 2)) / (r.width * 0.6)));
      view.ty = Math.max(-1, Math.min(1, (e.clientY - (r.top + r.height / 2)) / (r.height * 0.6)));
      kick();
    });
    stage.addEventListener("pointerleave", () => { view.tx = 0; view.ty = 0; });
  }
  // Layar sempit (HP): kamera lebih deket dan ngikutin token dari kartu ke kartu.
  let follow = false;
  const SPAN = path[path.length - 1].x - 1.1;
  function placeCamera() {
    const phi = ORBIT.phi + view.y * ORBIT.pitch;
    const theta = ORBIT.theta + view.x * ORBIT.yaw;
    const r = follow ? 7.6 : ORBIT.r;
    camera.position.set(
      target.x + r * Math.sin(phi) * Math.sin(theta),
      target.y + r * Math.cos(phi),
      target.z + r * Math.sin(phi) * Math.cos(theta),
    );
    camera.lookAt(target);
  }
  function resize() {
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    follow = w / h < 1.6;
    camera.zoom = follow ? 1 : Math.min(1, (w / h) / 2.1);
    if (!follow) target.x = 0;
    camera.updateProjectionMatrix();
    if (!raf) draw();
  }

  let clock = 0, lastT = 0, raf = 0, onScreen = true;
  const draw = () => {
    placeCamera();
    renderer.render(scene, camera);
  };
  function frame(now) {
    raf = 0;
    if (!onScreen || document.hidden) return;
    const dt = Math.min((now - lastT) / 1000, 0.05);
    lastT = now;
    clock += dt;
    if (!hoverable) view.tx = Math.sin(clock * 0.35) * 0.5;
    const k = 1 - Math.exp(-dt * 5);
    view.x += (view.tx - view.x) * k;
    view.y += (view.ty - view.y) * k;
    pose(clock);
    if (follow) target.x += (Math.max(-SPAN, Math.min(SPAN, token.position.x)) - target.x) * (1 - Math.exp(-dt * 2.2));
    draw();
    raf = requestAnimationFrame(frame);
  }
  function kick() {
    if (animated && !raf && onScreen && !document.hidden) {
      lastT = performance.now();
      raf = requestAnimationFrame(frame);
    }
  }
  new IntersectionObserver(([entry]) => {
    onScreen = entry.isIntersecting;
    kick();
  }).observe(stage);
  document.addEventListener("visibilitychange", kick);
  new ResizeObserver(resize).observe(stage);
  canvas.addEventListener("webglcontextlost", () => {
    cancelAnimationFrame(raf);
    raf = 0;
    onScreen = false;
    stage.classList.remove("is-3d");
    canvas.remove();
  });

  // Tanpa animasi: satu frame diam pas lagi dicek, stempel udah nempel.
  if (!animated) pose(0.9 + N * (HOP + HOLD) + CHECK * 0.8);
  else pose(0);
  resize();
  draw();
  requestAnimationFrame(() => stage.classList.add("is-3d"));
  kick();
}

function cardTexture(renderer, s, i) {
  const c = document.createElement("canvas");
  c.width = TEX.w;
  c.height = TEX.h;
  const g = c.getContext("2d");
  const dark = s.color === "#22304a";
  const fg = dark ? "#fff8e7" : C.ink;
  const soft = dark ? "#9fb0c8" : "#8a7f6c";
  g.fillStyle = s.color;
  g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = C.orange;
  g.beginPath();
  g.arc(58, 58, 30, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#fff";
  g.font = "700 34px system-ui, 'Segoe UI', sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(String(i + 1), 58, 60);
  g.textAlign = "left";
  g.fillStyle = fg;
  g.font = "800 50px system-ui, 'Segoe UI', sans-serif";
  g.fillText(s.label, 104, 60);
  g.fillStyle = soft;
  g.font = "600 28px system-ui, 'Segoe UI', sans-serif";
  g.fillText(s.sub, 34, 338);
  drawIcon(g, s.icon, dark);
  const texture = new THREE.CanvasTexture(c);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  return texture;
}

function drawIcon(g, icon, dark) {
  const box = { x: 34, y: 112, w: 444, h: 180 };
  g.lineCap = "round";
  if (icon === "lines") {
    g.fillStyle = "#cfc6b4";
    [0.95, 0.8, 0.9, 0.6].forEach((w, k) => g.fillRect(box.x, box.y + 14 + k * 42, box.w * w, 16));
  } else if (icon === "wave") {
    g.fillStyle = C.teal;
    for (let k = 0; k < 22; k++) {
      const x = box.x + k * 20;
      const a = 16 + 62 * Math.abs(Math.sin(k * 0.9) * Math.cos(k * 0.31));
      g.fillRect(x, box.y + box.h / 2 - a, 10, a * 2);
    }
  } else if (icon === "table") {
    g.fillStyle = C.ink;
    g.fillRect(box.x, box.y, box.w, 40);
    g.strokeStyle = "#d8d0bd";
    g.lineWidth = 3;
    for (let r = 1; r <= 3; r++) {
      g.beginPath();
      g.moveTo(box.x, box.y + 40 + r * 44);
      g.lineTo(box.x + box.w, box.y + 40 + r * 44);
      g.stroke();
    }
    g.fillStyle = "#fbd8ca";
    g.fillRect(box.x, box.y + 40 + 44, box.w, 44);
    g.font = "700 26px ui-monospace, Consolas, monospace";
    g.fillStyle = "#fff8e7";
    g.fillText(t("kata   mulai  selesai", "word   start  end"), box.x + 14, box.y + 21);
    g.fillStyle = C.ink;
    g.fillText("Gue    0,00   0,18", box.x + 14, box.y + 62);
    g.fillStyle = C.orange;
    g.fillText("data   16,50  16,78", box.x + 14, box.y + 106);
    g.fillStyle = C.ink;
    g.fillText("data   27,02  27,34", box.x + 14, box.y + 150);
  } else if (icon === "code") {
    g.font = "700 30px ui-monospace, Consolas, monospace";
    g.fillStyle = "#e6e6dc";
    g.fillText('K.cut({ tex: "kartu",', box.x, box.y + 30);
    g.fillStyle = "#96dca0";
    g.fillText('  inT: at("data", 3) });', box.x, box.y + 80);
    g.fillStyle = "#e6e6dc";
    g.fillText("K.cam([ ... ]);", box.x, box.y + 130);
  } else if (icon === "film") {
    g.fillStyle = "#1f2a3d";
    g.fillRect(box.x, box.y + 10, box.w, box.h - 20);
    g.fillStyle = "#fffdf7";
    for (let x = box.x + 12; x < box.x + box.w - 20; x += 34) {
      g.fillRect(x, box.y + 20, 18, 12);
      g.fillRect(x, box.y + box.h - 32, 18, 12);
    }
    ["#f2c94c", "#96bdb3", "#f6c6b4", "#c8d2e6"].forEach((col, k) => {
      g.fillStyle = col;
      g.fillRect(box.x + 14 + k * 106, box.y + 46, 94, box.h - 92);
    });
  } else if (icon === "check") {
    const items = ["kata ganda", "gambar lengkap", "frame awal = akhir"];
    items.forEach((t, k) => {
      const y = box.y + 22 + k * 56;
      g.fillStyle = C.green;
      g.beginPath();
      g.arc(box.x + 20, y, 18, 0, Math.PI * 2);
      g.fill();
      g.strokeStyle = "#fff";
      g.lineWidth = 6;
      g.beginPath();
      g.moveTo(box.x + 11, y);
      g.lineTo(box.x + 18, y + 8);
      g.lineTo(box.x + 30, y - 8);
      g.stroke();
      g.fillStyle = dark ? "#fff" : C.ink;
      g.font = "700 30px system-ui, 'Segoe UI', sans-serif";
      g.fillText(t, box.x + 52, y + 2);
    });
  }
}
