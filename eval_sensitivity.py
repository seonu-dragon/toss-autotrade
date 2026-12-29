"""민감도 모니터의 '실제 성능' 평가 — 신호가 미래와 관련 있는지 룩어헤드 없이 검사.

  python eval_sensitivity.py --market kr|us

검사 항목 (전부 t 시점까지의 데이터로 만든 신호 vs t 이후 20 거래일 실현값)
  A. 민감도 급등 플래그(21일 민감도 이력 90분위↑ & 상승) 유무 → 이후 20일 실현변동성·|수익률|·수익률
  B. 민감도 지수(상위 5개 요인 21일 민감도 합) → 이후 20일 변동성과의 상관, 그리고 '최근 20일 변동성'만으로 설명한 뒤 남는 증분 설명력
  C. 5일 누적 충격 |z|≥2 요인 개수 → 이후 20일 변동성·수익률
  D. 조건부 반응 표의 표본외 안정성: 2023-01 이전 이력으로 만든 '≥+1σ / ≤−1σ 다음 5일 평균' 부호가 이후 기간에 유지되는 비율
  E. 뉴스·불확실성 지수(EPU, GPR) 급등 → 다음 날 |수익률|
결론 기준: 변동성(위험) 예측엔 쓸 수 있는가 / 방향 예측엔 쓸 수 없는가 를 숫자로.
"""
from __future__ import annotations

import argparse
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from sensitivity import model  # noqa: E402
from sensitivity.sources import load_series  # noqa: E402

CACHE = ROOT / "data_cache" / "sensitivity"
H = 20


