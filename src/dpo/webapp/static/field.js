// 현장 경로 계획 화면 – dpo.field 의 POST /api/field/plan 을 부르는 지도 화면.
// 상태는 요청 JSON 과 같은 모양으로 들고 있어서, '요청 저장' 파일을 명령줄(dpo-field plan)에도 그대로 쓸 수 있다.
"use strict";
const $ = (id) => document.getElementById(id);
const KEY = "dpo-field-request-v1";

const S = {
  fly: null,              // [[lat, lon], ...]
  zones: [],              // [{name, margin_m, polygon}]
  start: null, goal: null,
  sel: -1,                // 선택한 금지구역 번호
  result: null, stale: false,
};

// ------------------------------------------------------------------ 지도
const map = L.map("map", { zoomControl: true, doubleClickZoom: true, maxZoom: 23 }).setView([35.0206, 128.3891], 19);
const bases = {
  esri: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 23, maxNativeZoom: 18, attribution: "Esri World Imagery" }),
  osm: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 23, maxNativeZoom: 19, attribution: "© OpenStreetMap" }),
  none: null,
};
let base = null;
function setBase(k) {
  if (base) map.removeLayer(base);
  base = bases[k];
  if (base) base.addTo(map);
  $("map").style.background = k === "none" ? "#E9EEF1" : "";
}
$("base").onchange = (e) => { setBase(e.target.value); localStorage.setItem(KEY + "-base", e.target.value); };
L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);
map.on("mousemove", (e) => { $("coord").textContent = `${e.latlng.lat.toFixed(8)}, ${e.latlng.lng.toFixed(8)}`; });

const gInput = L.layerGroup().addTo(map);
const gEdit = L.layerGroup().addTo(map);
const gResult = L.layerGroup().addTo(map);
const gDraw = L.layerGroup().addTo(map);

const pinIcon = (cls, t) => L.divIcon({ className: "", html: `<div class="pin ${cls}">${t}</div>`, iconSize: [24, 24], iconAnchor: [12, 12] });
const vtxIcon = L.divIcon({ className: "", html: '<div class="vtx"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });

function centroid(poly) {
  let a = 0, b = 0;
  poly.forEach((p) => { a += p[0]; b += p[1]; });
  return [a / poly.length, b / poly.length];
}

function drawInput() {
  gInput.clearLayers(); gEdit.clearLayers();
  if (S.fly) L.polygon(S.fly, { color: "#2CA58D", weight: 3, fill: false, interactive: false }).addTo(gInput);
  S.zones.forEach((z, i) => {
    const sel = i === S.sel;
    const pg = L.polygon(z.polygon, { color: "#D7263D", weight: sel ? 3 : 2, fillColor: "#D7263D", fillOpacity: sel ? 0.45 : 0.3 }).addTo(gInput);
    pg.on("click", (e) => { if (!mode) { L.DomEvent.stop(e); selectZone(i); } });
    L.tooltip({ permanent: true, direction: "center", className: "lbl" }).setLatLng(centroid(z.polygon)).setContent(z.name).addTo(gInput);
    if (sel) {
      z.polygon.forEach((p, k) => {
        const m = L.marker(p, { icon: vtxIcon, draggable: true }).addTo(gEdit);
        m.on("drag", (e) => { z.polygon[k] = [e.latlng.lat, e.latlng.lng]; pg.setLatLngs(z.polygon); });
        m.on("dragend", () => { changed(); drawInput(); });
      });
    }
  });
  if (S.start) {
    const m = L.marker(S.start, { icon: pinIcon("s", "S"), draggable: true, zIndexOffset: 1000 }).addTo(gInput);
    m.on("dragend", (e) => { S.start = [e.latlng.lat, e.latlng.lng]; changed(); });
  }
  if (S.goal) {
    const m = L.marker(S.goal, { icon: pinIcon("g", "G"), draggable: true, zIndexOffset: 1000 }).addTo(gInput);
    m.on("dragend", (e) => { S.goal = [e.latlng.lat, e.latlng.lng]; changed(); });
  }
}

function fitAll() {
  // 작업 영역(금지구역·출발·목적지·경로) 위주로 맞춘다. 활주로 전체(200 m)에 맞추면 4 m 구역이 점처럼 보인다.
  let pts = [].concat(...S.zones.map((z) => z.polygon), S.start ? [S.start] : [], S.goal ? [S.goal] : []);
  if (S.result) pts.push(...S.result.mission_path);
  if (pts.length < 2 && S.fly) pts = pts.concat(S.fly);
  if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.15), { maxZoom: 21 });
}
$("bFit").onclick = fitAll;

