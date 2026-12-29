# 02. 어떤 전략이 실제로 돈이 됐나 — 실코드 레포 18개 검증 (2026-09-10)

01 조사 목록에서 **실제 매매·백테스트 코드가 있는 레포만** 골라 전략 로직과 공개 성과를 대조했다.
세 갈래(암호화폐 봇 / LLM 에이전트 / 고전 퀀트·ML)로 나눠 원문 README·전략 파일·논문·이슈·독립 재현 논문을 읽었다.

## 결론

**비용을 반영한 뒤에도 Buy&Hold 를 이겼다고 검증된 전략은 한 건도 없다.** 다만 "돈을 잃지 않으면서 위험을 줄인" 전략군은 두 가지가 반복해서 살아남았다:
① 추세추종 + 변동성 스케일링, ② 지수 풋 매도(옵션 프리미엄).

## 전략군별 성과 근거

| 전략군 | 대표 코드 | 공개된 성과 | 판정 |
|---|---|---|---|
| 무손절 물타기·그라인드 DCA | NostalgiaForInfinity (freqtrade) | 현물 2025 +75~100%, 시장 −57% 구간에서 양수. 선물 3배 최악 월 −17%, MDD 27% | 조건부. **매월 지갑 리셋** 백테스트라 물린 포지션 이월 손실이 사라짐. 라이브 공개 수치 0 |
| 추세추종 + 변동성 스케일링 | momentum-lab, quant-trading Oil Money | GLD 테스트 CAGR 36~54% vs 보유 24%. NOK 모멘텀 트레이드당 +2% | 방향은 맞으나 강세장 표본. 저자가 결과표를 내림. **MDD 축소 효과만 일관** |
| 지수 풋 매도 (Wheel) | thetagang | 봇 실적 없음. CBOE PUT 지수 30년 연 10.1%·Sharpe 0.67·MDD −33% vs S&P 9.8%·0.47·−51% | 유일하게 학술적으로 지속되는 프리미엄. 초과수익 아닌 **낙폭 절반** 전략 |
| 평균회귀·페어·RSI | quant-trading | NVDA/AMD 페어 +5.5% 후 공적분 붕괴. FX Lasso 홀드아웃 Sharpe −0.16 | **실패**. 저자 본인 "RSI 는 헛소리, 다이버전스 포기" |
| 지표 hyperopt 조합 | freqtrade-strategies 60여 개 | 2018 20일 표 하나뿐, 2026-08-05 메인테이너가 "오해 소지"로 삭제 | 커브피팅 표본. 익절 1% vs 손절 10% 구조라 손익분기 승률 92.7% |
| 그리드·트레일링 | chrisleekr binance-trading-bot, OctoBot | 수치 0건. 저자 "실자금 비권장" | 횡보장 수익·추세장 손실이 구조적 |
| ML·강화학습 | ML4T 케이스 9건, pybroker, rltrader | ML4T 검증 Sharpe 1~3 이 봉인 홀드아웃에서 −0.49~+0.5, EW 보유를 이긴 사례 0. pybroker 예제 Sharpe 0.04 | **거의 전부 과적합**. 예외는 월별 저빈도 횡단면 팩터(홀드아웃 +1.77, CI 가 0 포함) |
| LLM 에이전트 판단 | TradingAgents, ai-hedge-fund, AI-Trader, gpt-bitcoin | 논문 Sharpe 8.2 는 3종목·3개월·비용 0. 독립 1년 재현 순 Sharpe 0.22, 5종목 중 4개 보유 이하. 라이브 5주: 미국 6모델 중 3개만 QQQ 초과, A주 0/6, 크립토 1/6. 실전 함대 승률 41% vs 리테일 50% | **증거 없음**. 컷오프 이후 알파 −15~−22%p 붕괴 = 훈련 데이터 기억 |

## 갈래별 세부

### A. 암호화폐 봇

