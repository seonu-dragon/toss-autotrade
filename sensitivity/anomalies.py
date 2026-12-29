"""이상 낌새 탐지. 매수·매도 판단이 아니라 '지금 확인할 것' 목록이다.

플래그 종류
  level_extreme     요인 레벨이 1년 분포에서 극단 (예: 하이일드 스프레드 상위 2%)
  shock_5d          요인의 최근 5일 누적 충격 |z| ≥ 2
  sens_spike        21일 민감도가 자기 이력 90 분위 이상이면서 상승 추세 → 시장이 이 이슈에 '새로' 민감해짐
  sens_fading       민감도가 이력 상위였다가 60일 평균 대비 0.6 배 이하로 감쇠 → '반영 완료' 후보
  sign_flip         21일 베타 부호가 252일 베타와 반대 → 관계가 뒤집힘 (국면 전환 의심)
  attention_spike   뉴스량 z ≥ 2 이고 뉴스-변동성 상관이 양수 → 주의도 급등
  target_stretch    타깃이 200일선 대비 ±2σ 이탈, 또는 52주 고점 대비 −15% 이하, 실현변동성 상위 10%
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Flag:
    severity: int          # 1 낮음 ~ 3 높음
    kind: str
    subject: str
    message: str


def factor_flags(fs_list, Z: pd.DataFrame, levels: dict[str, pd.Series], long_betas: dict[str, float]) -> list[Flag]:
    flags: list[Flag] = []
    for fs in fs_list:
        # 5일 누적 충격
        if np.isfinite(fs.last_z) and abs(fs.last_z) >= 2.0:
            flags.append(Flag(2, "shock_5d", fs.name, f"최근 5일 누적 충격 {fs.last_z:+.1f}σ (방향 {'상승' if fs.last_z > 0 else '하락'}). 이 요인에 대한 현재 민감도 {fs.sens_month:.2f}%/σ"))
        # 민감도 급등
        if fs.pct_rank >= 0.9 and fs.trend == "▲":
            flags.append(Flag(3, "sens_spike", fs.name, f"시장이 이 이슈에 새로 민감해짐: 21일 민감도 {fs.sens_month:.2f}%/σ (이력 상위 {100 - fs.pct_rank * 100:.0f}%), 60일 평균의 {fs.trend_ratio:.1f}배"))
        # 감쇠
        if fs.trend == "▼" and fs.trend_ratio <= 0.6 and fs.sens_quarter > fs.sens_year:
            flags.append(Flag(1, "sens_fading", fs.name, f"반응이 식는 중: 21일 민감도가 60일 평균의 {fs.trend_ratio:.1f}배. 이슈가 가격에 반영됐을 가능성"))
        # 부호 반전
        lb = long_betas.get(fs.id, 0.0)
        # 21일 창은 부호가 자주 흔들리므로, 양쪽 베타가 모두 의미 있는 크기이고 최근 설명력이 있을 때만 알린다
        if (fs.sign_recent != 0 and np.sign(lb) != 0 and fs.sign_recent != np.sign(lb)
                and fs.sens_month > 0.5 and abs(lb) > 0.003 and np.isfinite(fs.r2_month) and fs.r2_month > 0.08):
            flags.append(Flag(2, "sign_flip", fs.name, f"관계가 뒤집힘: 1년 베타 {'+' if lb > 0 else '−'} → 최근 21일 {'+' if fs.sign_recent > 0 else '−'}. 이 요인이 이제 반대로 작용"))
        # 뉴스 주의도
        if fs.id.startswith("news_") or fs.id in ("epu", "gpr"):
            z5 = Z[fs.id].iloc[-5:].sum() if fs.id in Z else np.nan
            if np.isfinite(z5) and z5 >= 2.0 and np.isfinite(fs.attention_corr) and fs.attention_corr > 0.1:
                flags.append(Flag(2, "attention_spike", fs.name, f"뉴스 주의도 급등 {z5:+.1f}σ, 뉴스-변동성 상관 {fs.attention_corr:+.2f}: 이 주제가 뉴스에 오를 때 시장이 흔들리는 국면"))
        # 레벨 극단 (레벨형 변수만)
        lv = levels.get(fs.id)
        if lv is not None and len(lv.dropna()) > 200:
            hist = lv.dropna().iloc[-252:]
            cur = float(hist.iloc[-1])
            pr = float((hist < cur).mean())
            if pr >= 0.98 or pr <= 0.02:
                flags.append(Flag(2, "level_extreme", fs.name, f"레벨 {cur:,.2f} 이 최근 1년 분포의 {'상위' if pr >= 0.98 else '하위'} 2% 극단"))
    return flags


def target_flags(name: str, price: pd.Series) -> list[Flag]:
    flags: list[Flag] = []
    p = price.dropna()
    if len(p) < 260:
        return flags
    sma = p.rolling(200).mean()
    dev = (p / sma - 1)
    dev_z = (dev.iloc[-1] - dev.iloc[-252:].mean()) / max(dev.iloc[-252:].std(), 1e-9)
    if abs(dev_z) >= 2:
        flags.append(Flag(2, "target_stretch", name, f"200일선 대비 {dev.iloc[-1]:+.1%} (1년 기준 {dev_z:+.1f}σ) — {'과열' if dev_z > 0 else '과매도'} 구간"))
    dd = p.iloc[-1] / p.iloc[-252:].max() - 1
    if dd <= -0.15:
        flags.append(Flag(2, "target_stretch", name, f"52주 고점 대비 {dd:+.1%}"))
    rv = p.pct_change().rolling(20).std() * np.sqrt(252)
    pr = float((rv.iloc[-252:] < rv.iloc[-1]).mean())
    if pr >= 0.9:
        flags.append(Flag(2, "target_stretch", name, f"20일 실현변동성 {rv.iloc[-1]:.0%} (1년 상위 {100 - pr * 100:.0f}%)"))
    return flags
