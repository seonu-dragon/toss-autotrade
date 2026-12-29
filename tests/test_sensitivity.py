"""민감도 모델 단위 테스트 (네트워크 없음)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sensitivity import anomalies, history, model  # noqa: E402


def make_data(n=700, beta=0.004, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2023-01-02", periods=n)
    f = pd.Series(rng.normal(0, 1.0, n), index=idx)            # 요인 충격 (이미 σ=1)
    y = beta * f + rng.normal(0, 0.006, n)                       # 타깃 수익률: 1σ 당 +0.4%
    return pd.Series(y, index=idx), f


def test_rolling_beta_recovers_true_sensitivity():
    y, f = make_data()
    z = model.standardize(f, 252)
    b, r2 = model.rolling_beta(y, z, 252)
    assert abs(b.dropna().iloc[-1] - 0.004) < 0.0012
    assert 0.1 < r2.dropna().iloc[-1] < 0.6


def test_no_lookahead_in_sensitivity():
    y, f = make_data()
    z = model.standardize(f, 252)
    b_full, _ = model.rolling_beta(y, z, 21)
    b_cut, _ = model.rolling_beta(y.iloc[:-30], z.iloc[:-30], 21)
    assert np.isclose(b_full.iloc[-31], b_cut.iloc[-1])


def test_trend_label_detects_rise():
    idx = pd.bdate_range("2024-01-01", periods=200)
    s = pd.Series(np.r_[np.full(160, 1.0), np.linspace(1.0, 2.0, 40)], index=idx)
    lab, ratio = model.trend_label(s)
    assert lab == "▲" and ratio > 1.25


def test_align_sums_weekend_changes_into_next_trading_day():
    idx = pd.bdate_range("2024-01-01", periods=10)
    ret = pd.Series(0.0, index=idx)
    daily = pd.Series(1.0, index=pd.date_range("2024-01-05", "2024-01-08"))  # 금·토·일·월
    out = model.align_to_target(ret, {"x": daily})
    assert out.loc["2024-01-05", "x"] == 1.0
    assert out.loc["2024-01-08", "x"] == 3.0   # 토·일·월 합산


def test_conditional_table_and_event_study_shapes():
    y, f = make_data()
    price = (1 + y).cumprod() * 100
    z = model.standardize(f, 252).dropna()
    tbl = history.conditional_table(z, price)
    assert list(tbl["bucket"]) == [b[2] for b in history.BUCKETS]
    assert tbl["n"].sum() > 300
    ev = history.event_study(z, price, threshold=2.0)
    assert "up" in ev and "down" in ev
    if ev["up"]["n"]:
        assert len(ev["up"]["mean_path"]) == 21


def test_target_flags_drawdown():
    idx = pd.bdate_range("2023-01-02", periods=400)
    p = pd.Series(np.r_[np.linspace(100, 200, 300), np.linspace(200, 150, 100)], index=idx)
    fl = anomalies.target_flags("T", p)
    assert any("52주 고점" in f.message for f in fl)
