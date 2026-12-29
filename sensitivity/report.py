"""콘솔·마크다운·HTML 리포트. HTML 은 Chart.js(cdnjs) 하나만 외부 로드, 데이터는 인라인."""
from __future__ import annotations

import html
import json
from datetime import datetime

import numpy as np
import pandas as pd

CHARTJS = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"


def _f(x, nd=2, suffix=""):
    return "—" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{nd}f}{suffix}"


def factor_table_rows(fs_list) -> list[dict]:
    rows = []
    for fs in sorted(fs_list, key=lambda f: (f.sens_month if np.isfinite(f.sens_month) else -1), reverse=True):
        rows.append({
            "이슈": fs.name, "그룹": fs.group, "방향": "+" if fs.sign_recent > 0 else ("−" if fs.sign_recent < 0 else "0"),
            "최근10일": _f(fs.sens_recent), "1개월": _f(fs.sens_month), "3개월": _f(fs.sens_quarter), "1년": _f(fs.sens_year),
            "R²(1개월)": _f(fs.r2_month), "추세": f"{fs.trend} {fs.trend_ratio:.1f}x", "이력분위": f"{fs.pct_rank * 100:.0f}%",
            "5일충격σ": _f(fs.last_z, 1), "귀속%": _f(fs.attribution_share, 0), "뉴스→변동": _f(fs.attention_corr),
        })
    return rows


def console_summary(target_name: str, last_date, fs_list, flags, attribution_r2: float) -> str:
    lines = [f"\n=== {target_name}  (기준일 {last_date})  3개월 다변량 설명력 R²={_f(attribution_r2)}"]
    lines.append("  민감도 = 요인 1σ 충격당 지수 평균 변동(%)   추세 ▲=커지는 중 ▼=식는 중")
    lines.append(f"  {'이슈':<22}{'방향':<4}{'10일':>7}{'1개월':>7}{'3개월':>7}{'1년':>7}{'추세':>9}{'분위':>6}{'5일σ':>7}{'귀속%':>6}")
    for r in factor_table_rows(fs_list)[:14]:
        lines.append(f"  {r['이슈']:<22}{r['방향']:<4}{r['최근10일']:>7}{r['1개월']:>7}{r['3개월']:>7}{r['1년']:>7}{r['추세']:>9}{r['이력분위']:>6}{r['5일충격σ']:>7}{r['귀속%']:>6}")
    if flags:
        lines.append("  [이상 낌새]")
        for fl in sorted(flags, key=lambda f: -f.severity):
            lines.append(f"   {'!' * fl.severity:<3} {fl.subject}: {fl.message}")
    else:
        lines.append("  [이상 낌새] 없음")
    return "\n".join(lines)


def markdown_report(results: list[dict], market: str) -> str:
    md = [f"# 시장 민감도 모니터 — {market.upper()}  ({datetime.now():%Y-%m-%d %H:%M})\n",
          "민감도 = 요인이 1σ 움직일 때 지수가 평균 몇 % 움직였나 (창별 회귀 기울기). 추세 ▲ 커지는 중 / ▼ 식는 중. 귀속% = 최근 3개월 움직임에서 각 요인의 몫(릿지 회귀).\n"]
    for res in results:
        md.append(f"\n## {res['target_name']}  (기준일 {res['last_date']}, 20일 변동성 {res['rv20']:.0%}, 3개월 R² {_f(res['attr_r2'])})\n")
        rows = factor_table_rows(res["fs"])
        cols = list(rows[0].keys()) if rows else []
        md.append("| " + " | ".join(cols) + " |")
        md.append("|" + "---|" * len(cols))
        for r in rows:
            md.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
        md.append("\n**이상 낌새**\n")
        if res["flags"]:
            for fl in sorted(res["flags"], key=lambda f: -f.severity):
                md.append(f"- {'!' * fl.severity} **{fl.subject}** — {fl.message}")
        else:
            md.append("- 없음")
        md.append("\n**과거 조건부 반응** (요인 충격 구간별 지수 수익률 평균 % / 승률 %)\n")
        for fid, tbl in res["cond"].items():
            md.append(f"\n*{res['meta'][fid]['name']}* (전체 이력)\n")
            if len(tbl):
                md.append(tbl.to_markdown(index=False))
        md.append("")
    return "\n".join(md)


