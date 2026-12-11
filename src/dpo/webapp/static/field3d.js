// 3차원 보기 – 금지구역·장애물(높이)·비행 가능 구역·계획 경로(고도)·기체 위치를 three.js 로 그린다.
// 인터넷 없이 동작 (three.js 는 vendor 에 있음). field.js 의 S, $, map 을 쓴다. 좌표: x 동, y 위, z 남 [m] (출발점 원점).
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";

const C = { nofly: 0xD7263D, avoid: 0xB23A48, over: 0xE8A33D, path: 0x1B6CA8, fly: 0x2CA58D, veh: 0xE46C0A, ground: 0xC9D3C4 };
const R_E = 6378137.0;
let renderer = null, scene, camera, controls, root, vehMesh = null, meMesh = null, origin = null, timer = null, center = new THREE.Vector3(), span = 60;
let satSeq = 0;

// ---- 지면에 위성 사진·지도 (인터넷이 될 때만. 안 되면 단색 지면 그대로)
const TILE = {
  esri: { url: (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${y}/${x}`, maxZ: 18 },
  osm: { url: (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`, maxZ: 19 },
};
const lon2x = (lon, z) => ((lon + 180) / 360) * 2 ** z;
const lat2y = (lat, z) => ((1 - Math.log(Math.tan((lat * Math.PI) / 180) + 1 / Math.cos((lat * Math.PI) / 180)) / Math.PI) / 2) * 2 ** z;
const x2lon = (x, z) => (x / 2 ** z) * 360 - 180;
const y2lat = (y, z) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / 2 ** z))) * 180) / Math.PI;
function unenu(x, zs) {      // ENU (x 동, z 남) → [위도, 경도]
  return [origin[0] + ((-zs / R_E) * 180) / Math.PI, origin[1] + ((x / (R_E * Math.cos((origin[0] * Math.PI) / 180))) * 180) / Math.PI];
}
function satellite(gc, gs, ground, grid) {
  const kind = $("base").value;
  const T = TILE[kind];
  const seq = ++satSeq;
  if (!T) return;
  const nw = unenu(gc.x - gs / 2, gc.z - gs / 2), se = unenu(gc.x + gs / 2, gc.z + gs / 2);
  let z = T.maxZ, x0, x1, y0, y1;
  for (; z > 10; z--) {      // 타일 36장 이하가 되는 가장 자세한 단계
    x0 = Math.floor(lon2x(nw[1], z)); x1 = Math.floor(lon2x(se[1], z)); y0 = Math.floor(lat2y(nw[0], z)); y1 = Math.floor(lat2y(se[0], z));
    if ((x1 - x0 + 1) * (y1 - y0 + 1) <= 36) break;
  }
  const nx = x1 - x0 + 1, ny = y1 - y0 + 1;
  const cv = document.createElement("canvas");
  cv.width = nx * 256; cv.height = ny * 256;
  const g = cv.getContext("2d");
  let left = nx * ny, okN = 0;
  const done = () => {
    if (--left > 0 || seq !== satSeq || okN < nx * ny * 0.6 || !ground.parent) return;
    try { cv.toDataURL(); } catch (e) { return; }           // 교차 출처로 막힌 그림이면 포기
    const a = enu(y2lat(y0, z), x2lon(x0, z)), b = enu(y2lat(y1 + 1, z), x2lon(x1 + 1, z));     // 타일 묶음의 북서·남동 모서리
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
    ground.geometry.dispose();
    ground.geometry = new THREE.PlaneGeometry(b.x - a.x, b.z - a.z);
    ground.position.set((a.x + b.x) / 2, -0.02, (a.z + b.z) / 2);
    ground.material.dispose();
    ground.material = new THREE.MeshBasicMaterial({ map: tex });
    grid.material.transparent = true; grid.material.opacity = 0.18;
  };
  for (let ty = y0; ty <= y1; ty++) for (let tx = x0; tx <= x1; tx++) {
    const im = new Image();
    im.crossOrigin = "anonymous";
    im.onload = () => { g.drawImage(im, (tx - x0) * 256, (ty - y0) * 256, 256, 256); okN++; done(); };
    im.onerror = done;
    im.src = T.url(z, tx, ty);
  }
}

function enu(lat, lon, h = 0) {
  const x = (lon - origin[1]) * Math.PI / 180 * R_E * Math.cos(origin[0] * Math.PI / 180);
  const n = (lat - origin[0]) * Math.PI / 180 * R_E;
  return new THREE.Vector3(x, h, -n);
}

