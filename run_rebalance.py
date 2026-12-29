"""리밸런싱 실행 (토스증권 Open API).

  python run_rebalance.py --accounts                    # 계좌 목록(accountSeq) 확인
  python run_rebalance.py --market kr --mode dry        # 목표 비중·주문 계획만 출력 (API 키 필요, 주문 안 냄)
  python run_rebalance.py --market kr --mode dry --data fdr   # API 키 없이 FDR 데이터로 신호만 확인
  python run_rebalance.py --market us --mode live       # 실제 주문 (.env TOSS_LIVE=1 필요)
  python run_rebalance.py --market kr --mode live --force      # 리밸런싱 주기 무시하고 지금 실행

동작:
  1) 리밸런싱 주기 확인 (data_cache/state_{market}.json 의 마지막 실행일 기준 거래일 수)
  2) 토스 캔들로 종가 프레임 → 전략 목표 비중
  3) 보유·매수가능금액·현재가 → 주문 계획 (매도 → 매수)
  4) 가드: 중단 파일, 휴장, 유의종목, 계좌 낙폭, 고액주문
  5) live 면 주문 전송 (clientOrderId 로 멱등), 결과를 data_cache/orders_{market}.jsonl 에 기록

권장 실행 시각: KR 08:40~08:55 KST (전일 종가 신호, 개장 지정가), US 22:35~23:00 KST (정규장 개장 직후).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from toss_trade import risk  # noqa: E402
from toss_trade.data import load_history_fdr, load_history_toss  # noqa: E402
from toss_trade.portfolio import plan_orders  # noqa: E402
from toss_trade.strategies import build_strategy  # noqa: E402
from toss_trade.strategies.kr_etf_momentum import KR_NAMES  # noqa: E402
from toss_trade.toss_client import TossApiError, TossClient  # noqa: E402

CACHE = ROOT / "data_cache"
HALT = ROOT / "HALT"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("rebalance")


def load_state(market: str) -> dict:
    f = CACHE / f"state_{market}.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {}


def save_state(market: str, d: dict):
    CACHE.mkdir(exist_ok=True)
    (CACHE / f"state_{market}.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")


def trading_days_since(closes: pd.DataFrame, last_date: str | None) -> int | None:
    if not last_date:
        return None
    return int((closes.index > pd.Timestamp(last_date)).sum())


def fmt_weights(w: dict, market: str) -> str:
    return ", ".join(f"{s}({KR_NAMES.get(s, '')}) {v:.1%}" if market == "kr" else f"{s} {v:.1%}" for s, v in w.items() if v > 0.0005)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["kr", "us"])
    ap.add_argument("--mode", choices=["dry", "live"], default="dry")
    ap.add_argument("--data", choices=["toss", "fdr"], default="toss", help="dry 에서 fdr 를 쓰면 API 키 없이 신호 확인")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--force", action="store_true", help="리밸런싱 주기 무시")
    ap.add_argument("--allow-high-value", action="store_true", help="고액(1억/7만$) 주문 허용 (confirmHighValueOrder)")
    ap.add_argument("--accounts", action="store_true", help="계좌 목록만 출력")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT.parent / ".env")  # 상위 폴더 .env 도 읽는다 (프로젝트 .env 가 우선)
    cfg = yaml.safe_load(Path(args.config).read_text("utf-8"))

    if args.accounts:
        c = TossClient(token_cache=CACHE / "token.json")
        for a in c.accounts():
            print(a)
        return
    if not args.market:
        ap.error("--market 필요")

    market = args.market
    mcfg = cfg[market]
    live_cfg = mcfg.get("live", {})
    strat = build_strategy(mcfg["strategy"], mcfg)
    print(strat.describe())

    client = None
    if args.data == "toss" or args.mode == "live":
        client = TossClient(token_cache=CACHE / "token.json")

    # ---- 1) 가격 데이터 & 신호
    if args.data == "fdr":
        closes = load_history_fdr(strat.symbols, start="2023-01-01", cache_dir=CACHE)
    else:
        closes = load_history_toss(client, strat.symbols, n_bars=max(strat.warmup + 30, 320))
    last_bar = closes.index[-1].date()
    state = load_state(market)
    since = trading_days_since(closes, state.get("last_rebalance"))
    print(f"데이터 마지막 봉 {last_bar}, 마지막 리밸런싱 {state.get('last_rebalance')} (거래일 {since} 경과, 주기 {strat.rebalance_days})")
    if not args.force and since is not None and since < strat.rebalance_days:
        print("→ 리밸런싱 주기 미도래. 종료 (--force 로 강제 가능)")
        return

    targets = strat.target_weights(closes)
    print("목표 비중:", fmt_weights(targets, market))
    if args.mode == "dry" and client is None:
        print("(fdr 데이터 dry: 계좌 조회·주문 계획 생략)")
        return

    # ---- 2) 계좌 상태
    risk.check_halt_file(HALT)
    currency = "KRW" if market == "kr" else "USD"
    hold = client.holdings()
    items = [h for h in hold.get("items", []) if h.get("marketCountry") == market.upper()]
    holdings = {h["symbol"]: float(h["quantity"]) for h in items}
    cash = client.buying_power(currency)
    symbols = list(dict.fromkeys(strat.symbols + list(holdings)))
    prices = client.price_map(symbols)
    for h in items:  # 현재가 조회 실패 시 보유 항목의 lastPrice 로 보완
        prices.setdefault(h["symbol"], float(h["lastPrice"]))
    print(f"보유: {holdings}  현금({currency}): {cash:,.2f}")

    # ---- 3) 주문 계획
    etfs = set(strat.symbols) if market == "kr" else set()
    orders, summary = plan_orders(
        targets, holdings, prices, cash, market.upper(),
        order_type=live_cfg.get("order_type", "LIMIT"),
        price_offset=float(live_cfg.get("price_offset", 0.002)),
        min_trade_value=float(live_cfg.get("min_trade_value", 0)),
        max_weight=float(live_cfg.get("max_weight", 1.0)),
        etf_symbols=etfs,
        cash_symbol=strat.cfg.cash,
    )
    print("계획 요약:", json.dumps(summary, ensure_ascii=False))
    if summary.get("note") == "NAV 0":
        print("→ 해당 통화 잔고가 없어 종료 (상태 저장 안 함). 입금·환전 후 다시 실행")
        return
    for o in orders:
        print(f"  {o.side:4s} {o.symbol:8s} x{o.quantity:<6d} {o.order_type} @{o.price}  ≈{o.est_value:,.0f}  [{o.reason}]")
    plan_path = CACHE / f"plan_{market}_{date.today().isoformat()}.json"
    CACHE.mkdir(exist_ok=True)
    plan_path.write_text(json.dumps({"targets": targets, "orders": [o.to_dict() for o in orders], "summary": summary}, ensure_ascii=False, indent=2), "utf-8")

    if not orders:
        print("→ 조정할 주문 없음")
        save_state(market, {**state, "last_rebalance": str(last_bar), "targets": targets, "checked_at": datetime.now().isoformat()})
        return
    if args.mode == "dry":
        print(f"→ dry 모드: 주문 전송 안 함 (계획 저장 {plan_path})")
        return

    # ---- 4) 가드
    if os.environ.get("TOSS_LIVE") != "1":
        raise SystemExit("live 모드는 .env 에 TOSS_LIVE=1 이 있어야 합니다")
    risk.check_market_open(client, market.upper())
    risk.check_drawdown(hold, float(cfg["risk"]["drawdown_kill"]), HALT)
    blocked = risk.check_symbol_warnings(client, [o.symbol for o in orders if o.side == "BUY"]) if market == "kr" else set()
    orders = [o for o in orders if not (o.side == "BUY" and o.symbol in blocked)]
    max_val = float(cfg["risk"]["max_order_value_krw" if market == "kr" else "max_order_value_usd"])
    risk.check_order_limits(orders, max_val, args.allow_high_value)

    # ---- 5) 전송 (매도 먼저)
    log_path = CACHE / f"orders_{market}.jsonl"
    results = []
    for o in orders:
        cid = f"{date.today():%Y%m%d}-{market}-{o.symbol}-{o.side}"[:64]
        try:
            r = client.create_order(
                o.symbol, o.side, quantity=o.quantity, order_type=o.order_type, price=o.price,
                client_order_id=cid, confirm_high_value=args.allow_high_value,
            )
            rec = {"at": datetime.now().isoformat(), "order": o.to_dict(), "clientOrderId": cid, "result": r}
            log.info("주문 접수 %s %s x%d → %s", o.side, o.symbol, o.quantity, r.get("orderId"))
        except TossApiError as e:
            rec = {"at": datetime.now().isoformat(), "order": o.to_dict(), "clientOrderId": cid, "error": {"code": e.code, "message": e.message, "data": e.data}}
            log.error("주문 실패 %s %s: %s", o.side, o.symbol, e)
        results.append(rec)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    ok = [r for r in results if "result" in r]
    print(f"→ 접수 {len(ok)}/{len(results)}건. 미체결은 장중 WTS 또는 `orders(status='OPEN')` 로 확인")
    save_state(market, {**state, "last_rebalance": str(last_bar), "targets": targets, "orders_at": datetime.now().isoformat(), "n_orders": len(ok)})


if __name__ == "__main__":
    try:
        main()
    except risk.GuardError as e:
        print(f"[가드] {e}")
        sys.exit(2)
