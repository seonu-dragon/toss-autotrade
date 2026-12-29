"""뉴스 조회 CLI (Alpaca News / Benzinga).

사용:
  python run_news.py --symbols SPY,QQQ,AAPL --days 2            # 최근 2일 헤드라인 + 일별 건수 (Alpaca)
  python run_news.py --symbols NVDA --days 7 --source benzinga  # Benzinga 직접 API (채널 태그 포함)
  python run_news.py --symbols SPY --days 3 --out reports/news_SPY.md
  python run_news.py --stream --symbols AAPL,TSLA               # 실시간 스트림 (Ctrl+C 로 종료)
  python run_news.py --volume SPY --start 2025-09-01            # 일별 기사 건수 시계열 (민감도 모니터용 캐시 생성)

뉴스는 매매 신호가 아니라 관측·회피 필터다 (docs/07).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from toss_trade import news  # noqa: E402

ROOT = Path(__file__).resolve().parent


def fmt_table(arts: list[news.Article], width: int = 88) -> str:
    lines = [f"{'KST':16} {'심볼':14} {'출처':8} 헤드라인", "-" * (width + 40)]
    for a in arts:
        syms = ",".join(a.symbols[:3]) + ("…" if len(a.symbols) > 3 else "")
        head = a.headline if len(a.headline) <= width else a.headline[: width - 1] + "…"
        lines.append(f"{a.ts_kst.strftime('%m-%d %H:%M'):16} {syms:14} {a.source:8} {head}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbols", default="", help="쉼표 구분 (비우면 전체 뉴스)")
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--source", choices=["alpaca", "benzinga"], default="alpaca")
    ap.add_argument("--out", default="", help="마크다운 저장 경로")
    ap.add_argument("--stream", action="store_true", help="실시간 웹소켓 (Alpaca)")
    ap.add_argument("--volume", default="", help="이 심볼의 일별 건수 시계열을 만들고 출력")
    ap.add_argument("--start", default=(date.today().replace(day=1)).isoformat(), help="--volume 시작일")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    news.load_env()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or None

    if args.stream:
        print(f"실시간 뉴스 스트림 시작 ({','.join(symbols) if symbols else '전체'}). Ctrl+C 로 종료")

        def show(a: news.Article):
            print(f"{a.ts_kst.strftime('%H:%M:%S')} [{','.join(a.symbols[:4])}] {a.headline}")

        try:
            asyncio.run(news.stream(show, symbols))
        except KeyboardInterrupt:
            pass
        return 0

    if args.volume:
        s = news.fetch_news_volume(args.volume, args.start)
        print(f"{args.volume.upper()} 일별 기사 건수 ({args.start}~): 합계 {int(s.sum())}, 일평균 {s.mean():.1f}, 최근 7일 평균 {s.tail(7).mean():.1f}")
        print(s.tail(14).astype(int).to_string())
        print(f"캐시: data_cache/news/volume_{args.volume.upper()}.csv")
        return 0

    arts = news.collect(symbols, args.days, source=args.source)
    if not arts:
        print("기사 없음")
        return 0
    table = fmt_table(arts)
    counts = news.daily_counts(arts, symbols)
    print(table)
    print(f"\n총 {len(arts)}건 / 최근 {args.days}일 / 출처 {args.source}")
    print("\n일별 건수:")
    print(counts.to_string())
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        md = [f"# 뉴스 {','.join(symbols) if symbols else '전체'} · 최근 {args.days}일 · {args.source}", "",
              f"생성 {date.today().isoformat()} · {len(arts)}건", "", "## 일별 건수", "", counts.to_markdown(), "", "## 헤드라인", ""]
        for a in arts:
            md.append(f"- {a.ts_kst.strftime('%m-%d %H:%M')} `{','.join(a.symbols[:3])}` [{a.headline}]({a.url})")
        out.write_text("\n".join(md), encoding="utf-8")
        print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
