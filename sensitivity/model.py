"""시장 민감도 모델.

핵심 정의
  - 요인 충격 z_f(t): 변환(diff/pct/logdiff/level→차분)한 값을 252일 롤링 표준편차로 나눈 것. 단위 = "1σ 충격".
  - 민감도 S_f(w, t): 창 w 에서 타깃 일수익률을 z_f 에 회귀한 기울기의 절대값.
        = "요인이 1σ 움직일 때 타깃이 평균 몇 % 움직였나". 부호는 따로 보관.
  - 설명력 R²_f(w, t): 같은 회귀의 R².
  - 추세: 21일 창 민감도를 매일 계산한 시계열의 최근 20일 기울기와, 60일 평균 대비 비율로 ▲/▼/─ 판정.
  - 귀속(attribution): 63일 창 릿지 다변량 회귀 → |β_i|·σ_i 비중 = "지난 3개월 움직임에서 각 요인의 몫".
  - 뉴스 주의도(attention): 뉴스량 z 와 |수익률| 의 상관 = "이 주제가 뉴스에 오를 때 변동이 커지는가".
전부 벡터 연산이고 룩어헤드 없음 (t 시점 값은 t 까지의 데이터만 사용).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

TRADING_DAYS = 252


# ----------------------------------------------------------------- 변환
def transform(s: pd.Series, how: str) -> pd.Series:
    s = s.astype(float)
    if how == "diff":
        return s.diff()
    if how == "pct":
        return s.pct_change()
    if how == "logdiff":
        return np.log(s).diff()
    if how == "level":
        # 뉴스량·지수: 7일 이동평균 대비 로그 변화 (계절성·주말 효과 완화)
        sm = s.rolling(7, min_periods=3).mean()
        return np.log(sm.clip(lower=1e-6)).diff()
    raise ValueError(how)


def standardize(x: pd.Series, window: int = TRADING_DAYS) -> pd.Series:
    sd = x.rolling(window, min_periods=max(40, window // 4)).std()
    return x / sd


def align_to_target(target_ret: pd.Series, factors: dict[str, pd.Series]) -> pd.DataFrame:
    """요인들을 타깃 거래일에 맞춘다. 비거래일 값은 다음 거래일로 누적되지 않고 ffill 된 레벨의 변화로 처리하기 위해
    '레벨' 단계에서 ffill 후 변환하는 대신, 여기서는 이미 변환된 일변화를 거래일 기준으로 합산한다."""
    idx = target_ret.index
    out = {}
    for k, s in factors.items():
        # 해당 거래일 이전(직전 거래일 이후) 발생한 변화 합산 → 주말·휴일 뉴스도 다음 거래일에 반영
        grp = pd.Series(idx, index=idx).reindex(s.index.union(idx)).bfill()
        summed = s.groupby(grp.reindex(s.index)).sum(min_count=1)
        out[k] = summed.reindex(idx)
    return pd.DataFrame(out, index=idx)


# ----------------------------------------------------------------- 롤링 회귀
def rolling_beta(y: pd.Series, x: pd.Series, window: int) -> tuple[pd.Series, pd.Series]:
    """단변량 롤링 회귀. 반환: (beta, R²). x 는 z 단위라 beta = '1σ 당 타깃 %'."""
    mp = max(5, int(window * 0.7))
    cov = y.rolling(window, min_periods=mp).cov(x)
    var = x.rolling(window, min_periods=mp).var()
    beta = cov / var
    corr = y.rolling(window, min_periods=mp).corr(x)
    return beta, corr ** 2


def ewm_beta(y: pd.Series, x: pd.Series, halflife: int) -> pd.Series:
    cov = y.ewm(halflife=halflife, min_periods=halflife * 2).cov(x)
    var = x.ewm(halflife=halflife, min_periods=halflife * 2).var()
    return cov / var


def trend_label(series: pd.Series, lookback: int = 20, base: int = 60) -> tuple[str, float]:
    """민감도 시계열의 추세. 최근 lookback 기울기(연 단위 아님, 일당 변화)와 base 평균 대비 비율."""
    s = series.dropna()
    if len(s) < base + lookback:
        return "─", 0.0
    recent = s.iloc[-lookback:]
    x = np.arange(len(recent))
    slope = float(np.polyfit(x, recent.values, 1)[0])
    ratio = float(recent.mean() / max(s.iloc[-base - lookback:-lookback].mean(), 1e-9))
    if ratio > 1.25 and slope > 0:
        return "▲", ratio
    if ratio < 0.8 and slope < 0:
        return "▼", ratio
    return "─", ratio


def ridge_attribution(y: pd.Series, X: pd.DataFrame, window: int, alpha: float = 1.0) -> tuple[pd.Series, float]:
    """63일 창 릿지 회귀 → 각 요인의 |β|·σ 비중(%)과 전체 R²."""
    df = pd.concat([y, X], axis=1).dropna().iloc[-window:]
    if len(df) < window * 0.6 or X.shape[1] == 0:
        return pd.Series(dtype=float), float("nan")
    yy = df.iloc[:, 0].values - df.iloc[:, 0].values.mean()
    XX = df.iloc[:, 1:].values
    XX = XX - XX.mean(axis=0)
    sd = XX.std(axis=0)
    sd[sd == 0] = 1.0
    XX = XX / sd
    n, k = XX.shape
    beta = np.linalg.solve(XX.T @ XX + alpha * np.eye(k), XX.T @ yy)
    resid = yy - XX @ beta
    r2 = float(1 - resid.var() / max(yy.var(), 1e-12))
    share = np.abs(beta)
    share = share / max(share.sum(), 1e-12) * 100
    return pd.Series(share, index=df.columns[1:]), r2


# ----------------------------------------------------------------- 결과 컨테이너
@dataclass
class FactorSensitivity:
    id: str
    name: str
    group: str
    sign_recent: int
    sens_recent: float      # 10일 창 |β| (% per 1σ)
    sens_month: float       # 21일
    sens_quarter: float     # 63일
    sens_year: float        # 252일
    r2_month: float
    trend: str
    trend_ratio: float
    pct_rank: float         # 현재 21일 민감도가 자기 이력에서 몇 분위인지 (0~1)
    last_z: float           # 요인의 최근 5일 누적 충격 (σ)
    attribution_share: float = float("nan")
    attention_corr: float = float("nan")  # 뉴스량 z 와 |수익률| 상관 (뉴스 요인만)
    history: pd.Series = field(default_factory=pd.Series, repr=False)  # 21일 민감도 시계열


def compute_sensitivities(target_ret: pd.Series, Z: pd.DataFrame, meta: dict[str, dict], windows: dict) -> list[FactorSensitivity]:
    out = []
    w_r, w_m, w_q, w_y = windows["recent"], windows["month"], windows["quarter"], windows["history"]
    abs_ret = target_ret.abs()
    for fid in Z.columns:
        x = Z[fid]
        if x.dropna().shape[0] < w_q:
            continue
        b_r, _ = rolling_beta(target_ret, x, w_r)
        b_m, r2_m = rolling_beta(target_ret, x, w_m)
        b_q, _ = rolling_beta(target_ret, x, w_q)
        b_y, _ = rolling_beta(target_ret, x, w_y)
        sens_m = b_m.abs()
        hist = sens_m.dropna()
        if hist.empty:
            continue
        cur = float(hist.iloc[-1])
        pct_rank = float((hist < cur).mean())
        tr, ratio = trend_label(sens_m)
        att = float(abs_ret.rolling(w_q).corr(x.abs()).iloc[-1]) if fid.startswith("news_") or fid in ("epu", "gpr") else float("nan")
        out.append(FactorSensitivity(
            id=fid, name=meta[fid]["name"], group=meta[fid]["group"],
            sign_recent=int(np.sign(b_m.iloc[-1])) if pd.notna(b_m.iloc[-1]) else 0,
            sens_recent=float(abs(b_r.iloc[-1])) * 100 if pd.notna(b_r.iloc[-1]) else float("nan"),
            sens_month=cur * 100, sens_quarter=float(abs(b_q.iloc[-1])) * 100, sens_year=float(abs(b_y.iloc[-1])) * 100,
            r2_month=float(r2_m.iloc[-1]) if pd.notna(r2_m.iloc[-1]) else float("nan"),
            trend=tr, trend_ratio=ratio, pct_rank=pct_rank,
            last_z=float(x.iloc[-5:].sum()) if x.iloc[-5:].notna().any() else float("nan"),
            attention_corr=att, history=sens_m * 100,
        ))
    return out
