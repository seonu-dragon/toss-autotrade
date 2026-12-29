# 04. 토스증권 Open API 요점 (스펙 v1.2.15, 2026-09-10 확인)

공식 문서: https://developers.tossinvest.com/docs · LLM 용 요약 https://developers.tossinvest.com/llms.txt
OpenAPI JSON(정본): https://openapi.tossinvest.com/openapi-docs/latest/openapi.json
개요(한도·에러·웹소켓): https://openapi.tossinvest.com/openapi-docs/overview.md

## 준비

1. 토스증권 WTS 로그인 → 설정 → Open API → `client_id` / `client_secret` 발급
2. **허용 IP 관리**에 이 PC 의 공인 IP 등록. 미등록 IP 는 403 (REST·웹소켓 동일)
3. `GET /api/v1/accounts` 로 `accountSeq` 확인 → `.env` 의 `TOSS_ACCOUNT_SEQ`
4. 모의투자(샌드박스) 없음. 실계좌에 1주짜리 소액으로 먼저 검증할 것

## 인증

- `POST /oauth2/token`, `application/x-www-form-urlencoded`, `grant_type=client_credentials&client_id=..&client_secret=..`
- 응답 `{access_token, token_type: Bearer, expires_in}` (예시 86400초). refresh token 없음
- **client 당 유효 토큰 1개. 재발급하면 이전 토큰 즉시 무효화** → `toss_client.py` 는 `data_cache/token.json` 에 캐시해 재사용한다. 다른 프로세스가 같은 키로 재발급하면 401 이 나므로 클라이언트는 401 시 1회 재발급·재시도한다
- 계좌·자산·주문·조건주문 API 는 `X-Tossinvest-Account: {accountSeq}` 헤더 추가

## 엔드포인트 (프로젝트에서 쓰는 것)

| 용도 | 엔드포인트 | 메모 |
|---|---|---|
| 현재가 | `GET /api/v1/prices?symbols=005930,AAPL` | 최대 200개, `lastPrice` 문자열 |
| 일봉 | `GET /api/v1/candles?symbol=&interval=1d&count=200&adjusted=true` | 최신순, 200봉/페이지, `nextBefore` 로 페이지네이션. `interval` 은 `1m`/`1d` 만 |
| 종목 정보 | `GET /api/v1/stocks?symbols=` · `/stocks/all?market=KOSPI&securityType=ETF` | market: KOSPI·KOSDAQ·NYSE·NASDAQ·AMEX·KR_ETC·US_ETC |
| 유의사항 | `GET /api/v1/stocks/{symbol}/warnings` | LIQUIDATION_TRADING·INVESTMENT_WARNING·INVESTMENT_RISK·VI_* |
| 투자자 매매동향 | `GET /api/v1/stocks/{symbol}/investor-trading?count=20` | KR 전용. 개인·외국인·기관·기타법인 일별 |
| 환율 | `GET /api/v1/exchange-rate?baseCurrency=USD&quoteCurrency=KRW` | `rate`(매수환율)·`midRate` |
| 장 운영 | `GET /api/v1/market-calendar/KR` · `/US` | `today.integrated.regularMarket`(KR) / `today.regularMarket`(US) 가 null 이면 휴장 |
| 계좌 | `GET /api/v1/accounts` | `accountSeq`, `accountType: BROKERAGE` |
| 보유 | `GET /api/v1/holdings` | `items[].symbol/quantity/lastPrice/marketCountry`, 합계 `profitLoss.rateAfterCost` |
| 매수가능 | `GET /api/v1/buying-power?currency=KRW` | `cashBuyingPower` |
| 수수료 | `GET /api/v1/commissions` | `commissionRate` (예 0.00015) |
| 주문 | `POST /api/v1/orders` | 아래 규칙 |
| 주문 조회 | `GET /api/v1/orders?status=OPEN` · `/orders/{orderId}` | status: PENDING·PARTIAL_FILLED·FILLED·CANCELED·REJECTED… |
| 정정·취소 | `POST /api/v1/orders/{id}/modify` · `/cancel` | |
| 조건주문 | `POST /api/v1/conditional-orders` | SINGLE·OCO·OTO, `expireDate` 필수 |

