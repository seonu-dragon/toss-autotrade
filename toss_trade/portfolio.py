"""목표 비중 → 실제 주문 목록.

- 매도 먼저(현금 확보) → 매수. 매수 총액은 (현금 + 예상 매도금) 을 넘지 않게 비례 축소.
- 최소 거래금액 미만의 미세 조정은 생략 (수수료 낭비 방지).
- 지정가는 체결을 위해 현재가에서 price_offset 만큼 공격적으로 (매수 ↑, 매도 ↓), 호가단위로 반올림.
- 국내 호가단위: ETF/ETN 5원 고정, 주식은 가격대별 (2026 KRX 기준).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict


@dataclass
class Order:
    symbol: str
    side: str          # BUY / SELL
    quantity: int
    order_type: str    # LIMIT / MARKET
    price: float | None
    est_value: float
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def kr_tick_size(price: float, is_etf: bool = False) -> int:
    if is_etf:
        return 5
    if price < 2_000:
        return 1
    if price < 5_000:
        return 5
    if price < 20_000:
        return 10
    if price < 50_000:
        return 50
    if price < 200_000:
        return 100
    if price < 500_000:
        return 500
    return 1_000


def round_to_tick(price: float, tick: float, side: str) -> float:
    """매수는 위로, 매도는 아래로 붙여서 체결 확률을 높인다."""
    if tick <= 0:
        return price
    q = price / tick
    return round((math.ceil(q) if side == "BUY" else math.floor(q)) * tick, 4)


def limit_price(last: float, side: str, market: str, offset: float, is_etf: bool) -> float:
    raw = last * (1 + offset) if side == "BUY" else last * (1 - offset)
    tick = kr_tick_size(raw, is_etf) if market == "KR" else 0.01
    return round_to_tick(raw, tick, side)


def plan_orders(
    targets: dict[str, float],
    holdings: dict[str, float],
    prices: dict[str, float],
    cash: float,
    market: str,
    *,
    order_type: str = "LIMIT",
    price_offset: float = 0.002,
    min_trade_value: float = 0.0,
    max_weight: float = 1.0,
    etf_symbols: set[str] | None = None,
    cash_symbol: str | None = None,
) -> tuple[list[Order], dict]:
    """targets: {symbol: weight} (현금 ETF 포함 가능). holdings: {symbol: qty}. cash: 현금 매수가능금액.
    반환: (주문 목록, 요약)"""
    etf_symbols = etf_symbols or set()
    symbols = set(targets) | set(holdings)
    nav = cash + sum(holdings.get(s, 0) * prices.get(s, 0.0) for s in holdings)
    if nav <= 0:
        return [], {"nav": nav, "note": "NAV 0"}

    sells: list[Order] = []
    buys: list[Order] = []
    for s in sorted(symbols):
        px = prices.get(s)
        if not px or px <= 0:
            continue
        w = targets.get(s, 0.0)
        if s != cash_symbol:  # 현금 ETF 는 상한 예외 (위험자산 집중만 제한)
            w = min(w, max_weight)
        cur_qty = holdings.get(s, 0.0)
        tgt_qty = math.floor(w * nav / px)
        diff = tgt_qty - cur_qty
        value = abs(diff) * px
        if diff == 0 or value < min_trade_value:
            continue
        side = "BUY" if diff > 0 else "SELL"
        price = limit_price(px, side, market, price_offset, s in etf_symbols) if order_type == "LIMIT" else None
        est = abs(diff) * (price or px)
        o = Order(s, side, int(abs(diff)), order_type, price, est, f"w={w:.3f} cur={cur_qty:.0f} tgt={tgt_qty}")
        (buys if side == "BUY" else sells).append(o)

    # 매수 예산 = 현금 + 매도 예상금 (안전계수 0.995). 초과분은 비례 축소 (현금 ETF 부터 줄임)
    budget = (cash + sum(o.est_value for o in sells)) * 0.995
    total_buy = sum(o.est_value for o in buys)
    if total_buy > budget and buys:
        scale = budget / total_buy
        for o in buys:
            new_qty = math.floor(o.quantity * scale)
            o.quantity = max(new_qty, 0)
            o.est_value = o.quantity * (o.price or prices[o.symbol])
        buys = [o for o in buys if o.quantity > 0 and o.est_value >= min_trade_value]

    summary = {
        "nav": round(nav, 2),
        "cash": round(cash, 2),
        "n_sell": len(sells),
        "n_buy": len(buys),
        "sell_value": round(sum(o.est_value for o in sells), 2),
        "buy_value": round(sum(o.est_value for o in buys), 2),
        "turnover": round((sum(o.est_value for o in sells) + sum(o.est_value for o in buys)) / nav, 4),
    }
    return sells + buys, summary
