"""바람 정보가 배터리(SoC) 예측·판정에 얼마나 영향을 주는가 – 비행 거리별 정량 (X650 현장 모델).

업체 질문 (2026-12-11 시연): "바람이 실시간으로 들어오는 정보가 아닌데 의미가 있는가?"
11/27 시험 경로(편도 20–40 m)는 짧아서 바람 영향이 작다. 얼마나 길어야 의미가 생기는지를 현장 모델로 계산한다.

  (A) 바람이 소모를 바꾸는 크기      직선 편도 L 을 맞바람/뒷바람으로 날 때 SoC 차이 [%p]
  (B) 바람을 모를 때 드는 여유        신뢰수준 95 % 상한 − 예측 [SoC %p]: 바람 모름(±3) / 예보(±1.9) / 기체 추정(±1.0 m/s)
  (C) 바람 정보의 값                 (바람 모름의 상한) − (바람을 알 때의 상한)  → 같은 배터리로 더 멀리 '가능' 판정

모델: dpo.field.predict (순항 소모율 = 5.86 − 0.147 × (대기속도 − 설정속도) mAh/s, 11/27 구간 34개 맞춤, 바람 ≤ 7 m/s).
2 km 를 넘는 거리는 실측 범위 밖의 외삽이다.

    python scripts/wind_vs_length_x650.py   → results/wind_vs_length_x650.json, results/figures/F44_wind_vs_length.png
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dpo import field as F  # noqa: E402

CAP = 10000.0
ALT, SPD = 10.0, 5.0
LENGTHS = [20, 40, 100, 200, 300, 500, 700, 1000, 1500, 2000, 3000]
WINDS = [3.0, 5.0, 7.0]
SD = F.X650_FIELD["wind_sd"]


def wind_from(speed, from_deg):
    return (-speed * math.cos(math.radians(from_deg)), -speed * math.sin(math.radians(from_deg)))


def run(L, round_trip, wind=None, wind_sd=None, conf=95.0):
    legs = [L, L] if round_trip else [L]
    hd = [0.0, 180.0] if round_trip else [0.0]          # 북쪽으로 갔다가 돌아옴
    return F.predict(legs, ALT, SPD, end="rtl" if round_trip else "land", headings=hd, wind=wind, conf=conf, wind_sd=wind_sd)


def first_over(xs, ys, thr):
    """ys 가 thr 를 처음 넘는 x (선형 보간). 없으면 None."""
    for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        if y0 < thr <= y1:
            return round(x0 + (thr - y0) * (x1 - x0) / (y1 - y0))
    return xs[0] if ys[0] >= thr else None


def main():
    pct = lambda mah: 100.0 * mah / CAP  # noqa: E731
    out = dict(model=F.X650_FIELD["source"], alt_m=ALT, speed_ms=SPD, capacity_mah=CAP, wind_sd=SD, lengths_m=LENGTHS, A={}, B={}, C={})
    fine = list(range(20, 3001, 20))
    # (A) 편도: 맞바람 − 뒷바람 소모 차이
    for w in WINDS:
        row, f_row = [], []
        for Ls, dst in ((LENGTHS, row), (fine, f_row)):
            for L in Ls:
                head = run(L, False, wind_from(w, 0.0))["mah_total"]        # 북으로 가는데 북풍 = 맞바람
                tail = run(L, False, wind_from(w, 180.0))["mah_total"]
                calm = run(L, False)["mah_total"]
                dst.append(dict(L=L, calm_pct=round(pct(calm), 2), head_pct=round(pct(head), 2), tail_pct=round(pct(tail), 2),
                                diff_pp=round(pct(tail - head), 3)))
        out["A"][f"{w:g}"] = dict(rows=row, L_1pp=first_over(fine, [r["diff_pp"] for r in f_row], 1.0),
                                  L_half_pp=first_over(fine, [r["diff_pp"] for r in f_row], 0.5))
    # (B)(C) 왕복: 신뢰수준 95 % 여유 – 바람 정보별
    for name, rt in (("one_way", False), ("round_trip", True)):
        rows, f_rows = [], []
        for Ls, dst in ((LENGTHS, rows), (fine, f_rows)):
            for L in Ls:
                w = wind_from(4.0, 45.0)                # 평균 4 m/s 비스듬한 바람 (11/27 수준)
                base = run(L, rt, w, None)
                d = dict(L=L, pred_pct=round(pct(base["mah_total"]), 2))
                for k in ("unknown", "forecast", "vehicle"):
                    pr = run(L, rt, None if k == "unknown" else w, SD[k])
                    d[k] = dict(upper_pct=round(pct(pr["mah_p95"]), 3), margin_pp=round(pct(pr["mah_p95"] - pr["mah_total"]), 3),
                                sd_wind_pp=round(pct(pr["conf"]["sd_wind_mah"]), 3), sd_model_pp=round(pct(pr["conf"]["sd_model_mah"]), 3))
                d["value_forecast_pp"] = round(d["unknown"]["margin_pp"] - d["forecast"]["margin_pp"], 3)
                d["value_vehicle_pp"] = round(d["unknown"]["margin_pp"] - d["vehicle"]["margin_pp"], 3)
                dst.append(d)
        out["B"][name] = rows
        out["C"][name] = dict(L_wind_gt_model=first_over(fine, [r["unknown"]["sd_wind_pp"] - r["unknown"]["sd_model_pp"] for r in f_rows], 0.0),
                              L_value_forecast_half_pp=first_over(fine, [r["value_forecast_pp"] for r in f_rows], 0.5),
                              L_value_vehicle_1pp=first_over(fine, [r["value_vehicle_pp"] for r in f_rows], 1.0))
    # 사용 가능 거리: 100 % 에서 예비 20 % 를 지키는 최대 편도 거리 (왕복)
    reach = {}
    for k in ("unknown", "forecast", "vehicle"):
        best = 0
        for L in range(100, 6001, 20):
            pr = run(L, True, None if k == "unknown" else wind_from(4.0, 45.0), SD[k])
            if pct(pr["mah_p95"]) <= 80.0:
                best = L
        reach[k] = best
    out["reach_round_trip_m"] = reach
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "wind_vs_length_x650.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print("(A) 편도 직선, 맞바람 vs 뒷바람 소모 차이 [SoC %p]")
    print("   L[m]   " + "".join(f"{w:g} m/s   " for w in WINDS))
    for i, L in enumerate(LENGTHS):
        print(f"  {L:5d}   " + "".join(f"{out['A'][f'{w:g}']['rows'][i]['diff_pp']:6.2f}    " for w in WINDS))
    print("  1 %p 가 되는 거리:", {w: out["A"][f"{w:g}"]["L_1pp"] for w in WINDS})
    print("(B) 왕복, 신뢰수준 95 % 여유 [SoC %p]  예측 | 모름 / 예보 / 기체 | 예보의 값")
    for r in out["B"]["round_trip"]:
        print(f"  {r['L']:5d}  {r['pred_pct']:6.2f} | {r['unknown']['margin_pp']:5.2f} / {r['forecast']['margin_pp']:5.2f} / {r['vehicle']['margin_pp']:5.2f} | {r['value_forecast_pp']:5.2f}")
    print("(C)", out["C"], "도달 거리", reach)
    figure(out)


def figure(out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": ["Malgun Gothic", "DejaVu Sans"], "axes.unicode_minus": False})
    fg, ax = plt.subplots(1, 3, figsize=(13.5, 4.0), dpi=150)
    col = {"3": "#8FB8DE", "5": "#1B6CA8", "7": "#0B2545"}
    for w, d in out["A"].items():
        ax[0].plot([r["L"] for r in d["rows"]], [r["diff_pp"] for r in d["rows"]], "o-", color=col[w], ms=3, label=f"바람 {w} m/s")
    ax[0].axhline(1.0, color="#D7263D", ls="--", lw=0.8)
    ax[0].axvspan(20, 40, color="#E8A33D", alpha=0.25)
    ax[0].text(22, ax[0].get_ylim()[1] * 0.9, "11/27\n시험", fontsize=7, color="#9A5B00")
    ax[0].set_xscale("log"); ax[0].set_xlabel("편도 거리 [m]"); ax[0].set_ylabel("맞바람 − 뒷바람 소모 차이 [SoC %p]")
    ax[0].set_title("(A) 바람이 소모를 바꾸는 크기 (편도 직선)", fontsize=9); ax[0].legend(fontsize=7); ax[0].grid(alpha=0.3)
    rt = out["B"]["one_way"]
    rr = out["B"]["round_trip"]
    L = [r["L"] for r in rt]
    for k, c, nm in (("unknown", "#D7263D", "바람 모름 (±3 m/s)"), ("forecast", "#E8A33D", "현장 기상 예보 (±1.9)"), ("vehicle", "#2CA58D", "기체 추정 (±1.0)")):
        ax[1].plot(L, [r[k]["margin_pp"] for r in rt], "o-", color=c, ms=3, label=nm)
    ax[1].plot(L, [1.86 * r["unknown"]["sd_model_pp"] for r in rt], ":", color="#666", lw=1, label="모델 오차만")
    ax[1].set_xscale("log"); ax[1].set_xlabel("편도 거리 [m] (편도 비행)"); ax[1].set_ylabel("신뢰수준 95 % 여유 [SoC %p]")
    ax[1].set_title("(B) 판정에 잡아야 하는 여유", fontsize=9); ax[1].legend(fontsize=7); ax[1].grid(alpha=0.3)
    ax[2].plot(L, [r["value_forecast_pp"] for r in rt], "o-", color="#E8A33D", ms=3, label="현장 기상 예보")
    ax[2].plot(L, [r["value_vehicle_pp"] for r in rt], "o-", color="#2CA58D", ms=3, label="기체 추정 (실시간)")
    ax[2].plot(L, [r["value_vehicle_pp"] for r in rr], "o--", color="#999", ms=2, lw=0.8, label="같은 길 왕복 (바람이 상쇄)")
    ax[2].axhline(1.0, color="#D7263D", ls="--", lw=0.8)
    ax[2].set_xscale("log"); ax[2].set_xlabel("편도 거리 [m] (편도 비행)"); ax[2].set_ylabel("줄어드는 여유 [SoC %p]")
    ax[2].set_title("(C) 바람 정보의 값 = 모름 대비 줄어드는 여유", fontsize=9); ax[2].legend(fontsize=7); ax[2].grid(alpha=0.3)
    fg.suptitle(f"X650 현장 모델 · 고도 {out['alt_m']:g} m · {out['speed_ms']:g} m/s · 10 Ah (2 km 초과는 외삽)", fontsize=9)
    fg.tight_layout()
    p = ROOT / "results" / "figures" / "F44_wind_vs_length.png"
    fg.savefig(p)
    print("그림:", p)


if __name__ == "__main__":
    main()