| 레포 | 로직 | 성과·출처 | 캐비앗 |
|---|---|---|---|
| freqtrade-strategies (★5.5k) | 5분봉 지표 조합 26+30+7개, 대부분 hyperopt 산출물. ROI 5%→1% 사다리, 손절 −10% | README 표(2018-01 20일) 를 2026-08-05 커밋 e5e1791c 로 삭제. 이슈 #337 "재현 불가" | 손익 비대칭: 1% 익절 12.75회 = 손절 1회 |
| NostalgiaForInfinity (★3.4k) | 79,208줄. 손절 −99%, grind/rebuy/derisk 로 물타기. 진입 태그 100여 개 | CI 백테스트(월 리셋, 10,000 USDT): Kucoin 2025 +74.7%(시장 −57.5%), 2026 1~8월 +17%; Binance 선물 3x 2024 +362%(합산) | 월 리셋이라 장기 물림 리스크 미측정, 고정 페어리스트 생존편향, 라이브 수치 0 |
| binance-trading-bot (★5.6k) | 트레일링 그리드 매수(최저가 추종) + 트레일링 매도. 손절 기본 off | 수치 0. "test project, 수익 보장 못 함" | 하락장 bag holding |
| OctoBot / Jesse | grid·DCA·AI 모드 / 프레임워크(Monte Carlo·유의성 검정 도구) | OctoBot "ETH/BTC 8%" 이미지 1장. Jesse "수익 전략 제공 안 함" 명시 | Jesse 의 검증 도구가 오히려 유용 |
| gpt-bitcoin (★289) | 30일봉+지표+뉴스+공포탐욕+차트 스크린샷을 GPT-4o 에 넣어 buy/sell/hold JSON | 조코딩 라이브 2개월 +35%(본인: 보유가 더 이득), okky 사용자 1개월 −11.6%(시장 −9.8%) | 백테스트 불가, 표본 2건, 둘 다 B&H 이하 |

### B. LLM 에이전트

