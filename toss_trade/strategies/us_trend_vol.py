"""미국 시장: 추세추종(듀얼 모멘텀) + 200일선 필터 + 변동성 목표.

근거 (docs/03_kr_vs_us_strategy.md):
- 미국은 시계열 모멘텀·200일선 필터·변동성 스케일링이 여러 독립 레포에서 일관되게 최대낙폭을 줄였다.
- 사용자 스캐너 5년 워크포워드에서도 미국 20일 구간의 저변동성·52주고점 근접이 기저율을 이겼다(KR 은 전부 미통과).
- 거래비용이 낮고(거래세 0), 금액 단위 시장가 주문이 가능해 월 1회 리밸런싱 마찰이 작다.

기본 유니버스: SPY(미국 대형), QQQ(나스닥100), GLD(금), TLT(장기채) / 현금: BIL(초단기 국채)
"""
from __future__ import annotations

from .base import MomentumConfig, MomentumStrategy

DEFAULTS = {
    "universe": ["SPY", "QQQ", "GLD", "TLT"],
    "cash": "BIL",
    "lookbacks": [63, 126, 252],
    "top_n": 2,
    "sma_filter": 200,
    "target_vol": 0.12,
    "vol_window": 20,
    "max_exposure": 1.0,
    "rebalance_days": 21,
}


class USTrendVol(MomentumStrategy):
    name = "us_trend_vol"
    market = "US"

    @classmethod
    def from_config(cls, d: dict | None = None) -> "USTrendVol":
        merged = {**DEFAULTS, **(d or {})}
        return cls(MomentumConfig.from_dict(merged))