function label(text, color = "#1F2D3A", size = 1.0) {
  const c = document.createElement("canvas"), g = c.getContext("2d");
  const fs = 44;
  g.font = `bold ${fs}px "Malgun Gothic", sans-serif`;
  const w = Math.ceil(g.measureText(text).width) + 24;
  c.width = w; c.height = fs + 20;
  g.font = `bold ${fs}px "Malgun Gothic", sans-serif`;
  g.fillStyle = "rgba(255,255,255,0.88)"; g.fillRect(0, 0, w, c.height);
  g.fillStyle = color; g.textBaseline = "middle"; g.fillText(text, 12, c.height / 2);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
  const h = 1.3 * size;
  sp.scale.set(h * w / c.height, h, 1);
  sp.renderOrder = 10;
  return sp;
}

function prism(poly, h0, h1, color, opacity) {
  // poly: [[lat, lon]] → 바닥 h0 ~ 꼭대기 h1 기둥 + 모서리 선
  const pts = poly.map(([a, b]) => enu(a, b));
  const shape = new THREE.Shape(pts.map((p) => new THREE.Vector2(p.x, -p.z)));
  const geo = new THREE.ExtrudeGeometry(shape, { depth: h1 - h0, bevelEnabled: false });
  geo.rotateX(-Math.PI / 2);           // 모양 평면(x, 북) → 지면(x, -z), 돌출 방향 → 위(y)
  geo.translate(0, h0, 0);
  const g = new THREE.Group();
  const m = new THREE.Mesh(geo, new THREE.MeshLambertMaterial({ color, transparent: opacity < 1, opacity, side: THREE.DoubleSide, depthWrite: opacity >= 1 }));
  g.add(m);
  g.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({ color: 0x5A1420, transparent: true, opacity: 0.6 })));
  return g;
}

function tube(points, color, r = 0.16) {
  const path = new THREE.CurvePath();
  for (let i = 1; i < points.length; i++) if (points[i].distanceTo(points[i - 1]) > 1e-3) path.add(new THREE.LineCurve3(points[i - 1], points[i]));
  if (!path.curves.length) return new THREE.Group();
  return new THREE.Mesh(new THREE.TubeGeometry(path, Math.max(8, path.curves.length * 8), r, 8, false), new THREE.MeshLambertMaterial({ color }));
}

function dashed(points, color, opacity = 0.7) {
  const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), new THREE.LineDashedMaterial({ color, dashSize: 0.6, gapSize: 0.4, transparent: true, opacity }));
  l.computeLineDistances();
  return l;
}

function init() {
  const host = $("view3d");
  renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  host.prepend(renderer.domElement);
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xDDE5EA);
  camera = new THREE.PerspectiveCamera(45, 1, 0.1, 5000);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI * 0.495;           // 땅 밑으로 내려가지 않게
  scene.add(new THREE.HemisphereLight(0xFFFFFF, 0x7A8A70, 1.6));
  const sun = new THREE.DirectionalLight(0xFFFFFF, 1.4);
  sun.position.set(-40, 80, 30);
  scene.add(sun);
  new ResizeObserver(resize).observe(host);
  $("b3dTop").onclick = () => view("top");
  $("b3dSide").onclick = () => view("side");
  (function loop() { requestAnimationFrame(loop); if (host.style.display !== "none") { controls.update(); renderer.render(scene, camera); } })();
}

function resize() {
  const host = $("view3d");
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}

function view(kind) {
  controls.target.copy(center);
  const d = span * 1.25;
  if (kind === "top") camera.position.set(center.x, center.y + d * 1.4, center.z + 0.01);
  else camera.position.set(center.x - d * 0.55, center.y + d * 0.75, center.z + d * 0.95);
  controls.update();
}