심볼: KR 은 6자리 코드(`005930`, `0101N0`), US 는 티커(`AAPL`). 영문·숫자·`.`·`-` 만.

## 주문 규칙

- 본문: `symbol, side(BUY/SELL), orderType(LIMIT/MARKET), quantity, price(LIMIT 필수), timeInForce(DAY/CLS/OPG, 기본 DAY), clientOrderId(멱등키), confirmHighValueOrder`
- **금액 주문** `orderAmount`(달러): US MARKET 전용, 정규장 시작~종료 1시간 전까지만 (`422 amount-order-outside-regular-hours`)
- 소수점 수량: US MARKET SELL 만
- **1억 원 이상** 주문은 `confirmHighValueOrder=true` 없으면 `400 confirm-high-value-order-required`
- `clientOrderId` 를 주면 같은 값의 재요청은 중복 생성되지 않는다 → 이 프로젝트는 `YYYYMMDD-market-symbol-side`
- 주문 불가 시간 `422 order-hours-closed`, 호가단위 오류 `invalid-tick-size`, 한도 초과 `order-limit-exceeded`
- KR 은 투자자지시 거래소 설정이 통합(SOR)이어야 함 (`422 investor-exchange-not-integrated`)

## Rate limit (초당)

| 그룹 | 한도 | 이 프로젝트에서 쓰는 API |
|---|---|---|
| AUTH 5 · ACCOUNT 1 · ASSET 5 | | accounts, holdings |
| MARKET_DATA 15 · MARKET_DATA_CHART 20 | | prices, candles |
| STOCK 5 · STOCK_ALL 1 · STOCK_TRADING_TREND 10 | | stocks, warnings, investor-trading |
| MARKET_INFO 3 | | exchange-rate, market-calendar |
| ORDER 10 · ORDER_INFO 6 (09:00~09:10 은 3) · ORDER_HISTORY 5 | | orders, buying-power, sellable |

429 이면 `Retry-After` 초만큼 대기 후 재시도. 응답 헤더 `X-RateLimit-Limit/Remaining/Reset` 으로 잔여 확인. `toss_client.py` 의 `_RateLimiter` 가 그룹별 최소 간격을 지키고, 429 는 최대 3회 재시도한다.

## 에러 envelope

```json
{"error": {"code": "invalid-tick-size", "message": "...", "data": {...}}}
```
주요 코드: `invalid-token`(401) · 허용 IP 미등록(403) · `unsupported-symbol` · `order-not-found` · `order-hours-closed` · `rate-limit-exceeded` · `maintenance`(500)

## 웹소켓 (이 프로젝트 미사용)

`wss://openapi-ws.tossinvest.com/ws/v1`, Bearer 헤더, 계정당 동시 2연결, 선언형 구독 `[{"type":"trade:us","codes":["AAPL"]}, {"type":"personal:order","codes":["3"]}]`. 일 단위 리밸런싱에는 불필요. 체결 확인은 REST `orders(status="OPEN")` 로 충분.

## 세션 시간 (토스 달력 API 예시값, KST)

- KR: 정규장 09:00~15:30, NXT 프리 08:00~, 애프터 ~20:00 (`integrated` 기준)
- US: 데이마켓 09:00~16:50, 프리 17:00~22:30, 정규 22:30~05:00, 애프터 05:00~07:00 (서머타임 기준; 해제 시 +1h)

## 커뮤니티 도구 (참고)

- 비공식 SDK https://github.com/nbsp1221/tossinvest-openapi (PyPI)
- CLI/MCP https://github.com/JungHoonGhae/tossinvest-cli
- 에이전트 스킬(드라이런 CLI) https://github.com/BEOKS/tossinvest-skill
