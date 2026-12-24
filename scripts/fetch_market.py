#!/usr/bin/env python3
"""국내주식 실측 보드 데이터 수집 (네이버 금융 공개 엔드포인트 전용).

- 실제 네이버 금융 응답만 쓴다. 모의값·난수·추정치를 만들지 않는다.
- 받지 못한 항목은 null 로 두고 errors 에 사유를 남긴다.
- ETF/ETN 은 stockEndType 과 이름 패턴으로 걸러 지수·종목 목록에서 제외한다.

출력: data/market.json
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "data" / "market.json"

TIMEOUT = 10
RETRIES = 2
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    ),
    "Accept": "application/json,text/xml,*/*",
    "Referer": "https://m.stock.naver.com/",
}

URL_BASIC = "https://m.stock.naver.com/api/index/{code}/basic"
URL_INTEG = "https://m.stock.naver.com/api/index/{code}/integration"
URL_STOCKS = "https://m.stock.naver.com/api/stocks/marketValue/{market}?page=1&pageSize=100"
# 지수 구성종목: 시가총액·거래대금·거래량이 네이버 지수 페이지 표기와 같은 기준으로 내려온다.
URL_ENROLL = "https://m.stock.naver.com/api/index/{code}/enrollStocks?page=1&pageSize={size}"
URL_INDUSTRY = "https://m.stock.naver.com/api/stocks/industry?page=1&pageSize=100"
URL_FCHART = "https://fchart.stock.naver.com/sise.nhn?symbol={symbol}&timeframe=day&count={count}&requestType=0"

# KOSPI200 지수는 네이버 코드가 KPI200 이다(KOSPI200 은 409 StockConflict).
INDEX_CODES = [
    # key, 네이버 코드, 표시 이름
    ("KOSPI", "KOSPI", "코스피"),
    ("KOSDAQ", "KOSDAQ", "코스닥"),
    ("KOSPI200", "KPI200", "코스피200"),
]

FUND_RE = re.compile(
    r"(KODEX|TIGER|ARIRANG|KBSTAR|HANARO|KOSEF|ACE|SOL|RISE|PLUS|TIMEFOLIO|"
    r"WOORI|마이다스|히어로즈|ETN|ETF|레버리지|인버스|합성)",
    re.IGNORECASE,
)

TOP_N = 20       # 시가총액 TOP 목록에 담을 종목 수
HEATMAP_N = 30   # 히트맵에 담을 코스피 시총 상위 종목 수
HISTORY_DAYS = 60


# ------------------------------------------------------------------ helpers

def fetch(url: str) -> requests.Response:
    last = None
    for attempt in range(RETRIES + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            return r
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < RETRIES:
                time.sleep(0.8 * (attempt + 1))
    raise last  # type: ignore[misc]


def fetch_json(url: str):
    return fetch(url).json()


def fetch_daily(symbol: str, count: int = 130):
    """fchart 일봉 XML: data='YYYYMMDD|시가|고가|저가|종가|거래량(천주)'."""
    text = fetch(URL_FCHART.format(symbol=symbol, count=count)).content.decode(
        "euc-kr", errors="replace"
    )
    rows = []
    for raw in re.findall(r'data="([^"]+)"', text):
        parts = raw.split("|")
        if len(parts) < 6:
            continue
        try:
            rows.append(
                {
                    "d": parts[0],
                    "o": float(parts[1]),
                    "h": float(parts[2]),
                    "l": float(parts[3]),
                    "c": float(parts[4]),
                    "v": int(float(parts[5])),  # 천주
                }
            )
        except ValueError:
            continue
    return rows[-HISTORY_DAYS:]


def fnum(value, default=None):
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", "").replace("+", "")
    if s in ("", "-", "N/A", "nan"):
        return default
    try:
        return float(s)
    except ValueError:
        return default


def amount(value, unit_mult):
    """'15,232,939백만' 처럼 단위 글자가 붙은 문자열 → 원 단위 정수."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(round(float(value) * unit_mult))
    s = re.sub(r"[^0-9.\-]", "", str(value))
    if s in ("", "-", "."):
        return None
    try:
        return int(round(float(s) * unit_mult))
    except ValueError:
        return None


def is_plain_stock(s: dict) -> bool:
    kind = s.get("stockEndType")
    name = s.get("stockName") or ""
    if kind and kind != "stock":
        return False
    if FUND_RE.search(name):
        return False
    return True


# ------------------------------------------------------------------ builders

