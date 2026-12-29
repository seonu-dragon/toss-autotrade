"""전략 공통 골격.

핵심 규칙 (docs/02, 03 의 결론을 코드로 옮긴 것):
  1. 절대 모멘텀: 자산 점수가 현금(단기채) 점수보다 높을 때만 보유 (Antonacci 듀얼 모멘텀)
  2. 상대 모멘텀: 통과한 자산 중 상위 top_n 을 동일가중
  3. (선택) 장기 이평 필터: 종가 > SMA(n) 인 자산만
  4. 변동성 목표: 선택 바스켓의 최근 실현변동성이 목표보다 높으면 노출을 비례 축소, 나머지는 현금
  5. 리밸런싱 주기 고정 (US 21 거래일, KR 42 거래일) — 주기를 짧게 하면 휩쏘로 성과가 깎이는 것이 실측됨
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..indicators import momentum_score, realized_vol, sma


@dataclass
class MomentumConfig:
    universe: list[str]
    cash: str
    lookbacks: list[int] = field(default_factory=lambda: [63, 126, 252])
    top_n: int = 2
    sma_filter: int = 0            # 0 이면 미사용
    target_vol: float = 0.12       # 연환산. 0 이면 변동성 목표 미사용
    vol_window: int = 20
    max_exposure: float = 1.0      # 레버리지 금지 (1.0 초과 불가)
    rebalance_days: int = 21
    min_history: int = 0           # 0 이면 max(lookbacks, sma_filter)+vol_window 자동

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MomentumConfig":
        keys = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in d.items() if k in keys})

    @property
    def warmup(self) -> int:
        if self.min_history:
            return self.min_history
        return max(max(self.lookbacks), self.sma_filter) + self.vol_window + 1


class MomentumStrategy:
    """듀얼 모멘텀 + 변동성 목표. 시장별 서브클래스는 기본값·설명만 다르다."""

    name = "momentum"
    market = "XX"

    def __init__(self, cfg: MomentumConfig):
        if cfg.max_exposure > 1.0:
            raise ValueError("max_exposure 는 1.0 이하 (레버리지 금지)")
        self.cfg = cfg

    # ------------------------------------------------------------------ api
    @property
    def symbols(self) -> list[str]:
        return list(dict.fromkeys(self.cfg.universe + [self.cfg.cash]))

    @property
    def rebalance_days(self) -> int:
        return self.cfg.rebalance_days

    @property
    def warmup(self) -> int:
        return self.cfg.warmup

    def target_weights(self, closes: pd.DataFrame) -> dict[str, float]:
        """closes: 결정 시점까지의 종가 (행=날짜, 열=심볼). 마지막 행이 결정일.
        반환: {symbol: weight}, 합계 ≤ 1. 현금 심볼 비중이 명시적으로 포함된다."""
        c = self.cfg
        px = closes.reindex(columns=self.symbols)
        if len(px) < c.warmup:
            return {c.cash: 1.0}

        score = momentum_score(px, c.lookbacks).iloc[-1]
        cash_score = score.get(c.cash, np.nan)
        hurdle = cash_score if pd.notna(cash_score) else 0.0

        eligible: list[str] = []
        last = px.iloc[-1]
        sma_last = sma(px, c.sma_filter).iloc[-1] if c.sma_filter else None
        for s in c.universe:
            sc = score.get(s, np.nan)
            if pd.isna(sc) or sc <= hurdle:
                continue
            if sma_last is not None and (pd.isna(sma_last[s]) or last[s] <= sma_last[s]):
                continue
            eligible.append(s)

        if not eligible:
            return {c.cash: 1.0}

        picks = sorted(eligible, key=lambda s: float(score[s]), reverse=True)[: c.top_n]
        w_each = 1.0 / c.top_n  # 통과 종목이 top_n 보다 적으면 나머지는 현금 (집중 금지)
        weights = {s: w_each for s in picks}

        scale = self._vol_scale(px[picks])
        weights = {s: w * scale for s, w in weights.items()}
        risk_total = sum(weights.values())
        weights[c.cash] = max(0.0, 1.0 - risk_total)
        return weights

    def _vol_scale(self, px: pd.DataFrame) -> float:
        c = self.cfg
        if not c.target_vol:
            return c.max_exposure
        rets = px.pct_change().iloc[-c.vol_window - 1:]
        basket = rets.mean(axis=1)  # 동일가중 바스켓
        vol = float(realized_vol(basket, c.vol_window).iloc[-1])
        if not np.isfinite(vol) or vol <= 0:
            return c.max_exposure
        return float(min(c.max_exposure, c.target_vol / vol))

    def describe(self) -> str:
        c = self.cfg
        return (
            f"{self.name} [{self.market}] universe={c.universe} cash={c.cash} lookbacks={c.lookbacks} "
            f"top_n={c.top_n} sma_filter={c.sma_filter} target_vol={c.target_vol} rebalance={c.rebalance_days}d"
        )
