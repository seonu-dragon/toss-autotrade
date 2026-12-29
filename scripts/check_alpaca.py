"""Alpaca Market Data 키 검증.

사용:
  python scripts/check_alpaca.py            # 프로젝트 또는 상위 폴더 .env 의 ALPACA_API_KEY / ALPACA_API_SECRET 사용

확인 항목: 계좌(paper) 인증, 최근 체결(iex), 일봉, 뉴스 API. 전부 무료 Basic 플랜 범위.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # Windows cp949 콘솔 깨짐 방지

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for p in (ROOT / ".env", ROOT.parent / ".env"):
        if not p.exists():
            continue
        for line in p.read_text("utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    env.update({k: v for k, v in os.environ.items() if k.startswith("ALPACA_")})
    return env


def get(url: str, headers: dict[str, str]) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main() -> int:
    env = load_env()
    key, sec = env.get("ALPACA_API_KEY", ""), env.get("ALPACA_API_SECRET", "")
    if not key or not sec:
        print("ALPACA_API_KEY / ALPACA_API_SECRET 가 .env 에 없습니다.")
        return 1
    h = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec, "Accept": "application/json"}
    checks = [
        ("paper 계좌 인증", "https://paper-api.alpaca.markets/v2/account"),
        ("최근 체결 (iex)", "https://data.alpaca.markets/v2/stocks/AAPL/trades/latest?feed=iex"),
        ("일봉 5개", "https://data.alpaca.markets/v2/stocks/bars?" + urllib.parse.urlencode(
            {"symbols": "SPY", "timeframe": "1Day", "limit": 5, "feed": "iex",
             "start": (date.today() - timedelta(days=14)).isoformat(), "sort": "desc"})),
        ("뉴스 3건", "https://data.alpaca.markets/v1beta1/news?" + urllib.parse.urlencode(
            {"symbols": "AAPL", "limit": 3})),
    ]
    ok = True
    for name, url in checks:
        status, body = get(url, h)
        flag = "OK " if status == 200 else "FAIL"
        ok &= status == 200
        snippet = body[:160].replace("\n", " ")
        if status == 200:
            try:
                d = json.loads(body)
                if "account_number" in d:
                    snippet = f"account={d['account_number']} status={d.get('status')} cash={d.get('cash')}"
                elif "news" in d:
                    snippet = " | ".join(n.get("headline", "")[:50] for n in d["news"])
                elif "bars" in d:
                    bars = d["bars"].get("SPY", [])
                    snippet = f"{len(bars)} bars, last={bars[-1]['t'][:10] if bars else '-'} close={bars[-1]['c'] if bars else '-'}"
                elif "trade" in d:
                    snippet = f"price={d['trade'].get('p')} at {d['trade'].get('t')}"
            except Exception:
                pass
        print(f"[{flag}] {name}: {status} {snippet}")
    print("\n결과:", "모두 통과" if ok else "실패 항목 있음 (401=키 오류, 403=플랜/권한, 429=한도)")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