// ------------------------------------------------------------------ 그리기 / 찍기 모드
let mode = null, temp = [];
function setMode(m, text) {
  mode = m; temp = [];
  gDraw.clearLayers();
  $("modebar").style.display = m ? "block" : "none";
  $("modetext").textContent = text || "";
  $("bModeDone").style.display = m === "zone" || m === "fly" ? "" : "none";
  map.getContainer().style.cursor = m ? "crosshair" : "";
  if (m) map.doubleClickZoom.disable(); else map.doubleClickZoom.enable();
  ["bDrawZone", "bDrawFly", "bPickStart", "bPickGoal"].forEach((b) => $(b).classList.remove("on"));
  const btn = { zone: "bDrawZone", fly: "bDrawFly", start: "bPickStart", goal: "bPickGoal" }[m];
  if (btn) $(btn).classList.add("on");
}
function drawTemp() {
  gDraw.clearLayers();
  if (!temp.length) return;
  const col = mode === "fly" ? "#2CA58D" : "#D7263D";
  L.polyline(temp.concat(temp.length > 2 ? [temp[0]] : []), { color: col, weight: 2, dashArray: "5 4" }).addTo(gDraw);
  temp.forEach((p) => L.circleMarker(p, { radius: 4, color: col, fillColor: "#fff", fillOpacity: 1, weight: 2 }).addTo(gDraw));
  $("modetext").textContent = (mode === "fly" ? "비행 가능 구역" : "금지구역") + ` 꼭짓점 ${temp.length}개 – 계속 누르거나 완료 (Backspace: 마지막 점 취소)`;
}
function finishPoly() {
  if (temp.length < 3) { alert("꼭짓점이 3개 이상 필요합니다."); return; }
  if (mode === "fly") S.fly = temp.slice();
  else { S.zones.push({ name: nextName(), margin_m: num("dMargin", 1.0), polygon: temp.slice() }); S.sel = S.zones.length - 1; }
  setMode(null); changed(); drawInput(); renderZones();
}
map.on("click", (e) => {
  const p = [e.latlng.lat, e.latlng.lng];
  if (mode === "zone" || mode === "fly") { temp.push(p); drawTemp(); return; }
  if (mode === "start") { S.start = p; setMode(null); changed(); return; }
  if (mode === "goal") { S.goal = p; setMode(null); changed(); return; }
  if (S.sel >= 0) { S.sel = -1; drawInput(); renderZones(); }
});
map.on("dblclick", () => { if ((mode === "zone" || mode === "fly") && temp.length >= 3) { temp.pop(); finishPoly(); } });
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
  if (e.key === "Escape" && mode) setMode(null);
  if (e.key === "Backspace" && temp.length) { e.preventDefault(); temp.pop(); drawTemp(); }
  if (e.key === "Enter" && (mode === "zone" || mode === "fly")) finishPoly();
});
$("bModeDone").onclick = finishPoly;
$("bModeCancel").onclick = () => setMode(null);
$("bDrawZone").onclick = () => setMode("zone", "금지구역: 지도에서 꼭짓점을 차례로 누르세요");
$("bDrawFly").onclick = () => setMode("fly", "비행 가능 구역: 지도에서 꼭짓점을 차례로 누르세요");
$("bPickStart").onclick = () => setMode("start", "출발점을 지도에서 누르세요");
$("bPickGoal").onclick = () => setMode("goal", "목적지를 지도에서 누르세요");
$("bDelFly").onclick = () => { if (S.fly && confirm("비행 가능 구역을 지울까요?")) { S.fly = null; changed(); } };

