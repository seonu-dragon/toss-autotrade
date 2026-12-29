"""뉴스 API 클라이언트: Alpaca News (Benzinga 공급, Alpaca 키) + Benzinga 직접 API (BENZINGA_API_KEY).

Alpaca REST : GET https://data.alpaca.markets/v1beta1/news
              params symbols, start, end (RFC3339), limit(<=50), sort(desc|asc), include_content, exclude_contentless, page_token
              헤더 APCA-API-KEY-ID / APCA-API-SECRET-KEY. 무료 Basic 플랜 포함, 분당 200회.
Alpaca WS   : wss://stream.data.alpaca.markets/v1beta1/news
              {"action":"auth","key":..,"secret":..} → {"action":"subscribe","news":["*"]} (또는 심볼 목록)
Benzinga    : GET https://api.benzinga.com/api/v2/news?token=..&tickers=..&dateFrom=..&dateTo=..&pageSize=100&page=n
              같은 기사 풀(Benzinga)이지만 channels·tags 필드가 더 있고, 플랜에 따라 캘린더(실적·등급) API 도 열린다.

원칙: 뉴스는 매매 신호가 아니라 관측·회피 필터다 (docs/07). 여기서는 수집·정규화·일별 건수까지만 담당한다.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
import requests

log = logging.getLogger("news")
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE = ROOT / "data_cache" / "news"
KST = timezone(timedelta(hours=9))

ALPACA_NEWS_URL = "https://data.alpaca.markets/v1beta1/news"
ALPACA_NEWS_WS = "wss://stream.data.alpaca.markets/v1beta1/news"
BENZINGA_NEWS_URL = "https://api.benzinga.com/api/v2/news"


# ----------------------------------------------------------------- 정규화
@dataclass
class Article:
    id: str
    ts: datetime                      # UTC aware
    headline: str
    source: str                       # "alpaca" | "benzinga"
    symbols: list[str] = field(default_factory=list)
    summary: str = ""
    url: str = ""
    author: str = ""
    channels: list[str] = field(default_factory=list)

    @property
    def ts_kst(self) -> datetime:
        return self.ts.astimezone(KST)

    @property
    def day(self) -> date:
        """일별 집계 기준일 = 미국 동부 기준이 아닌 UTC 날짜 (단순·재현 가능)."""
        return self.ts.date()

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["ts"] = self.ts.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Article":
        d = dict(d)
        d["ts"] = datetime.fromisoformat(d["ts"])
        if d["ts"].tzinfo is None:
            d["ts"] = d["ts"].replace(tzinfo=timezone.utc)
        return cls(**d)


def _parse_ts(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        # Benzinga: "Thu, 10 Sep 2026 05:58:26 -0400"
        dt = datetime.strptime(s, "%a, %d %b %Y %H:%M:%S %z")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_alpaca(item: dict) -> Article:
    return Article(
        id=f"alpaca:{item['id']}",
        ts=_parse_ts(item.get("created_at") or item.get("updated_at")),
        headline=(item.get("headline") or "").strip(),
        source="alpaca",
        symbols=[str(s).upper() for s in item.get("symbols") or []],
        summary=(item.get("summary") or "").strip(),
        url=item.get("url") or "",
        author=item.get("author") or "",
    )


def normalize_benzinga(item: dict) -> Article:
    stocks = item.get("stocks") or []
    return Article(
        id=f"benzinga:{item['id']}",
        ts=_parse_ts(item.get("created") or item.get("updated")),
        headline=(item.get("title") or "").strip(),
        source="benzinga",
        symbols=[str(s.get("name") if isinstance(s, dict) else s).upper() for s in stocks],
        summary=(item.get("teaser") or "").strip(),
        url=item.get("url") or "",
        author=item.get("author") or "",
        channels=[str(c.get("name") if isinstance(c, dict) else c) for c in item.get("channels") or []],
    )


def dedupe(articles: Iterable[Article]) -> list[Article]:
    """id 기준 중복 제거 + 시간순 정렬. 같은 기사가 Alpaca·Benzinga 양쪽에 있으면 headline+시각(분) 으로도 합친다."""
    seen: dict[str, Article] = {}
    for a in articles:
        key = a.id
        alt = (a.headline.lower(), a.ts.strftime("%Y%m%d%H%M"))
        if key in seen:
            continue
        if any((b.headline.lower(), b.ts.strftime("%Y%m%d%H%M")) == alt for b in seen.values()):
            continue
        seen[key] = a
    return sorted(seen.values(), key=lambda a: a.ts)


def daily_counts(articles: Iterable[Article], symbols: Iterable[str] | None = None) -> pd.DataFrame:
    """일별 × 심볼 기사 건수. symbols 가 None 이면 등장한 모든 심볼 + 'ALL'."""
    rows = []
    for a in articles:
        syms = a.symbols or ["(none)"]
        for s in syms:
            rows.append({"day": pd.Timestamp(a.day), "symbol": s})
        rows.append({"day": pd.Timestamp(a.day), "symbol": "ALL"})
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).groupby(["day", "symbol"]).size().unstack(fill_value=0).sort_index()
    if symbols:
        cols = ["ALL"] + [s.upper() for s in symbols]
        for c in cols:
            if c not in df.columns:
                df[c] = 0
        df = df[cols]
    return df


# ----------------------------------------------------------------- 디스크 캐시 (일별 JSONL, id 로 병합)
class NewsCache:
    def __init__(self, cache_dir: Path | str = DEFAULT_CACHE):
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, day: date) -> Path:
        return self.dir / f"news_{day.isoformat()}.jsonl"

    def load(self, start: date, end: date) -> list[Article]:
        out: list[Article] = []
        d = start
        while d <= end:
            p = self._path(d)
            if p.exists():
                for line in p.read_text("utf-8").splitlines():
                    if line.strip():
                        out.append(Article.from_dict(json.loads(line)))
            d += timedelta(days=1)
        return out

    def merge(self, articles: Iterable[Article]) -> int:
        """기사들을 날짜 파일에 병합. 새로 추가된 건수 반환."""
        by_day: dict[date, list[Article]] = {}
        for a in articles:
            by_day.setdefault(a.day, []).append(a)
        added = 0
        for day, items in by_day.items():
            existing = {a.id: a for a in self.load(day, day)}
            n0 = len(existing)
            for a in items:
                existing.setdefault(a.id, a)
            added += len(existing) - n0
            with self._path(day).open("w", encoding="utf-8") as fh:
                for a in sorted(existing.values(), key=lambda x: x.ts):
                    fh.write(json.dumps(a.to_dict(), ensure_ascii=False) + "\n")
        return added


# ----------------------------------------------------------------- Alpaca REST
def _default_get(url: str, params: dict, headers: dict) -> tuple[int, dict, dict]:
    r = requests.get(url, params=params, headers=headers, timeout=30)
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:300]}
    return r.status_code, dict(r.headers), body


class AlpacaNews:
    def __init__(self, key: str | None = None, secret: str | None = None, *, getter: Callable = _default_get):
        self.key = key or os.environ.get("ALPACA_API_KEY", "")
        self.secret = secret or os.environ.get("ALPACA_API_SECRET", "")
        if not self.key or not self.secret:
            raise ValueError("ALPACA_API_KEY / ALPACA_API_SECRET 가 필요합니다 (.env)")
        self._get = getter

    @property
    def headers(self) -> dict:
        return {"APCA-API-KEY-ID": self.key, "APCA-API-SECRET-KEY": self.secret, "Accept": "application/json"}

    def fetch(
        self,
        symbols: Iterable[str] | None = None,
        start: datetime | date | str | None = None,
        end: datetime | date | str | None = None,
        *,
        limit: int = 50,
        max_pages: int = 40,
        include_content: bool = False,
        sort: str = "desc",
    ) -> list[Article]:
        params: dict = {"limit": min(int(limit), 50), "sort": sort, "include_content": str(include_content).lower(),
                        "exclude_contentless": "false"}
        if symbols:
            params["symbols"] = ",".join(s.upper() for s in symbols)
        if start:
            params["start"] = _rfc3339(start)
        if end:
            params["end"] = _rfc3339(end)
        out: list[Article] = []
        token = None
        for _ in range(max_pages):
            if token:
                params["page_token"] = token
            body = self._request(params)
            items = body.get("news") or []
            out.extend(normalize_alpaca(i) for i in items)
            token = body.get("next_page_token")
            if not token or not items:
                break
        return dedupe(out)

    def _request(self, params: dict) -> dict:
        for attempt in range(4):
            status, hdrs, body = self._get(ALPACA_NEWS_URL, params, self.headers)
            if status == 200:
                return body
            if status == 429 and attempt < 3:
                wait = float(hdrs.get("Retry-After") or hdrs.get("retry-after") or 5)
                log.warning("Alpaca news 429, %.0fs 대기", wait)
                time.sleep(wait)
                continue
            raise RuntimeError(f"Alpaca news {status}: {str(body)[:200]}")
        raise RuntimeError("Alpaca news 재시도 초과")


def _rfc3339(v: datetime | date | str) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{v.isoformat()}T00:00:00Z"


# ----------------------------------------------------------------- Benzinga 직접
class BenzingaNews:
    def __init__(self, token: str | None = None, *, getter: Callable = _default_get):
        self.token = token or os.environ.get("BENZINGA_API_KEY", "")
        if not self.token:
            raise ValueError("BENZINGA_API_KEY 가 필요합니다 (.env)")
        self._get = getter

    def fetch(self, tickers: Iterable[str] | None = None, start: date | str | None = None, end: date | str | None = None,
              *, page_size: int = 100, max_pages: int = 20, channels: Iterable[str] | None = None) -> list[Article]:
        # 관찰(2026-09-10): dateFrom/dateTo 를 주면 0건이 돌아오고, tickers 필터도 심볼에 따라 0건(NVDA·SPY)이라
        # 날짜는 서버에 보내지 않고 최신순 페이지를 start 이전이 나올 때까지 받아 로컬에서 거른다.
        params: dict = {"token": self.token, "pageSize": min(int(page_size), 100), "displayOutput": "abstract"}
        if channels:
            params["channels"] = ",".join(channels)
        start_dt = _as_utc(start) if start else None
        end_dt = _as_utc(end, end_of_day=True) if end else None
        want = {t.upper() for t in tickers} if tickers else None
        if want:
            params["tickers"] = ",".join(sorted(want))
        out = self._pages(params, max_pages, stop_before=start_dt)
        if not out and want:
            params.pop("tickers", None)
            out = self._pages(params, max_pages, stop_before=start_dt)
        if want:
            out = [a for a in out if want & set(a.symbols)]
        if start_dt:
            out = [a for a in out if a.ts >= start_dt]
        if end_dt:
            out = [a for a in out if a.ts <= end_dt]
        return dedupe(out)

    def _pages(self, params: dict, max_pages: int, stop_before: datetime | None = None) -> list[Article]:
        out: list[Article] = []
        for page in range(max_pages):
            params["page"] = page
            status, hdrs, body = self._get(BENZINGA_NEWS_URL, params, {"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
            if status == 429:
                time.sleep(float(hdrs.get("Retry-After") or 5))
                continue
            if status != 200:
                raise RuntimeError(f"Benzinga {status}: {str(body)[:200]}")
            items = body if isinstance(body, list) else body.get("news") or []
            if not items:
                break
            batch = [normalize_benzinga(i) for i in items]
            out.extend(batch)
            if len(items) < params["pageSize"]:
                break
            if stop_before and min(a.ts for a in batch) < stop_before:
                break
        return out


def _as_utc(v: datetime | date | str, end_of_day: bool = False) -> datetime:
    if isinstance(v, str):
        v = datetime.fromisoformat(v) if len(v) > 10 else date.fromisoformat(v)
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    dt = datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    return dt + timedelta(days=1) - timedelta(microseconds=1) if end_of_day else dt


# ----------------------------------------------------------------- 편의 함수
def load_env():
    """프로젝트 .env → 상위 폴더 .env 순으로 로드 (run_rebalance.py 와 동일 규칙)."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT.parent / ".env")


