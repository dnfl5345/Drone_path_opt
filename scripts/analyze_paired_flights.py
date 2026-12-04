"""실증 짝 비교 비행 분석 (설계서 8장) – 기록표(xlsx)를 읽어 Q1 짝 차이, Q2 예측 오차 를 계산한다.

    python scripts/analyze_paired_flights.py <기록표.xlsx> [--out results/E18_field_pairs.json]

입력: '비행' 시트, 1행 key, 2행 설명, 3행 예시(무시), 4행부터 자료. energy_wh 는 비행 기록에서 계산해 채운 값
      (비어 있으면 SoC 차이 × 배터리 에너지 99 Wh 로 대신하고 그 사실을 출력에 적는다 – 1 % 단위라 거칠다).
      pred_wh 열이 있으면 Q2 MAPE 를 계산한다 (KETI 가 계획을 다시 돌려 채움).
출력: 짝마다 (C−A)/A, 평균·95 % 신뢰구간(짝 t), Wilcoxon 부호순위 p, 다음 시험에 필요한 짝 수.
note 에 '개입'·'중단' 이 있는 비행이 든 짝은 따로 세고 본 분석에서 뺀다.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

BATTERY_WH = 99.0      # M4T 배터리


def read_sheet(path: Path):
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True)["비행"]
    keys = [c.value for c in ws[1]]
    rows = []
    for r in ws.iter_rows(min_row=4, values_only=True):
        d = dict(zip(keys, r))
        if not d.get("date") or not d.get("test"):
            continue
        rows.append(d)
    return rows


def flight_energy(d):
    """한 줄의 에너지 [Wh]와 출처."""
    if d.get("energy_wh") not in (None, ""):
        return float(d["energy_wh"]), "log"
    if d.get("soc_start") not in (None, "") and d.get("soc_end") not in (None, ""):
        return (float(d["soc_start"]) - float(d["soc_end"])) / 100.0 * BATTERY_WH, "soc"
    return None, None


def paired(rows):
    """짝마다 (A)·(C) 의 왕복 에너지 (가는 편 + 오는 편)."""
    acc = defaultdict(lambda: defaultdict(float))
    src, bad, legs = set(), set(), defaultdict(lambda: defaultdict(set))
    for d in rows:
        if str(d["test"]).upper() != "B":
            continue
        key = (str(d["date"])[:10], int(d["pair"]), int(d.get("payload_g") or 0))
        e, s = flight_energy(d)
        if e is None:
            bad.add(key)
            continue
        m = str(d["method"]).upper()
        acc[key][m] += e
        legs[key][m].add(str(d.get("leg") or "all"))
        src.add(s)
        note = str(d.get("note") or "")
        if any(w in note for w in ("개입", "중단", "abort")):
            bad.add(key)
    out = []
    for key, v in sorted(acc.items()):
        if "A" not in v or "C" not in v or key in bad:
            continue
        if legs[key]["A"] != legs[key]["C"]:          # 두 방식이 같은 구간을 다 날았을 때만
            continue
        out.append(dict(date=key[0], pair=key[1], payload_g=key[2], e_A=v["A"], e_C=v["C"], diff_pct=(v["C"] / v["A"] - 1) * 100))
    return out, sorted(src), sorted(str(k) for k in bad)


def stats(diffs):
    import numpy as np
    from scipy import stats as st
    x = np.asarray(diffs, float)
    n = len(x)
    if n < 2:
        return dict(n=n)
    m, s = float(x.mean()), float(x.std(ddof=1))
    t = float(st.t.ppf(0.975, n - 1))
    half = t * s / math.sqrt(n)
    w = st.wilcoxon(x) if n >= 6 and np.any(x != 0) else None
    return dict(n=n, mean=m, sd=s, ci=[m - half, m + half], t_p=float(st.ttest_1samp(x, 0.0).pvalue),
                wilcoxon_p=None if w is None else float(w.pvalue), wins_C=int((x < 0).sum()),
                n_needed_for_half_equal_mean=None if m == 0 else int(math.ceil((t * s / abs(m)) ** 2)))


def mape(rows):
    errs = []
    for d in rows:
        e, s = flight_energy(d)
        if e and s == "log" and d.get("pred_wh") not in (None, ""):
            errs.append(abs(float(d["pred_wh"]) - e) / e * 100)
    return dict(n=len(errs), mape=sum(errs) / len(errs) if errs else None)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("sheet")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    rows = read_sheet(Path(a.sheet))
    pairs, src, bad = paired(rows)
    res = dict(n_rows=len(rows), energy_source=src, excluded_pairs=bad, pairs=pairs,
               all=stats([p["diff_pct"] for p in pairs]), q2=mape(rows))
    for pl in sorted({p["payload_g"] for p in pairs}):
        res[f"payload_{pl}g"] = stats([p["diff_pct"] for p in pairs if p["payload_g"] == pl])
    if "soc" in src:
        res["warning"] = "일부 에너지가 비행 기록이 아닌 SoC 차이(1 % 단위)로 계산됨 – 논문에는 비행 기록 값만 쓸 것"
    s = res["all"]
    print(f"짝 {s.get('n', 0)}개 (제외 {len(bad)}), 에너지 출처 {src}")
    if s.get("n", 0) >= 2:
        print(f"(C−A)/A 평균 {s['mean']:+.2f} % (95 % 신뢰구간 {s['ci'][0]:+.2f}, {s['ci'][1]:+.2f}), sd {s['sd']:.2f} %, "
              f"t 검정 p={s['t_p']:.3g}, Wilcoxon p={s['wilcoxon_p']}, C 가 작은 짝 {s['wins_C']}/{s['n']}, "
              f"신뢰구간 반폭을 평균만큼으로 하려면 짝 {s['n_needed_for_half_equal_mean']}개")
    if res["q2"]["n"]:
        print(f"Q2 예측 오차 MAPE {res['q2']['mape']:.1f} % ({res['q2']['n']}비행)")
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print("저장:", a.out)
    return res


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