function nextName() {
  const used = new Set(S.zones.map((z) => z.name));
  for (let i = 0; i < 26; i++) { const n = String.fromCharCode(65 + i); if (!used.has(n)) return n; }
  return "Z" + (S.zones.length + 1);
}

// ------------------------------------------------------------------ 금지구역 목록
function selectZone(i) { S.sel = S.sel === i ? -1 : i; drawInput(); renderZones(); }
function renderZones() {
  const tb = $("zoneTable").querySelector("tbody");
  tb.innerHTML = "";
  S.zones.forEach((z, i) => {
    const tr = document.createElement("tr");
    if (i === S.sel) tr.className = "sel";
    tr.innerHTML = `<td><input type="text" value="${esc(z.name)}"></td><td><input type="number" step="0.1" min="0" value="${z.margin_m}"></td>
      <td><input type="number" step="0.5" min="0" max="120" placeholder="무관" value="${z.height_m ?? ""}" style="width:52px"></td>
      <td>${z.polygon.length}개 <button data-a="sel">${i === S.sel ? "편집 끝" : "꼭짓점 편집"}</button></td><td><button class="warn" data-a="del">삭제</button></td>`;
    const [nm, mg, ht] = tr.querySelectorAll("input");
    nm.onchange = () => { z.name = nm.value.trim() || nextName(); changed(); };
    mg.onchange = () => { z.margin_m = Math.max(0, parseFloat(mg.value) || 0); changed(); };
    ht.onchange = () => { const v = parseFloat(ht.value); z.height_m = Number.isFinite(v) ? Math.max(0, v) : null; changed(); };
    tr.querySelector('[data-a="sel"]').onclick = () => selectZone(i);
    tr.querySelector('[data-a="del"]').onclick = () => { if (confirm(`금지구역 ${z.name} 을(를) 지울까요?`)) { S.zones.splice(i, 1); S.sel = -1; changed(); } };
    tb.appendChild(tr);
  });
  $("zoneEmpty").style.display = S.zones.length ? "none" : "";
  $("flyInfo").textContent = S.fly ? `꼭짓점 ${S.fly.length}개` : "없음 (제한 없이 계획)";
}
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function parsePoly(txt) {
  const pts = [];
  for (const line of txt.split(/\r?\n/)) {
    const t = line.trim();
    if (!t) continue;
    const m = t.match(/(-?\d+(?:\.\d+)?)\s*[,\t ;]\s*(-?\d+(?:\.\d+)?)/);
    if (!m) throw new Error(`좌표를 읽을 수 없습니다: "${t}"`);
    const a = parseFloat(m[1]), b = parseFloat(m[2]);
    if (Math.abs(a) > 90 || Math.abs(b) > 180) throw new Error(`위도·경도 범위 밖: "${t}" (위도, 경도 순서인지 확인하세요)`);
    pts.push([a, b]);
  }
  if (pts.length < 3) throw new Error("꼭짓점이 3개 이상 필요합니다.");
  return pts;
}
$("bPasteZone").onclick = () => {
  try {
    S.zones.push({ name: nextName(), margin_m: num("dMargin", 1.0), polygon: parsePoly($("txtPoly").value) });
    S.sel = -1; $("txtPoly").value = ""; changed(); fitAll();
  } catch (e) { alert(e.message); }
};
$("bPasteFly").onclick = () => {
  try { S.fly = parsePoly($("txtPoly").value); $("txtPoly").value = ""; changed(); fitAll(); } catch (e) { alert(e.message); }
};

// ------------------------------------------------------------------ 출발·목적지 칸
function syncPointInputs() {
  const f = (v) => (v == null ? "" : v.toFixed(8));
  $("sLat").value = S.start ? f(S.start[0]) : ""; $("sLon").value = S.start ? f(S.start[1]) : "";
  $("gLat").value = S.goal ? f(S.goal[0]) : ""; $("gLon").value = S.goal ? f(S.goal[1]) : "";
}
function readPoint(a, b) {
  const la = parseFloat($(a).value), lo = parseFloat($(b).value);
  return Number.isFinite(la) && Number.isFinite(lo) ? [la, lo] : null;
}
["sLat", "sLon"].forEach((id) => ($(id).onchange = () => { S.start = readPoint("sLat", "sLon"); changed(); }));
["gLat", "gLon"].forEach((id) => ($(id).onchange = () => { S.goal = readPoint("gLat", "gLon"); changed(); }));

