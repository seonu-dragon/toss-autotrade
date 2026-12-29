# 01. GitHub·소셜 인기 자동매매 조사 (2026-09-10)

조사 방법: GitHub Search API(스타·생성일·최근 push), Hacker News Algolia, Threads·YouTube 실측(뷰·좋아요·조회수), 웹 검색. Reddit(r/algotrading, r/quant)은 API 차단으로 미수집.

## 1. GitHub: 무게중심이 "봇 코드"에서 "LLM 에이전트 + 일일 리포트"로

| 스타 | 레포 | 생성 | 요지 |
|---|---|---|---|
| 104k | TauricResearch/TradingAgents | 2024-12 | 애널리스트·리스크·PM 을 각각 LLM 에이전트로 둔 다중 에이전트. 8월 v0.4 룩어헤드 수정 |
| 64.9k | ZhuLinsen/daily_stock_analysis | **2026-01** | LLM 다중시장 종목 분석 + 뉴스 + 자동 푸시. 8개월 만에 65k. 매매 코드 없음 |
| 63k | virattt/ai-hedge-fund | 2024-11 | 버핏·멍거 등 페르소나 에이전트 헤지펀드. 성과 수치 미공개 |
| 54k | freqtrade/freqtrade | 2017 | 크립토 봇 프레임워크의 표준 |
| 48k | microsoft/qlib | 2020 | AI 퀀트 플랫폼 |
| 33k | HKUDS/Vibe-Trading | **2026-04** | 자연어 → 리서치·백테스트·알파 벤치·제한적 실주문. 7/12 GitHub 트렌딩 1위, 하루 800 스타 |
| 29k | nautechsystems/nautilus_trader | 2018 | Rust 이벤트 드리븐 엔진 |
| 22k | HKUDS/AI-Trader | 2025 | LLM 들이 $10k 페이퍼 계좌로 경쟁하는 라이브 아레나 |
| 20k | hummingbot/hummingbot | 2019 | 마켓메이킹·차익 봇 |
| 16k | xbtlin/ai-berkshire | **2026-04** | Claude Code/Codex 기반 가치투자 리서치 프레임워크 |
| 12.9k | NoFxAiOS/nofx | 2025-10 | AI 트레이딩 터미널 |
| 7k | TraderAlice/OpenAlice | **2026-02** | "1인 월스트리트" 에이전트 |

최근 한 달 신규 레포는 Polymarket 봇, DeepSeek Harness 퀀트, "agent-native trading harness" 류가 100~300 스타로 몰려 있다.

국내 레포는 규모가 작다: pykrx 1,090, quantylab/rltrader 366, python-kis 288, korea-stock-mcp 175, gameworkerkim/vibe-investing 330(2026 신작).

## 2. 소셜: "코딩 못 해도 Claude Code 로 자동매매 만들었다"

| 채널 | 게시물 | 반응 |
|---|---|---|
| YouTube | 누구나 만들 수 있는 주식 비서 자동화, 매일 아침 7시 클로드가 카톡으로 포트폴리오 관리 (5/28) | **57만 회** |
| YouTube | 코딩 없이 AI 주식 자동매매봇 만드는 방법 (Feat.클로드 코드) (5/7) | 1.1만 회 |
| Threads | 매매 자동화 프로그램 사지 마세요, Codex 하세요 (5/27) | 1.85만 뷰 |
| Threads | 클로드 코드 알려준 지 18시간 만에 아빠가 자동매매 프로그램 만들어옴 (3/21) | 8.3천 뷰, 87 좋아요 |
| Threads | 클로드로 자동매매 페이지 만들고 20만원 테스트 후 접음 (4/1) | 6.5천 뷰 |
| Threads | Claude Code 백테스트가 미래 데이터 참조해서 또 당했다, 검증 어떻게 하세요 (5/23) | 1.6천 뷰, **댓글 30** (반응률 최고) |
| Hacker News | WSJ "AI 가 개인투자자를 미니 퀀트펀드로" (9/6), EdotEnv YC S26 런치 (8월), Claude 봇 Polymarket $1→$3.3M (4월) | 10~40점, 회의적 |
| 언론 | WSJ·Bloomberg(ING vibe coding 트레이딩 시스템)·Technologies.org | "vibe-coding trading" 을 2026 트렌드로 |

## 3. 시사점

1. 대중 관심은 "자동 주문"이 아니라 **"AI 가 매일 분석해서 메신저로 보내주는 것"** 에 있다 (57만 조회 영상, 65k 스타 daily_stock_analysis 가 같은 형태).
2. 사용자 불안의 핵심은 **백테스트 신뢰성(look-ahead)** 이다. TradingAgents 도 8월에 고쳤고 Threads 에서 댓글이 가장 많았다.
3. **국내 오픈소스는 공백**이다. 한국 시장용 에이전트형 분석·브리핑 레포가 300 스타 이하.

## 출처

- https://www.star-history.com/tauricresearch/tradingagents/ · https://trendshift.io/repositories/25527 · https://andrew.ooo/posts/vibe-trading-hkuds-personal-trading-agent-review/
- https://news.ycombinator.com/item?id=49586961 · https://news.ycombinator.com/item?id=49172936 · https://news.ycombinator.com/item?id=47650581
- https://technologies.org/retail-investors-vibe-coding-trading-algorithms/ · https://www.bloomberg.com/news/articles/2026-05-26/ing-s-vibe-coding-ai-is-building-its-new-trading-systems
- https://www.youtube.com/watch?v=ITzgH6CeZns · https://www.youtube.com/watch?v=WhNa086vuyY
- https://www.threads.com/@jbyun9802/post/DWKtLBfkdWk · https://www.threads.com/@kuro_mode/post/DY3XQgfD4mO/ · https://www.threads.com/@builder_sean_/post/DYr6AyBklIL/ · https://www.threads.com/@graphicdesignerpa/post/DWnF-Y_Adfn/
- https://ultralab.tw/en/blog/ai-finance-github-projects-2026
