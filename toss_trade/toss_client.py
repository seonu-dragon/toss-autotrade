"""토스증권 Open API REST 클라이언트.

스펙: https://openapi.tossinvest.com/openapi-docs/latest/openapi.json (v1.2.15, 2026-09 확인)
- 인증: OAuth2 client_credentials (application/x-www-form-urlencoded) → Bearer
  · client 당 유효 토큰 1개. 재발급하면 이전 토큰이 즉시 무효화되므로 파일 캐시로 재사용한다.
- 계좌·주문 API: `X-Tossinvest-Account: {accountSeq}` 헤더 필수
- 응답: 성공 `{"result": ...}` / 실패 `{"error": {"code","message","data"}}`
- Rate limit: 그룹별 초당 한도. 429 이면 Retry-After 만큼 대기 후 재시도.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import requests

log = logging.getLogger("toss")

BASE_URL = "https://openapi.tossinvest.com"

# overview.md 의 Rate Limits 표 (초당 허용 요청 수)
RATE_LIMITS = {
    "AUTH": 5, "ACCOUNT": 1, "ASSET": 5, "STOCK": 5, "STOCK_ALL": 1,
    "STOCK_TRADING_TREND": 10, "MARKET_INFO": 3, "MARKET_DATA": 15,
    "MARKET_DATA_CHART": 20, "RANKING": 5, "MARKET_INDICATOR_PRICE": 10,
    "MARKET_INDICATOR": 10, "MARKET_INDICATOR_CHART": 5, "ORDER": 10,
    "ORDER_HISTORY": 5, "ORDER_INFO": 6, "CONDITIONAL_ORDER": 5,
    "CONDITIONAL_ORDER_HISTORY": 10,
}


class TossApiError(Exception):
    def __init__(self, status: int, code: str, message: str, data: Any = None):
        super().__init__(f"[{status}] {code}: {message}")
        self.status, self.code, self.message, self.data = status, code, message, data


class _RateLimiter:
    """그룹별 최소 호출 간격을 지키는 단순 리미터 (서버 버킷보다 보수적)."""

    def __init__(self):
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, group: str):
        per_sec = RATE_LIMITS.get(group, 5)
        interval = 1.0 / per_sec
        with self._lock:
            now = time.monotonic()
            due = self._last.get(group, 0.0) + interval
            if due > now:
                time.sleep(due - now)
            self._last[group] = time.monotonic()


@dataclass
class Candle:
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class TossClient:
    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        account_seq: int | str | None = None,
        base_url: str = BASE_URL,
        token_cache: str | Path | None = None,
        timeout: float = 10.0,
    ):
        self.client_id = client_id or os.environ.get("TOSS_CLIENT_ID", "")
        self.client_secret = client_secret or os.environ.get("TOSS_CLIENT_SECRET", "")
        self.account_seq = account_seq or os.environ.get("TOSS_ACCOUNT_SEQ")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token_cache = Path(token_cache) if token_cache else None
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._sess = requests.Session()
        self._rl = _RateLimiter()
        if not self.client_id or not self.client_secret:
            raise ValueError("TOSS_CLIENT_ID / TOSS_CLIENT_SECRET 이 필요합니다 (.env 참조)")

    # ------------------------------------------------------------------ auth
    def _load_cached_token(self) -> bool:
        if not self.token_cache or not self.token_cache.exists():
            return False
        try:
            d = json.loads(self.token_cache.read_text("utf-8"))
            if d.get("client_id") == self.client_id and d.get("exp", 0) - 120 > time.time():
                self._token, self._token_exp = d["access_token"], d["exp"]
                return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def _issue_token(self) -> str:
        self._rl.wait("AUTH")
        r = self._sess.post(
            f"{self.base_url}/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=self.timeout,
        )
        if r.status_code != 200:
            raise TossApiError(r.status_code, "auth-failed", r.text[:300])
        d = r.json()
        self._token = d["access_token"]
        self._token_exp = time.time() + float(d.get("expires_in", 3600))
        if self.token_cache:
            self.token_cache.parent.mkdir(parents=True, exist_ok=True)
            self.token_cache.write_text(
                json.dumps({"client_id": self.client_id, "access_token": self._token, "exp": self._token_exp}),
                "utf-8",
            )
        log.info("토스 토큰 발급, 만료까지 %.0f분", (self._token_exp - time.time()) / 60)
        return self._token

    def token(self) -> str:
        if self._token and self._token_exp - 120 > time.time():
            return self._token
        if self._load_cached_token():
            return self._token  # type: ignore[return-value]
        return self._issue_token()

    # --------------------------------------------------------------- request
    def _request(
        self,
        method: str,
        path: str,
        group: str,
        params: dict | None = None,
        body: dict | None = None,
        account: bool = False,
        retries: int = 3,
    ) -> Any:
        headers = {"Authorization": f"Bearer {self.token()}", "Accept": "application/json"}
        if account:
            if not self.account_seq:
                raise ValueError("계좌 API 에는 account_seq (TOSS_ACCOUNT_SEQ) 가 필요합니다")
            headers["X-Tossinvest-Account"] = str(self.account_seq)
        url = f"{self.base_url}{path}"
        for attempt in range(retries + 1):
            self._rl.wait(group)
            r = self._sess.request(method, url, params=params, json=body, headers=headers, timeout=self.timeout)
            if r.status_code == 429 and attempt < retries:
                wait = float(r.headers.get("Retry-After", "1") or 1)
                log.warning("429 %s, %.1fs 대기", path, wait)
                time.sleep(wait)
                continue
            if r.status_code == 401 and attempt < retries:
                # 토큰 만료·무효화(다른 프로세스가 재발급) → 재발급 후 1회 재시도
                self._issue_token()
                headers["Authorization"] = f"Bearer {self._token}"
                continue
            try:
                payload = r.json()
            except ValueError:
                payload = {}
            if r.status_code >= 400:
                err = payload.get("error", {}) if isinstance(payload, dict) else {}
                raise TossApiError(r.status_code, err.get("code", "http-error"), err.get("message", r.text[:200]), err.get("data"))
            return payload.get("result", payload) if isinstance(payload, dict) else payload
        raise TossApiError(429, "rate-limit-exceeded", f"{path} 재시도 초과")

    # ----------------------------------------------------------- market data
    def prices(self, symbols: Iterable[str]) -> list[dict]:
        syms = list(symbols)
        out: list[dict] = []
        for i in range(0, len(syms), 200):
            out += self._request("GET", "/api/v1/prices", "MARKET_DATA", params={"symbols": ",".join(syms[i:i + 200])})
        return out

    def price_map(self, symbols: Iterable[str]) -> dict[str, float]:
        return {p["symbol"]: float(p["lastPrice"]) for p in self.prices(symbols) if p.get("lastPrice") is not None}

    def candles(self, symbol: str, interval: str = "1d", count: int = 200, before: str | None = None, adjusted: bool = True) -> dict:
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "count": min(count, 200), "adjusted": str(adjusted).lower()}
        if before:
            params["before"] = before
        return self._request("GET", "/api/v1/candles", "MARKET_DATA_CHART", params=params)

    def daily_candles(self, symbol: str, n_bars: int = 300, adjusted: bool = True) -> list[Candle]:
        """일봉 n_bars 개를 오래된 순으로 반환 (페이지네이션 before/nextBefore)."""
        out: list[Candle] = []
        before = None
        while len(out) < n_bars:
            res = self.candles(symbol, "1d", min(200, n_bars - len(out)), before, adjusted)
            rows = res.get("candles", [])
            if not rows:
                break
            out += [
                Candle(c["timestamp"], float(c["openPrice"]), float(c["highPrice"]), float(c["lowPrice"]), float(c["closePrice"]), float(c["volume"]))
                for c in rows
            ]
            before = res.get("nextBefore")
            if not before:
                break
        out.sort(key=lambda c: c.timestamp)
        return out

    def stocks(self, symbols: Iterable[str]) -> list[dict]:
        return self._request("GET", "/api/v1/stocks", "STOCK", params={"symbols": ",".join(symbols)})

    def stocks_all(self, market: str, security_type: str | None = None, status: str = "ACTIVE") -> list[dict]:
        params = {"market": market, "status": status}
        if security_type:
            params["securityType"] = security_type
        return self._request("GET", "/api/v1/stocks/all", "STOCK_ALL", params=params)

    def warnings(self, symbol: str) -> list[dict]:
        return self._request("GET", f"/api/v1/stocks/{symbol}/warnings", "STOCK")

    def investor_trading(self, symbol: str, count: int = 20, until: str | None = None) -> dict:
        params: dict[str, Any] = {"count": min(count, 100)}
        if until:
            params["until"] = until
        return self._request("GET", f"/api/v1/stocks/{symbol}/investor-trading", "STOCK_TRADING_TREND", params=params)

    def exchange_rate(self, base: str = "USD", quote: str = "KRW") -> dict:
        return self._request("GET", "/api/v1/exchange-rate", "MARKET_INFO", params={"baseCurrency": base, "quoteCurrency": quote})

    def market_calendar(self, country: str, date: str | None = None) -> dict:
        params = {"date": date} if date else None
        return self._request("GET", f"/api/v1/market-calendar/{country.upper()}", "MARKET_INFO", params=params)

    def rankings(self, type_: str, market_country: str, duration: str = "1d", count: int = 50, exclude_caution: bool = True) -> dict:
        return self._request(
            "GET", "/api/v1/rankings", "RANKING",
            params={"type": type_, "marketCountry": market_country, "duration": duration, "count": count, "excludeInvestmentCaution": str(exclude_caution).lower()},
        )

    # --------------------------------------------------------------- account
    def accounts(self) -> list[dict]:
        return self._request("GET", "/api/v1/accounts", "ACCOUNT")

    def holdings(self, symbol: str | None = None) -> dict:
        params = {"symbol": symbol} if symbol else None
        return self._request("GET", "/api/v1/holdings", "ASSET", params=params, account=True)

    def buying_power(self, currency: str) -> float:
        res = self._request("GET", "/api/v1/buying-power", "ORDER_INFO", params={"currency": currency}, account=True)
        return float(res.get("cashBuyingPower", 0))

    def sellable_quantity(self, symbol: str) -> float:
        res = self._request("GET", "/api/v1/sellable-quantity", "ORDER_INFO", params={"symbol": symbol}, account=True)
        return float(res.get("sellableQuantity", 0))

    def commissions(self) -> list[dict]:
        return self._request("GET", "/api/v1/commissions", "ORDER_INFO", account=True)

    # ---------------------------------------------------------------- orders
    def create_order(
        self,
        symbol: str,
        side: str,
        quantity: float | int | None = None,
        order_type: str = "LIMIT",
        price: float | None = None,
        time_in_force: str = "DAY",
        order_amount: float | None = None,
        client_order_id: str | None = None,
        confirm_high_value: bool = False,
    ) -> dict:
        side, order_type = side.upper(), order_type.upper()
        body: dict[str, Any] = {"symbol": symbol, "side": side, "orderType": order_type, "confirmHighValueOrder": bool(confirm_high_value)}
        if order_amount is not None:  # 금액 주문: US MARKET 전용
            if order_type != "MARKET":
                raise ValueError("orderAmount 는 MARKET 주문에만 허용")
            body["orderAmount"] = f"{order_amount:.2f}"
        else:
            if quantity is None:
                raise ValueError("quantity 또는 order_amount 중 하나가 필요")
            q = float(quantity)
            body["quantity"] = str(int(q)) if q.is_integer() else f"{q:.6f}".rstrip("0")
            body["timeInForce"] = time_in_force
            if order_type == "LIMIT":
                if price is None:
                    raise ValueError("LIMIT 주문에는 price 필요")
                body["price"] = _fmt_price(price)
        if client_order_id:
            body["clientOrderId"] = client_order_id[:64]
        return self._request("POST", "/api/v1/orders", "ORDER", body=body, account=True)

    def get_order(self, order_id: str) -> dict:
        return self._request("GET", f"/api/v1/orders/{order_id}", "ORDER_HISTORY", account=True)

    def orders(self, status: str = "OPEN", symbol: str | None = None, **kw) -> dict:
        params: dict[str, Any] = {"status": status}
        if symbol:
            params["symbol"] = symbol
        params.update({k: v for k, v in kw.items() if v is not None})
        return self._request("GET", "/api/v1/orders", "ORDER_HISTORY", params=params, account=True)

    def cancel_order(self, order_id: str) -> dict:
        return self._request("POST", f"/api/v1/orders/{order_id}/cancel", "ORDER", body={}, account=True)

    def modify_order(self, order_id: str, price: float | None = None, quantity: float | None = None) -> dict:
        body: dict[str, Any] = {}
        if price is not None:
            body["price"] = _fmt_price(price)
        if quantity is not None:
            body["quantity"] = str(int(quantity))
        return self._request("POST", f"/api/v1/orders/{order_id}/modify", "ORDER", body=body, account=True)

    def create_conditional_order(self, body: dict) -> dict:
        """조건주문(SINGLE/OCO/OTO). 스키마가 복잡해 본문을 그대로 전달한다. 스펙 ConditionalOrderApi 참조."""
        return self._request("POST", "/api/v1/conditional-orders", "CONDITIONAL_ORDER", body=body, account=True)

    def conditional_orders(self, status: str = "OPEN") -> dict:
        return self._request("GET", "/api/v1/conditional-orders", "CONDITIONAL_ORDER_HISTORY", params={"status": status}, account=True)

    def cancel_conditional_order(self, cid: str) -> dict:
        return self._request("DELETE", f"/api/v1/conditional-orders/{cid}", "CONDITIONAL_ORDER", account=True)


def _fmt_price(p: float) -> str:
    return str(int(p)) if float(p).is_integer() else f"{p:.4f}".rstrip("0").rstrip(".")


def decode_jwt_payload(token: str) -> dict:
    """디버그용: JWT payload 디코드 (서명 검증 안 함)."""
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:  # noqa: BLE001
        return {}
