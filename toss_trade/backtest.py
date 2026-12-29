"""백테스트 엔진 + 성과 지표 + 과적합 자가진단.

설계 원칙 (조사에서 반복 확인된 실패 원인을 막기 위함):
  - 신호는 t 종가로 계산, 체결은 t+lag 종가 (기본 lag=1). 룩어헤드 없음.
  - 비용: 편도 수수료 + 슬리피지 (+ 매도세). 회전율 기준 부과.
  - 현금 심볼도 실제 ETF 가격으로 수익률 반영 (무위험 0% 가정 안 함).
  - 지표는 qsx-strategy-score 기준(이력 ≥2년, 거래 ≥10, Sharpe>5·CAGR>100% 는 결함 의심,
    시간순 70/30 후반 감쇠) 을 플래그로 같이 출력한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .indicators import TRADING_DAYS, drawdown


@dataclass
class CostModel:
    commission: float = 0.00015  # 편도 수수료율
    slippage: float = 0.0005     # 편도 슬리피지 (5bp)
    sell_tax: float = 0.0        # 매도 시 세금 (국내 개별주식 0.15%, ETF 0)

    def rate(self, side: str) -> float:
        return self.commission + self.slippage + (self.sell_tax if side == "SELL" else 0.0)


@dataclass
class BacktestResult:
    equity: pd.Series
    weights: pd.DataFrame
    trades: int
    rebalances: int
    turnover: float
    cost_paid: float
    benchmark: pd.Series | None = None
    metrics: dict = field(default_factory=dict)


def run_backtest(
    closes: pd.DataFrame,
    strategy,
    cost: CostModel | None = None,
    start: str | None = None,
    end: str | None = None,
    lag: int = 1,
    benchmark: str | None = None,
) -> BacktestResult:
    cost = cost or CostModel()
    px = closes.reindex(columns=strategy.symbols).copy()
    if start:
        # 워밍업만큼 앞 데이터를 포함해서 자르되, 성과 집계는 start 이후
        first_idx = px.index.searchsorted(pd.Timestamp(start))
        px = px.iloc[max(0, first_idx - strategy.warmup - 5):]
    if end:
        px = px.loc[:end]
    rets = px.pct_change().fillna(0.0)
    dates = px.index
    n = len(dates)
    syms = list(px.columns)
    cash = strategy.cfg.cash

    values = pd.Series(0.0, index=syms)
    values[cash] = 1.0
    equity = np.empty(n)
    w_hist = np.zeros((n, len(syms)))
    pending: dict[str, float] | None = None
    pending_day = -1
    trades = rebalances = 0
    turnover = cost_paid = 0.0
    start_ts = pd.Timestamp(start) if start else dates[0]
    next_rebalance = None

    for i, t in enumerate(dates):
        # 1) 보유분 가격 반영 (결측 종목은 수익률 0)
        values = values * (1.0 + rets.iloc[i].values)
        total = float(values.sum())

        # 2) 예약된 리밸런싱 체결 (lag 일 뒤 종가)
        if pending is not None and i >= pending_day:
            target = pd.Series({s: pending.get(s, 0.0) * total for s in syms})
            diff = target - values
            traded = float(diff.abs().sum())
            if traded > 1e-12:
                c = sum(abs(d) * cost.rate("SELL" if d < 0 else "BUY") for d in diff.values)
                total -= c
                cost_paid += c
                turnover += traded / max(total, 1e-12)
                trades += int((diff.abs() > 1e-9).sum())
                values = pd.Series({s: pending.get(s, 0.0) * total for s in syms})
            pending = None

        equity[i] = float(values.sum())
        w_hist[i] = values.values / max(equity[i], 1e-12)

        # 3) 신호 계산 (리밸런싱 날짜)
        if t < start_ts or i + 1 < strategy.warmup:
            continue
        if next_rebalance is None or i >= next_rebalance:
            hist = px.iloc[: i + 1]
            tw = strategy.target_weights(hist)
            pending, pending_day = tw, i + lag
            next_rebalance = i + strategy.rebalance_days
            rebalances += 1

    eq = pd.Series(equity, index=dates)
    eq = eq.loc[start_ts:]
    eq = eq / eq.iloc[0]
    weights = pd.DataFrame(w_hist, index=dates, columns=syms).loc[start_ts:]
    bench = None
    if benchmark and benchmark in closes.columns:
        b = closes[benchmark].loc[eq.index[0]: eq.index[-1]].dropna()
        bench = b / b.iloc[0]
    res = BacktestResult(eq, weights, trades, rebalances, turnover, cost_paid, bench)
    res.metrics = summarize(eq, bench, trades=trades)
    return res


# ------------------------------------------------------------------ metrics
def _sharpe(r: pd.Series) -> float:
    sd = r.std()
    return float(r.mean() / sd * np.sqrt(TRADING_DAYS)) if sd > 0 else 0.0


def summarize(equity: pd.Series, benchmark: pd.Series | None = None, trades: int = 0) -> dict:
    r = equity.pct_change().dropna()
    years = max((equity.index[-1] - equity.index[0]).days / 365.25, 1e-9)
    cagr = float(equity.iloc[-1] ** (1 / years) - 1)
    vol = float(r.std() * np.sqrt(TRADING_DAYS))
    dd = drawdown(equity)
    mdd = float(dd.min())
    monthly = equity.resample("ME").last().pct_change().dropna()
    down = r[r < 0].std()
    m = {
        "years": round(years, 2),
        "total_return": round(float(equity.iloc[-1] - 1), 4),
        "cagr": round(cagr, 4),
        "vol": round(vol, 4),
        "sharpe": round(_sharpe(r), 3),
        "sortino": round(float(r.mean() / down * np.sqrt(TRADING_DAYS)) if down and down > 0 else 0.0, 3),
        "mdd": round(mdd, 4),
        "calmar": round(cagr / abs(mdd), 3) if mdd < 0 else None,
        "worst_month": round(float(monthly.min()), 4) if len(monthly) else None,
        "positive_months": round(float((monthly > 0).mean()), 3) if len(monthly) else None,
        "trades": trades,
    }
    if benchmark is not None and len(benchmark) > 1:
        bm = summarize(benchmark)
        m["bench_cagr"], m["bench_sharpe"], m["bench_mdd"] = bm["cagr"], bm["sharpe"], bm["mdd"]
        m["excess_cagr"] = round(cagr - bm["cagr"], 4)
    m["sharpe_ci95"] = bootstrap_sharpe_ci(r)
    m["flags"] = sanity_flags(m, r)
    return m


def bootstrap_sharpe_ci(r: pd.Series, n_iter: int = 300, block: int = 21, seed: int = 7) -> list[float]:
    """블록 부트스트랩 Sharpe 95% 신뢰구간. 구간이 0 을 포함하면 '우위 입증 안 됨'."""
    rng = np.random.default_rng(seed)
    x = r.values
    n = len(x)
    if n < block * 4:
        return [float("nan"), float("nan")]
    n_blocks = int(np.ceil(n / block))
    out = np.empty(n_iter)
    for k in range(n_iter):
        starts = rng.integers(0, n - block + 1, size=n_blocks)
        sample = np.concatenate([x[s: s + block] for s in starts])[:n]
        sd = sample.std()
        out[k] = sample.mean() / sd * np.sqrt(TRADING_DAYS) if sd > 0 else 0.0
    return [round(float(np.percentile(out, 2.5)), 3), round(float(np.percentile(out, 97.5)), 3)]


def sanity_flags(m: dict, r: pd.Series) -> list[str]:
    """qsx-strategy-score 식 자가진단. 플래그가 있으면 결과를 믿기 전에 원인을 찾을 것."""
    flags = []
    if m["years"] < 2:
        flags.append("short_history(<2y)")
    if m["trades"] < 10:
        flags.append("few_trades(<10)")
    if m["sharpe"] > 5 or m["cagr"] > 1.0:
        flags.append("too_good(sharpe>5 or cagr>100%)")
    if m.get("positive_months") and m["positive_months"] > 0.9 and m["mdd"] > -0.03:
        flags.append("too_smooth(pos_months>90% & mdd<3%)")
    if r.autocorr(1) > 0.30:
        flags.append("autocorr>0.3(smoothed?)")
    k = int(len(r) * 0.7)
    if k > 60 and len(r) - k > 60:
        early, late = _sharpe(r.iloc[:k]), _sharpe(r.iloc[k:])
        if late < 0 and early - late > 1.0:
            flags.append(f"late_decay(early={early:.2f}, late={late:.2f})")
    lo, hi = m.get("sharpe_ci95", [np.nan, np.nan])
    if np.isfinite(lo) and lo <= 0:
        flags.append("sharpe_ci_includes_0")
    return flags


# --------------------------------------------------------------- walk-forward
def walk_forward(
    closes: pd.DataFrame,
    strategy_cls,
    base_cfg: dict,
    grid: list[dict],
    cost: CostModel,
    start: str,
    train_years: int = 4,
    test_years: int = 1,
) -> dict:
    """확장창 워크포워드: 각 테스트 구간 직전까지의 데이터로 grid 중 Sharpe 최고 파라미터를 고르고
    그 파라미터로 테스트 구간을 돌린다. 이어 붙인 OOS 곡선이 '정직한' 성과다."""
    first = pd.Timestamp(start)
    last = closes.index[-1]
    segments = []
    test_start = first + pd.DateOffset(years=train_years)
    while test_start < last:
        test_end = min(test_start + pd.DateOffset(years=test_years) - pd.Timedelta(days=1), last)
        best, best_sh = None, -np.inf
        for g in grid:
            strat = strategy_cls.from_config({**base_cfg, **g})
            res = run_backtest(closes, strat, cost, start=start, end=(test_start - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
            if res.metrics["sharpe"] > best_sh:
                best, best_sh = g, res.metrics["sharpe"]
        strat = strategy_cls.from_config({**base_cfg, **best})
        res = run_backtest(closes, strat, cost, start=test_start.strftime("%Y-%m-%d"), end=test_end.strftime("%Y-%m-%d"))
        segments.append({"test_start": str(test_start.date()), "test_end": str(test_end.date()), "params": best,
                         "train_sharpe": round(best_sh, 3), "oos": res.equity})
        test_start = test_end + pd.Timedelta(days=1)
    if not segments:
        return {"segments": [], "oos_equity": None, "metrics": {}}
    pieces, level = [], 1.0
    for seg in segments:
        e = seg["oos"] * level
        pieces.append(e)
        level = float(e.iloc[-1])
    oos = pd.concat(pieces)
    oos = oos[~oos.index.duplicated(keep="last")]
    for seg in segments:
        seg["oos_return"] = round(float(seg["oos"].iloc[-1] - 1), 4)
        del seg["oos"]
    return {"segments": segments, "oos_equity": oos, "metrics": summarize(oos, trades=10 * len(segments))}
