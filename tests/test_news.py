"""뉴스 모듈 단위 테스트 (네트워크 없음): python -m pytest tests/test_news.py -q"""
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from toss_trade import news  # noqa: E402


def _alpaca_item(i, created="2026-09-10T05:58:26Z", syms=("AAPL",), head="h"):
    return {"id": i, "created_at": created, "headline": f"{head}{i}", "symbols": list(syms), "summary": "s", "url": f"u{i}", "author": "a"}


def test_normalize_alpaca_and_benzinga_same_shape():
    a = news.normalize_alpaca(_alpaca_item(1))
    b = news.normalize_benzinga({"id": 7, "created": "Thu, 10 Sep 2026 05:58:26 -0400", "title": "T",
                                 "stocks": [{"name": "aapl"}], "channels": [{"name": "Tech"}], "url": "x"})
    assert a.ts.tzinfo is not None and a.ts.utcoffset().total_seconds() == 0
    assert b.ts == datetime(2026, 9, 10, 9, 58, 26, tzinfo=timezone.utc)  # -0400 → UTC
    assert b.symbols == ["AAPL"] and b.channels == ["Tech"]
    assert a.ts_kst.hour == 14  # 05:58 UTC = 14:58 KST


def test_dedupe_by_id_and_headline_minute():
    x = news.normalize_alpaca(_alpaca_item(1, head="Same"))
    y = news.normalize_alpaca(_alpaca_item(1, head="Same"))
    z = news.normalize_benzinga({"id": 9, "created": "2026-09-10T05:58:40Z", "title": "Same1", "stocks": []})
    w = news.normalize_alpaca(_alpaca_item(2, created="2026-09-09T01:00:00Z"))
    out = news.dedupe([x, y, z, w])
    assert [a.id for a in out] == ["alpaca:2", "alpaca:1"]  # 시간순, 중복(같은 id·같은 헤드라인+분) 제거


def test_daily_counts_columns():
    arts = [news.normalize_alpaca(_alpaca_item(1, syms=("AAPL", "MSFT"))),
            news.normalize_alpaca(_alpaca_item(2, created="2026-09-09T12:00:00Z", syms=("AAPL",)))]
    df = news.daily_counts(arts, ["AAPL", "NVDA"])
    assert list(df.columns) == ["ALL", "AAPL", "NVDA"]
    assert df.loc[pd.Timestamp("2026-09-10"), "AAPL"] == 1 and df.loc[pd.Timestamp("2026-09-09"), "ALL"] == 1
    assert df["NVDA"].sum() == 0


def test_alpaca_pagination_and_429(monkeypatch):
    calls = []

    def fake_get(url, params, headers):
        calls.append(dict(params))
        assert headers["APCA-API-KEY-ID"] == "k"
        if len(calls) == 1:
            return 429, {"Retry-After": "0"}, {}
        if "page_token" not in params:
            return 200, {}, {"news": [_alpaca_item(1), _alpaca_item(2)], "next_page_token": "p2"}
        return 200, {}, {"news": [_alpaca_item(3)], "next_page_token": None}

    monkeypatch.setattr(news.time, "sleep", lambda s: None)
    c = news.AlpacaNews("k", "s", getter=fake_get)
    out = c.fetch(["aapl"], date(2026, 9, 9), limit=999)
    assert [a.id for a in out] == ["alpaca:1", "alpaca:2", "alpaca:3"]
    assert calls[1]["symbols"] == "AAPL" and calls[1]["limit"] == 50 and calls[1]["start"] == "2026-09-09T00:00:00Z"
    assert calls[-1]["page_token"] == "p2"


def test_cache_merge_idempotent(tmp_path):
    cache = news.NewsCache(tmp_path)
    arts = [news.normalize_alpaca(_alpaca_item(i)) for i in (1, 2)]
    assert cache.merge(arts) == 2
    assert cache.merge(arts + [news.normalize_alpaca(_alpaca_item(3))]) == 1
    loaded = cache.load(date(2026, 9, 10), date(2026, 9, 10))
    assert len(loaded) == 3 and loaded[0].ts.tzinfo is not None


def test_fetch_news_volume_incremental(tmp_path):
    class Fake:
        def __init__(self):
            self.calls = []

        def fetch(self, symbols, start, end, max_pages=1):
            self.calls.append(start)
            days = ["2026-09-01", "2026-09-01", "2026-09-03"] if len(self.calls) == 1 else ["2026-09-03", "2026-09-04"]
            return [news.normalize_alpaca(_alpaca_item(i, created=f"{d}T10:00:00Z", syms=tuple(symbols))) for i, d in enumerate(days)]

    f = Fake()
    s1 = news.fetch_news_volume("spy", "2026-09-01", cache_dir=tmp_path, client=f)
    assert s1[pd.Timestamp("2026-09-01")] == 2 and s1[pd.Timestamp("2026-09-02")] == 0 and s1[pd.Timestamp("2026-09-03")] == 1
    s2 = news.fetch_news_volume("spy", "2026-09-01", cache_dir=tmp_path, client=f)
    assert f.calls[1] >= date(2026, 9, 2)  # 두 번째는 캐시 마지막 날 근처부터만
    assert s2[pd.Timestamp("2026-09-01")] == 2 and s2[pd.Timestamp("2026-09-04")] == 1
    assert (tmp_path / "volume_SPY.csv").exists()
