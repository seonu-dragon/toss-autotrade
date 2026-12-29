"""시장 민감도 모니터 실행.

  python run_sensitivity.py --market kr            # 코스피·코스닥
  python run_sensitivity.py --market us            # S&P500·나스닥
  python run_sensitivity.py --market kr --targets 005930,000660   # 보유 종목 추가
  python run_sensitivity.py --market us --no-news  # GDELT 뉴스량 생략 (빠름)

출력: 콘솔 요약 + reports/sensitivity_{market}_{date}.md / .html (브라우저로 열기)
답하는 질문:
  1) 지금(10일·1개월·3개월) 시장이 어떤 이슈에 얼마나 민감한가, 그 민감도가 커지는 중인가 식는 중인가
  2) 과거에 그 변수가 크게 움직였을 때 지수는 어땠나 (구간별 반응, 큰 충격 후 20일 경로, 최근 1년 vs 전체)
  3) 지금 확인해야 할 이상 낌새 (민감도 급등·반전·감쇠, 뉴스 주의도, 레벨 극단, 지수 과열·과매도)
매수·매도 판단은 하지 않는다.
"""
from __future__ import annotations

import argparse
import logging
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from sensitivity import anomalies, history, model, report  # noqa: E402
from sensitivity.sources import load_series  # noqa: E402

CACHE = ROOT / "data_cache" / "sensitivity"
REPORTS = ROOT / "reports"
logging.basicConfig(level=logging.WARNING, format="%(name)s %(levelname)s %(message)s")
log = logging.getLogger("sensitivity")

ALWAYS_SHOW = {"kr": ["us10y", "usdkrw", "vix", "hy_spread", "sox"], "us": ["us10y", "vix", "hy_spread", "dxy", "sox"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["kr", "us"], required=True)
    ap.add_argument("--targets", default="", help="추가 타깃 (FDR 심볼, 콤마 구분: 005930,AAPL)")
    ap.add_argument("--years", type=int, default=6)
    ap.add_argument("--no-news", action="store_true", help="GDELT 뉴스량 요인 생략")
    ap.add_argument("--top-cond", type=int, default=4, help="조건부 반응 표를 만들 상위 요인 수")
    args = ap.parse_args()

    cat = yaml.safe_load((ROOT / "sensitivity" / "catalog.yaml").read_text("utf-8"))
    windows = cat["windows"]
    start = (date.today() - timedelta(days=365 * args.years)).isoformat()
    CACHE.mkdir(parents=True, exist_ok=True)

    # ---- 요인 수집
    factors_meta: dict[str, dict] = {}
    raw: dict[str, pd.Series] = {}
    for f in cat["factors"]:
        if "markets" in f and args.market not in f["markets"]:
            continue
        if args.no_news and f["source"] == "gdelt":
            continue
        try:
            s = load_series(f["source"], str(f["key"]), start, CACHE, name=f["id"])
            if len(s.dropna()) < 80:
                log.warning("%s: 데이터 %d개뿐, 제외", f["id"], len(s))
                continue
            raw[f["id"]] = s
            factors_meta[f["id"]] = f
            print(f"  · {f['name']:<24} {len(s):>5}개  {s.index[-1].date()}")
        except Exception as e:  # noqa: BLE001
            log.warning("%s 수집 실패: %s", f["id"], str(e)[:120])
    if not raw:
        raise SystemExit("요인 데이터가 없습니다")
    changes = {fid: model.transform(s, factors_meta[fid]["transform"]) for fid, s in raw.items()}

    # ---- 타깃
    targets = list(cat["targets"][args.market])
    for t in [x.strip() for x in args.targets.split(",") if x.strip()]:
        targets.append({"id": t, "name": t, "source": "fdr"})

    results = []
    for tg in targets:
        try:
            price = load_series(tg["source"], tg["id"], start, CACHE, name=tg["id"]).dropna()
        except Exception as e:  # noqa: BLE001
            log.warning("타깃 %s 수집 실패: %s", tg["id"], e)
            continue
        ret = price.pct_change().dropna()
        aligned = model.align_to_target(ret, changes)
        Z = pd.DataFrame({c: model.standardize(aligned[c], windows["history"]) for c in aligned.columns})
        # 같은 날 동시 요인(자기 시장 지수 등)은 제외되어 있음. 타깃과 동일 심볼이면 제거
        Z = Z.drop(columns=[c for c in Z.columns if factors_meta[c]["key"] == tg["id"]], errors="ignore")
        y = ret.reindex(Z.index)

        fs_list = model.compute_sensitivities(y, Z, factors_meta, windows)
        # 귀속 (3개월, 릿지) — 뉴스 요인은 변동성 설명용이라 방향 귀속에서 제외
        dir_cols = [f.id for f in fs_list if not f.id.startswith("news_") and f.id != "vix"]  # VIX 는 지수 변동성 자체라 귀속에서 제외
        share, attr_r2 = model.ridge_attribution(y, Z[dir_cols], windows["quarter"]) if dir_cols else (pd.Series(dtype=float), np.nan)
        for f in fs_list:
            if f.id in share.index:
                f.attribution_share = float(share[f.id])
        # 장기 베타 (부호 반전 판정용)
        long_betas = {}
        for f in fs_list:
            b, _ = model.rolling_beta(y, Z[f.id], windows["history"])
            long_betas[f.id] = float(b.iloc[-1]) if pd.notna(b.iloc[-1]) else 0.0
        levels = {fid: raw[fid] for fid in raw if factors_meta[fid]["transform"] in ("diff", "level")}
        flags = anomalies.factor_flags(fs_list, Z, levels, long_betas) + anomalies.target_flags(tg["name"], price)

        # 조건부 반응: 항상 보여줄 것 + 현재 상위
        order = sorted(fs_list, key=lambda f: (f.sens_month if np.isfinite(f.sens_month) else -1), reverse=True)
        cond_ids = [i for i in ALWAYS_SHOW[args.market] if i in Z.columns]
        for f in order:
            if f.id not in cond_ids and not f.id.startswith("news_") and len(cond_ids) < len(ALWAYS_SHOW[args.market]) + args.top_cond:
                cond_ids.append(f.id)
        cond, events, regime = {}, {}, {}
        for fid in cond_ids:
            z = Z[fid].dropna()
            cond[fid] = history.conditional_table(z, price)
            events[fid] = history.event_study(z, price)
            regime[fid] = history.regime_shift(z, price)

        rv20 = float(ret.iloc[-20:].std() * np.sqrt(252))
        res = {"target_name": tg["name"], "last_date": ret.index[-1].date(), "rv20": rv20, "fs": fs_list, "flags": flags,
               "attr_r2": attr_r2, "cond": cond, "events": events, "regime": regime, "meta": factors_meta}
        results.append(res)
        print(report.console_summary(tg["name"], res["last_date"], fs_list, flags, attr_r2))

    REPORTS.mkdir(exist_ok=True)
    stamp = date.today().isoformat()
    md_path = REPORTS / f"sensitivity_{args.market}_{stamp}.md"
    html_path = REPORTS / f"sensitivity_{args.market}_{stamp}.html"
    md_path.write_text(report.markdown_report(results, args.market), "utf-8")
    html_path.write_text(report.html_report(results, args.market), "utf-8")
    print(f"\n→ {md_path}\n→ {html_path}  (브라우저로 열기)")


if __name__ == "__main__":
    main()
