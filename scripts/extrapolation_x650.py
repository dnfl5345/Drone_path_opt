"""X650 현장 모델의 외삽 근거: 11/27 자료가 덮는 범위, 바람 항(순항 소모율의 대기속도 기울기)의 불확실성,
선형 가정·전압 의존·구간 길이 의존 검정, 외삽 구간의 예측 구간, 검증 시험에 필요한 길이·횟수.

자료  정상 순항 점 (scripts/wind_x650_1127.py 의 steady_mask, 자동비행 9회) 과 구간 34개 (results/field_x650_fit.json).
방법  비행 단위 군집 부트스트랩 (비행 9회를 복원 추출, 4000회) → 계수의 95 % 구간.  표본이 9회라 구간이 넓게 나오는 것이 정상.

사용: PYTHONPATH=src python scripts/extrapolation_x650.py → results/extrapolation_x650.json, results/figures/F45_extrapolation.png
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wind_x650_1127 import AUTO, RES, load_tracks, steady_mask  # noqa: E402

from dpo import field as F  # noqa: E402

RNG = np.random.default_rng(20261127)
NB = 4000
M = F.X650_FIELD


def ci(x, lo=2.5, hi=97.5):
    return [float(np.percentile(x, lo)), float(np.percentile(x, hi))]


def points():
    """비행별 정상 순항 점: 대기속도(기상·자세 바람), 소모율 mAh/s, 전압, 전력."""
    T = load_tracks()
    W = {f["flight"]: f for f in json.load(open(os.path.join(RES, "wind_x650_1127.json"), encoding="utf-8"))["flights"]}
    out = {}
    for f in AUTO:
        r = T[f]
        m = steady_mask(r, need_motion=True)
        d = dict(rate=r["curr"][m] / 3.6, volt=r["volt"][m], vg=np.hypot(r["vn"], r["ve"])[m], P=(r["volt"] * r["curr"])[m])
        for k in ("meteo", "tilt"):
            d["va_" + k] = np.hypot(r["vn"] - W[f][k]["wn"], r["ve"] - W[f][k]["we"])[m]
        d["wind"] = W[f]["meteo"]["speed"]
        out[f] = d
    return out


def stack(P, flights, cols):
    return [np.concatenate([P[f][c] for f in flights]) for c in cols]


def ols(A, y):
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    return c


def boot(P, fn):
    fl = list(P)
    est = fn(fl)
    B = np.array([fn(list(RNG.choice(fl, len(fl)))) for _ in range(NB)])
    return est, B


def main():
    P = points()
    global FILE_OF
    T0 = load_tracks()
    FILE_OF = {f: T0[f]["file"] for f in P}
    fit = json.load(open(os.path.join(RES, "field_x650_fit.json"), encoding="utf-8"))["flights"]
    wv = json.load(open(os.path.join(RES, "field_x650_wind_validation.json"), encoding="utf-8"))
    S = {}

    # ---------- 1. 자료가 덮는 범위
    legs = [g for r in fit for g in r["legs"]]
    allp = {c: np.concatenate([P[f][c] for f in P]) for c in ("va_meteo", "va_tilt", "volt", "vg", "rate")}
    S["coverage"] = dict(
        flights=len(fit), legs=len(legs), steady_points=int(len(allp["rate"])),
        leg_length_m=[min(g["L"] for g in legs), max(g["L"] for g in legs)], leg_time_s=[min(g["t"] for g in legs), max(g["t"] for g in legs)],
        cruise_time_s_max=max(sum(g["t"] for g in r["legs"]) for r in fit), air_time_s_max=max(r["air"]["t"] for r in fit),
        flight_mah_max=max(r["total_mah"] for r in fit), flight_soc_used_pct_max=max(r["total_mah"] for r in fit) / M["capacity_mah"] * 100,
        ground_speed_ms=[3.0, 7.0], altitude_m=[min(r["alt"] for r in fit), max(r["alt"] for r in fit)],
        airspeed_meteo_ms=ci(allp["va_meteo"], 1, 99), airspeed_tilt_ms=ci(allp["va_tilt"], 1, 99),
        volt_V=[float(allp["volt"].min()), float(allp["volt"].max())], wind_meteo_ms=[min(P[f]["wind"] for f in P), max(P[f]["wind"] for f in P)],
        days=1)

    # ---------- 2. 바람 항: 소모율 = a + b·va  (점 자료, 비행 군집 부트스트랩)
    S["slope"] = {}
    for k in ("meteo", "tilt"):
        def fn(fl, k=k):
            va, y = stack(P, fl, ("va_" + k, "rate"))
            return ols(np.c_[np.ones_like(va), va], y)
        est, B = boot(P, fn)
        loo = [float(fn([f for f in P if f != g])[1]) for g in P]
        S["slope"][k] = dict(a=float(est[0]), b=float(est[1]), b_se=float(B[:, 1].std(ddof=1)), b_ci95=ci(B[:, 1]),
                             b_leave_one_flight_out=[min(loo), max(loo)], p_b_ge_0=float((B[:, 1] >= 0).mean()))
    # 구간 자료 (프로그램에 들어간 값의 출처): mah = a t + b t va
    rows = wv["flights"]
    lg = {r["file"]: [(g["t"], g["mah"], q["va"]) for g, q in zip(next(x for x in fit if x["file"] == r["file"])["legs"], r["legs"])] for r in rows}

    def fn_leg(fl):
        A, y = [], []
        for f in fl:
            for t, mah, va in lg[f]:
                A.append([t, t * va])
                y.append(mah)
        return ols(np.array(A), np.array(y))
    files = list(lg)
    est = fn_leg(files)
    B = np.array([fn_leg(list(RNG.choice(files, len(files)))) for _ in range(NB)])
    loo = [float(fn_leg([f for f in files if f != g])[1]) for g in files]
    S["slope"]["legs_program"] = dict(a=float(est[0]), b=float(est[1]), b_se=float(B[:, 1].std(ddof=1)), b_ci95=ci(B[:, 1]),
                                      b_leave_one_flight_out=[min(loo), max(loo)], p_b_ge_0=float((B[:, 1] >= 0).mean()),
                                      va_range=[min(v for f in lg for _, _, v in lg[f]), max(v for f in lg for _, _, v in lg[f])])
    b0, bse, bci = est[1], S["slope"]["legs_program"]["b_se"], S["slope"]["legs_program"]["b_ci95"]
    Bleg = B[:, 1]
    # 바람을 무엇으로 구했는가에 따라 기울기가 달라진다 (기상 바람 vs 자세 추정 바람) → 방법 간 차이의 절반을 표준오차에 더한다
    gap = abs(S["slope"]["meteo"]["b"] - S["slope"]["tilt"]["b"])
    bse_tot = math.hypot(bse, gap / 2)
    S["slope"]["combined"] = dict(b=float(b0), se_boot=float(bse), method_gap=float(gap), se_total=float(bse_tot),
                                  b_range_methods=[float(S["slope"]["tilt"]["b"]), float(b0)],
                                  note="부트스트랩 표준오차와 바람 추정 방법 간 차이(절반)를 제곱합. 프로그램의 rate_per_va_se")

    # ---------- 3. 선형 가정: 2차 항, 전력 곡선의 꼭짓점
    def fn_q(fl):
        va, y = stack(P, fl, ("va_tilt", "P"))
        return ols(np.c_[np.ones_like(va), va, va ** 2], y)
    est, B = boot(P, fn_q)
    vtx = -B[:, 1] / (2 * B[:, 2])
    ok = B[:, 2] > 0
    S["linearity"] = dict(power_coef=[float(v) for v in est], c2_ci95=ci(B[:, 2]), p_c2_le_0=float((B[:, 2] <= 0).mean()),
                          vertex_va_ms=float(-est[1] / (2 * est[2])) if est[2] > 0 else None, vertex_ci95=ci(vtx[ok]) if ok.sum() > 100 else None,
                          share_convex=float(ok.mean()),
                          note="전력 = c0 + c1·va + c2·va². c2 > 0 이면 꼭짓점(최소 전력 속도) 위에서는 전력이 다시 늘어 선형 외삽이 틀린다")

    # ---------- 4. 전압(잔량) 의존: 소모율 = a + b·va + c·(V0 − V0평균).  순간 전압은 전류가 크면 내려가므로(내부저항) 쓰지 않고,
    #            비행마다 시동 전 전압 V0 (잔량의 대리 변수) 를 쓴다
    v0 = {S_f: next(r["volt0"] for r in fit if r["file"] == T_file) for S_f, T_file in FILE_OF.items()}
    vbar = float(np.mean(list(v0.values())))
    rbar = float(allp["rate"].mean())

    def fn_v(fl):
        va, y = stack(P, fl, ("va_meteo", "rate"))
        v = np.concatenate([np.full(len(P[f]["rate"]), v0[f] - vbar) for f in fl])
        if np.ptp(v) == 0:
            return np.array([0.0, 0.0, 0.0])
        return ols(np.c_[np.ones_like(va), va, v], y)
    est, B = boot(P, fn_v)
    S["voltage"] = dict(volt0_range=[min(v0.values()), max(v0.values())], volt0_mean=vbar, rate_mean=rbar, c_per_V=float(est[2]), c_ci95=ci(B[:, 2]),
                        p_c_ge_0=float((B[:, 2] >= 0).mean()), const_power_expect=-rbar / vbar,
                        effect_100_to_20_pct=dict(volt_drop_V=25.2 - 22.4, const_power_rate_increase_pct=(25.2 / 22.4 - 1) * 100),
                        note="전력이 같으면 전압이 내려갈수록 전류가 는다: 기대 기울기 = -I/V. 긴 임무는 잔량을 더 써 전압이 더 내려간다")

    # ---------- 5. 구간 길이(시간) 의존: 구간 소모율 잔차 ~ 구간 시간  (8 s 이상 구간)
    long_legs = {f: [(t, mah / t - (S["slope"]["legs_program"]["a"] + b0 * va)) for t, mah, va in lg[f] if t >= 8] for f in files}

    def fn_t(fl):
        t = np.array([x[0] for f in fl for x in long_legs[f]])
        e = np.array([x[1] for f in fl for x in long_legs[f]])
        if len(t) < 3 or t.std() == 0:
            return np.array([0.0, 0.0])
        return ols(np.c_[np.ones_like(t), t - 20.0], e)
    est = fn_t(files)
    B = np.array([fn_t(list(RNG.choice(files, len(files)))) for _ in range(NB)])
    S["leg_time"] = dict(n=sum(len(v) for v in long_legs.values()), slope_mAhs_per_s=float(est[1]), ci95=ci(B[:, 1]),
                         drift_at_200s_pct=float(est[1] * 180 / rbar * 100), drift_ci95_pct=[v * 180 / rbar * 100 for v in ci(B[:, 1])],
                         note="구간이 길어질수록 소모율이 달라지는가 (8–39 s 안에서). 200 s 구간으로 늘렸을 때의 변화로 환산")

    # ---------- 6. 분산 성분: 비행 사이 / 비행 안 (8 s 이상 구간의 소모율 잔차, %)
    res = {f: np.array([x[1] for x in long_legs[f]]) / rbar * 100 for f in files if long_legs[f]}
    within = np.sqrt(np.mean([v.var(ddof=1) for v in res.values() if len(v) > 1]))
    means = np.array([v.mean() for v in res.values()])
    nbar = np.mean([len(v) for v in res.values()])
    between = math.sqrt(max(0.0, means.var(ddof=1) - within ** 2 / nbar))
    S["variance"] = dict(within_flight_pct=float(within), between_flight_pct=float(between), n_flights=len(res),
                         note="비행 사이 성분은 구간이 길어져도 줄지 않는다 → 긴 경로 순항 소모의 상대 오차 하한")

    # ---------- 7. 맞바람−뒷바람 차이와 1 %p 거리의 구간 (기울기 불확실성 반영)
    v, cap = 5.0, M["capacity_mah"]

    def diff_pp(L, w, b):          # 편도 L, 바람 w 가 진행 방향과 나란할 때: 소모율 차 = |b|·2w, 시간 L/v
        return abs(b) * 2 * w * (L / v) / cap * 100
    S["head_tail"] = {}
    for w in (3.0, 5.0):
        L1 = lambda b: 1.0 / (abs(b) * 2 * w / v / cap * 100) if b < 0 else float("inf")   # noqa: E731
        l1b = np.array([L1(b) for b in Bleg])
        S["head_tail"][str(int(w))] = dict(
            L_1pp_m=L1(b0), L_1pp_tilt_slope_m=L1(S["slope"]["tilt"]["b"]), L_1pp_ci95=[float(np.percentile(l1b, 2.5)), float(np.percentile(l1b[np.isfinite(l1b)], 97.5)) if np.isfinite(l1b).any() else None],
            rows=[dict(L=L, diff_pp=diff_pp(L, w, b0), ci95=[diff_pp(L, w, bci[1]) if bci[1] < 0 else 0.0, diff_pp(L, w, bci[0])]) for L in (100, 180, 300, 500, 1000, 2000)])

    # ---------- 8. 검증 시험 설계
    # (가) 구간 쌍 비교: 같은 비행의 맞바람·뒷바람 구간 소모율 차. 쌍 차이의 잡음 = 11/27 직선 왕복 5쌍의 (실측 − 모델) 표준편차
    pr = wv["summary"]["straight_pairs"]
    dres = np.array([p["d_amps"] / 3.6 - b0 * p["d_va"] for p in pr])
    sd_pair = float(dres.std(ddof=1))
    z = 1.96 + 0.8416
    design = dict(pair_noise_mAhs=sd_pair, pair_n_1127=len(pr), pair_obs_d_amps=[p["d_amps"] for p in pr], pair_obs_d_va=[p["d_va"] for p in pr], cases=[])
    for w in (2.0, 3.0, 5.0):
        delta = abs(b0) * 2 * w
        design["cases"].append(dict(wind_along_ms=w, expected_diff_mAhs=delta, expected_diff_A=delta * 3.6,
                                    pairs_detect_80=int(math.ceil((z * sd_pair / delta) ** 2)),
                                    pairs_slope_pm25=int(math.ceil((1.96 * sd_pair / (0.25 * delta)) ** 2)),
                                    pairs_slope_pm10=int(math.ceil((1.96 * sd_pair / (0.10 * delta)) ** 2))))
    # (나) 편도 임무의 총 소모: 맞바람 임무와 뒷바람 임무의 차 D(L) 가 임무 간 잡음(총 소모의 4.7 %)을 넘는 길이
    sd_rel = M["err_sd"]

    def total(L, wn):              # 북쪽으로 편도, 목적지 착륙. wn = 바람의 북쪽(불어 가는) 성분: 음수면 맞바람
        return F._predict0([L], 10.0, v, "land", M, headings=[0.0], wind=(wn, 0.0))["mah_total"]
    tot = []
    for L in (100, 180, 300, 500, 750, 1000, 1500, 2000):
        row = dict(L=L)
        for w in (3.0, 5.0):
            head, tail = total(L, -w), total(L, +w)
            D, C = tail - head, 0.5 * (head + tail)      # 뒷바람이면 대기속도가 낮아 더 쓴다 (11/27 북행 구간과 같은 방향)
            sdd = math.sqrt(2) * sd_rel * C
            row[str(int(w))] = dict(head=head, tail=tail, diff_mah=D, noise_sd_mah=sdd, snr=D / sdd,
                                    flights_each_80=int(math.ceil(2 * (z * sd_rel * C / D) ** 2)) if D > 0 else None)
        tot.append(row)
    design["one_way_total"] = tot
    S["design"] = design

    # ---------- 9. 프로그램에 넣을 값
    S["program"] = dict(rate_per_va=float(b0), rate_per_va_se=float(bse), rate_per_va_ci95=bci,
                        valid=dict(leg_m=S["coverage"]["leg_length_m"][1], cruise_s=S["coverage"]["cruise_time_s_max"],
                                   air_s=S["coverage"]["air_time_s_max"], soc_used_pct=S["coverage"]["flight_soc_used_pct_max"],
                                   va_ms=S["slope"]["legs_program"]["va_range"], wind_ms=S["coverage"]["wind_meteo_ms"][1]))
    S["program"]["rate_per_va_se"] = float(bse_tot)
    json.dump(S, open(os.path.join(RES, "extrapolation_x650.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(S, ensure_ascii=False, indent=1))
    fig(P, S, Bleg, lg)


def fig(P, S, Bleg, lg):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "Malgun Gothic"
    plt.rcParams["axes.unicode_minus"] = False
    fg, ax = plt.subplots(1, 3, figsize=(15, 4.6))
    # (a) 소모율 vs 대기속도
    a = ax[0]
    sl = S["slope"]["legs_program"]
    for f in lg:
        t = np.array([x[0] for x in lg[f]]); mah = np.array([x[1] for x in lg[f]]); va = np.array([x[2] for x in lg[f]])
        k = t >= 8
        a.scatter(va[k], (mah / t)[k], s=28, color="#1f77b4", zorder=3)
        a.scatter(va[~k], (mah / t)[~k], s=12, color="#9ecae1", zorder=2)
    x = np.linspace(0, 14, 100)
    Ba = np.array([sl["a"] + (b - sl["b"]) * (-np.mean([v for f in lg for _, _, v in lg[f]])) for b in Bleg])   # 평균점을 지나게
    band = np.array([Ba[i] + Bleg[i] * x for i in range(0, len(Bleg), 4)])
    a.fill_between(x, np.percentile(band, 2.5, 0), np.percentile(band, 97.5, 0), color="#fdd0a2", alpha=0.7, label="기울기 95 % 구간")
    a.plot(x, sl["a"] + sl["b"] * x, color="#e6550d", lw=2, label=f"소모율 = {sl['a']:.2f} - {abs(sl['b']):.3f}·va")
    lo, hi = sl["va_range"]
    a.axvspan(lo, hi, color="#c7e9c0", alpha=0.45, label=f"자료 범위 {lo:.1f}–{hi:.1f} m/s")
    a.set_xlabel("대기속도 va [m/s]"); a.set_ylabel("순항 소모율 [mAh/s]"); a.set_title("(가) 바람 항: 자료 범위와 외삽"); a.legend(fontsize=8); a.grid(alpha=0.3)
    a.set_ylim(3.5, 8)
    # (b) 맞바람 − 뒷바람 차이
    a = ax[1]
    for w, c in ((3, "#3182bd"), (5, "#e6550d")):
        rows = S["head_tail"][str(w)]["rows"]
        L = [r["L"] for r in rows]
        a.plot(L, [r["diff_pp"] for r in rows], "o-", color=c, label=f"바람 {w} m/s")
        a.fill_between(L, [r["ci95"][0] for r in rows], [r["ci95"][1] for r in rows], color=c, alpha=0.18)
    a.axhline(1.0, color="k", ls="--", lw=1); a.axvspan(0, S["coverage"]["leg_length_m"][1], color="#c7e9c0", alpha=0.45, label="11/27 구간 길이")
    a.set_xscale("log"); a.set_yscale("log"); a.set_xlabel("편도 거리 [m]"); a.set_ylabel("맞바람과 뒷바람의 소모 차 [배터리 %p]")
    a.set_title("(나) 거리별 차이와 95 % 구간"); a.legend(fontsize=8); a.grid(alpha=0.3, which="both")
    # (c) 편도 총 소모로 구분하는 데 필요한 비행 수
    a = ax[2]
    for w, c in ((3, "#3182bd"), (5, "#e6550d")):
        rows = S["design"]["one_way_total"]
        a.plot([r["L"] for r in rows], [r[str(w)]["flights_each_80"] for r in rows], "o-", color=c, label=f"바람 {w} m/s")
    a.set_yscale("log"); a.set_xlabel("편도 거리 [m]"); a.set_ylabel("방향별 필요한 비행 수 (검정력 80 %)")
    a.axhline(3, color="k", ls="--", lw=1); a.set_ylim(0.8, 12); a.set_title("(다) 총 소모로 바람 효과를 확인하려면"); a.legend(fontsize=8); a.grid(alpha=0.3, which="both")
    from matplotlib.ticker import FuncFormatter
    for a in (ax[1], ax[2]):
        a.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    ax[1].xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    fg.tight_layout()
    fg.savefig(os.path.join(RES, "figures", "F45_extrapolation.png"), dpi=160)


if __name__ == "__main__":
    main()
