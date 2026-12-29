"""과거 조건부 반응: "이 변수가 이렇게 움직였을 때 주가는 어땠나".

  - 버킷 표: 요인 일별 충격 z 를 5구간(≤−1σ, −1~−0.3, −0.3~0.3, 0.3~1, ≥1σ)으로 나눠
    당일·5일·21일 후 타깃 수익률 평균·중앙값·승률·표본수.
  - 이벤트 스터디: |z| ≥ 2 인 날(큰 충격) 이후 0~20일 평균 누적 경로.
  - 국면 비교: 최근 1년 vs 전체 이력의 버킷 반응 차이 (민감도가 구조적으로 변했는지).
룩어헤드 없음: 미래 수익률은 '표'에만 쓰이고 신호로 쓰이지 않는다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BUCKETS = [(-np.inf, -1.0, "≤ −1σ"), (-1.0, -0.3, "−1σ ~ −0.3σ"), (-0.3, 0.3, "−0.3σ ~ +0.3σ"), (0.3, 1.0, "+0.3σ ~ +1σ"), (1.0, np.inf, "≥ +1σ")]


def forward_returns(price: pd.Series, horizons=(1, 5, 21)) -> pd.DataFrame:
    out = {}
    for h in horizons:
        out[f"fwd_{h}d"] = price.shift(-h) / price - 1.0
    out["same_day"] = price.pct_change()
    return pd.DataFrame(out)


def conditional_table(z: pd.Series, price: pd.Series, since: str | None = None) -> pd.DataFrame:
    fwd = forward_returns(price)
    df = pd.concat([z.rename("z"), fwd], axis=1).dropna(subset=["z"])
    if since:
        df = df.loc[since:]
    rows = []
    for lo, hi, label in BUCKETS:
        sub = df[(df["z"] > lo) & (df["z"] <= hi)]
        if len(sub) < 5:
            rows.append({"bucket": label, "n": len(sub)})
            continue
        row = {"bucket": label, "n": len(sub)}
        for col, lab in (("same_day", "당일"), ("fwd_1d", "+1일"), ("fwd_5d", "+5일"), ("fwd_21d", "+21일")):
            v = sub[col].dropna()
            row[f"{lab}_avg"] = round(float(v.mean()) * 100, 2)
            row[f"{lab}_win"] = round(float((v > 0).mean()) * 100, 0)
        rows.append(row)
    return pd.DataFrame(rows)


def event_study(z: pd.Series, price: pd.Series, threshold: float = 2.0, horizon: int = 20) -> dict:
    """|z|≥threshold 날 이후 평균 누적 경로 (양의 충격/음의 충격 분리)."""
    ret = price.pct_change()
    out = {}
    for sign, label in ((1, "up"), (-1, "down")):
        days = z[(z * sign) >= threshold].index
        paths = []
        for d in days:
            if d not in ret.index:
                continue
            i = ret.index.get_loc(d)
            seg = ret.iloc[i: i + horizon + 1]
            if len(seg) < horizon + 1:
                continue
            paths.append((1 + seg).cumprod().values - 1)
        if paths:
            arr = np.array(paths)
            out[label] = {"n": len(paths), "mean_path": (arr.mean(axis=0) * 100).round(2).tolist(),
                          "end_win": round(float((arr[:, -1] > 0).mean()) * 100, 0)}
        else:
            out[label] = {"n": 0, "mean_path": [], "end_win": None}
    return out


def regime_shift(z: pd.Series, price: pd.Series) -> dict:
    """최근 1년 vs 전체: '≥+1σ' 와 '≤−1σ' 버킷의 당일 평균 반응 비교."""
    full = conditional_table(z, price)
    recent = conditional_table(z, price, since=(price.index[-1] - pd.DateOffset(years=1)).strftime("%Y-%m-%d"))
    def pick(t, b):
        r = t[t["bucket"] == b]
        return float(r["당일_avg"].iloc[0]) if len(r) and "당일_avg" in r and pd.notna(r["당일_avg"].iloc[0]) else float("nan")
    return {
        "up_full": pick(full, "≥ +1σ"), "up_recent": pick(recent, "≥ +1σ"),
        "down_full": pick(full, "≤ −1σ"), "down_recent": pick(recent, "≤ −1σ"),
    }