def build_index(code_key: str, code: str, basic: dict, integ: dict | None, history):
    facts = {}
    for item in (integ or {}).get("totalInfos", []):
        facts[item.get("code")] = item.get("value")

    deal = (integ or {}).get("dealTrendInfo") or {}
    breadth = (integ or {}).get("upDownStockInfo") or {}

    def to_int(src, key):
        v = fnum(src.get(key))
        return int(v) if v is not None else None

    flows = None
    if deal:
        p = fnum(deal.get("personalValue"))
        f = fnum(deal.get("foreignValue"))
        i = fnum(deal.get("institutionalValue"))
        if p is not None or f is not None or i is not None:
            flows = {
                # 네이버 금융 지수 수급 표기 단위: 억원
                "unit": "억원",
                "personal": p,
                "foreign": f,
                "institutional": i,
                "date": deal.get("bizdate"),
            }

    br = None
    if breadth:
        br = {
            "rise": to_int(breadth, "riseCount"),
            "fall": to_int(breadth, "fallCount"),
            "steady": to_int(breadth, "steadyCount"),
            "upper": to_int(breadth, "upperCount"),
            "lower": to_int(breadth, "lowerCount"),
        }

    traded_at = basic.get("localTradedAt")
    return {
        "key": code_key,
        "code": basic.get("itemCode") or code,
        "name": basic.get("stockName"),
        "price": fnum(basic.get("closePrice")),
        "change": fnum(basic.get("compareToPreviousClosePrice")),
        "pct": fnum(basic.get("fluctuationsRatio")),
        "status": basic.get("marketStatus"),
        "traded_at": traded_at,
        "open": fnum(facts.get("openPrice")),
        "high": fnum(facts.get("highPrice")),
        "low": fnum(facts.get("lowPrice")),
        "prev_close": fnum(facts.get("lastClosePrice")),
        # 거래량은 '천주', 거래대금은 '백만원' 표기 → 원/주 단위로 환산
        "volume": amount(facts.get("accumulatedTradingVolume"), 1000),
        "trade_value": amount(facts.get("accumulatedTradingValue"), 1000000),
        "breadth": br,
        "flows": flows,
        "history": history or [],
    }


def build_top(raw, limit: int):
    """enrollStocks(list) 또는 marketValue(dict) 응답 → 시가총액 상위 목록."""
    rows = raw if isinstance(raw, list) else (raw or {}).get("stocks", [])
    out, skipped = [], 0
    for s in rows:
        if not is_plain_stock(s):
            skipped += 1
            continue
        cap = amount(s.get("marketValueRaw"), 1)
        if cap is None:
            cap = amount(s.get("marketValue"), 100000000)  # 억원 → 원
        val = amount(s.get("accumulatedTradingValueRaw"), 1)
        if val is None:
            val = amount(s.get("accumulatedTradingValue"), 1000000)  # 백만원 → 원
        vol = amount(s.get("accumulatedTradingVolumeRaw"), 1)
        if vol is None:
            vol = amount(s.get("accumulatedTradingVolume"), 1)  # 주
        out.append(
            {
                "code": s.get("itemCode"),
                "name": s.get("stockName"),
                "price": fnum(s.get("closePriceRaw"), fnum(s.get("closePrice"))),
                "change": fnum(
                    s.get("compareToPreviousClosePriceRaw"),
                    fnum(s.get("compareToPreviousClosePrice")),
                ),
                "pct": fnum(s.get("fluctuationsRatio")),
                "cap": int(cap) if cap is not None else None,
                "trade_value": int(val) if val is not None else None,
                "volume": int(vol) if vol is not None else None,
            }
        )
    out = [r for r in out if r["cap"]]
    out.sort(key=lambda r: r["cap"], reverse=True)
    out = out[:limit]
    for rank, row in enumerate(out, 1):
        row["rank"] = rank
    return out, skipped


def build_sectors(raw: dict):
    groups = []
    for g in raw.get("groups", []):
        pct = fnum(g.get("changeRate"))
        if pct is None:
            continue
        groups.append(
            {
                "name": g.get("name"),
                "pct": pct,
                "total": int(fnum(g.get("totalCount"), 0) or 0),
                "rise": int(fnum(g.get("riseCount"), 0) or 0),
                "fall": int(fnum(g.get("fallCount"), 0) or 0),
                "steady": int(fnum(g.get("steadyCount"), 0) or 0),
            }
        )
    groups.sort(key=lambda x: x["pct"], reverse=True)
    return {
        "count": len(groups),
        "top": groups[:6],
        "bottom": list(reversed(groups[-6:])),
        "all": groups,
    }


# ------------------------------------------------------------------ main