function build() {
  if (root) { scene.remove(root); root.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) { if (o.material.map) o.material.map.dispose(); o.material.dispose(); } }); }
  root = new THREE.Group();
  scene.add(root);
  vehMesh = null; meMesh = null;
  const r = S.result && !S.stale ? S.result : null;
  const t3 = r && r.three_d;
  const pts = [].concat(...S.zones.map((z) => z.polygon), S.fly || [], S.start ? [S.start] : [], S.goal ? [S.goal] : []);
  if (!pts.length) { $("v3info").textContent = "입력이 없습니다. ① 구역 · ② 출발·목적지를 넣으세요."; return false; }
  origin = S.start || pts[0];
  const alt = t3 ? t3.altitude_m : parseFloat($("alt").value) || 10;
  const top = Math.max(alt, parseFloat($("maxAlt").value) || 30, ...S.zones.map((z) => z.height_m || 0)) + 2;
  // 범위·지면
  // 카메라는 금지구역·출발·목적지·경로 쪽에 맞춘다 (활주로 같은 비행 가능 구역 전체는 너무 길어서)
  const focus = [].concat(...S.zones.map((z) => z.polygon), S.start ? [S.start] : [], S.goal ? [S.goal] : [], r ? r.mission_path : []);
  const box = new THREE.Box3();
  (focus.length ? focus : pts).forEach(([a, b]) => box.expandByPoint(enu(a, b)));
  const sz = box.getSize(new THREE.Vector3());
  span = Math.max(sz.x, sz.z, 20);
  box.getCenter(center);
  center.y = alt * 0.4;
  const all = new THREE.Box3();
  pts.forEach(([a, b]) => all.expandByPoint(enu(a, b)));
  const asz = all.getSize(new THREE.Vector3());
  const gs = Math.ceil((Math.max(asz.x, asz.z, span) * 1.3 + 20) / 10) * 10;
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(gs, gs), new THREE.MeshLambertMaterial({ color: C.ground }));
  ground.rotation.x = -Math.PI / 2;
  const gc = all.getCenter(new THREE.Vector3());
  ground.position.set(gc.x, -0.02, gc.z);
  root.add(ground);
  const grid = new THREE.GridHelper(gs, Math.round(gs / 5), 0x8D9A88, 0xAAB6A6);
  grid.position.set(gc.x, 0, gc.z);
  root.add(grid);
  satellite(gc, gs, ground, grid);
  // 북쪽 표시
  const nl = label("N ↑", "#33414D", 1.2);
  nl.position.set(center.x, 0.5, center.z - span * 0.8 - 3);
  root.add(nl);
  // 비행 가능 구역
  const fly = t3 && t3.flyable ? t3.flyable : S.fly;
  if (fly) {
    const ring = fly.concat([fly[0]]).map(([a, b]) => enu(a, b, 0.05));
    root.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(ring), new THREE.LineBasicMaterial({ color: C.fly })));
    root.add(prism(fly, 0, 0.04, C.fly, 0.18));
  }
  // 금지구역 · 장애물
  const modes = {};
  if (t3) t3.zones.forEach((z) => (modes[z.name] = z.mode));
  S.zones.forEach((z) => {
    const h = z.height_m;
    const mode = modes[z.name] || (h == null ? "nofly" : "avoid");
    const g = mode === "nofly" ? prism(z.polygon, 0, top, C.nofly, 0.22) : prism(z.polygon, 0, Math.max(h, 0.2), C[mode], mode === "over" ? 0.85 : 0.8);
    root.add(g);
    const c = z.polygon.reduce((s, p) => [s[0] + p[0] / z.polygon.length, s[1] + p[1] / z.polygon.length], [0, 0]);
    const lb = label(mode === "nofly" ? `${z.name} 금지` : `${z.name} ${h} m${mode === "over" ? " (위로)" : ""}`, mode === "over" ? "#9A5B00" : "#8E1B2B", 0.9);
    lb.position.copy(enu(c[0], c[1], (mode === "nofly" ? Math.min(top, alt + 3) : h) + 1.1));
    root.add(lb);
  });
  // 출발 · 목적지
  if (S.start) { const l = label("S", "#1B6CA8"); l.position.copy(enu(S.start[0], S.start[1], 0.9)); root.add(l); }
  if (S.goal) { const l = label("G", "#D7263D"); l.position.copy(enu(S.goal[0], S.goal[1], 0.9)); root.add(l); }
  // 계획 경로 (수직 상승 → 순항 → 수직 하강)
  if (r) {
    const mp = r.mission_path.map(([a, b]) => enu(a, b, alt));
    const first = mp[0].clone(), last = mp[mp.length - 1].clone();
    const p3 = [new THREE.Vector3(first.x, 0, first.z), ...mp, new THREE.Vector3(last.x, 0, last.z)];
    root.add(tube(p3, C.path));
    root.add(dashed(r.mission_path.map(([a, b]) => enu(a, b, 0.06)), 0x33414D, 0.55));      // 지면 그림자
    r.path.forEach(([a, b], i) => {
      const p = enu(a, b, alt);
      const s = new THREE.Mesh(new THREE.SphereGeometry(0.35, 16, 12), new THREE.MeshLambertMaterial({ color: 0xFFFFFF }));
      s.position.copy(p); root.add(s);
      root.add(dashed([p, new THREE.Vector3(p.x, 0, p.z)], 0x1B6CA8, 0.5));
      if (i > 0) { const l = label(String(i), "#1B6CA8", 0.8); l.position.set(p.x, p.y + 1.0, p.z); root.add(l); }
    });
    const al = label(`고도 ${alt} m`, "#1B6CA8", 0.9);
    al.position.set(first.x, alt + 2.2, first.z); root.add(al);
  }
  $("v3info").innerHTML = r
    ? `비행 고도 <b>${alt} m</b> · 예상 소모 ${r.battery.predicted_mah.toFixed(0)} mAh · ${r.time_s.toFixed(0)} s` +
      (t3 && t3.alternatives.length > 1 ? ` · 비교한 고도 ${t3.alternatives.map((a) => a.altitude_m + " m").join(", ")}` : "")
    : (S.stale ? "입력이 바뀌었습니다. ▶ 경로 계획을 누르면 경로가 나옵니다." : "▶ 경로 계획을 누르면 경로가 나옵니다.") + ` (지금 고도 입력 ${alt} m)`;
  return true;
}

