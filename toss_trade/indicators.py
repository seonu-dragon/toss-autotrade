"""전략에서 쓰는 지표. 전부 벡터 연산, 룩어헤드 없음 (t 시점 값은 t 까지의 종가만 사용)."""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def sma(px: pd.DataFrame | pd.Series, n: int):
    return px.rolling(n, min_periods=n).mean()


def total_return(px: pd.DataFrame | pd.Series, n: int):
    return px / px.shift(n) - 1.0


def momentum_score(px: pd.DataFrame, lookbacks=(63, 126, 252)) -> pd.DataFrame:
    """복수 룩백 수익률의 단순 평균. 한 룩백이라도 결측이면 NaN (상장 초기 종목 자동 제외)."""
    parts = [total_return(px, n) for n in lookbacks]
    return sum(parts) / len(parts)


def realized_vol(returns: pd.DataFrame | pd.Series, window: int = 20, ann: int = TRADING_DAYS):
    return returns.rolling(window, min_periods=window).std() * np.sqrt(ann)


def high_proximity(px: pd.DataFrame | pd.Series, n: int = 252):
    """52주 고점 대비 위치 (1.0 = 신고가). 사용자 스캐너 검증에서 US 20일 구간만 통과한 팩터."""
    return px / px.rolling(n, min_periods=n).max()


def drawdown(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1.0
