# toss-autotrade

토스증권 Open API 로 국내·미국 ETF 를 **규칙 기반으로 리밸런싱**하는 자동매매 프로젝트.
2026-09-10 에 GitHub·소셜 인기 자동매매 저장소 18개를 전수 분석한 결과를 바탕으로 설계했다
(조사 보고서는 `docs/` 참조).

## 한 줄 요약

> 비용 반영 후 Buy&Hold 를 이긴다고 **검증된** 오픈소스 전략은 없었다. 반복해서 살아남은 것은
> "추세추종 + 변동성 목표" 와 "지수 풋매도" 두 가지뿐이고, 둘 다 **수익 향상이 아니라 낙폭 절반 축소** 전략이다.
> 이 프로젝트는 그중 토스 API 로 구현 가능한 전자를, 국내는 ETF 단위 듀얼 모멘텀(42 거래일), 미국은 추세+200일선+변동성 목표(21 거래일)로 나눠 구현한다.

## 폴더 구조

```
toss-autotrade/
├── README.md                       ← 이 문서
├── config.yaml                     ← 전략·비용·리스크 설정 (근거는 docs/03)
├── .env.example                    ← 토스 API 키 템플릿 (.env 로 복사)
├── run_backtest.py                 ← 백테스트 + 워크포워드
├── run_rebalance.py                ← 리밸런싱 (dry / live)
├── run_sensitivity.py              ← 시장 민감도 모니터 (이슈별 민감도·추세·과거 반응·이상 낌새, 판단은 사용자)
├── run_news.py                     ← 뉴스 조회 (Alpaca News/Benzinga: 헤드라인·일별 건수·실시간 스트림, 신호 아님)
├── scripts/check_alpaca.py         ← Alpaca 키 검증 (계좌·IEX 체결·일봉·뉴스)
├── sensitivity/                    ← catalog.yaml(대리변수 30여 개)·sources·model·history·anomalies·report
├── reports/                        ← 실행하면 생기는 결과 (저장소에는 없음)
├── toss_trade/
│   ├── toss_client.py              ← 토스 Open API 클라이언트 (인증·rate limit·재시도)
│   ├── data.py                     ← 시세 로더 (백테스트 FDR / 라이브 토스 캔들)
│   ├── indicators.py               ← 모멘텀·이평·실현변동성·52주고점
│   ├── news.py                     ← Alpaca News·Benzinga 클라이언트, 일별 캐시, 심볼별 뉴스량(민감도 `alpaca_news` 소스)
│   ├── strategies/
│   │   ├── base.py                 ← 듀얼 모멘텀 + 변동성 목표 공통 로직
│   │   ├── kr_etf_momentum.py      ← 국내 (ETF 5종 + 국고채 현금, 42일)
│   │   └── us_trend_vol.py         ← 미국 (SPY/QQQ/GLD/TLT + BIL, 200일선, 21일)
│   ├── backtest.py                 ← lag-1·비용·부트스트랩 CI·과적합 플래그·워크포워드
│   ├── portfolio.py                ← 목표비중 → 주문 (호가단위·매도우선·예산제한)
│   └── risk.py                     ← 가드 (휴장·유의종목·계좌낙폭·고액주문·중단파일)
├── tests/                          ← 네트워크 없는 단위 테스트 22개
└── docs/
    ├── 01_popular_repos_survey.md  ← GitHub·소셜 인기 자동매매 조사
    ├── 02_strategy_evidence.md     ← 어떤 전략이 실제로 돈이 됐나 (18개 레포 검증)
    ├── 03_kr_vs_us_strategy.md     ← 국내 vs 미국 차이 분석 + 채택 전략 + 백테스트 결과
    ├── 04_toss_api_notes.md        ← 토스 Open API 요점 (엔드포인트·한도·주문 규칙)
    ├── 06_sensitivity_monitor.md   ← 민감도 모니터 설계·읽는 법·플래그 정의
    └── 07_alpaca_news.md           ← 뉴스 API 키·용도(관측·회피 필터·민감도 입력)·명령·한도
```

## 설치

```bash
cd toss-autotrade
pip install -r requirements.txt
copy .env.example .env      # 토스 WTS > 설정 > Open API 에서 발급한 키 입력, 허용 IP 등록
python -m pytest tests -q   # 22 passed
```

## 사용 순서

```bash
# 1) 백테스트 (2016~, lag-1, 비용 포함, 벤치마크 비교, 과적합 플래그)
python run_backtest.py --market kr
python run_backtest.py --market us --walk-forward

# 2) 계좌 확인 → .env 의 TOSS_ACCOUNT_SEQ 에 accountSeq 기입
python run_rebalance.py --accounts

# 3) 드라이런 (주문 안 냄). API 키가 아직 없으면 --data fdr 로 신호만 확인
python run_rebalance.py --market kr --mode dry
python run_rebalance.py --market us --mode dry --data fdr

# 4) 실주문 (.env TOSS_LIVE=1 필요). 주기 미도래면 자동 종료, --force 로 강제
python run_rebalance.py --market kr --mode live
```