def boot_ci(a: np.ndarray, b: np.ndarray, n=2000, seed=0):
    """평균 차이(a−b)의 95% 부트스트랩 CI."""
    rng = np.random.default_rng(seed)
    d = np.array([rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean() for _ in range(n)])
    return float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["kr", "us"], required=True)
    ap.add_argument("--years", type=int, default=7)
    args = ap.parse_args()
    cat = yaml.safe_load((ROOT / "sensitivity" / "catalog.yaml").read_text("utf-8"))
    w = cat["windows"]
    start = (date.today() - timedelta(days=365 * args.years)).isoformat()

    meta, raw = {}, {}
    for f in cat["factors"]:
        if f["source"] == "gdelt" or ("markets" in f and args.market not in f["markets"]):
            continue
        try:
            s = load_series(f["source"], str(f["key"]), start, CACHE, name=f["id"])
            if len(s.dropna()) > 300:
                raw[f["id"]], meta[f["id"]] = s, f
        except Exception:  # noqa: BLE001
            pass
    tg = cat["targets"][args.market][0]
    price = load_series(tg["source"], tg["id"], start, CACHE, name=tg["id"]).dropna()
    ret = price.pct_change().dropna()
    aligned = model.align_to_target(ret, {k: model.transform(s, meta[k]["transform"]) for k, s in raw.items()})
    Z = pd.DataFrame({c: model.standardize(aligned[c], w["history"]) for c in aligned.columns})
    y = ret.reindex(Z.index)
    print(f"{tg['name']}  {y.index[0].date()}~{y.index[-1].date()}  요인 {len(Z.columns)}개 (뉴스 제외)")

    # ---- 신호 (t 까지의 정보만)
    sens = {}
    for c in Z.columns:
        b, _ = model.rolling_beta(y, Z[c], w["month"])
        sens[c] = b.abs()
    S = pd.DataFrame(sens)
    rank = S.expanding(min_periods=120).rank(pct=True)                       # 확장창 분위 (t 까지)
    ma20 = S.rolling(20).mean()
    ma60_prev = S.rolling(60).mean().shift(20)
    rising = (ma20 / ma60_prev > 1.25)
    spike_cnt = ((rank >= 0.9) & rising).sum(axis=1)
    sens_idx = S.apply(lambda r: r.nlargest(5).sum(), axis=1)
    shock_cnt = (Z.rolling(5).sum().abs() >= 2).sum(axis=1)
    trailing_vol = y.rolling(20).std() * np.sqrt(252)

    # ---- 미래 실현값 (평가에만 사용)
    fwd_ret = price.shift(-H) / price - 1
    fwd_vol = y[::-1].rolling(H).std()[::-1].shift(-1) * np.sqrt(252)
    df = pd.DataFrame({"spike": spike_cnt, "sidx": sens_idx, "shock": shock_cnt, "tvol": trailing_vol,
                       "fret": fwd_ret.reindex(y.index), "fvol": fwd_vol, "fabs": fwd_ret.reindex(y.index).abs()}).dropna()
    df = df.iloc[::5]  # 주 1회 관측 (겹침 축소)
    n = len(df)
    print(f"평가 표본 {n}주 ({df.index[0].date()}~{df.index[-1].date()})\n")

    def compare(mask, label):
        a, b = df[mask], df[~mask]
        if len(a) < 15 or len(b) < 15:
            print(f"  {label}: 표본 부족 (신호 {len(a)}주)")
            return
        for col, nm in (("fvol", "이후20일 변동성"), ("fabs", "이후20일 |수익률|"), ("fret", "이후20일 수익률")):
            lo, hi = boot_ci(a[col].values, b[col].values)
            mark = "★" if (lo > 0 or hi < 0) else " "
            print(f"  {label:<26} {nm:<14} 신호시 {a[col].mean():+.3f} vs 없을때 {b[col].mean():+.3f}  차이CI[{lo:+.3f},{hi:+.3f}] {mark}  (신호 {len(a)}주)")

    print("A. 민감도 급등 플래그 ≥1개")
    compare(df["spike"] >= 1, "spike≥1")
    compare(df["spike"] >= 3, "spike≥3")
    print("\nC. 5일 누적충격 |z|≥2 요인 ≥2개")
    compare(df["shock"] >= 2, "shock≥2")

    print("\nB. 민감도 지수 vs 이후 20일 변동성")
    c1 = df["sidx"].corr(df["fvol"])
    c0 = df["tvol"].corr(df["fvol"])
    X = np.column_stack([np.ones(n), df["tvol"].values])
    beta = np.linalg.lstsq(X, df["fvol"].values, rcond=None)[0]
    resid = df["fvol"].values - X @ beta
    c_inc = np.corrcoef(df["sidx"].values, resid)[0, 1]
    X2 = np.column_stack([X, df["sidx"].values])
    r2_0 = 1 - resid.var() / df["fvol"].var()
    r2_1 = 1 - (df["fvol"].values - X2 @ np.linalg.lstsq(X2, df["fvol"].values, rcond=None)[0]).var() / df["fvol"].var()
    print(f"  상관(민감도지수, 이후변동성)={c1:+.2f}   상관(최근20일변동성, 이후변동성)={c0:+.2f}")
    print(f"  최근변동성으로 설명한 뒤 잔차와의 상관={c_inc:+.2f}   R² {r2_0:.2f} → {r2_1:.2f} (증분 {r2_1 - r2_0:+.3f})")
    print(f"  상관(민감도지수, 이후수익률)={df['sidx'].corr(df['fret']):+.2f}")

    print("\nD. 조건부 반응 표의 표본외 부호 유지율 (학습 ~2022-12 / 검증 2023-01~)")
    split = pd.Timestamp("2023-01-01")
    f5 = (price.shift(-5) / price - 1).reindex(y.index)
    agree, total, pnl = 0, 0, []
    for c in Z.columns:
        z = Z[c]
        for lo, hi in ((1.0, np.inf), (-np.inf, -1.0)):
            m = (z > lo) & (z <= hi)
            tr = f5[m & (y.index < split)].dropna()
            te = f5[m & (y.index >= split)].dropna()
            if len(tr) < 30 or len(te) < 15:
                continue
            total += 1
            same = np.sign(tr.mean()) == np.sign(te.mean())
            agree += int(same)
            pnl.append(np.sign(tr.mean()) * te.mean())   # 학습 부호대로 5일 보유했을 때 검증기간 평균
    print(f"  부호 유지 {agree}/{total} = {agree / max(total, 1):.0%} (동전던지기 50%)   학습부호대로 5일 보유 시 검증기간 평균 {np.mean(pnl) * 100:+.2f}%/회 (중앙값 {np.median(pnl) * 100:+.2f}%)")

    print("\nE. 불확실성 지수 급등(5일 z≥2) → 다음 날 |수익률|")
    for c in ("epu", "gpr"):
        if c not in Z:
            continue
        sig = Z[c].rolling(5).sum() >= 2
        nxt = y.shift(-1).abs()
        a, b = nxt[sig].dropna(), nxt[~sig].dropna()
        lo, hi = boot_ci(a.values, b.values)
        print(f"  {meta[c]['name']:<22} 급등 후 {a.mean() * 100:.2f}% vs 평소 {b.mean() * 100:.2f}%  차이CI[{lo * 100:+.2f},{hi * 100:+.2f}] {'★' if lo > 0 else ' '}  (n={len(a)})")


if __name__ == "__main__":
    main()