| 레포 | 성과 주장 | 검증 결과 |
|---|---|---|
| TradingAgents (★104k) | arXiv 2412.20138 Table 1: 2024-01~03 AAPL/GOOGL/AMZN CR 23~27%, Sharpe 5.6~8.2 (B&H −5~+17%) | 이슈 #168 재현: AAPL 동일 기간 **−25.4%**, 2025 뉴스가 2024 백테스트에 유입. v0.3~0.4 에서 룩어헤드 8건 이상 수정했으나 논문 미재실행. README 에 "재현 보장 안 함" 추가. *The Alpha Illusion*(2605.16895) 1년 재현: 순 Sharpe 0.43→0.22, 5종목 중 4개 B&H 이하 |
| ai-hedge-fund (★63k) | 없음 (교육용 명시) | 사용자 보고 +210%/Sharpe 11 은 계산 버그(#203) |
| AI-Trader (★22k) | 라이브 페이퍼 5주(2025-10~11): DeepSeek +8.4%, MiniMax +9.6% vs QQQ +1.9% | 룩어헤드 無이나 6모델 다중비교·5주. A주 0/6, 크립토 1/6 벤치 초과. 논문 초록 "most agents poor returns" |
| Vibe-Trading (★33k) | 452 알파 IC 연구 1편: GTJA 191 중 생존 5% | 전략 PnL·라이브 실적 없음. Shadow Account PnL 0.00 버그(#1217) 등 최근까지 수정 중 |
| DXAI continuous-record (arXiv 2609.05663) | 실전 3,505 볼트 + 500 에이전트 함대 6개월 | 승률 41% vs 리테일 50%, 고정 2%/4% 브래킷이 LLM 재량 청산보다 +39bp 우수 |

독립 벤치마크: Look-Ahead-Bench(2601.13770) 컷오프 전/후 알파 +20.7%→−1.0%; StockBench(2510.02209) 최고 모델 2.5% vs B&H 0.4%; KTD-Fin 종목선택 알파 ≈0~음수; Agentic Trading 서베이 77편 중 재현성 기준 충족 0편.

### C. 고전 퀀트·ML

| 레포 | 규칙 | 결과 | 저자 경고 |
|---|---|---|---|
| je-suis-tm/quant-trading (★10.7k) | MACD·AO·페어·하이킨아시·런던 돌파·Dual Thrust·SAR·볼린저·RSI·Oil Money·Monte Carlo·포트폴리오 최적화 | Oil Money NOK 모멘텀 +2%/트레이드(2017-11 이후 붕괴). Monte Carlo 방향 적중 = 동전. Markowitz 인샘플 1위→OOS 최하위 | "riskless stat-arb 없다", "RSI 는 bull shit", "house of cards" |
| momentum-lab (★101, 2026-08) | 26 전략 × 29만 조합 | v0.1 GLD: Regime Aware test CAGR 36%, TSMOM 49%, B&H 24% (강세장) | v0.6 에서 결과표 삭제, "보편 최적전략 주장 안 함", 자체 감사 P1 결함 6건 |
| thetagang (★2.7k) | 델타 0.30·DTE 45 현금담보 풋, P&L 90% 또는 DTE≤15 롤, 배정 시 커버드콜 | 봇 실적 없음. CBOE PUT 1986~2015 연 10.1%/Sharpe 0.67/MDD −33% vs S&P 9.8%/0.47/−51% | IV>RV 가정 깨지면 손실 |
| pybroker (★3.5k) | 선형회귀 walk-forward 예제 | NVDA·AMD 2017~22 총수익 10.4%, **Sharpe 0.038** | "선형회귀는 부적합" |
| rltrader (★366) | A2C/PPO, 삼성전자·카카오·POSCO 2018~19 학습 → 2020~21 테스트 | 수익률 숫자 없음 | "학습 결과 들쭉날쭉", 비용 없이 학습 권고 |
| ML4T 3판 (★20.9k) | 케이스스터디 9건, 봉인 홀드아웃 | US 패널 Sharpe 2.03→**−0.49**, ETF 1.15→0.23(EW 1.36 에 패배), 옵션 스트래들 비용 후 전부 음수 | "검증 1~3 → 홀드아웃 0 근처" |
| qsx-strategy-score (★910) | 백테스트 신뢰성 채점 | 기준: 이력 ≥2년, 거래 ≥10, Sharpe>5·CAGR>100% 플래그, 70/30 후반 감쇠, 자기상관>0.3 | 이 프로젝트 `backtest.sanity_flags` 의 원형 |

## 왜 백테스트와 실전이 다른가

- **룩어헤드**: TradingAgents 뉴스·매크로·펀더멘털 미래 유출. Threads 최다 댓글 게시물("Claude Code 백테스트가 미래 데이터 참조")과 같은 문제.
- **비용 0 가정**: quant-trading, TradingAgents, freqtrade-strategies 모두. ML4T 스트래들은 비용 그리드 32행 전부 음수 전환.
- **표본 선택**: 강세장 자산(GLD 2024~25, NVDA, 삼성전자·카카오 2020~21)에 롱 편향 전략.
- **월 리셋·모델 다중비교**: NFI 승률 100%·MDD 0%, AI-Trader 5주 Sharpe 4 는 구조가 만든 착시.

## 실무 함의 → 이 프로젝트의 설계 원칙

1. **쓸 것**: 추세 필터(장기 이평·절대 모멘텀) + 변동성 목표 포지션 사이징. 기대치는 "낙폭 절반", 초과수익 아님.
2. **버릴 것**: RSI·볼린저 평균회귀, hyperopt 지표 조합, 단일 종목 RL, LLM 매매 신호.
3. **검증 최소선**: 이력 2년+, 거래 10회+, Sharpe>5 면 결함 의심, 70/30 후반 감쇠, 블록 부트스트랩 CI, 워크포워드 OOS.

## 출처

TradingAgents 논문 https://arxiv.org/abs/2412.20138 · 이슈 #168 https://github.com/TauricResearch/TradingAgents/issues/168 · Alpha Illusion https://arxiv.org/abs/2605.16895 · Look-Ahead-Bench https://arxiv.org/abs/2601.13770 · AI-Trader 논문 https://arxiv.org/abs/2512.10971 · DXAI https://arxiv.org/abs/2609.05663 · StockBench https://arxiv.org/abs/2510.02209 · NFI 결과 https://github.com/iterativv/NostalgiaForInfinity/tree/main/docs/backtest-results · freqtrade-strategies 삭제 커밋 https://github.com/freqtrade/freqtrade-strategies/commit/e5e1791c · 이슈 #337 https://github.com/freqtrade/freqtrade-strategies/issues/337 · gpt-bitcoin 후기 https://www.threads.com/@youtubejocoding/post/DCp-2EeTc7g · https://okky.kr/articles/1528250 · quant-trading https://github.com/je-suis-tm/quant-trading · momentum-lab v0.1 https://github.com/nmj94/momentum-lab/blob/e4d1e8c7/README.md · thetagang https://github.com/brndnmtthws/thetagang/blob/main/thetagang.toml · CBOE PUT https://www.cxoadvisory.com/equity-options/performance-of-cboe-putwrite-indexes/ · pybroker https://www.pybroker.com/en/latest/notebooks/6.%20Training%20a%20Model.html · ML4T https://github.com/stefan-jansen/machine-learning-for-trading/tree/main/case_studies · qsx https://github.com/jianweiweng05/qsx-strategy-score