권장 실행 시각: **KR 08:40~08:55 KST**(전일 종가 신호, 개장 지정가), **US 22:35~23:00 KST**(정규장 개장 직후. 서머타임 해제 후 23:35~).
Windows 작업 스케줄러에 각각 등록하면 된다. 리밸런싱 주기(KR 42·US 21 거래일)는 `data_cache/state_{market}.json` 으로 자동 관리된다.

## 시장 민감도 모니터 (자동매매와 별도, 판단 보조)

```bash
python run_sensitivity.py --market kr --targets 005930     # 코스피·코스닥·삼성전자
python run_sensitivity.py --market us --no-news           # GDELT 뉴스량 생략(빠름)
```
지금 시장이 어떤 이슈(금리·환율·전쟁·정책·AI 등 30여 개 대리변수)에 얼마나 민감한지, 그 민감도가 커지는지 식는지,
과거에 그 변수가 크게 움직인 날 지수는 어땠는지, 지금 확인할 이상 낌새를 `reports/*.html` 로 만든다. 상세는 `docs/06`.

## 백테스트 결과 요약 (2016-01 ~ 2026-09, 비용 포함, lag-1)

| 시장 | 전략 | CAGR | Sharpe | MDD | 최악 월 | 벤치 CAGR / Sharpe / MDD | 워크포워드 OOS Sharpe [95% CI] |
|---|---|---|---|---|---|---|---|
| KR | ETF 듀얼모멘텀 42일 + 변동성 10% | +12.9% | 1.20 | −16.6% | −5.5% | KODEX200 +17.9% / 0.80 / −40.8% | 1.19 [0.38, 2.01] |
| US | 추세+200일선+변동성 12% 21일 | +10.0% | 0.85 | −24.1% | −9.1% | SPY +15.1% / 0.89 / −33.7% | 0.84 [0.17, 1.53] |

- 두 시장 모두 **절대수익은 벤치마크보다 낮고, 위험조정수익과 낙폭은 개선**된다. 조사 결론과 정확히 같은 모양이다.
- 자가진단 플래그(Sharpe>5, 후반 감쇠, CI 가 0 포함 등) 없음. 상세 변형 실험은 `docs/03` 참조.
- 미국은 2016~2026 강세장에서 SPY 보유의 Sharpe 를 근소하게 못 넘는다. 추세 전략의 값은 하락장 방어에 있으므로 이 기간만으로 우열을 가리지 말 것.

## 안전장치

| 가드 | 동작 |
|---|---|
| `TOSS_LIVE=1` + `--mode live` | 둘 다 있어야 주문 전송 |
| `HALT` 파일 | 존재하면 즉시 중단. 계좌 손익률이 `risk.drawdown_kill`(−15%) 이하면 자동 생성 |
| 휴장 확인 | `/market-calendar` 로 정규장 없으면 생략 |
| 유의종목 | 정리매매·투자경고·투자위험 종목 매수 차단 (KR) |
| 고액주문 | 1억 원 / 7만 달러 이상은 `--allow-high-value` 없으면 거부 |
| 멱등키 | `clientOrderId = YYYYMMDD-market-symbol-side` 로 중복 주문 방지 |
| 레버리지 금지 | `max_exposure ≤ 1.0` 강제, 매수 예산은 현금+예상 매도금 이내 |

## 하지 않는 것 (조사 결과 근거)

- 개별 종목 RSI·볼린저 평균회귀, 지표 조합 hyperopt, 단일 종목 강화학습, LLM 이 매매 신호를 내는 구조. 전부 봉인 홀드아웃에서 붕괴했거나 저자가 부인한 방식이다.
- 무손절 물타기(NFI 형). 백테스트 승률 100% 는 월 리셋 구조의 산물이고 꼬리 손실이 숨는다.
- 분 단위 단타. 토스 REST 는 초당 한도가 낮고 (주문 10회/초), 수수료·슬리피지가 엣지를 지운다.

## 관련 프로젝트

- [kiwoom-etf-autotrade](https://github.com/seonu-dragon/kiwoom-etf-autotrade): 키움 API 기반 국내 ETF 듀얼 모멘텀. 이 프로젝트의 국내 전략은 그 검증 설정(126일, 42일, 현금 114260)을 토스 API 로 옮긴 것이다.
- [Mir_US_Stocks](https://github.com/seonu-dragon/Mir_US_Stocks): 미국·국내 주식 대시보드. 개별 종목 팩터 검증 결과(국내 전부 미통과)가 여기서 ETF 단위 전략을 택한 근거다.

## 면책

연구용 코드이며 투자 권유가 아니다. 백테스트 성과는 미래 수익을 보장하지 않는다.
