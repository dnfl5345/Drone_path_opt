// ⑤ 비행 – 기체 연결 · 비행 전 점검 · 미션 탑재/대조 · 실시간 분석 · 비행 후 보고서 (서버: dpo.field_ops)
// field.js 의 S(입력·계획 결과), map, $, esc, showTab 를 쓴다. 이 화면은 기체를 조종하지 않는다.
"use strict";
(function () {
  const O = { on: false, kind: null, timer: null, last: null, alarms: new Set(), shownReport: false };
  const gOps = L.layerGroup().addTo(map);
  const post = async (act, body) => {
    const rs = await fetch("/api/field/ops/" + act, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const js = await rs.json();
    if (!rs.ok || js.ok === false) throw new Error(js.error || rs.statusText);
    return js;
  };

  // ---------------------------------------------------------------- 연결 방식
  function kindRows() {
    const k = $("oKind").value;
    $("oRowPort").style.display = k === "serial" ? "" : "none";
    $("oRowUrl").style.display = k === "udp" || k === "tcp" ? "" : "none";
    $("oRowLog").style.display = k === "replay" ? "" : "none";
    $("oRowSpeed").style.display = k === "replay" || k === "sim" ? "" : "none";
    $("oRowFault").style.display = k === "sim" ? "" : "none";
    $("oPre").style.display = k === "replay" ? "none" : "";
    if (k === "udp" && !$("oUrl").value.startsWith("udp")) $("oUrl").value = "udpin:0.0.0.0:14550";
    if (k === "tcp" && !$("oUrl").value.startsWith("tcp")) $("oUrl").value = "tcp:127.0.0.1:5760";
    if (k === "sim" && $("oSpeed").value === "0") $("oSpeed").value = "1";
    $("oSpeed").querySelector('option[value="0"]').disabled = k === "sim";
    $("oPlanNote").textContent = k === "replay"
      ? "로그 속 미션을 기준으로 다시 분석합니다. 금지구역·배터리 용량은 지금 ①~③ 입력을 씁니다."
      : "계획 없이도 연결해 기체 데이터를 받을 수 있습니다. 점검·탑재·실시간 분석은 ④ 의 최신 계획을 기준으로 합니다.";
  }
  $("oKind").onchange = kindRows;
  async function loadPorts() {
    try {
      const js = await (await fetch("/api/field/ops/ports")).json();
      const sel = $("oPort"), cur = sel.value;
      sel.innerHTML = js.ports.length ? js.ports.map((p) => `<option value="${esc(p.device)}">${esc(p.device)} – ${esc(p.desc)}</option>`).join("")
        : '<option value="">포트 없음 – 무선 모뎀을 꽂으세요</option>';
      if (cur) sel.value = cur;
    } catch (e) { /* 서버 없음 */ }
  }
  $("oPorts").onclick = loadPorts;

  const FAULTS = { wind: { push: [0, -4], lateral: 0.4 }, drain: { drain: 1.2 }, gps: { gps_drop_at: 25 }, pack: { fc_full: true, start_pct: 60 },
                   all: { push: [0, -4], lateral: 0.4, drain: 1.2, gps_drop_at: 25 } };

  $("oConnect").onclick = async () => {
    const k = $("oKind").value;
    const btn = $("oConnect"); btn.disabled = true; $("oStatus").textContent = "연결 중…";
    try {
      let body;
      if (k === "replay") {
        const f = $("oLog").files[0];
        if (!f) throw new Error("로그 파일(.BIN)을 고르세요.");
        $("oStatus").textContent = `로그 올리는 중… (${(f.size / 1e6).toFixed(1)} MB)`;
        const up = await (await fetch("/api/field/ops/log", { method: "POST", headers: { "X-Filename": encodeURIComponent(f.name).replace(/%/g, "") || "log.BIN" }, body: f })).json();
        if (!up.ok) throw new Error(up.error);
        let req = null;
        try { req = buildRequest(); } catch (e) { /* 입력 없음 */ }
        body = { kind: "replay", log: up.path, speed: parseFloat($("oSpeed").value), request: req };
      } else {
        O.planned = !!(S.result && !S.stale);
        if (O.planned) await post("plan", S.reqUsed);
        if (k === "sim") body = { kind: "sim", speed: parseFloat($("oSpeed").value) || 1, faults: FAULTS[$("oFault").value] || null };
        else {
          const url = k === "serial" ? $("oPort").value : $("oUrl").value.trim();
          if (!url) throw new Error("연결할 포트·주소를 고르세요.");
          body = { kind: "link", url, baud: parseInt($("oBaud").value, 10) };
        }
      }
      const js = await post("connect", body);
      O.on = true; O.kind = k; O.alarms.clear(); O.shownReport = false;
      $("oStatus").textContent = "연결됨 · 기록 " + js.dir.split(/[\\/]/).pop();
      $("oDisconnect").disabled = false; $("oCheck").disabled = $("oUpload").disabled = $("oVerify").disabled = k === "replay";
      $("oRowSimGo").style.display = k === "sim" ? "" : "none";
      $("oChecks").innerHTML = $("oUploads").innerHTML = $("oBat").innerHTML = ""; $("oRep").style.display = "none";
      gOps.clearLayers(); $("lgTrack").style.display = "";
      poll(); O.timer = setInterval(poll, 500);
      if (k !== "replay" && O.planned) setTimeout(() => $("oCheck").click(), 1500);     // 계획이 있으면 연결 뒤 바로 점검
      if (k !== "replay" && !O.planned) $("oChecks").innerHTML = '<p class="hint">계획 없이 연결했습니다. 기체 데이터를 받아 ②·③ 에 넣고 ▶ 경로 계획 뒤 점검하세요.</p>';
    } catch (e) {
      $("oStatus").textContent = "연결 안 됨"; alert(e.message);
    } finally { btn.disabled = O.on; }
  };
  $("oDisconnect").onclick = async () => {
    try { await post("disconnect"); } catch (e) { /* 이미 끊김 */ }
    stopPoll(); poll(true);
  };
  function stopPoll() {
    O.on = false; clearInterval(O.timer); O.timer = null;
    $("oConnect").disabled = false; $("oDisconnect").disabled = true;
    ["oCheck", "oUpload", "oVerify"].forEach((id) => ($(id).disabled = true));
    $("oRowSimGo").style.display = "none"; $("oStatus").textContent = "연결 끊음";
  }

  // ---------------------------------------------------------------- 점검 · 탑재
  const ckHtml = (rows) => '<div class="ck">' + rows.map((c) =>
    `<div class="lv ${c.level}">${{ ok: "정상", warn: "주의", fail: "불가" }[c.level] || c.level}</div><div><b>${esc(c.item)}</b> ${esc(c.msg)}</div>`).join("") + "</div>";
  async function act(btn, fn) {
    const b = $(btn), t = b.textContent; b.disabled = true; b.textContent = "진행 중…";
    try { await fn(); } catch (e) { alert(e.message); } finally { b.disabled = !O.on; b.textContent = t; }
  }
  $("oCheck").onclick = () => act("oCheck", async () => {
    const js = await post("check");
    const nf = js.checks.filter((c) => c.level === "fail").length, nw = js.checks.filter((c) => c.level === "warn").length;
    $("oChecks").innerHTML = ckHtml(js.checks) + `<p class="hint">${nf ? `<b style="color:#D7263D">불가 ${nf}건 – 해결 전에는 비행하지 마십시오.</b>` : "불가 항목 없음."} 주의 ${nw}건.</p>`;
    showBattery(js.battery);
  });

  // 연결된 채 ▶ 경로 계획을 하면 그 계획을 점검·탑재·분석 기준으로 넘기고 다시 점검 (시동 전에만 서버가 바꿈)
  window.onPlanned = async () => {
    if (!O.on || O.kind === "replay" || !S.result || S.stale) return;
    try {
      await post("plan", S.reqUsed);
      O.planned = true;
      $("oCheck").click();
    } catch (e) { alert("기체 연결에 새 계획을 넘기지 못했습니다: " + e.message); }
  };

  // ---------------------------------------------------------------- 기체 데이터 (계획 없이도)
  function showVehicle(st) {
    const v = st.vehicle, chip = $("vChip");
    $("oVeh").style.display = v ? "" : "none";
    if (!v) {
      chip.className = "vchip"; chip.textContent = st.connected && st.kind === "replay" ? "로그 재생 중" : "기체 연결 안 됨";
      return;
    }
    O.veh = v;
    const f = (x, d) => (x == null ? "–" : Number(x).toFixed(d));
    const b = v.battery;
    const lost = v.hb_age == null || v.hb_age > 3;
    const gpsCls = v.fix == null || v.fix < 3 ? "bad" : v.fix < 6 ? "mid" : "";
    const cell = (cls, lab, val) => `<div class="${cls}">${lab}<b>${val}</b></div>`;
    $("oVehGrid").innerHTML = [
      cell(lost ? "bad" : "", "연결", lost ? "끊김" : `시스템 ${v.sysid}`),
      cell("", "모드 · 시동", `${esc(v.mode || "–")} · ${v.armed ? "<span style='color:#D7263D'>시동</span>" : "꺼짐"}`),
      cell(v.prearm_ok === false || v.ekf_ok === false ? "bad" : "", "이륙 전 점검 · EKF",
        `${v.prearm_ok == null ? "–" : v.prearm_ok ? "통과" : "실패"} · ${v.ekf_ok == null ? "–" : v.ekf_ok ? "정상" : "불량"}`),
      cell(gpsCls, "GPS", `${esc(String(v.fix_name ?? "–"))} · ${v.sats ?? "–"}개`),
      cell("", "HDOP · 수평 정확도", `${f(v.hdop, 2)} · ${v.h_acc != null ? f(v.h_acc, 2) + " m" : "–"}`),
      cell("", "고도 (홈 기준)", `${f(v.alt, 1)} m`),
      cell("", "위치", v.lat != null ? `${v.lat.toFixed(7)}<br>${v.lon.toFixed(7)}` : "–"),
      cell("", "속도 · 방위", `${f(v.gs, 1)} m/s · ${v.heading ?? "–"}°`),
      cell(v.radio && v.radio.rssi < 80 ? "mid" : "", "무선 신호 (기체/지상)",
        v.radio ? `${v.radio.remrssi} / ${v.radio.rssi}` : "–"),
      cell("", "전압 · 전류", `${f(v.volt, 2)} V · ${f(v.curr, 1)} A`),
      cell(b && b.level === "warn" ? "mid" : "", "잔량 (계획에 쓸 값)", b && b.pct != null ? `${b.pct.toFixed(0)} %` : "–"),
      cell("", "기체 표시 · 전압 추정", `${v.fc_pct != null ? v.fc_pct.toFixed(0) + " %" : "–"} · ${b && b.ocv_pct != null ? b.ocv_pct.toFixed(0) + " %" : "–"}`),
    ].join("");
    $("oVehAge").textContent = v.pos_age != null ? `위치 ${v.pos_age.toFixed(1)} s 전` : "";
    const notes = [];
    if (b && b.note) notes.push("배터리: " + b.note);
    if (v.params && v.params.BATT_CAPACITY && S.reqUsed && S.reqUsed.battery && Math.abs(v.params.BATT_CAPACITY - (S.reqUsed.battery.capacity_mah || 10000)) > 1)
      notes.push(`기체 BATT_CAPACITY ${v.params.BATT_CAPACITY.toFixed(0)} mAh ≠ 계획 ${S.reqUsed.battery.capacity_mah} mAh`);
    $("oVehMsg").innerHTML = notes.concat((v.statustext || []).slice().reverse()).map((t) => `<div>${esc(t)}</div>`).join("") || "기체 메시지 없음";
    $("oUseStart").disabled = v.lat == null || !!v.armed;
    $("oUseBat").disabled = !b || b.pct == null || !!v.armed;
    chip.className = "vchip " + (lost ? "bad" : v.armed ? "warn" : gpsCls === "bad" ? "warn" : "on");
    chip.textContent = lost ? "기체 신호 끊김" : `기체 ${esc(v.mode || "")} · ${v.fix_name ?? "GPS –"} · ${f(v.volt, 1)} V` +
      (b && b.pct != null ? ` · ${b.pct.toFixed(0)} %` : "");
  }
  $("vChip").onclick = () => showTab("t5");
  window.vehicleNow = () => (O.on ? O.veh : null);          // 3D 보기가 기체 위치를 그린다 (field3d.js)
  $("oUseStart").onclick = () => {
    const v = O.veh;
    if (!v || v.lat == null) return;
    if (v.fix != null && v.fix < 6 && !confirm(`GPS 가 ${v.fix_name} 입니다 (RTK Fixed 아님). 그래도 이 위치를 출발점으로 할까요?`)) return;
    S.start = [v.lat, v.lon]; changed(); fitAll();
    $("oUseStart").textContent = "출발점 넣음 ✓"; setTimeout(() => ($("oUseStart").textContent = "기체 위치를 출발점으로"), 2000);
  };
  $("oUseBat").onclick = () => {
    const v = O.veh, b = v && v.battery;
    if (!b || b.pct == null) return;
    $("batPct").value = Math.floor(b.pct); $("batMah").value = "";
    if (v.params && v.params.BATT_CAPACITY) $("cap").value = Math.round(v.params.BATT_CAPACITY);
    $("batPct").dispatchEvent(new Event("change", { bubbles: true }));
    $("oUseBat").textContent = "③ 에 넣음 ✓"; setTimeout(() => ($("oUseBat").textContent = "기체 배터리를 ③ 에 넣기"), 2000);
  };

  // ---------------------------------------------------------------- 기체 배터리 → 계획 잔량
  // 계획의 초기 잔량은 ③ 에 손으로 넣은 값이다. 점검에서 기체가 알려 준 값(전압으로 대조한 값)과 다르면 그 값으로 다시 계획한다.
  function planPct() {
    const b = (S.reqUsed && S.reqUsed.battery) || {};
    if (b.remaining_mah != null) return 100 * b.remaining_mah / (b.capacity_mah || 10000);
    return b.remaining_pct != null ? b.remaining_pct : 100;
  }
  function showBattery(b) {
    const el = $("oBat");
    if (!b || b.pct == null) { el.innerHTML = ""; return; }
    const use = Math.floor(b.pct), pin = planPct(), diff = Math.abs(pin - b.pct) > 1;
    el.innerHTML = `<div class="ck"><div class="lv ${b.level}">${{ ok: "기체", warn: "확인", fail: "불가" }[b.level] || ""}</div><div>` +
      `<b>기체 기준 초기 잔량 ${b.pct.toFixed(0)} %</b> (${esc(b.source || "")}) · 계획 입력 ${pin.toFixed(0)} %` +
      (b.volt ? ` · ${b.volt.toFixed(2)} V${b.cell_v ? ` (셀당 ${b.cell_v.toFixed(2)} V)` : ""}` : "") + "</div></div>" +
      (diff ? `<div class="row"><button id="oBatPlan" class="primary">기체 잔량 ${use} % 로 다시 계획</button>` +
              `<span class="hint">③ 의 현재 잔량을 바꾸고 ▶ 경로 계획 → 점검을 다시 합니다</span></div>` : "");
    if (diff) $("oBatPlan").onclick = () => act("oBatPlan", async () => {
      $("batPct").value = use; $("batMah").value = "";
      $("batPct").dispatchEvent(new Event("change", { bubbles: true }));
      await runPlan();                      // 연결 중이면 onPlanned 가 새 계획을 넘기고 다시 점검한다
      showTab("t5");
      if (!S.result || S.stale) throw new Error("다시 계획하지 못했습니다: " + (S.error || ""));
    });
  }
  $("oUpload").onclick = () => act("oUpload", async () => {
    if (!confirm(`기체의 미션${$("oFence").checked ? "과 지오펜스" : ""}를 이 계획으로 바꿉니다. 기체는 시동 꺼진 상태여야 합니다. 올릴까요?`)) return;
    const js = await post("upload", { fence: $("oFence").checked });
    $("oUploads").innerHTML = ckHtml(js.upload);
  });
  $("oVerify").onclick = () => act("oVerify", async () => { const js = await post("verify"); $("oUploads").innerHTML = ckHtml([js.verify]); });
  $("oSimGo").onclick = () => act("oSimGo", async () => { await post("sim_start"); });

  // ---------------------------------------------------------------- 실시간
  let vMark = null;
  async function poll(final) {
    let st;
    try { st = await (await fetch("/api/field/ops/state")).json(); } catch (e) { $("oStatus").textContent = "서버 응답 없음"; return; }
    O.last = st;
    const m = st.mon;
    if (st.link && st.link.age != null && st.link.age > 2.5 && O.on) $("oStatus").textContent = `텔레메트리 ${st.link.age.toFixed(0)} s 끊김`;
    else if (O.on && st.connected) $("oStatus").textContent = "연결됨 · " + (st.kind === "replay" && st.replay ? `재생 ${st.replay.i}/${st.replay.n}` : (st.link ? st.link.url : ""));
    if (st.error) $("oSub").textContent = st.error;
    showVehicle(st);
    drawOps(st);
    if (!m) return;
    // 배너
    const alarms = (m.alerts || []).filter((a) => a.level === "alarm"), warns = (m.alerts || []).filter((a) => a.level === "warn");
    const bn = $("opBanner");
    bn.className = m.done ? "done" : alarms.length ? "alarm" : warns.length ? "warn" : m.armed ? "fly" : "";
    bn.innerHTML = `${esc(m.phase || "")}<small>${m.elapsed != null ? `시동 후 ${m.elapsed.toFixed(0)} s · ` : ""}모드 ${esc(m.mode || "-")} · GPS ${esc(m.fix_name || "-")}` +
      `${m.volt ? ` · ${m.volt.toFixed(1)} V` : ""}${m.curr != null ? ` · ${m.curr.toFixed(1)} A` : ""}</small>`;
    $("opAlerts").innerHTML = alarms.concat(warns).map((a) => `<div class="${a.level}">${a.level === "alarm" ? "경보" : "주의"} · ${esc(a.msg)}</div>`).join("");
    alarms.forEach((a) => { if (!O.alarms.has(a.code)) { O.alarms.add(a.code); beep(); } });
    [...O.alarms].forEach((c) => { if (!alarms.find((a) => a.code === c)) O.alarms.delete(c); });
    if (m.armed && !O.wasArmed) $("oLiveH").scrollIntoView({ behavior: "smooth" });      // 이륙하면 실시간 분석으로
    O.wasArmed = !!m.armed;
    // 숫자
    const f = (v, d) => (v == null ? "–" : v.toFixed(d));
    $("oAlt").textContent = f(m.alt, 1);
    $("oXt").textContent = f(m.xtrack, 2);
    $("sXt").className = "stat" + (m.xtrack != null && m.xtrack > 1.0 ? " bad" : m.xtrack != null && m.xtrack > 0.5 ? " mid" : "");
    $("oProg").textContent = m.progress_pct != null ? m.progress_pct.toFixed(0) + " %" : "–";
    const cl = m.clearance || {};
    let near = null;
    Object.keys(cl).forEach((k) => { if (!near || cl[k].tip - cl[k].margin < near.tip - near.margin) near = Object.assign({ name: k }, cl[k]); });
    $("oClr").textContent = near ? `${near.name} ${near.tip.toFixed(2)}` : "–";
    $("sClr").className = "stat" + (near && m.armed ? (near.tip < near.margin ? " bad" : near.tip < near.margin + 0.5 ? " mid" : "") : "");
    const vc = m.vclear || {};
    const vk = Object.keys(vc)[0];
    if (vk) {          // 위로 넘는 장애물 위: 높이 여유를 보여 준다
      const vm = (S.reqUsed && S.reqUsed.vertical_margin_m) || 2;
      $("oClr").textContent = `${vk} 위 ${vc[vk].vertical.toFixed(1)}↑`;
      $("sClr").className = "stat" + (vc[vk].vertical < vm / 2 ? " bad" : vc[vk].vertical < vm - 0.3 ? " mid" : "");
    }
    $("oMah").textContent = m.mah_used != null ? `${m.mah_used.toFixed(0)} / ${m.mah_pred_now != null ? m.mah_pred_now.toFixed(0) : "–"}` : "–";
    $("sMah").className = "stat" + (m.mah_ratio != null && m.mah_ratio > 1.08 ? " mid" : "");
    $("oEnd").textContent = m.end_pct_proj != null ? m.end_pct_proj.toFixed(1) + " %" : "–";
    const rp = st.plan;
    $("sEnd").className = "stat" + (m.end_pct_proj != null && S.reqUsed && m.end_pct_proj < (S.reqUsed.reserve_pct ?? 20) ? " bad" : "");
    const mc = m.min_clearance || {};
    $("oSub").textContent = (Object.keys(mc).length ? "비행 중 최소 이격(끝): " + Object.keys(mc).map((k) => `${k} ${mc[k] == null ? "–" : mc[k].toFixed(2) + " m"}`).join(", ") + " · " : "") +
      `최대 이탈 ${f(m.max_xtrack, 2)} m` + (rp ? ` · 예측 전체 ${rp.mah_pred.toFixed(0)} mAh (상한 ${rp.mah_p95.toFixed(0)})` : "") +
      (m.mah_ratio != null ? ` · 실측/예측 ${(m.mah_ratio * 100).toFixed(0)} %` : "");
    $("opLog").innerHTML = (m.events || []).slice().reverse().map((e) =>
      `<div class="${e.level}">${e.elapsed != null ? e.elapsed.toFixed(1).padStart(6, " ") + " s" : "     "}  ${esc(e.msg)}</div>`).join("");
    chart(m.series || [], rp, Object.values(cl).map((c) => c.margin));
    if (m.report && !O.shownReport) { O.shownReport = true; showReport(m.report, st.dir); }
    if (st.kind === "replay" && st.replay && st.replay.done && m.report && O.on) { stopPoll(); $("oStatus").textContent = "재생 끝"; }
    if (final) bn.className = m.done ? "done" : "";
  }

  function drawOps(st) {
    const m = st.mon;
    gOps.clearLayers(); vMark = null;
    if (st.plan && (st.kind === "replay" || !S.result)) {
      L.polyline(st.plan.path, { color: "#1B6CA8", weight: 3, dashArray: "6 5", interactive: false }).addTo(gOps);
    }
    if (!m) {
      const v = st.vehicle;
      if (v && v.lat != null) {
        vMark = L.marker([v.lat, v.lon], { icon: L.divIcon({ className: "", html: '<div class="veh"></div>', iconSize: [18, 18], iconAnchor: [9, 9] }),
          zIndexOffset: 2000, interactive: false }).addTo(gOps).bindTooltip("기체");
      }
      return;
    }
    if (m.track && m.track.length > 1) {
      L.polyline(m.track, { color: "#FFFFFF", weight: 5, opacity: 0.8, interactive: false }).addTo(gOps);
      L.polyline(m.track, { color: "#E46C0A", weight: 2.5, interactive: false }).addTo(gOps);
    }
    if (m.lat != null) {
      vMark = L.marker([m.lat, m.lon], { icon: L.divIcon({ className: "", html: '<div class="veh"></div>', iconSize: [18, 18], iconAnchor: [9, 9] }),
        zIndexOffset: 2000, interactive: false }).addTo(gOps);
      if (O.on && $("t5").classList.contains("on") && !map.getBounds().pad(-0.1).contains([m.lat, m.lon])) map.panTo([m.lat, m.lon]);
    }
  }

  function chart(series, plan, margins) {
    const cv = $("cMah"), dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    if (!W) return;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
    g.font = "10px Malgun Gothic, sans-serif"; g.fillStyle = "#4C5A66";
    if (!series.length) { g.fillText("이륙하면 그래프가 그려집니다", 10, 20); return; }
    const L0 = 34, R0 = W - 6, h1 = H * 0.58, top2 = h1 + 8, h2 = H - top2 - 12;
    const tmax = Math.max(plan ? plan.time_s : 0, series[series.length - 1][0]) * 1.03;
    const ymax = Math.max(plan ? plan.mah_p95 : 0, ...series.map((r) => r[2] || 0)) * 1.08;
    const X = (t) => L0 + (R0 - L0) * t / tmax, Y = (v) => 4 + (h1 - 8) * (1 - v / ymax);
    g.strokeStyle = "#D5DEE5"; g.beginPath(); g.moveTo(L0, 4); g.lineTo(L0, h1); g.lineTo(R0, h1); g.stroke();
    g.fillText(ymax.toFixed(0), 2, 12); g.fillText("0", 22, h1);
    if (plan) { g.strokeStyle = "#B8C4CE"; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(L0, Y(plan.mah_p95)); g.lineTo(R0, Y(plan.mah_p95)); g.stroke(); }
    const line = (col, idx, dash) => {
      g.strokeStyle = col; g.lineWidth = 2; g.setLineDash(dash || []); g.beginPath();
      let st = false;
      series.forEach((r) => { if (r[idx] == null) return; const x = X(r[0]), y = Y(r[idx]); if (!st) { g.moveTo(x, y); st = true; } else g.lineTo(x, y); });
      g.stroke(); g.setLineDash([]); g.lineWidth = 1;
    };
    line("#1B6CA8", 3, [5, 4]); line("#E46C0A", 2);
    // 이격
    const cs = series.map((r) => r[4]).filter((v) => v != null);
    if (cs.length) {
      const mg = margins.length ? Math.min(...margins) : 1, cmax = Math.max(mg * 2.5, Math.min(Math.max(...cs), mg * 6));
      const Y2 = (v) => top2 + h2 * (1 - Math.max(0, Math.min(v, cmax)) / cmax);
      g.strokeStyle = "#D5DEE5"; g.beginPath(); g.moveTo(L0, top2); g.lineTo(L0, top2 + h2); g.lineTo(R0, top2 + h2); g.stroke();
      g.fillText(cmax.toFixed(1) + " m", 0, top2 + 8); g.fillText("0", 22, top2 + h2);
      g.strokeStyle = "#D7263D"; g.beginPath(); g.moveTo(L0, Y2(mg)); g.lineTo(R0, Y2(mg)); g.stroke();
      g.strokeStyle = "#2CA58D"; g.lineWidth = 2; g.beginPath(); let s0 = false;
      series.forEach((r) => { if (r[4] == null) return; const x = X(r[0]), y = Y2(r[4]); if (!s0) { g.moveTo(x, y); s0 = true; } else g.lineTo(x, y); });
      g.stroke(); g.lineWidth = 1;
    }
    g.fillStyle = "#4C5A66"; g.fillText(`${tmax.toFixed(0)} s`, R0 - 26, H - 1);
  }

  let actx = null;
  function beep() {
    try {
      actx = actx || new (window.AudioContext || window.webkitAudioContext)();
      [0, 0.25].forEach((d) => {
        const o = actx.createOscillator(), v = actx.createGain();
        o.frequency.value = 880; v.gain.value = 0.15; o.connect(v); v.connect(actx.destination);
        o.start(actx.currentTime + d); o.stop(actx.currentTime + d + 0.15);
      });
    } catch (e) { /* 소리 없음 */ }
  }

  // ---------------------------------------------------------------- 보고서
  function showReport(r, dir) {
    $("oRep").style.display = "";
    const bad = r.alarms > 0 || r.verdict.some((v) => !v.startsWith("계획 기준을 모두"));
    $("oVerdict").innerHTML = `<b style="color:${bad ? "#D7263D" : "#2CA58D"}">${bad ? "확인 필요" : "계획대로 비행"}</b>` +
      `<ul class="warn" style="color:#16202A">${r.verdict.map((v) => `<li>${esc(v)}</li>`).join("")}</ul>`;
    $("oRepTable").querySelector("tbody").innerHTML = r.rows.map((x) =>
      `<tr><td>${esc(x[0])}</td><td><b>${esc(x[1])}</b></td><td>${esc(x[2])}</td><td style="color:${["침범", "미달", "초과", "확인"].includes(x[3]) ? "#D7263D" : "#2CA58D"}">${esc(x[3])}</td></tr>`).join("");
    $("oRepNote").textContent = r.model_ratio != null ? `모델 보정 비율 (실측 소모 / 예측) ${r.model_ratio.toFixed(3)} – 같은 조건 비행이 쌓이면 X650 소모율 재보정에 씁니다.` : "";
    $("oDir").textContent = dir ? "비행 기록 폴더: " + dir : "";
    showTab("t5");
  }
  const dl = (name) => () => { window.location.href = "/api/field/ops/file/" + name; };
  $("oDlRep").onclick = dl("report.json"); $("oDlCsv").onclick = dl("telemetry.csv");
  $("oDlEv").onclick = dl("events.jsonl"); $("oDlWp").onclick = dl("mission.waypoints");

  kindRows(); loadPorts();
  // 화면을 새로 열었을 때 서버에 진행 중인 연결이 있으면 이어서 본다
  fetch("/api/field/ops/state").then((r) => r.json()).then((st) => {
    if (st.connected) {
      O.on = true; O.kind = st.kind; $("oConnect").disabled = true; $("oDisconnect").disabled = false;
      if (st.kind === "replay" || st.kind === "sim") { $("oKind").value = st.kind; kindRows(); }
      $("oRowSimGo").style.display = st.kind === "sim" ? "" : "none";
      showTab("t5"); $("lgTrack").style.display = "";
      $("oCheck").disabled = $("oUpload").disabled = $("oVerify").disabled = st.kind === "replay";
      poll(); O.timer = setInterval(poll, 500);
    }
  }).catch(() => {});
})();