def html_report(results: list[dict], market: str) -> str:
    parts = [f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>시장 민감도 모니터 {market.upper()}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<script src="{CHARTJS}"></script>
<style>
body{{font-family:Pretendard,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;padding:20px 24px;background:#f6f7f9;color:#1b1f24}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:17px;margin:28px 0 8px;border-left:4px solid #2f6fed;padding-left:8px}} h3{{font-size:14px;margin:18px 0 6px;color:#333}}
.sub{{color:#666;font-size:12px;margin-bottom:14px}}
table{{border-collapse:collapse;font-size:12.5px;background:#fff;width:100%;max-width:1200px}} th,td{{border-bottom:1px solid #e5e7eb;padding:5px 8px;text-align:right;white-space:nowrap}} th{{background:#eef2f7;font-weight:600}} td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){{text-align:left}}
.up{{color:#c62828;font-weight:600}} .down{{color:#1565c0;font-weight:600}} .flat{{color:#777}}
.flag{{padding:6px 10px;margin:4px 0;border-radius:6px;background:#fff;border:1px solid #e5e7eb;font-size:13px}} .s3{{border-left:5px solid #c62828}} .s2{{border-left:5px solid #ef6c00}} .s1{{border-left:5px solid #9e9e9e}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:18px;max-width:1200px}} .card{{background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:12px}}
canvas{{max-height:300px}} .note{{font-size:12px;color:#666}}
</style></head><body>
<h1>시장 민감도 모니터 — {market.upper()}</h1>
<div class="sub">생성 {datetime.now():%Y-%m-%d %H:%M} · 민감도 = 요인 1σ 충격당 지수 평균 변동(%) · 추세 ▲ 커지는 중 / ▼ 식는 중 · 귀속% = 최근 3개월 릿지 회귀에서 각 요인의 몫 · 매수·매도 판단은 포함하지 않음</div>"""]
    charts = []
    for ti, res in enumerate(results):
        fs_sorted = sorted(res["fs"], key=lambda f: (f.sens_month if np.isfinite(f.sens_month) else -1), reverse=True)
        parts.append(f"<h2>{html.escape(res['target_name'])} <span class='note'>기준일 {res['last_date']} · 20일 변동성 {res['rv20']:.0%} · 3개월 다변량 R² {_f(res['attr_r2'])}</span></h2>")
        # 플래그
        if res["flags"]:
            for fl in sorted(res["flags"], key=lambda f: -f.severity):
                parts.append(f"<div class='flag s{fl.severity}'><b>{html.escape(fl.subject)}</b> — {html.escape(fl.message)}</div>")
        else:
            parts.append("<div class='flag s1'>이상 낌새 없음</div>")
        # 표
        rows = factor_table_rows(res["fs"])
        cols = list(rows[0].keys()) if rows else []
        parts.append("<h3>이슈별 민감도</h3><div style='overflow-x:auto'><table><tr>" + "".join(f"<th>{c}</th>" for c in cols) + "</tr>")
        for r in rows:
            cls = "up" if r["추세"].startswith("▲") else ("down" if r["추세"].startswith("▼") else "flat")
            parts.append("<tr>" + "".join(f"<td class='{cls if c == '추세' else ''}'>{html.escape(str(r[c]))}</td>" for c in cols) + "</tr>")
        parts.append("</table></div>")
        # 차트: 귀속 바 + 민감도 추이
        top = [f for f in fs_sorted if len(f.history.dropna()) > 30][:6]
        hist_idx = None
        for f in top:
            h = f.history.dropna().iloc[-180:]
            hist_idx = h.index if hist_idx is None or len(h.index) > len(hist_idx) else hist_idx
        labels = [d.strftime("%m-%d") for d in (hist_idx if hist_idx is not None else [])]
        datasets = []
        palette = ["#2f6fed", "#c62828", "#2e7d32", "#ef6c00", "#6a1b9a", "#00838f"]
        for i, f in enumerate(top):
            h = f.history.reindex(hist_idx) if hist_idx is not None else f.history
            datasets.append({"label": f.name, "data": [None if not np.isfinite(v) else round(float(v), 3) for v in h.values], "borderColor": palette[i % 6], "borderWidth": 1.6, "pointRadius": 0, "tension": 0.25})
        attr = [(f.name, f.attribution_share) for f in fs_sorted if np.isfinite(f.attribution_share)]
        attr.sort(key=lambda x: -x[1])
        attr = attr[:10]
        parts.append(f"""<div class="grid"><div class="card"><h3>최근 3개월 움직임의 귀속 (%)</h3><canvas id="attr{ti}"></canvas></div>
<div class="card"><h3>1개월 민감도 추이 (상위 6개 이슈, 최근 180거래일)</h3><canvas id="sens{ti}"></canvas></div></div>""")
        charts.append(f"""new Chart(document.getElementById('attr{ti}'),{{type:'bar',data:{{labels:{json.dumps([a[0] for a in attr], ensure_ascii=False)},datasets:[{{data:{json.dumps([round(a[1], 1) for a in attr])},backgroundColor:'#2f6fed'}}]}},options:{{animation:false,responsive:true,indexAxis:'y',plugins:{{legend:{{display:false}}}},scales:{{x:{{beginAtZero:true}}}}}}}});
new Chart(document.getElementById('sens{ti}'),{{type:'line',data:{{labels:{json.dumps(labels)},datasets:{json.dumps(datasets, ensure_ascii=False)}}},options:{{animation:false,responsive:true,interaction:{{mode:'index',intersect:false}},plugins:{{legend:{{position:'bottom',labels:{{boxWidth:10,font:{{size:11}}}}}}}},scales:{{y:{{title:{{display:true,text:'% per 1σ'}}}}}}}}}});""")
        # 조건부 반응 표 + 이벤트 스터디
        parts.append("<h3>과거 조건부 반응 — 요인이 이만큼 움직인 날, 지수는 어땠나 (평균 % / 승률 %)</h3><div class='grid'>")
        for fid, tbl in res["cond"].items():
            name = res["meta"][fid]["name"]
            rs = res["regime"].get(fid, {})
            ev = res["events"].get(fid, {})
            parts.append(f"<div class='card'><b>{html.escape(name)}</b> <span class='note'>전체 이력 · 최근 1년 당일반응: +1σ {_f(rs.get('up_recent'))}% (전체 {_f(rs.get('up_full'))}%), −1σ {_f(rs.get('down_recent'))}% (전체 {_f(rs.get('down_full'))}%)</span>")
            if len(tbl):
                parts.append("<div style='overflow-x:auto'><table><tr>" + "".join(f"<th>{c}</th>" for c in tbl.columns) + "</tr>")
                for _, r in tbl.iterrows():
                    parts.append("<tr>" + "".join(f"<td>{'' if pd.isna(v) else v}</td>" for v in r.values) + "</tr>")
                parts.append("</table></div>")
            cid = f"ev{ti}_{fid}"
            up, dn = ev.get("up", {}), ev.get("down", {})
            if up.get("mean_path") or dn.get("mean_path"):
                parts.append(f"<div class='note'>큰 충격(|z|≥2) 이후 20일 평균 경로 — 상승충격 n={up.get('n', 0)} (20일 후 양수 {up.get('end_win')}%), 하락충격 n={dn.get('n', 0)} (양수 {dn.get('end_win')}%)</div><canvas id='{cid}' style='max-height:180px'></canvas>")
                charts.append(f"""new Chart(document.getElementById('{cid}'),{{type:'line',data:{{labels:{json.dumps(list(range(21)))},datasets:[{{label:'상승충격 후',data:{json.dumps(up.get('mean_path', []))},borderColor:'#c62828',pointRadius:0,borderWidth:1.5}},{{label:'하락충격 후',data:{json.dumps(dn.get('mean_path', []))},borderColor:'#1565c0',pointRadius:0,borderWidth:1.5}}]}},options:{{animation:false,responsive:true,plugins:{{legend:{{position:'bottom',labels:{{boxWidth:10,font:{{size:11}}}}}}}},scales:{{y:{{title:{{display:true,text:'누적 %'}}}},x:{{title:{{display:true,text:'충격 후 거래일'}}}}}}}}}});""")
            parts.append("</div>")
        parts.append("</div>")
    parts.append("<script>" + "\n".join(charts) + "</script></body></html>")
    return "\n".join(parts)
