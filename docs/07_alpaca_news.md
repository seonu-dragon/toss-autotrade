# 07. 뉴스 API (Alpaca News · Benzinga)

작성 2026-09-10. 키는 `.env` 에 둔다 (`.env.example` 참고).

| 키 | 용도 | 확인 |
|---|---|---|
| `ALPACA_API_KEY` / `ALPACA_API_SECRET` | Alpaca 페이퍼 계좌. 시세(IEX)·일봉·**뉴스 REST/웹소켓** | `python scripts/check_alpaca.py` 4종 통과 |
| `BENZINGA_API_KEY` (`bz.` 로 시작) | Benzinga 직접 API. Alpaca 뉴스와 같은 기사 풀 + `channels` 태그, 플랜에 따라 캘린더 API | `run_news.py --source benzinga` 200 확인 |

Alpaca 뉴스는 Benzinga 가 공급하므로 **둘 중 하나만 있어도 된다.** Alpaca 쪽은 페이퍼 계좌만 있으면 무기한 무료(분당 200회)이고, Benzinga 직접 키는 발급 경로에 따라 체험판일 수 있으니 만료되면 Alpaca 로만 운용한다.

## 무엇에 쓰나

뉴스는 **매매 신호가 아니다.** 이 프로젝트에서 뉴스의 역할은 세 가지뿐이다.

1. **관측**: 리밸런싱 전에 보유·후보 ETF 관련 헤드라인을 한 번 훑는다 (`run_news.py --symbols SPY,QQQ,GLD,TLT --days 2`).
2. **회피 필터(추후)**: 특정 심볼의 일별 기사 건수가 평소의 몇 배로 튀면(이벤트 진행 중) 그날 신규 진입을 미룬다. 임계값은 백테스트로 정하기 전엔 켜지 않는다.
3. **민감도 모니터 입력**: `sensitivity/catalog.yaml` 에 `source: alpaca_news` 팩터를 추가하면 GDELT 대신 심볼 단위 뉴스량을 쓴다. GDELT 는 IP 일일 예산 때문에 429 가 잦았는데, Alpaca 는 그 문제가 없다.

## 명령

```bash
python run_news.py --symbols SPY,QQQ,AAPL --days 2              # 헤드라인(KST) + 일별 건수
python run_news.py --symbols NVDA --days 7 --source benzinga    # Benzinga 직접 (채널 태그 포함)
python run_news.py --symbols SPY --days 3 --out reports/news_SPY.md
python run_news.py --volume SPY --start 2025-09-01              # 일별 건수 시계열 → data_cache/news/volume_SPY.csv
python run_news.py --stream --symbols AAPL,TSLA                 # 실시간 웹소켓 (Ctrl+C 종료)
```

## 모듈 (`toss_trade/news.py`)

| 이름 | 역할 |
|---|---|
| `Article` | 정규화 레코드: `id`(`alpaca:123`/`benzinga:456`), `ts`(UTC), `ts_kst`, `headline`, `symbols`, `summary`, `url`, `channels` |
| `AlpacaNews.fetch(symbols, start, end)` | REST 페이지네이션(`next_page_token`), 50건/페이지, 429 는 `Retry-After` 대기 후 3회 재시도 |
| `BenzingaNews.fetch(tickers, start, end)` | `page`/`pageSize`(≤100) 페이지네이션 |
| `dedupe()` | id + (헤드라인, 분) 기준 중복 제거, 시간순 |
| `daily_counts()` | 일별 × 심볼 건수 표 (`ALL` 열 포함) |
| `NewsCache` | `data_cache/news/news_YYYY-MM-DD.jsonl` 에 id 로 병합 |
| `collect(symbols, days)` | 수집 → 캐시 병합 → 기간 내 전체 반환 |
| `fetch_news_volume(symbol, start)` | 일별 건수 시계열, `volume_{SYMBOL}.csv` 증분 캐시. 민감도 모니터 `alpaca_news` 소스가 호출 |
| `stream(on_article, symbols)` | `wss://stream.data.alpaca.markets/v1beta1/news` 구독 (`websockets` 패키지) |

일별 집계 기준일은 UTC 날짜다. 미국 장 기준(동부시간)으로 바꾸면 한국 새벽 기사가 전날로 묶여 리밸런싱 시각(22:35 KST)과 어긋나므로 UTC 로 고정했다.

## 한도·주의

- Alpaca Basic: 분당 200회. `--volume` 으로 1년치 대형주를 처음 받을 때 200페이지쯤 되어 약 1분 걸린다. 이후엔 증분.
- Alpaca `symbols` 없이 호출하면 전체 시장 기사(하루 1~2천 건)라 `--days` 를 크게 잡지 말 것.
- Benzinga 직접 API 는 플랜에 따라 과거 조회 범위·호출량 제한이 다르다. 403/401 이 나면 체험판 만료로 보고 Alpaca 로 전환.
- **Benzinga 직접 키 실측(2026-09-10)**: 한도는 초당 250·분당 4,000 으로 넉넉하지만 `dateFrom/dateTo` 가 무시되고, `tickers=NVDA`·`SPY` 는 0건인데 필터 없는 결과에는 NVDA 가 포함되는 등 **티커 필터가 일관되지 않는다** (AAPL 은 정상). 그래서 `BenzingaNews.fetch` 는 티커 필터 결과가 0건이면 필터 없이 받아 로컬에서 심볼로 거른다. 일별 건수 통계는 Alpaca 로만 만든다.
- 두 소스를 동시에 캐시에 넣어도 `dedupe` 가 같은 기사를 합치지만, 건수 통계는 한 소스로만 뽑는다.
- 웹소켓은 Alpaca 계정당 연결 수 제한이 있으므로 시세 스트림과 뉴스 스트림을 각각 1개만 연다.

## 테스트

```bash
python -m pytest tests/test_news.py -q     # 네트워크 없음: 정규화·중복 제거·페이지네이션·429·캐시·증분 건수
```
