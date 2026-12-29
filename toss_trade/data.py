"""가격 데이터 로더.

- 백테스트: FinanceDataReader (KRX 종목코드·US 티커 모두 지원, 2010~). 심볼별 CSV 캐시(하루 1회 갱신).
- 라이브:  토스 캔들 API (일봉, 수정주가, 최대 200봉/페이지 → 페이지네이션).
둘 다 `DataFrame(index=날짜, columns=심볼)` 의 종가 프레임을 돌려준다.
"""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import pandas as pd

log = logging.getLogger("data")


def _fdr_close(symbol: str, start: str) -> pd.Series:
    import FinanceDataReader as fdr  # 지연 임포트 (라이브 모드에선 불필요)

    df = fdr.DataReader(symbol, start)
    if df is None or df.empty:
        raise ValueError(f"{symbol}: FDR 데이터 없음")
    col = "Adj Close" if "Adj Close" in df.columns else "Close"
    s = df[col].astype(float)
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    s.name = symbol
    return s[~s.index.duplicated(keep="last")]


def load_history_fdr(symbols: list[str], start: str = "2015-01-01", cache_dir: str | Path | None = None) -> pd.DataFrame:
    cache = Path(cache_dir) if cache_dir else None
    today = date.today().isoformat()
    series = []
    for sym in symbols:
        f = cache / f"{sym}_{start}.csv" if cache else None
        if f and f.exists() and f.read_text("utf-8", errors="ignore").startswith(f"# {today}"):
            s = pd.read_csv(f, comment="#", index_col=0, parse_dates=True).iloc[:, 0]
            s.name = sym
        else:
            s = _fdr_close(sym, start)
            if f:
                f.parent.mkdir(parents=True, exist_ok=True)
                with f.open("w", encoding="utf-8") as fh:
                    fh.write(f"# {today}\n")
                    s.to_csv(fh, header=["close"])
        series.append(s)
    df = pd.concat(series, axis=1).sort_index()
    return df.ffill(limit=5)  # 휴장일 어긋남 보정 (5일 이상 결측은 그대로 둬 상장 전 구간 보존)


def load_history_toss(client, symbols: list[str], n_bars: int = 320) -> pd.DataFrame:
    series = []
    for sym in symbols:
        candles = client.daily_candles(sym, n_bars=n_bars, adjusted=True)
        if not candles:
            log.warning("%s: 토스 캔들 없음", sym)
            continue
        idx = pd.to_datetime([c.timestamp for c in candles]).tz_localize(None).normalize()
        s = pd.Series([c.close for c in candles], index=idx, name=sym)
        series.append(s[~s.index.duplicated(keep="last")])
    if not series:
        raise RuntimeError("토스 캔들 데이터를 하나도 받지 못했습니다")
    return pd.concat(series, axis=1).sort_index().ffill(limit=5)
