# korea-market-board

국내주식 실측 보드 — 노션 `국내주식` 페이지 임베드용 GitHub Pages 사이트.

- 데이터: 네이버 금융 공개 엔드포인트(`m.stock.naver.com`, `fchart.stock.naver.com`) 실측 응답만 사용
- 모의값·난수 없음. 받지 못한 항목은 `null` + `errors`로 표시
- ETF/ETN 제외 (`stockEndType`, 운용사 브랜드명 필터)
- 갱신: 평일 08:10·16:40 KST 하루 2회 GitHub Actions (`.github/workflows/update-market.yml`, `cron: 10 23 * * 0-4` / `40 7 * * 1-5` UTC)
  - 장 마감 후 종가 기준 스냅샷 — 장중 15분 간격 갱신은 하지 않는다(GitHub Actions `schedule`이 수십 분~수 시간 지연되어 장중 갱신이 사실상 불가)
  - GitHub schedule 지연으로 실제 반영 시각은 슬롯보다 수 시간 늦을 수 있다. 화면의 기준 시각·`장중`/`종가 기준` 배지·오래된 데이터 경고로 신선도를 확인하고, 장중 값이 필요하면 `workflow_dispatch`로 수동 실행한다.

## 보기

| URL | 내용 |
| --- | --- |
| `/` | 전체 통합 보드 |
| `?view=heatmap` | 코스피 시가총액 상위 히트맵 (면적=시총, 색=등락률) |
| `?view=kospi` | 코스피 지수·차트·등락 종목 수·수급 |
| `?view=kosdaq` | 코스닥 지수·차트·등락 종목 수·수급 |
| `?view=top10` | 시가총액 TOP 10 (시가총액순/등락률순 전환) |
| `?view=breadth` | 상승·하락·보합 종목 수, 거래대금, 투자자별 순매수 |
| `?view=sectors` | 업종별 등락률 TOP/BOTTOM + 전체 79개 업종 |

기준 시각(`updated_at`)은 화면 상단·하단에 표시되며, 5분마다 `data/market.json`을 다시 읽는다.

### 신선도 표기 (`session` · `basis`)

- `data/market.json`의 `session`은 수집 시각이 정규장 안이면 `intraday`, 그 밖(장마감 후·개장 전·주말)이면 `close`이며, `basis`는 `장중 스냅샷 (정규장 진행 중)` 또는 `종가 기준 (장마감 후 스냅샷)` 문구다.
- 화면 상단 배지는 `session`을 따라 `장중`/`종가 기준`을 보여주고, 기준 시각 옆에 `basis`를 함께 적는다. `updated_at`이 가장 최근 예약 슬롯(평일 08:10·16:40 KST)보다 오래되어 있으면(8시간 유예 후) 상단에 `⚠ 최근 예약 갱신이 반영되지 않았습니다` 경고를 띄운다.
- `session`·`basis`가 없는 옛 `market.json`은 지수 `status`(OPEN/CLOSE)로 배지를 대신한다.

## 파일

- `scripts/fetch_market.py` — 데이터 수집 → `data/market.json`
- `index.html` — 프론트엔드 (외부 CDN 없음, 순수 SVG 차트·트리맵)
- `data/market.json` — 최신 스냅샷
- `tests/test_market_data.py` — `market.json` 파싱·필수 필드·신선도 메타 검증 (표준 라이브러리 unittest)

## 로컬 실행

```bash
pip install requests
python scripts/fetch_market.py
python -m http.server 8000   # http://localhost:8000
python -m unittest discover -s tests -v   # market.json 파싱 검증
```

## 데이터 기준

- 지수: 코스피(`KOSPI`), 코스닥(`KOSDAQ`), 코스피200(`KPI200` — 네이버 코드, `KOSPI200`은 409)
- 일봉 추이: `fchart.stock.naver.com/sise.nhn?timeframe=day` 최근 60거래일
- 시가총액·거래대금: 지수 구성종목 목록 `api/index/KOSPI/enrollStocks`(시총 내림차순, 네이버 지수 페이지와 같은 기준). 실패 시 `api/stocks/marketValue/KOSPI`로 대체
- 투자자별 매매동향: 지수 integration `dealTrendInfo` — 단위 **억원**
- 거래대금: 지수 integration `accumulatedTradingValue`("백만" 표기) → 원 환산

> 수치는 네이버 금융 표기 기준이며 지연·정정될 수 있다. 투자 판단의 근거로 쓰지 않는다.