// ------------------------------------------------------------------ 요청 JSON
const num = (id, d) => { const v = parseFloat($(id).value); return Number.isFinite(v) ? v : d; };
function buildRequest() {
  const r = {
    start: S.start, goal: S.goal,
    no_fly: S.zones.map((z) => Object.assign({ name: z.name, margin_m: z.margin_m, polygon: z.polygon }, z.height_m != null ? { height_m: z.height_m } : {})),
    default_margin_m: num("dMargin", 1.0),
    max_speed_ms: num("speed", 5), altitude_m: num("alt", 10), round_trip: $("trip").value === "1",
    battery: { capacity_mah: num("cap", 10000) }, reserve_pct: num("reserve", 20),
    snap_goal: $("snap").checked, hex_hybrid: $("hex").checked,
    vehicle: { radius_m: num("rad", 0.52), tracking_error_m: num("trk", 0.5) },
    vertical_margin_m: num("vMargin", 2), max_altitude_m: Math.max(num("maxAlt", 30), num("alt", 10)), climb_over: $("climbOver").checked,
  };
  const mah = parseFloat($("batMah").value);
  if (Number.isFinite(mah)) r.battery.remaining_mah = mah; else r.battery.remaining_pct = num("batPct", 100);
  if (S.fly) r.flyable_area = S.fly;
  if ($("windOn").checked) {
    r.wind = { speed_ms: num("ws", 0), from_deg: num("wd", 0) };
    const g = parseFloat($("wg").value);
    if (Number.isFinite(g)) r.wind.gust_ms = g;
  }
  return r;
}
function loadRequest(r) {
  S.start = r.start || null; S.goal = r.goal || null; S.fly = r.flyable_area || null; S.sel = -1;
  const dm = r.default_margin_m ?? 1.0;
  S.zones = (r.no_fly || []).map((z, i) => Array.isArray(z) ? { name: `Z${i + 1}`, margin_m: dm, polygon: z }
    : { name: z.name || `Z${i + 1}`, margin_m: z.margin_m ?? dm, polygon: z.polygon, height_m: z.height_m ?? null });
  const set = (id, v) => { if (v !== undefined && v !== null) $(id).value = v; };
  set("dMargin", dm); set("speed", r.max_speed_ms); set("alt", r.altitude_m);
  $("trip").value = r.round_trip === false ? "0" : "1";
  const b = r.battery || {};
  set("cap", b.capacity_mah ?? 10000);
  $("batMah").value = b.remaining_mah ?? ""; set("batPct", b.remaining_pct ?? 100);
  set("reserve", r.reserve_pct ?? 20);
  $("snap").checked = !!r.snap_goal; $("hex").checked = r.hex_hybrid !== false;
  const v = r.vehicle || {}; set("rad", v.radius_m ?? 0.52); set("trk", v.tracking_error_m ?? 0.5);
  set("vMargin", r.vertical_margin_m ?? 2); set("maxAlt", r.max_altitude_m ?? 30); $("climbOver").checked = r.climb_over !== false;
  $("windOn").checked = !!r.wind;
  if (r.wind) { set("ws", r.wind.speed_ms); set("wd", r.wind.from_deg); $("wg").value = r.wind.gust_ms ?? ""; }
  S.result = null; gResult.clearLayers(); showResult();
  changed(); fitAll();
}

function changed() {
  syncPointInputs(); drawInput(); renderZones(); tabMarks();
  if (S.result) { S.stale = true; showResult(); }
  if (window.View3D) window.View3D.refresh();
  try { localStorage.setItem(KEY, JSON.stringify(buildRequest())); } catch (e) { /* 저장 공간 없음 */ }
}
document.querySelectorAll("#t3 input, #t3 select, #t2 input[type=checkbox], #dMargin").forEach((el) => el.addEventListener("change", changed));