def collect(symbols: Iterable[str] | None, days: int = 2, *, source: str = "alpaca",
            cache: NewsCache | None = None, client=None) -> list[Article]:
    """최근 N일 기사를 가져와 캐시에 병합하고, 캐시 포함 전체(기간 내)를 돌려준다."""
    cache = cache or NewsCache()
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    if source == "benzinga":
        client = client or BenzingaNews()
        fresh = client.fetch(symbols, start.date(), end.date())
    else:
        client = client or AlpacaNews()
        fresh = client.fetch(symbols, start, end)
    added = cache.merge(fresh)
    log.info("%s: %d건 수신, %d건 신규 캐시", source, len(fresh), added)
    allx = [a for a in cache.load(start.date(), end.date()) if a.source == source]
    if symbols:
        want = {s.upper() for s in symbols}
        allx = [a for a in allx if want & set(a.symbols)]
    return [a for a in dedupe(allx) if a.ts >= start]


def fetch_news_volume(symbol: str, start: str | date, *, cache_dir: Path | str = DEFAULT_CACHE, client=None) -> pd.Series:
    """심볼별 일별 기사 건수 시계열 (민감도 모니터 `alpaca_news` 소스용). volume_{symbol}.csv 에 증분 캐시.

    Alpaca 는 50건/페이지라 1년치 대형주(SPY 약 30건/일) 는 200페이지 ≈ 1분. 캐시 이후엔 마지막 날짜부터만 받는다."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = cache_dir / f"volume_{symbol.upper()}.csv"
    start_d = date.fromisoformat(str(start)[:10])
    old = None
    fetch_from = start_d
    if p.exists():
        old = pd.read_csv(p, index_col=0, parse_dates=True).iloc[:, 0]
        if len(old):
            fetch_from = max(start_d, (old.index.max() - pd.Timedelta(days=1)).date())
    client = client or AlpacaNews()
    arts = client.fetch([symbol], fetch_from, datetime.now(timezone.utc), max_pages=400)
    new = pd.Series([a.day for a in arts]).value_counts().sort_index() if arts else pd.Series(dtype=float)
    new.index = pd.to_datetime(new.index)
    if old is not None and len(old):
        # 캐시는 오늘까지 0 으로 채워져 있으므로 fetch_from 이후는 새 값으로 통째로 교체한다
        s = pd.concat([old[old.index < pd.Timestamp(fetch_from)], new])
        s = s[~s.index.duplicated(keep="last")].sort_index()
    else:
        s = new
    if len(s):
        full = pd.date_range(s.index.min(), pd.Timestamp(date.today()), freq="D")
        s = s.reindex(full, fill_value=0).astype(float)
    s.name = f"news_{symbol.upper()}"
    s.to_csv(p, header=["value"])
    return s[s.index >= pd.Timestamp(start_d)]


# ----------------------------------------------------------------- Alpaca 웹소켓 (실시간)
async def stream(on_article: Callable[[Article], None], symbols: Iterable[str] | None = None,
                 key: str | None = None, secret: str | None = None):
    """실시간 뉴스 스트림. symbols 가 None 이면 전체('*'). websockets 패키지 필요."""
    import websockets  # 지연 import: 배치 사용자는 없어도 됨

    key = key or os.environ.get("ALPACA_API_KEY", "")
    secret = secret or os.environ.get("ALPACA_API_SECRET", "")
    subs = [s.upper() for s in symbols] if symbols else ["*"]
    async with websockets.connect(ALPACA_NEWS_WS, max_size=2**22) as ws:
        await ws.send(json.dumps({"action": "auth", "key": key, "secret": secret}))
        await ws.send(json.dumps({"action": "subscribe", "news": subs}))
        async for raw in ws:
            for msg in json.loads(raw):
                t = msg.get("T")
                if t == "n":
                    on_article(normalize_alpaca(msg))
                elif t == "error":
                    raise RuntimeError(f"Alpaca WS error: {msg}")
                else:
                    log.info("WS: %s", msg)
