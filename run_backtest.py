"""백테스트 실행.

  python run_backtest.py --market kr            # 기본 설정 백테스트 + 벤치마크 비교
  python run_backtest.py --market us --walk-forward
  python run_backtest.py --market kr --start 2018-01-01 --lookbacks 63,126,252 --rebalance 21

출력: 지표 표 + 자가진단 플래그. equity 곡선은 data_cache/backtest_{market}.csv 로 저장.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from toss_trade.backtest import CostModel, run_backtest, walk_forward  # noqa: E402
from toss_trade.data import load_history_fdr  # noqa: E402
from toss_trade.strategies import REGISTRY, build_strategy  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["kr", "us"], required=True)
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--lookbacks", default=None, help="예: 63,126,252")
    ap.add_argument("--rebalance", type=int, default=None)
    ap.add_argument("--top-n", type=int, default=None)
    ap.add_argument("--sma", type=int, default=None)
    ap.add_argument("--target-vol", type=float, default=None)
    ap.add_argument("--no-cost", action="store_true")
    ap.add_argument("--walk-forward", action="store_true")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text("utf-8"))
    mcfg = dict(cfg[args.market])
    if args.lookbacks:
        mcfg["lookbacks"] = [int(x) for x in args.lookbacks.split(",")]
    if args.rebalance:
        mcfg["rebalance_days"] = args.rebalance
    if args.top_n:
        mcfg["top_n"] = args.top_n
    if args.sma is not None:
        mcfg["sma_filter"] = args.sma
    if args.target_vol is not None:
        mcfg["target_vol"] = args.target_vol
    start = args.start or cfg["backtest"]["start"]
    bench = cfg["backtest"]["benchmark"][args.market]
    cost = CostModel(0, 0, 0) if args.no_cost else CostModel(**mcfg.get("costs", {}))

    strat = build_strategy(mcfg["strategy"], mcfg)
    symbols = list(dict.fromkeys(strat.symbols + [bench]))
    data_start = "2010-01-01" if args.market == "us" else "2014-01-01"
    closes = load_history_fdr(symbols, start=data_start, cache_dir=ROOT / "data_cache")
    print(strat.describe())
    print(f"데이터 {closes.index[0].date()} ~ {closes.index[-1].date()}, 비용 편도 {cost.rate('BUY')*100:.3f}%")

    res = run_backtest(closes, strat, cost, start=start, end=args.end, benchmark=bench)
    _print_metrics(res.metrics, res)
    out = ROOT / "data_cache" / f"backtest_{args.market}.csv"
    out.parent.mkdir(exist_ok=True)
    df = res.equity.rename("strategy").to_frame()
    if res.benchmark is not None:
        df["benchmark"] = res.benchmark
    df.join(res.weights.add_prefix("w_")).to_csv(out)
    print(f"→ {out}")

    if args.walk_forward:
        wf_cfg = cfg["backtest"]["walk_forward"]
        grid = wf_cfg["grid"][args.market]
        print(f"\n[워크포워드] train {wf_cfg['train_years']}y → test {wf_cfg['test_years']}y, grid {len(grid)}개")
        wf = walk_forward(closes, REGISTRY[mcfg["strategy"]], mcfg, grid, cost, start,
                          wf_cfg["train_years"], wf_cfg["test_years"])
        for seg in wf["segments"]:
            print(f"  {seg['test_start']}~{seg['test_end']} params={seg['params']} train_sharpe={seg['train_sharpe']} oos_return={seg['oos_return']:+.2%}")
        if wf["metrics"]:
            print("  OOS 합산:", {k: v for k, v in wf["metrics"].items() if k in ("cagr", "sharpe", "mdd", "sharpe_ci95", "flags")})


def _print_metrics(m: dict, res):
    keys = ["years", "total_return", "cagr", "vol", "sharpe", "sortino", "mdd", "calmar", "worst_month", "positive_months",
            "trades", "bench_cagr", "bench_sharpe", "bench_mdd", "excess_cagr", "sharpe_ci95"]
    print("\n지표")
    for k in keys:
        if k in m:
            v = m[k]
            if isinstance(v, float) and k not in ("years", "sharpe", "sortino", "calmar", "bench_sharpe"):
                v = f"{v:+.2%}" if k != "vol" else f"{v:.2%}"
            print(f"  {k:16s} {v}")
    print(f"  {'rebalances':16s} {res.rebalances}   turnover(total) {res.turnover:.2f}x   cost_paid {res.cost_paid:.4f}")
    print("  flags           ", m["flags"] or "없음")
    print("  last weights    ", json.dumps({k: round(float(v), 3) for k, v in res.weights.iloc[-1].items() if v > 0.001}, ensure_ascii=False))


if __name__ == "__main__":
    main()