function tabMarks() {
  const done = { t1: S.zones.length > 0 || !!S.fly, t2: !!(S.start && S.goal), t3: true, t4: !!S.result && !S.stale };
  document.querySelectorAll("nav.tabs button").forEach((b) => b.classList.toggle("done", !!done[b.dataset.tab]));
}

// ------------------------------------------------------------------ 탭
function showTab(t) {
  document.querySelectorAll("nav.tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("on", p.id === t));
}
document.querySelectorAll("nav.tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

// ------------------------------------------------------------------ 계획
async function runPlan() {
  if (!S.start || !S.goal) { showTab("t2"); alert("출발점과 목적지를 먼저 정하세요."); return; }
  const req = buildRequest();
  $("bPlan").disabled = true; $("bPlan").textContent = "계획 중…";
  try {
    const rs = await fetch("/api/field/plan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(req) });
    const js = await rs.json();
    if (!js.ok) { S.result = null; S.error = js.error || "알 수 없는 오류"; }
    else { S.result = js; S.error = null; S.stale = false; S.reqUsed = req; }
  } catch (e) {
    S.result = null; S.error = "서버에 연결할 수 없습니다. 명령창에서 dpo-field serve 가 실행 중인지 확인하세요.";
  } finally {
    $("bPlan").disabled = false; $("bPlan").textContent = "▶ 경로 계획";
  }
  if (!$("stem").value) $("stem").value = "field_" + stamp();
  showResult(); drawResult(); tabMarks(); showTab("t4");
  if (window.View3D) window.View3D.refresh();
  if (S.result && typeof window.onPlanned === "function") await window.onPlanned();   // 기체에 연결돼 있으면 새 계획으로 점검 (field_ops.js)
}
$("bPlan").onclick = runPlan;
const stamp = () => { const d = new Date(), p = (v) => String(v).padStart(2, "0"); return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`; };

function drawResult() {
  gResult.clearLayers();
  const r = S.result;
  if (!r) return;
  (r.fence_plan.geoFence.polygons || []).filter((p) => !p.inclusion).forEach((p) =>
    L.polygon(p.polygon, { color: "#D7263D", weight: 1.5, dashArray: "6 4", fill: false, interactive: false }).addTo(gResult));
  L.polyline(r.path, { color: "#FFFFFF", weight: 7, opacity: 0.9, interactive: false }).addTo(gResult);
  L.polyline(r.path, { color: "#1B6CA8", weight: 4, interactive: false }).addTo(gResult);
  r.path.slice(1).forEach((p, i) =>
    L.marker(p, { icon: L.divIcon({ className: "", html: `<div class="wpnum">${i + 1}</div>`, iconSize: [18, 18], iconAnchor: [9, 9] }), interactive: false }).addTo(gResult));
  if (r.goal_moved) {
    L.circleMarker(r.goal_moved.original, { radius: 6, color: "#D7263D", dashArray: "2 3", fill: false }).addTo(gResult)
      .bindTooltip(`원래 목적지 (${r.goal_moved.shift_m} m 옮김)`);
    L.polyline([r.goal_moved.original, r.goal_moved.moved], { color: "#D7263D", weight: 1.5, dashArray: "3 3" }).addTo(gResult);
    L.circleMarker(r.goal_moved.moved, { radius: 6, color: "#fff", weight: 2, fillColor: "#D7263D", fillOpacity: 1 }).addTo(gResult)
      .bindTooltip("옮긴 목적지");
  }
}

function showResult() {
  const r = S.result;
  $("noResult").style.display = r || S.error ? "none" : "";
  $("errBox").style.display = S.error && !r ? "" : "none";
  $("result").style.display = r ? "" : "none";
  if (S.error && !r) {
    let h = `<b>계획하지 못했습니다</b><br>${esc(S.error)}`;
    const m = S.error.match(/가장 가까운 가능 지점:\s*(-?\d+\.\d+),\s*(-?\d+\.\d+)/);
    if (m) h += `<div class="row"><button id="bMoveGoal" class="primary">목적지를 이 지점으로 옮기기</button></div>`;
    $("errBox").innerHTML = h;
    if (m) $("bMoveGoal").onclick = () => { S.goal = [parseFloat(m[1]), parseFloat(m[2])]; S.error = null; changed(); runPlan(); };
    return;
  }
  if (!r) return;
  const b = r.battery, v = $("verdict");
  if (S.stale) {
    v.className = "stale"; v.innerHTML = "입력이 바뀌었습니다<small>다시 ▶ 경로 계획을 누르세요. 그 전에는 파일을 저장할 수 없습니다.</small>";
  } else {
    v.className = r.decision.go ? "go" : "nogo";
    v.innerHTML = `비행 ${r.decision.word}<small>${esc(r.decision.reason)}</small>`;
  }
  ["dWp", "dFence", "dCsv", "dJson"].forEach((id) => ($(id).disabled = S.stale));
  $("rMah").textContent = b.predicted_mah.toFixed(0);
  $("rMah95").textContent = b.predicted_mah_p95.toFixed(0);
  $("rEnd").textContent = b.end_pct_p95.toFixed(1) + " %";
  const t = r.time_s; $("rTime").textContent = t >= 60 ? `${Math.floor(t / 60)}분 ${Math.round(t % 60)}초` : `${t.toFixed(0)}초`;
  $("rLen").textContent = r.length_m.toFixed(0) + " m";
  $("rWp").textContent = r.n_waypoints;
  const cb = $("clrTable").querySelector("tbody"); cb.innerHTML = "";
  const pm = r.clearance.planned_min_m, rq = r.clearance.required_m;
  Object.keys(pm).forEach((k) => {
    const ok = pm[k] + 1e-3 >= rq[k];
    cb.insertAdjacentHTML("beforeend", `<tr><td>${esc(k)}</td><td>${pm[k].toFixed(2)}</td><td>${rq[k].toFixed(2)}</td><td class="${ok ? "" : "bad"}">${ok ? "✔" : "✖"}</td></tr>`);
  });
  const vc = r.clearance.vertical_m || {};
  Object.keys(vc).forEach((k) => {
    const ok = vc[k] + 1e-3 >= r.clearance.vertical_required_m;
    cb.insertAdjacentHTML("beforeend", `<tr><td>${esc(k)} (위로)</td><td>꼭대기 위 ${vc[k].toFixed(1)}</td><td>${r.clearance.vertical_required_m.toFixed(1)}</td><td class="${ok ? "" : "bad"}">${ok ? "✔" : "✖"}</td></tr>`);
  });
  if (!Object.keys(pm).length && !Object.keys(vc).length) cb.innerHTML = '<tr><td colspan="4">금지구역 없음</td></tr>';
  const t3 = r.three_d;
  $("alt3d").innerHTML = !t3 ? "" : `<h2>비행 고도 ${t3.altitude_m} m <button class="pill" onclick="window.View3D && window.View3D.open()">3D 보기</button></h2>` +
    (t3.alternatives.length > 1
      ? '<table class="list"><thead><tr><th>고도</th><th>위로 넘음</th><th>돌아감</th><th>시간</th><th>소모 (mAh)</th><th></th></tr></thead><tbody>' +
        t3.alternatives.map((a) => `<tr class="${a.chosen ? "sel" : ""}"><td>${a.altitude_m} m</td><td>${esc(a.over.join(", ") || "–")}</td><td>${esc(a.avoid.join(", ") || "–")}</td>` +
          (a.ok ? `<td>${a.time_s.toFixed(0)} s</td><td>${a.mah.toFixed(0)}</td><td>${a.chosen ? "선택" : ""}</td>` : `<td colspan="3" class="bad" title="${esc(a.why)}">불가</td>`) + "</tr>").join("") +
        "</tbody></table><p class=\"hint\">옆으로 돌기와 위로 넘기를 모두 계산해 예상 소모가 가장 적은 고도를 골랐습니다.</p>"
      : `<p class="hint">높이가 있는 장애물이 없거나 넘을 수 없어 ${t3.altitude_m} m 한 고도로 계획했습니다.</p>`);
  $("warnBox").innerHTML = r.warnings.length ? `<h2>주의</h2><ul class="warn">${r.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>` : "";
  const wb = $("wpTable").querySelector("tbody"); wb.innerHTML = "";
  r.table.forEach((row) => wb.insertAdjacentHTML("beforeend",
    `<tr><td>${row.seq === 0 ? "홈" : row.seq}</td><td>${row.lat.toFixed(8)}</td><td>${row.lon.toFixed(8)}</td><td>${row.leg_m.toFixed(1)}</td><td>${row.t_s.toFixed(1)}</td></tr>`));
  const pl = r.planner === "visibility" ? "가시성 그래프" : `육각형 격자 ${r.planner.slice(3)} m`;
  $("planInfo").textContent = `경로 탐색: ${pl} · 속도 ${r.speed_ms} m/s · 고도 ${r.altitude_m} m · ${r.round_trip ? "왕복(RTL)" : "편도(착륙)"}` +
    (r.wind ? ` · 바람 ${r.wind.speed_ms} m/s, ${r.wind.from_deg}°에서` : "");
}

// ------------------------------------------------------------------ 저장
function download(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: type || "text/plain" }));
  a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}
const stem = () => ($("stem").value.trim() || "field").replace(/[\\/:*?"<>|]/g, "_");
$("dWp").onclick = () => download(stem() + ".waypoints", S.result.waypoints);
$("dFence").onclick = () => download(stem() + "_fence.plan", JSON.stringify(S.result.fence_plan, null, 1), "application/json");
$("dCsv").onclick = () => download(stem() + ".csv", "﻿seq,lat,lon,leg_m,t_s\n" +
  S.result.table.map((r) => `${r.seq},${r.lat.toFixed(8)},${r.lon.toFixed(8)},${r.leg_m},${r.t_s}`).join("\n") + "\n", "text/csv");
$("dJson").onclick = () => {
  const o = Object.assign({}, S.result); delete o.waypoints; delete o.fence_plan; o.request = S.reqUsed;
  download(stem() + "_result.json", JSON.stringify(o, null, 1), "application/json");
};

// ------------------------------------------------------------------ 상단 버튼
$("bSave").onclick = () => download("field_request_" + stamp() + ".json", JSON.stringify(buildRequest(), null, 1), "application/json");
$("bOpen").onclick = () => $("fOpen").click();
$("fOpen").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return;
  try { loadRequest(JSON.parse(await f.text())); } catch (err) { alert("요청 파일을 읽을 수 없습니다: " + err.message); }
  e.target.value = "";
};
$("bExample").onclick = async () => {
  if ((S.zones.length || S.fly) && !confirm("지금 입력을 지우고 예시(고성 11/27 배치)를 불러올까요?")) return;
  try { loadRequest(await (await fetch("/api/field/example?runway=1")).json()); showTab("t1"); }
  catch (e) { alert("서버에서 예시를 받지 못했습니다."); }
};
$("bReset").onclick = () => {
  if (!confirm("입력한 구역·출발·목적지를 모두 지울까요?")) return;
  S.fly = null; S.zones = []; S.start = S.goal = null; S.result = null; S.error = null; S.sel = -1;
  gResult.clearLayers(); showResult(); changed(); showTab("t1");
};

// ------------------------------------------------------------------ 시작
(async function init() {
  const b = localStorage.getItem(KEY + "-base") || "esri";
  $("base").value = b; setBase(b);
  try {
    const h = await (await fetch("/api/field/health")).json();
    $("srv").textContent = "서버 연결됨"; $("srv").className = "ok"; $("srv").title = h.model;
  } catch (e) { $("srv").textContent = "서버 연결 안 됨"; $("srv").className = "bad"; }
  const saved = localStorage.getItem(KEY);
  if (saved) { try { loadRequest(JSON.parse(saved)); } catch (e) { changed(); } } else changed();
})();
