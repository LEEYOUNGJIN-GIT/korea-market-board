# korea-market-board

국내주식 실측 보드 — 노션 `국내주식` 페이지 임베드용 GitHub Pages 사이트.

- 데이터: 네이버 금융 공개 엔드포인트(`m.stock.naver.com`, `fchart.stock.naver.com`) 실측 응답만 사용
- 모의값·난수 없음. 받지 못한 항목은 `null` + `errors`로 표시
- ETF/ETN 제외 (`stockEndType`, 운용사 브랜드명 필터)
- 갱신: 평일 09:00~15:45 KST 15분 간격 GitHub Actions (`.github/workflows/update-market.yml`)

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

## 파일

- `scripts/fetch_market.py` — 데이터 수집 → `data/market.json`
- `index.html` — 프론트엔드 (외부 CDN 없음, 순수 SVG 차트·트리맵)
- `data/market.json` — 최신 스냅샷

## 로컬 실행

```bash
pip install requests
python scripts/fetch_market.py
python -m http.server 8000   # http://localhost:8000
```

## 데이터 기준

- 지수: 코스피(`KOSPI`), 코스닥(`KOSDAQ`), 코스피200(`KPI200` — 네이버 코드, `KOSPI200`은 409)
- 일봉 추이: `fchart.stock.naver.com/sise.nhn?timeframe=day` 최근 60거래일
- 시가총액·거래대금: 지수 구성종목 목록 `api/index/KOSPI/enrollStocks`(시총 내림차순, 네이버 지수 페이지와 같은 기준). 실패 시 `api/stocks/marketValue/KOSPI`로 대체
- 투자자별 매매동향: 지수 integration `dealTrendInfo` — 단위 **억원**
- 거래대금: 지수 integration `accumulatedTradingValue`("백만" 표기) → 원 환산

> 수치는 네이버 금융 표기 기준이며 지연·정정될 수 있다. 투자 판단의 근거로 쓰지 않는다.
