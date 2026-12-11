"""현장 모드 X650 배터리 예측의 리브-원-아웃 검증 (11/27 AUTO 비행 9회).

비행 하나를 빼고 나머지 8회로 계수를 다시 맞춘 뒤, 뺀 비행의 미션(실제로 올린 경로점·고도·속도)으로 소모 mAh 를 예측해
실측과 비교한다. 입력은 scripts/fit_field_x650.py 가 만든 results/field_x650_fit.json.

사용: PYTHONPATH=src python scripts/validate_field_x650.py [results/field_x650_fit.json]
출력: results/field_x650_validation.json
"""
from __future__ import annotations

import json
import sys

import numpy as np
from scipy.optimize import least_squares

from dpo.field import X650_FIELD, descent_time, predict


def fit_params(rows):
    m = dict(X650_FIELD)
    L = np.array([g["L"] for r in rows for g in r["legs"]])
    v = np.array([r["speed"] for r in rows for g in r["legs"]])
    t = np.array([g["t"] for r in rows for g in r["legs"]])

    def model(x):
        a, c = x
        return np.where(L >= v * v / a, L / v + v / a, 2.0 * np.sqrt(L / a)) + c

    a, c = least_squares(lambda x: model(x) - t, [1.5, 0.0], bounds=([0.2, -2.0], [10.0, 5.0])).x
    h = np.array([r["alt"] for r in rows])
    tt = np.array([r["takeoff"]["t"] for r in rows])
    c0, k = np.linalg.lstsq(np.c_[np.ones_like(h), h], tt, rcond=None)[0]
    rtl_c0 = float(np.mean([r["rtl"]["t"] - descent_time(r["alt"]) for r in rows]))
    leg_mah = sum(g["mah"] for r in rows for g in r["legs"])
    leg_t = sum(g["t"] for r in rows for g in r["legs"])
    m.update(accel=float(a), leg_extra_s=float(c), takeoff_c0=float(c0), takeoff_per_m=float(k), rtl_c0=rtl_c0,
             rate_takeoff=sum(r["takeoff"]["mah"] for r in rows) / sum(r["takeoff"]["t"] for r in rows),
             rate_cruise=leg_mah / leg_t,
             rate_descent=sum(r["rtl"]["mah"] for r in rows) / sum(r["rtl"]["t"] for r in rows),
             ground_mah=float(np.median([r["ground_mah"] for r in rows])))
    return m


def main(path="results/field_x650_fit.json"):
    rows = json.load(open(path, encoding="utf-8"))["flights"]
    out = []
    for i, r in enumerate(rows):
        m = fit_params(rows[:i] + rows[i + 1:])
        pr = predict([g["L"] for g in r["legs"]], r["alt"], r["speed"], end="rtl", m=m)
        air_pred = pr["mah_total"] - m["ground_mah"]
        out.append(dict(file=r["file"], alt=r["alt"], speed=r["speed"], n_legs=len(r["legs"]),
                        air_s=r["air"]["t"], air_s_pred=round(pr["airborne_s"], 1),
                        air_mah=r["air"]["mah"], air_mah_pred=round(air_pred, 1),
                        err_air_pct=round(100 * (air_pred - r["air"]["mah"]) / r["air"]["mah"], 2),
                        total_mah=r["total_mah"], total_mah_pred=round(pr["mah_total"], 1),
                        err_total_pct=round(100 * (pr["mah_total"] - r["total_mah"]) / r["total_mah"], 2)))
    ea = np.array([o["err_air_pct"] for o in out])
    et = np.array([o["err_total_pct"] for o in out])
    full = fit_params(rows)
    summ = dict(n=len(out), air_mape=float(np.mean(np.abs(ea))), air_max_abs=float(np.max(np.abs(ea))),
                total_mape=float(np.mean(np.abs(et))), total_max_abs=float(np.max(np.abs(et))),
                note="air = 이륙~착지 (모델 대상). total = 로그 전체 (시동 후 지상 대기 포함, F01 은 지상 대기가 6분 넘게 길었다)",
                params_all={k: (round(v, 4) if isinstance(v, float) else v) for k, v in full.items()
                            if k in ("accel", "leg_extra_s", "takeoff_c0", "takeoff_per_m", "rtl_c0", "rate_takeoff", "rate_cruise",
                                     "rate_descent", "ground_mah")})
    res = dict(flights=out, summary=summ)
    with open("results/field_x650_validation.json", "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    for o in out:
        print(f"{o['file']}: 고도 {o['alt']:>4} m 속도 {o['speed']} m/s 구간 {o['n_legs']} | 비행 {o['air_s']:5.1f}/{o['air_s_pred']:5.1f} s | "
              f"비행 mAh {o['air_mah']:6.1f}/{o['air_mah_pred']:6.1f} ({o['err_air_pct']:+.1f} %) | 전체 {o['total_mah']:6.1f}/{o['total_mah_pred']:6.1f} ({o['err_total_pct']:+.1f} %)")
    print(json.dumps(summ, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
