"""11/27 고성 비행의 바람: 기상 자료(Open-Meteo)와 기체 자세로 추정한 바람을 비교하고, 바람을 넣었을 때 전류 설명력이 나아지는지 본다.

로그에 바람이 없다 (EKF 바람 추정 꺼짐). 그래서 두 가지로 바람을 구한다.
  기상   Open-Meteo 과거 자료 (지점 35.02 N, 128.39 E): 15분 간격 지상 10 m 바람 (best_match), 시간별 ERA5 10·100 m.
         비행 고도로는 로그 법칙 u(z) = u10 · ln(z/z0) / ln(10/z0), z0 = 0.05 m (짧은 풀·활주로).
  자세   정상 비행에서 기울기로 생기는 수평 추력 = 공기저항.  a_tilt = −g · R[0:2,2] / R[2,2]
         a_tilt = (k1 + k2 |va|) va + Rψ b,  va = vg − w    (w: 비행마다 바람, k1·k2·b(기체 좌표 기울기 오프셋): 공통)
         같은 비행 안에서 왕복·회피 구간이 방향을 바꾸므로 w 가 정해진다.

전류: 정상 구간(가속·상승 없음)의 전력을 대기속도의 2차식으로 맞춰, 대지속도(바람 0)·기상 바람·자세 바람 중 무엇이 잘 맞는지 R² 로 비교.

사용: python scripts/wind_x650_1127.py   (먼저 scripts/x650_tracks.py)  → results/wind_x650_1127.json, 그림 F42
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone

import numpy as np
from scipy.optimize import least_squares

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RES = os.path.join(ROOT, "results")
WX = os.path.join(ROOT, "data", "raw", "weather")
G0 = 9.80665
Z0 = 0.05
AUTO = ("F01", "F02", "F03", "F04", "F05", "F07", "F08", "F09", "F10")


def load_tracks():
    T = json.load(open(os.path.join(RES, "x650_1127_tracks.json"), encoding="utf-8"))
    return {r["flight"]: {k: (np.asarray(v) if isinstance(v, list) else v) for k, v in r.items()} for r in T}


def weather():
    """반환: f(utc 초, 고도 m) → (wn, we) [m/s, 바람이 불어 가는 방향 성분], 돌풍."""
    hf = json.load(open(os.path.join(WX, "goseong_20261127_hf.json"), encoding="utf-8"))
    m = hf["minutely_15"]
    ts = np.array([datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() - 9 * 3600 for s in m["time"]])
    sp = np.array([np.nan if v is None else v for v in m["wind_speed_10m_best_match"]], float)
    dr = np.array([np.nan if v is None else v for v in m["wind_direction_10m_best_match"]], float)
    gu = np.array([np.nan if v is None else v for v in m["wind_gusts_10m_best_match"]], float)
    # 풍향은 불어오는 방향 → 불어 가는 방향 성분
    un, ue = -sp * np.cos(np.radians(dr)), -sp * np.sin(np.radians(dr))

    def f(t, z):
        prof = math.log(max(z, 1.0) / Z0) / math.log(10.0 / Z0)
        return float(np.interp(t, ts, un)) * prof, float(np.interp(t, ts, ue)) * prof, float(np.interp(t, ts, gu))
    return f


def tilt_acc(r):
    """자세 → 기울기에 의한 수평 가속 (북, 동) [m/s²]."""
    ph, th, ps = (np.radians(r[k]) for k in ("roll", "pitch", "yaw"))
    r02 = np.cos(ps) * np.sin(th) * np.cos(ph) + np.sin(ps) * np.sin(ph)
    r12 = np.sin(ps) * np.sin(th) * np.cos(ph) - np.cos(ps) * np.sin(ph)
    r22 = np.cos(th) * np.cos(ph)
    return -G0 * r02 / r22, -G0 * r12 / r22


def steady_mask(r, need_motion=False):
    vn, ve, vz = r["vn"], r["ve"], r["vz"]
    dt = np.gradient(r["t"])
    an, ae = np.gradient(vn) / dt, np.gradient(ve) / dt
    k = np.ones(5) / 5
    acc = np.convolve(np.hypot(an, ae), k, "same")
    m = (r["alt"] > 2.0) & (np.abs(vz) < 0.3) & (acc < 0.35) & (r["curr"] > 5)
    if need_motion:
        m &= np.hypot(vn, ve) > 1.5
    return m


def fit_tilt_wind(T, flights):
    """비행마다 바람 w, 공통 k1, k2, b → least squares."""
    data = []
    for i, f in enumerate(flights):
        r = T[f]
        m = steady_mask(r)
        an, ae = tilt_acc(r)
        data.append((i, r["vn"][m], r["ve"][m], an[m], ae[m], np.radians(r["yaw"][m])))
    nf = len(flights)

    def res(x):
        k1, k2, bx, by = x[:4]
        out = []
        for i, vn, ve, an, ae, ps in data:
            wn, we = x[4 + 2 * i], x[5 + 2 * i]
            van, vae = vn - wn, ve - we
            s = k1 + k2 * np.hypot(van, vae)
            bn = np.cos(ps) * bx - np.sin(ps) * by
            be = np.sin(ps) * bx + np.cos(ps) * by
            out += [s * van + bn - an, s * vae + be - ae]
        return np.concatenate(out)
    x0 = np.r_[0.05, 0.01, 0.0, 0.0, np.zeros(2 * nf)]
    sol = least_squares(res, x0, loss="soft_l1", f_scale=0.3)
    J = sol.jac
    rr = sol.fun
    dof = max(1, len(rr) - len(sol.x))
    cov = np.linalg.pinv(J.T @ J) * (rr @ rr) / dof
    sd = np.sqrt(np.diag(cov))
    W = {f: dict(wn=float(sol.x[4 + 2 * i]), we=float(sol.x[5 + 2 * i]),
                 sd=float(math.hypot(sd[4 + 2 * i], sd[5 + 2 * i])), n=int(len(data[i][1]))) for i, f in enumerate(flights)}
    return W, dict(k1=float(sol.x[0]), k2=float(sol.x[1]), bias_x=float(sol.x[2]), bias_y=float(sol.x[3]),
                   rmse=float(np.sqrt(np.mean(rr ** 2))))


def to_speed_dir(wn, we):
    """불어 가는 방향 성분 → (풍속, 불어오는 방향 °)."""
    return math.hypot(wn, we), (math.degrees(math.atan2(-we, -wn)) + 360) % 360


def power_fit(T, flights, wind_of):
    """정상 순항 구간 전력을 대기속도의 2차식으로 맞춤. 반환: R², RMSE[W], 계수."""
    X, Y = [], []
    for f in flights:
        r = T[f]
        m = steady_mask(r, need_motion=True)
        wn, we = wind_of(f, r)
        va = np.hypot(r["vn"] - wn, r["ve"] - we)[m]
        P = (r["volt"] * r["curr"])[m]
        X.append(va)
        Y.append(P)
    va, P = np.concatenate(X), np.concatenate(Y)
    A = np.c_[np.ones_like(va), va, va ** 2]
    c, *_ = np.linalg.lstsq(A, P, rcond=None)
    pred = A @ c
    return dict(r2=float(1 - ((P - pred) ** 2).sum() / ((P - P.mean()) ** 2).sum()), rmse=float(np.sqrt(np.mean((P - pred) ** 2))),
                coef=[float(v) for v in c], n=int(len(P)), va=[float(va.min()), float(va.max())]), va, P


def main():
    T = load_tracks()
    wx = weather()
    W, tilt = fit_tilt_wind(T, list(AUTO))
    rows = []
    for f in AUTO:
        r = T[f]
        air = r["alt"] > 2.0
        tm, zm = float(np.mean(r["utc"][air])), float(np.mean(r["alt"][air]))
        on, oe, gu = wx(tm, zm)
        s_t, d_t = to_speed_dir(W[f]["wn"], W[f]["we"])
        s_o, d_o = to_speed_dir(on, oe)
        rows.append(dict(flight=f, kst=datetime.fromtimestamp(tm + 9 * 3600, timezone.utc).strftime("%H:%M"), alt=round(zm, 1),
                         tilt=dict(speed=round(s_t, 2), from_deg=round(d_t), sd=round(W[f]["sd"], 2), wn=W[f]["wn"], we=W[f]["we"]),
                         meteo=dict(speed=round(s_o, 2), from_deg=round(d_o), gust10=gu, wn=on, we=oe)))
    zero = lambda f, r: (0.0, 0.0)  # noqa: E731

    def met(f, r):
        out_n, out_e = np.zeros(len(r["t"])), np.zeros(len(r["t"]))
        for i, (t, z) in enumerate(zip(r["utc"], r["alt"])):
            out_n[i], out_e[i], _ = wx(t, z)
        return out_n, out_e
    tl = lambda f, r: (W[f]["wn"], W[f]["we"])  # noqa: E731
    pf = {}
    for name, fn in (("ground_speed", zero), ("meteo", met), ("tilt", tl)):
        pf[name], _, _ = power_fit(T, AUTO, fn)
    # 비행별 바람 비교 지표
    dv = [math.hypot(x["tilt"]["wn"] - x["meteo"]["wn"], x["tilt"]["we"] - x["meteo"]["we"]) for x in rows]
    out = dict(source=dict(meteo="Open-Meteo historical forecast best_match 15 min, 10 m (+ERA5 hourly 10·100 m 참고)",
                           point=[35.02, 128.39], z0=Z0),
               tilt_model=tilt, flights=rows, vector_diff_mean=float(np.mean(dv)), power_fit=pf)
    json.dump(out, open(os.path.join(RES, "wind_x650_1127.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"자세 모형 RMSE {tilt['rmse']:.3f} m/s²  k1 {tilt['k1']:.3f} k2 {tilt['k2']:.4f}  오프셋 {tilt['bias_x']:.3f}, {tilt['bias_y']:.3f}")
    for x in rows:
        print(f"{x['flight']} {x['kst']} {x['alt']:5.1f} m | 자세 {x['tilt']['speed']:.1f} m/s ({x['tilt']['from_deg']:3d}°) ±{x['tilt']['sd']:.2f}"
              f" | 기상 {x['meteo']['speed']:.1f} m/s ({x['meteo']['from_deg']:3d}°) 돌풍10m {x['meteo']['gust10']:.1f}")
    print(f"벡터 차 평균 {out['vector_diff_mean']:.2f} m/s")
    for k, v in pf.items():
        print(f"전력 ~ 대기속도 [{k:12s}] R² {v['r2']:.3f}  RMSE {v['rmse']:.0f} W  n {v['n']}  va {v['va'][0]:.1f}–{v['va'][1]:.1f}")
    fig(T, out, wx, W)


def fig(T, S, wx, W):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": ["Malgun Gothic", "DejaVu Sans"], "axes.unicode_minus": False,
                         "axes.spines.top": False, "axes.spines.right": False})
    fg, ax = plt.subplots(1, 3, figsize=(14, 4.4), dpi=140)
    # (1) 바람 시계열: 기상 10 m vs 자세 추정
    hf = json.load(open(os.path.join(WX, "goseong_20261127_hf.json"), encoding="utf-8"))
    m = hf["minutely_15"]
    hh = [int(s[11:13]) + int(s[14:16]) / 60 for s in m["time"]]
    ax[0].plot(hh, m["wind_speed_10m_best_match"], color="#1B6CA8", label="기상 10 m 풍속")
    ax[0].plot(hh, m["wind_gusts_10m_best_match"], color="#1B6CA8", ls=":", label="기상 10 m 돌풍")
    for x in S["flights"]:
        h = int(x["kst"][:2]) + int(x["kst"][3:]) / 60
        ax[0].errorbar(h, x["tilt"]["speed"], yerr=x["tilt"]["sd"], fmt="o", color="#C62828", ms=4, capsize=2)
        ax[0].plot(h, x["meteo"]["speed"], "s", mfc="none", color="#1B6CA8", ms=5)
    ax[0].plot([], [], "o", color="#C62828", label="자세로 추정 (비행 고도)")
    ax[0].plot([], [], "s", mfc="none", color="#1B6CA8", label="기상 → 비행 고도 (로그 법칙)")
    ax[0].set_xlim(9.5, 16)
    ax[0].set_xlabel("시각 (KST)")
    ax[0].set_ylabel("풍속 [m/s]")
    ax[0].legend(fontsize=7)
    ax[0].set_title("11/27 고성 바람: 기상 자료 vs 기체 자세", fontsize=9)
    # (2) 풍향 벡터
    for x in S["flights"]:
        for key, col in (("tilt", "#C62828"), ("meteo", "#1B6CA8")):
            ax[1].arrow(0, 0, x[key]["we"], x[key]["wn"], color=col, width=0.03, head_width=0.18, alpha=0.75, length_includes_head=True)
        ax[1].text(x["tilt"]["we"], x["tilt"]["wn"], x["flight"], fontsize=6)
    ax[1].set_aspect("equal")
    ax[1].axhline(0, color="#ccc", lw=0.5)
    ax[1].axvline(0, color="#ccc", lw=0.5)
    ax[1].set_xlabel("동쪽 성분 [m/s]")
    ax[1].set_ylabel("북쪽 성분 [m/s]")
    ax[1].set_title("바람이 불어 가는 방향 (빨강: 자세, 파랑: 기상)", fontsize=9)
    # (3) 전력 vs 대지속도 / 대기속도(자세 바람)
    for f in AUTO:
        r = T[f]
        mk = steady_mask(r, need_motion=True)
        P = (r["volt"] * r["curr"])[mk]
        vg = np.hypot(r["vn"], r["ve"])[mk]
        va = np.hypot(r["vn"] - W[f]["wn"], r["ve"] - W[f]["we"])[mk]
        ax[2].scatter(vg, P, s=5, color="#BDBDBD")
        ax[2].scatter(va, P, s=5, color="#1B6CA8")
    pf = S["power_fit"]
    v = np.linspace(0, 12, 50)
    c = pf["tilt"]["coef"]
    ax[2].plot(v, c[0] + c[1] * v + c[2] * v * v, color="#1B6CA8")
    ax[2].scatter([], [], s=8, color="#BDBDBD", label=f"대지속도 (R² {pf['ground_speed']['r2']:.2f})")
    ax[2].scatter([], [], s=8, color="#1B6CA8", label=f"대기속도, 자세 바람 (R² {pf['tilt']['r2']:.2f})")
    ax[2].set_xlabel("속도 [m/s]")
    ax[2].set_ylabel("전력 [W]")
    ax[2].legend(fontsize=7)
    ax[2].set_title(f"정상 순항 전력 (기상 바람 R² {pf['meteo']['r2']:.2f})", fontsize=9)
    fg.tight_layout()
    p = os.path.join(RES, "figures", "F42_wind_x650_1127.png")
    fg.savefig(p)
    print("그림", os.path.abspath(p))


if __name__ == "__main__":
    main()
