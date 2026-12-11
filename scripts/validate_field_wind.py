"""현장 모드 배터리 예측에 기상 바람을 넣으면 나아지는가 (11/27 AUTO 9회, 리브-원-아웃).

기존 (바람 없음)  순항 소모율 = 상수 (mAh/s)
바람 (기상)       순항 소모율 = a + b · va,  va = |v_대지 − w|  (구간 진행 방향, 설정 속도, 기상 바람)
                  w = Open-Meteo 15분 10 m 바람을 비행 고도로 (로그 법칙, z0 0.05 m), 비행 평균 시각.
                  X650 은 3–10 m/s 대기속도에서 속도가 빠를수록 전력이 줄어든다 (전이 양력) → b < 0 으로 맞춰진다.

사용: PYTHONPATH=src python scripts/validate_field_wind.py → results/field_x650_wind_validation.json
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_field_x650 import fit_params  # noqa: E402
from wind_x650_1127 import load_tracks, weather  # noqa: E402

from dpo.field import predict  # noqa: E402

FILE2FLIGHT = None


def leg_va(g, speed, w):
    c = math.radians(g["hdg"])
    vg = min(speed, g["L"] / max(g["t"], 1e-6) * 1.15)
    return math.hypot(vg * math.cos(c) - w[0], vg * math.sin(c) - w[1])


def fit_rate(rows, winds):
    A, y = [], []
    for r in rows:
        w = winds[r["file"]]
        for g in r["legs"]:
            va = leg_va(g, r["speed"], w)
            A.append([g["t"], g["t"] * va])
            y.append(g["mah"])
    (a, b), *_ = np.linalg.lstsq(np.array(A), np.array(y), rcond=None)
    return float(a), float(b)


def main():
    rows = json.load(open("results/field_x650_fit.json", encoding="utf-8"))["flights"]
    T = load_tracks()
    by_file = {v["file"]: v for v in T.values()}
    wx = weather()
    winds = {}
    for r in rows:
        tr = by_file[r["file"]]
        air = tr["alt"] > 2.0
        wn, we, _ = wx(float(np.mean(tr["utc"][air])), float(r["alt"]))
        winds[r["file"]] = (wn, we)
    out = []
    for i, r in enumerate(rows):
        train = rows[:i] + rows[i + 1:]
        m = fit_params(train)
        a, b = fit_rate(train, winds)
        legs = [g["L"] for g in r["legs"]]
        base = predict(legs, r["alt"], r["speed"], end="rtl", m=m)
        # 바람: 구간별 시간은 같고 소모율만 바꾼다
        cruise_w = sum(t * (a + b * leg_va(g, r["speed"], winds[r["file"]])) for t, g in zip(base["leg_s"], r["legs"]))
        wind_total = base["mah_total"] - base["mah"]["cruise"] + cruise_w
        act = r["air"]["mah"] + m["ground_mah"]
        cr_act = sum(g["mah"] for g in r["legs"])
        out.append(dict(file=r["file"], alt=r["alt"], speed=r["speed"], wind=[round(x, 2) for x in winds[r["file"]]],
                        actual=round(act, 1), base=round(base["mah_total"], 1), wind_pred=round(wind_total, 1),
                        err_base=round(100 * (base["mah_total"] - act) / act, 2), err_wind=round(100 * (wind_total - act) / act, 2),
                        cruise_actual=round(cr_act, 1), cruise_base=round(base["mah"]["cruise"], 1), cruise_wind=round(cruise_w, 1),
                        legs=[dict(hdg=g["hdg"], amps=g["amps"], va=round(leg_va(g, r["speed"], winds[r["file"]]), 2)) for g in r["legs"]]))
    eb = np.array([o["err_base"] for o in out])
    ew = np.array([o["err_wind"] for o in out])
    cb = np.array([(o["cruise_base"] - o["cruise_actual"]) / o["cruise_actual"] * 100 for o in out])
    cw = np.array([(o["cruise_wind"] - o["cruise_actual"]) / o["cruise_actual"] * 100 for o in out])
    # 구간 단위 (편도 임무에 해당): 실제 구간 시간 × 소모율, 리브-원-아웃
    le_b, le_w = [], []
    for i, r in enumerate(rows):
        train = rows[:i] + rows[i + 1:]
        m = fit_params(train)
        a_, b_ = fit_rate(train, winds)
        for g in r["legs"]:
            if g["t"] < 8:
                continue
            le_b.append(100 * (g["t"] * m["rate_cruise"] - g["mah"]) / g["mah"])
            le_w.append(100 * (g["t"] * (a_ + b_ * leg_va(g, r["speed"], winds[r["file"]])) - g["mah"]) / g["mah"])
    le_b, le_w = np.array(le_b), np.array(le_w)
    a, b = fit_rate(rows, winds)
    # 구간 단위: 같은 비행의 왕복 구간끼리 전류 차이 (북행 − 남행) 를 바람이 설명하는가
    pairs = []
    for o in out:
        L = o["legs"]
        if len(L) == 2:
            pairs.append(dict(file=o["file"], d_amps=round(L[0]["amps"] - L[1]["amps"], 2), d_va=round(L[0]["va"] - L[1]["va"], 2)))
    S = dict(n=len(out), base=dict(mape=float(np.mean(np.abs(eb))), max_abs=float(np.max(np.abs(eb))), worst_under=float(eb.min())),
             wind=dict(mape=float(np.mean(np.abs(ew))), max_abs=float(np.max(np.abs(ew))), worst_under=float(ew.min())),
             cruise=dict(base_mape=float(np.mean(np.abs(cb))), wind_mape=float(np.mean(np.abs(cw)))),
             legs=dict(n=int(len(le_b)), base_mape=float(np.mean(np.abs(le_b))), wind_mape=float(np.mean(np.abs(le_w))),
                       base_p90=float(np.percentile(np.abs(le_b), 90)), wind_p90=float(np.percentile(np.abs(le_w), 90))),
             rate_all=dict(a=a, b=b, note="순항 mAh/s = a + b·va"), straight_pairs=pairs)
    json.dump(dict(flights=out, summary=S), open("results/field_x650_wind_validation.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for o in out:
        print(f"{o['file'][-6:-4]} 고도 {o['alt']:>4} 속도 {o['speed']} | 실측 {o['actual']:6.1f} | 기존 {o['base']:6.1f} ({o['err_base']:+.1f} %)"
              f" | 바람 {o['wind_pred']:6.1f} ({o['err_wind']:+.1f} %) | 순항 {o['cruise_actual']:.0f}/{o['cruise_base']:.0f}/{o['cruise_wind']:.0f}")
    print(json.dumps(S, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
