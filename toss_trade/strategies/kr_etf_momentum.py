"""국내 시장: ETF 단위 듀얼 모멘텀 (개별 종목 모멘텀 미사용) + 42 거래일 리밸런싱 + 변동성 목표.

근거 (docs/03_kr_vs_us_strategy.md):
- 국내는 개별 종목 횡단면 모멘텀이 약하고 단기 반전이 강하다는 실증이 반복된다. 사용자 8팩터 검증도 KR 전부 미통과.
- 반면 ETF(지수) 단위 절대 모멘텀 + 현금(국고채) 대피는 사용자 AUTO_BUY_SELL 에서
  2018~2026 lag1·슬리피지 포함 Sharpe 1.50 / MDD −19% (벤치 0.94 / −38%), PBO 0.06 으로 검증됐다.
- 리밸런싱 21일→42일이 결정타였다(휩쏘 제거). SMA 필터는 기본 OFF (검증 설정과 동일).
- 거래세: 국내 ETF 는 증권거래세 면제 → 비용은 수수료+슬리피지만.

기본 유니버스: 069500 KODEX 200, 229200 KODEX 코스닥150, 360750 TIGER 미국S&P500,
              133690 TIGER 미국나스닥100, 132030 KODEX 골드선물(H) / 현금: 114260 KODEX 국고채3년
"""
from __future__ import annotations

from .base import MomentumConfig, MomentumStrategy

DEFAULTS = {
    "universe": ["069500", "229200", "360750", "133690", "132030"],
    "cash": "114260",
    "lookbacks": [126],
    "top_n": 2,
    "sma_filter": 0,
    "target_vol": 0.10,
    "vol_window": 20,
    "max_exposure": 1.0,
    "rebalance_days": 42,
}

KR_NAMES = {
    "069500": "KODEX 200", "229200": "KODEX 코스닥150", "360750": "TIGER 미국S&P500",
    "133690": "TIGER 미국나스닥100", "132030": "KODEX 골드선물(H)", "114260": "KODEX 국고채3년",
    "411060": "ACE KRX금현물", "305080": "TIGER 미국채10년선물", "390390": "KODEX 미국나스닥100선물(H)",
}


class KRETFDualMomentum(MomentumStrategy):
    name = "kr_etf_dual_momentum"
    market = "KR"

    @classmethod
    def from_config(cls, d: dict | None = None) -> "KRETFDualMomentum":
        merged = {**DEFAULTS, **(d or {})}
        return cls(MomentumConfig.from_dict(merged))

    def apply_flow_tilt(self, weights: dict[str, float], foreigner_net_20d: dict[str, float], factor: float = 0.5) -> dict[str, float]:
        """(선택, 기본 미사용) 외국인 20일 순매수가 음수인 위험자산 비중을 factor 배로 줄이고 현금으로 보낸다.
        국내 외국인 수급의 단기 선행성은 문헌이 갈리므로 백테스트로 검증 전에는 켜지 말 것."""
        out = dict(weights)
        moved = 0.0
        for s, w in weights.items():
            if s == self.cfg.cash:
                continue
            if foreigner_net_20d.get(s, 0.0) < 0:
                out[s] = w * factor
                moved += w - out[s]
        out[self.cfg.cash] = out.get(self.cfg.cash, 0.0) + moved
        return out