function drawVehicle() {
  const v = typeof window.vehicleNow === "function" ? window.vehicleNow() : null;
  if (!origin || !root) return;
  if (!v || v.lat == null) { if (vehMesh) { root.remove(vehMesh); vehMesh = null; } return; }
  if (!vehMesh) {
    vehMesh = new THREE.Group();
    const body = new THREE.Mesh(new THREE.SphereGeometry(0.45, 16, 12), new THREE.MeshLambertMaterial({ color: C.veh }));
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.75, 0.06, 6, 24), new THREE.MeshLambertMaterial({ color: 0x333333 }));
    ring.rotation.x = Math.PI / 2;
    vehMesh.add(body, ring);
    vehMesh.add(dashed([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, -1, 0)], C.veh, 0.8));
    root.add(vehMesh);
  }
  const p = enu(v.lat, v.lon, Math.max(v.alt || 0, 0) + 0.45);
  vehMesh.position.copy(p);
  vehMesh.children[2].scale.y = p.y;        // 지면까지 점선
}

function drawMe() {
  const m = typeof window.myPos === "function" ? window.myPos() : null;
  if (!origin || !root) return;
  if (!m) { if (meMesh) { root.remove(meMesh); meMesh = null; } return; }
  if (!meMesh) {
    meMesh = new THREE.Group();
    const pin = new THREE.Mesh(new THREE.ConeGeometry(0.5, 1.6, 16), new THREE.MeshLambertMaterial({ color: 0x2F6FED }));
    pin.rotation.x = Math.PI; pin.position.y = 0.8;
    const disc = new THREE.Mesh(new THREE.CircleGeometry(1, 40), new THREE.MeshBasicMaterial({ color: 0x2F6FED, transparent: true, opacity: 0.15, depthWrite: false }));
    disc.rotation.x = -Math.PI / 2; disc.position.y = 0.03;
    const lb = label("내 위치", "#2F6FED", 0.8); lb.position.y = 2.3;
    meMesh.add(pin, disc, lb);
    root.add(meMesh);
  }
  meMesh.position.copy(enu(m.lat, m.lon, 0));
  meMesh.children[1].scale.setScalar(Math.max(m.acc, 1));
}

window.View3D = {
  open() {
    $("view3d").style.display = "";
    $("b3d").textContent = "2D 지도";
    if (!renderer) init();
    resize();
    if (build()) view("side");
    clearInterval(timer);
    timer = setInterval(() => { drawVehicle(); drawMe(); }, 500);
  },
  close() {
    $("view3d").style.display = "none";
    $("b3d").textContent = "3D 보기";
    clearInterval(timer);
  },
  refresh() { if (renderer && $("view3d").style.display !== "none") build(); },
};
$("b3d").onclick = () => ($("view3d").style.display === "none" ? window.View3D.open() : window.View3D.close());
