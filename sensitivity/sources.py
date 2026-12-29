"""대리변수·타깃 시계열 수집. 전부 무료·무키 소스. 하루 1회 CSV 캐시.

  fred   : https://fred.stlouisfed.org/graph/fredgraph.csv?id=...
  fdr    : FinanceDataReader (KRX 코드, 지수 KS11/KQ11/US500/IXIC, USD/KRW)
  yf     : yfinance (^SOX, ETF, 선물, BTC)
  epu    : policyuncertainty.com 일별 미국 EPU
  gpr    : matteoiacoviello.com 일별 GPR (xls → xlrd 필요)
  gdelt  : GDELT DOC 2.0 timelinevol — 전세계 뉴스 중 해당 주제 기사 비율(%). 5초/요청 제한
"""
from __future__ import annotations

import io
import logging
import re
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

log = logging.getLogger("sources")
UA = {"User-Agent": "Mozilla/5.0 (Toss_AutoTrade sensitivity monitor)"}
_last_gdelt = 0.0


def _cache_path(cache_dir: Path, key: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", key)[:80]
    return cache_dir / f"{safe}.csv"


def _read_cache(p: Path, max_age_days: int = 1) -> pd.Series | None:
    if not p.exists():
        return None
    head = p.read_text("utf-8", errors="ignore")[:40]
    m = re.match(r"# (\d{4}-\d{2}-\d{2})", head)
    if not m or (date.today() - date.fromisoformat(m.group(1))).days > max_age_days - 1:
        return None
    s = pd.read_csv(p, comment="#", index_col=0, parse_dates=True).iloc[:, 0]
    return s


def _write_cache(p: Path, s: pd.Series):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as fh:
        fh.write(f"# {date.today().isoformat()}\n")
        s.to_csv(fh, header=["value"])


def _finish(s: pd.Series, name: str) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").dropna()
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.name = name
    return s


# ----------------------------------------------------------------- fetchers
def fetch_fred(series_id: str, start: str) -> pd.Series:
    r = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}", headers=UA, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    s = pd.Series(df.iloc[:, 1].values, index=pd.to_datetime(df.iloc[:, 0]))
    return _finish(s[s.index >= start], series_id)


def fetch_fdr(symbol: str, start: str) -> pd.Series:
    import FinanceDataReader as fdr

    df = fdr.DataReader(symbol, start)
    col = "Adj Close" if "Adj Close" in df.columns else "Close"
    return _finish(df[col], symbol)


def fetch_yf(symbol: str, start: str) -> pd.Series:
    import yfinance as yf

    df = yf.download(symbol, start=start, progress=False, auto_adjust=True)
    if df is None or df.empty:
        raise ValueError(f"{symbol}: yfinance 데이터 없음")
    close = df["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    return _finish(close, symbol)


def fetch_epu(column: str, start: str) -> pd.Series:
    r = requests.get("https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv", headers=UA, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    idx = pd.to_datetime(dict(year=df["year"], month=df["month"], day=df["day"]), errors="coerce")
    s = pd.Series(df[column].values, index=idx)
    return _finish(s[s.index >= start], "epu")


def fetch_gpr(column: str, start: str) -> pd.Series:
    r = requests.get("https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls", headers=UA, timeout=30)
    r.raise_for_status()
    df = pd.read_excel(io.BytesIO(r.content))
    idx = pd.to_datetime(df["DAY"].astype(int).astype(str), format="%Y%m%d", errors="coerce")
    s = pd.Series(df[column].values, index=idx)
    return _finish(s[s.index >= start], "gpr")


def fetch_gdelt(query: str, start: str, end: str | None = None) -> pd.Series:
    """GDELT timelinevol (일별 '해당 주제 기사 비율 %'). timespan 파라미터는 불안정해서 startdatetime/enddatetime 사용.
    호출 간격 10초, 429 는 20초 백오프로 1회만 재시도 (GDELT 는 IP 단위 일일 예산이 있어 막히면 다음 날 캐시 누적으로 채움)."""
    global _last_gdelt
    end = end or date.today().isoformat()
    sd = pd.Timestamp(start).strftime("%Y%m%d") + "000000"
    ed = pd.Timestamp(end).strftime("%Y%m%d") + "235959"
    for attempt in range(2):
        wait = 10.0 - (time.monotonic() - _last_gdelt)
        if wait > 0:
            time.sleep(wait)
        r = requests.get(
            "https://api.gdeltproject.org/api/v2/doc/doc",
            params={"query": query, "mode": "timelinevol", "startdatetime": sd, "enddatetime": ed, "format": "json"},
            headers=UA, timeout=40,
        )
        _last_gdelt = time.monotonic()
        if r.status_code == 429:
            log.warning("GDELT 429 (%s), %ds 대기", query[:30], 20 * (attempt + 1))
            time.sleep(20 * (attempt + 1))
            continue
        r.raise_for_status()
        try:
            j = r.json()
        except ValueError:
            time.sleep(20)
            continue
        data = j.get("timeline", [{}])[0].get("data", [])
        if not data:
            raise ValueError(f"GDELT 빈 응답: {query}")
        s = pd.Series([float(d["value"]) for d in data], index=pd.to_datetime([d["date"][:8] for d in data], format="%Y%m%d"))
        return _finish(s, "gdelt")
    raise RuntimeError(f"GDELT 실패: {query}")


def fetch_alpaca_news(symbol: str, start: str) -> pd.Series:
    """Alpaca News(Benzinga) 심볼별 일별 기사 건수. GDELT 와 달리 IP 예산·429 가 거의 없고 증분 캐시(data_cache/news/volume_*.csv).
    catalog 예: {id: news_spy, name: 뉴스량 SPY, group: 미국증시, source: alpaca_news, key: SPY, transform: level}"""
    import sys
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from toss_trade.news import fetch_news_volume, load_env
    load_env()
    return _finish(fetch_news_volume(symbol, start), "alpaca_news")


FETCHERS = {"fred": fetch_fred, "fdr": fetch_fdr, "yf": fetch_yf, "epu": fetch_epu, "gpr": fetch_gpr, "gdelt": fetch_gdelt,
            "alpaca_news": fetch_alpaca_news}


def load_series(source: str, key: str, start: str, cache_dir: Path, name: str | None = None) -> pd.Series:
    p = _cache_path(cache_dir, f"{source}_{key}")
    s = _read_cache(p)
    if s is None:
        if source == "gdelt":
            s = _load_gdelt_incremental(key, start, p)
        else:
            s = FETCHERS[source](key, start)
            _write_cache(p, s)
    s = s[s.index >= start]
    s.name = name or key
    return s


def _load_gdelt_incremental(query: str, start: str, p: Path) -> pd.Series:
    """GDELT 는 한 번에 12개월까지만 안정적이라, 캐시를 누적하며 마지막 날짜 이후만 증분 수집한다."""
    old = None
    if p.exists():
        try:
            old = pd.read_csv(p, comment="#", index_col=0, parse_dates=True).iloc[:, 0]
            old = _finish(old, "gdelt")
        except Exception:  # noqa: BLE001
            old = None
    if old is not None and len(old) > 30:
        fetch_from = (old.index[-1] - pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    else:
        fetch_from = max(pd.Timestamp(start), pd.Timestamp(date.today()) - pd.Timedelta(days=364)).strftime("%Y-%m-%d")
    new = fetch_gdelt(query, fetch_from)
    s = pd.concat([old, new]) if old is not None else new
    s = _finish(s, "gdelt")
    _write_cache(p, s)
    return s
