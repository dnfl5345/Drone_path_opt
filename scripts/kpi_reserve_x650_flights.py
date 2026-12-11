"""E17-X650 실비행 점검: 11/27 고성 자동비행 9회에 현장 모드의 출발 판정 규칙을 적용했을 때 예비 20 % 를 지키는가.

판정 규칙 (dpo.field): 상한 소모 = 예측 × (1 + 여유), 출발 SoC − 상한 소모 ≥ 20 % 이면 출발.
가장 엄한 조건 (승인이 겨우 나는 출발 SoC = 20 % + 상한 소모) 에서 실제 소모를 빼 종료 SoC 를 구한다.
  종료 SoC = 20 % + (상한 소모 − 실제 소모)  →  실제 소모 ≤ 상한 소모 이면 성공.

예측은 리브-원-아웃 (그 비행을 빼고 맞춘 모델, results/field_x650_validation.json).
여유는 두 가지로 본다.
  adopted  현장 모드가 쓰는 +8 %  (이 9회 오차를 보고 정한 값이라 이 9회에 대해서는 낙관적인 점검)
  nested   그 비행을 뺀 나머지 8회의 가장 큰 과소 예측  (여유를 정할 때도 그 비행을 보지 않음)

사용: python scripts/kpi_reserve_x650_flights.py   → results/E17_x650_flights.json
"""
import json
import math
from pathlib import Path

RES = Path(__file__).resolve().parents[1] / "results"
CAP = 10000.0
RESERVE = 20.0
ADOPTED = 0.08


def wilson(k, n, z=1.96):
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [max(0.0, c - h), min(1.0, c + h)]


def main():
    F = json.loads((RES / "field_x650_validation.json").read_text(encoding="utf-8"))["flights"]
    err = [f["err_total_pct"] for f in F]
    rows = []
    for i, f in enumerate(F):
        nested = max(0.0, max(-err[j] for j in range(len(F)) if j != i)) / 100.0
        r = dict(file=f["file"], alt=f["alt"], speed=f["speed"], used_mah=f["total_mah"], pred_mah=f["total_mah_pred"])
        for name, m in (("adopted", ADOPTED), ("nested", nested)):
            bound = f["total_mah_pred"] * (1 + m)
            end = RESERVE + 100.0 * (bound - f["total_mah"]) / CAP
            r[name] = dict(margin=m, bound_mah=bound, s0=RESERVE + 100.0 * bound / CAP, end_pct=end, ok=end >= RESERVE - 1e-9)
        rows.append(r)
    out = dict(n=len(rows), reserve=RESERVE, capacity_mah=CAP, flights=rows)
    for name in ("adopted", "nested"):
        k = sum(r[name]["ok"] for r in rows)
        out[name] = dict(success=k, n=len(rows), rate=k / len(rows), ci=wilson(k, len(rows)),
                         end_min=min(r[name]["end_pct"] for r in rows))
    (RES / "E17_x650_flights.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for name in ("adopted", "nested"):
        o = out[name]
        print(f"{name:8s} {o['success']}/{o['n']}  ({100 * o['rate']:.1f} %, 95 % CI {100 * o['ci'][0]:.1f}–{100 * o['ci'][1]:.1f})"
              f"  최저 종료 SoC {o['end_min']:.2f} %")
    for r in rows:
        print(f"  {r['file']}  실측 {r['used_mah']:.0f}  예측 {r['pred_mah']:.0f} mAh  "
              f"종료 {r['adopted']['end_pct']:.2f} / {r['nested']['end_pct']:.2f} %")


if __name__ == "__main__":
    main()
