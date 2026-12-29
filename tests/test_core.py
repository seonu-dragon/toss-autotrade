"""네트워크 없이 도는 단위 테스트: python -m pytest tests -q"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from toss_trade.backtest import CostModel, run_backtest, summarize  # noqa: E402
from toss_trade.indicators import momentum_score  # noqa: E402
from toss_trade.portfolio import kr_tick_size, limit_price, plan_orders  # noqa: E402
from toss_trade.strategies import KRETFDualMomentum, USTrendVol  # noqa: E402


def synth_prices(n=900, seed=0, drifts=None, vols=None, cols=("A", "B", "C", "CASH")):
    rng = np.random.default_rng(seed)
    drifts = drifts or {"A": 0.0008, "B": 0.0002, "C": -0.0005, "CASH": 0.0001}
    vols = vols or {"A": 0.015, "B": 0.012, "C": 0.02, "CASH": 0.001}
    idx = pd.bdate_range("2019-01-01", periods=n)
    data = {c: 100 * np.cumprod(1 + rng.normal(drifts[c], vols[c], n)) for c in cols}
    return pd.DataFrame(data, index=idx)


def test_momentum_score_no_lookahead():
    px = synth_prices()
    s = momentum_score(px, [63, 126])
    # 마지막 행 점수는 마지막 행까지의 데이터로만 결정: 뒤를 잘라도 같은 값
    assert np.isclose(s.iloc[-10]["A"], momentum_score(px.iloc[:-9], [63, 126]).iloc[-1]["A"])
    assert s.iloc[:126].isna().all().all()


def test_target_weights_sum_and_cash():
    px = synth_prices()
    strat = USTrendVol.from_config({"universe": ["A", "B", "C"], "cash": "CASH", "lookbacks": [63, 126], "sma_filter": 100})
    w = strat.target_weights(px)
    assert abs(sum(w.values()) - 1.0) < 1e-9
    assert all(v >= 0 for v in w.values())
    assert "CASH" in w
    # 하락 추세 자산 C 는 절대 모멘텀 필터에 걸려 제외
    assert w.get("C", 0.0) == 0.0


def test_target_weights_warmup_returns_cash():
    px = synth_prices(n=50)
    strat = KRETFDualMomentum.from_config({"universe": ["A", "B"], "cash": "CASH"})
    assert strat.target_weights(px) == {"CASH": 1.0}


def test_vol_target_reduces_exposure():
    px = synth_prices(vols={"A": 0.03, "B": 0.03, "C": 0.03, "CASH": 0.001})
    hi = USTrendVol.from_config({"universe": ["A", "B"], "cash": "CASH", "lookbacks": [63], "sma_filter": 0, "target_vol": 0.05})
    lo = USTrendVol.from_config({"universe": ["A", "B"], "cash": "CASH", "lookbacks": [63], "sma_filter": 0, "target_vol": 0.0})
    w_hi, w_lo = hi.target_weights(px), lo.target_weights(px)
    assert w_hi["CASH"] > w_lo["CASH"]


def test_backtest_runs_and_costs_reduce_return():
    px = synth_prices()
    strat = USTrendVol.from_config({"universe": ["A", "B", "C"], "cash": "CASH", "lookbacks": [63, 126], "sma_filter": 0, "rebalance_days": 21})
    free = run_backtest(px, strat, CostModel(0, 0, 0), start="2020-01-01", benchmark="A")
    paid = run_backtest(px, strat, CostModel(0.001, 0.0005, 0), start="2020-01-01", benchmark="A")
    assert free.rebalances > 10 and free.trades >= 10
    assert paid.equity.iloc[-1] < free.equity.iloc[-1]
    m = paid.metrics
    for k in ("cagr", "sharpe", "mdd", "sharpe_ci95", "flags", "bench_cagr"):
        assert k in m
    assert (paid.weights.sum(axis=1) - 1).abs().max() < 1e-6


def test_summarize_flags_too_good():
    idx = pd.bdate_range("2020-01-01", periods=600)
    eq = pd.Series(np.cumprod(1 + np.full(600, 0.004)), index=idx)
    m = summarize(eq, trades=50)
    assert any(f.startswith("too_good") for f in m["flags"])


def test_kr_tick_size_table():
    assert kr_tick_size(1500) == 1 and kr_tick_size(3000) == 5 and kr_tick_size(15000) == 10
    assert kr_tick_size(30000) == 50 and kr_tick_size(150000) == 100 and kr_tick_size(300000) == 500 and kr_tick_size(700000) == 1000
    assert kr_tick_size(123456, is_etf=True) == 5
    assert limit_price(10000, "BUY", "KR", 0.002, True) == 10020
    assert limit_price(10000, "SELL", "KR", 0.002, True) == 9980
    assert limit_price(100.004, "BUY", "US", 0.0, False) == 100.01


def test_plan_orders_sells_first_and_respects_budget():
    targets = {"A": 0.5, "B": 0.5, "CASH": 0.0}
    holdings = {"CASH": 100.0, "C": 10.0}
    prices = {"A": 50.0, "B": 25.0, "C": 10.0, "CASH": 10.0}
    orders, summary = plan_orders(targets, holdings, prices, cash=0.0, market="US", order_type="MARKET", min_trade_value=5)
    sides = [o.side for o in orders]
    assert sides[: sides.count("SELL")] == ["SELL"] * sides.count("SELL")  # 매도가 앞
    assert {o.symbol for o in orders if o.side == "SELL"} == {"CASH", "C"}
    buy_value = sum(o.est_value for o in orders if o.side == "BUY")
    sell_value = sum(o.est_value for o in orders if o.side == "SELL")
    assert buy_value <= sell_value * 0.995 + 1e-9
    assert summary["nav"] == pytest.approx(1100.0)


def test_plan_orders_skips_small_trades():
    orders, _ = plan_orders({"A": 0.5, "CASH": 0.5}, {"A": 10, "CASH": 50}, {"A": 100.0, "CASH": 10.0}, cash=0.0, market="US", min_trade_value=1000)
    assert orders == []


def test_plan_orders_cash_symbol_exempt_from_max_weight():
    orders, _ = plan_orders({"A": 0.2, "CASH": 0.8}, {}, {"A": 100.0, "CASH": 10.0}, cash=10000.0, market="KR",
                            order_type="MARKET", max_weight=0.6, cash_symbol="CASH")
    qty = {o.symbol: o.quantity for o in orders}
    # 0.8*10000/10 = 800, 0.2*10000/100 = 20. 예산 안전계수 0.995 로 소폭 축소될 수 있음
    assert 795 <= qty["CASH"] <= 800
    assert 19 <= qty["A"] <= 20