def session_basis(now: datetime) -> tuple[str, str]:
    """지금 시각(KST)이 정규장 시간인지로 스냅샷 기준을 나눈다.

    반환: (session, basis)
      - "intraday" / "장중 스냅샷 (정규장 진행 중)": 평일 09:00~15:29 KST
      - "close" / "종가 기준 (장마감 후 스냅샷)": 그 외 (장마감 후·개장 전·주말)
    """
    minutes = now.hour * 60 + now.minute
    if now.weekday() < 5 and 9 * 60 <= minutes < 15 * 60 + 30:
        return "intraday", "장중 스냅샷 (정규장 진행 중)"
    return "close", "종가 기준 (장마감 후 스냅샷)"


def build_payload() -> dict:
    errors: list[dict] = []

    jobs = {}
    for key, code, _ in INDEX_CODES:
        jobs[f"{key}_basic"] = URL_BASIC.format(code=code)
        jobs[f"{key}_integ"] = URL_INTEG.format(code=code)
    jobs["kospi_enroll"] = URL_ENROLL.format(code="KOSPI", size=max(TOP_N, HEATMAP_N))
    jobs["industry"] = URL_INDUSTRY

    raw: dict[str, object] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(fetch_json, url): name for name, url in jobs.items()}
        for fut, name in futures.items():
            try:
                raw[name] = fut.result()
            except Exception as exc:  # noqa: BLE001
                errors.append({"part": name, "error": type(exc).__name__})
                raw[name] = None

    histories = {}
    for key, code, _ in INDEX_CODES:
        try:
            histories[key] = fetch_daily(code)
        except Exception as exc:  # noqa: BLE001
            errors.append({"part": f"{key}_history", "error": type(exc).__name__})
            histories[key] = []

    indices = {}
    for key, code, label in INDEX_CODES:
        basic = raw.get(f"{key}_basic")
        if not isinstance(basic, dict):
            errors.append({"part": key, "error": "basic unavailable"})
            continue
        integ = raw.get(f"{key}_integ")
        indices[key] = build_index(key, code, basic, integ if isinstance(integ, dict) else None,
                                   histories.get(key))

    top, skipped, top_source = [], 0, None
    if isinstance(raw.get("kospi_enroll"), list) and raw["kospi_enroll"]:
        top, skipped = build_top(raw["kospi_enroll"], max(TOP_N, HEATMAP_N))
        top_source = "index/enrollStocks"
    elif isinstance(raw.get("kospi_stocks"), dict):
        top, skipped = build_top(raw["kospi_stocks"], max(TOP_N, HEATMAP_N))
        top_source = "stocks/marketValue"
    if not top:
        errors.append({"part": "kospi_top", "error": "unavailable"})

    sectors = build_sectors(raw["industry"]) if isinstance(raw.get("industry"), dict) else None
    if sectors is None:
        errors.append({"part": "industry", "error": "unavailable"})

    now = datetime.now(KST)
    session, basis = session_basis(now)
    kospi = indices.get("KOSPI") or {}
    kosdaq = indices.get("KOSDAQ") or {}

    total_value = None
    if kospi.get("trade_value") is not None and kosdaq.get("trade_value") is not None:
        total_value = kospi["trade_value"] + kosdaq["trade_value"]

    payload = {
        "ok": bool(indices),
        "source": "네이버 금융 (m.stock.naver.com)",
        "updated_at": now.isoformat(timespec="seconds"),
        "updated_at_label": now.strftime("%Y-%m-%d %H:%M") + " KST",
        "session": session,
        "basis": basis,
        "trade_date": (kospi.get("flows") or {}).get("date") or None,
        "indices": indices,
        "top": top[:TOP_N],
        "heatmap": top[:HEATMAP_N],
        "sectors": sectors,
        "markets": {
            "kospi_trade_value": kospi.get("trade_value"),
            "kosdaq_trade_value": kosdaq.get("trade_value"),
            "total_trade_value": total_value,
        },
        "meta": {
            "filters": "ETF/ETN 제외 (stockEndType, 운용사 브랜드명)",
            "excluded_funds": skipped,
            "top_n": TOP_N,
            "heatmap_n": HEATMAP_N,
            "history_days": HISTORY_DAYS,
            "top_source": top_source,
        },
        "errors": errors,
    }
    return payload


def main() -> int:
    payload = build_payload()
    if not payload.get("ok") or not payload.get("indices"):
        print("수집 실패: 지수를 하나도 받지 못했습니다.", file=sys.stderr)
        print(json.dumps(payload.get("errors"), ensure_ascii=False), file=sys.stderr)
        return 1
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_PATH.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, OUT_PATH)
    print(f"wrote {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")
    print(f"  session={payload.get('session')} basis={payload.get('basis')}")
    for key, idx in payload["indices"].items():
        print(f"  {key}: {idx.get('price')} ({idx.get('pct')}%) status={idx.get('status')}")
    print(f"  top={len(payload['top'])} sectors={payload['sectors']['count'] if payload['sectors'] else 0} "
          f"errors={payload['errors']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
