"""실매매 가드레일. 하나라도 걸리면 주문을 내지 않는다."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger("risk")

BLOCKING_WARNINGS = {"LIQUIDATION_TRADING", "INVESTMENT_RISK", "INVESTMENT_WARNING"}


class GuardError(RuntimeError):
    pass


def check_halt_file(path: Path):
    if path.exists():
        raise GuardError(f"중단 파일 존재: {path} (내용: {path.read_text('utf-8')[:200]!r}). 확인 후 삭제하면 재개")


def check_market_open(client, market: str) -> dict:
    """오늘 정규장이 있는지 (달력 API). 휴장일이면 GuardError."""
    cal = client.market_calendar(market)
    today = cal.get("today") or {}
    if market == "KR":
        sessions = today.get("integrated") or {}
        regular = sessions.get("regularMarket") if isinstance(sessions, dict) else None
    else:
        regular = today.get("regularMarket")
    if not regular:
        raise GuardError(f"{market} 오늘({today.get('date')}) 정규장 없음 — 주문 생략")
    return regular


def check_symbol_warnings(client, symbols: list[str]) -> set[str]:
    """정리매매·투자위험·투자경고 종목은 매수 금지 (매도는 허용)."""
    blocked = set()
    for s in symbols:
        try:
            ws = client.warnings(s)
        except Exception as e:  # noqa: BLE001
            log.warning("%s 유의사항 조회 실패: %s", s, e)
            continue
        kinds = {w.get("warningType") for w in ws}
        if kinds & BLOCKING_WARNINGS:
            blocked.add(s)
            log.warning("%s 매수 차단 (%s)", s, kinds & BLOCKING_WARNINGS)
    return blocked


def check_drawdown(holdings_summary: dict, limit: float, halt_path: Path):
    """계좌 손익률(세후) 이 limit (예: -0.15) 아래면 중단 파일을 만들고 예외."""
    try:
        rate = float(holdings_summary.get("profitLoss", {}).get("rateAfterCost") or 0.0)
    except (TypeError, ValueError):
        return
    if rate <= limit:
        halt_path.write_text(json.dumps({"reason": "drawdown_kill", "rate": rate, "at": datetime.now().isoformat()}), "utf-8")
        raise GuardError(f"계좌 손익률 {rate:.2%} ≤ 한도 {limit:.0%}. 중단 파일 생성: {halt_path}")


def check_order_limits(orders, max_order_value: float, allow_high_value: bool):
    for o in orders:
        if o.est_value >= max_order_value and not allow_high_value:
            raise GuardError(f"{o.symbol} {o.side} 예상금액 {o.est_value:,.0f} ≥ 고액 한도 {max_order_value:,.0f}. --allow-high-value 로만 허용")
