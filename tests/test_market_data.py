#!/usr/bin/env python3
"""korea-market-board 데이터·신선도 표기 검증 (표준 라이브러리 unittest).

`data/market.json`이 파싱 가능하고 필수 필드를 갖는지, `scripts/fetch_market.py`의
`session_basis()`가 장중/종가 기준을 바르게 나누는지, `index.html`이 실제 스케줄과
신선도 표기를 담고 있는지 확인한다. 네트워크는 쓰지 않는다.

실행: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))


def _load_fetch_module():
    path = ROOT / "scripts" / "fetch_market.py"
    spec = importlib.util.spec_from_file_location("fetch_market", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fetch_market"] = mod
    spec.loader.exec_module(mod)
    return mod


class MarketJsonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((ROOT / "data" / "market.json").read_text(encoding="utf-8"))

    def test_required_top_level_fields(self):
        d = self.data
        self.assertIs(d["ok"], True)
        for key in ("source", "updated_at", "updated_at_label", "trade_date",
                    "indices", "top", "heatmap", "sectors", "markets", "meta", "errors"):
            self.assertIn(key, d)
        self.assertIsInstance(d["errors"], list)

    def test_updated_at_is_iso_kst(self):
        dt = datetime.fromisoformat(self.data["updated_at"])
        self.assertEqual(dt.utcoffset(), timedelta(hours=9))
        self.assertIsInstance(self.data["updated_at_label"], str)
        self.assertIn("KST", self.data["updated_at_label"])

    def test_indices_and_top_rows_parse(self):
        indices = self.data["indices"]
        self.assertIn("KOSPI", indices)
        self.assertIn("KOSDAQ", indices)
        for key in ("KOSPI", "KOSDAQ"):
            idx = indices[key]
            self.assertIn("price", idx)
            self.assertIn("pct", idx)
        self.assertTrue(self.data["top"], "시가총액 상위 종목이 비어 있다")
        row = self.data["top"][0]
        for key in ("code", "name", "price", "pct", "cap"):
            self.assertIn(key, row)
        self.assertEqual(len(row["code"]), 6)
        if self.data["trade_date"] is not None:
            self.assertEqual(len(str(self.data["trade_date"])), 8)

    def test_session_fields_when_present(self):
        if "session" in self.data:
            self.assertIn(self.data["session"], ("intraday", "close"))
            self.assertIsInstance(self.data["basis"], str)

    def test_sectors_parse(self):
        s = self.data["sectors"]
        self.assertIsNotNone(s)
        self.assertEqual(s["count"], len(s["all"]))
        self.assertEqual(len(s["top"]), min(6, s["count"]))


class SessionBasisTest(unittest.TestCase):
    def test_session_basis_boundaries(self):
        try:
            mod = _load_fetch_module()
        except ModuleNotFoundError as exc:  # pragma: no cover - requests 없는 환경
            self.skipTest(f"fetch_market.py 의존성 없음: {exc}")
        cases = [
            (datetime(2026, 12, 24, 8, 10, tzinfo=KST), "close"),      # 개장 전(08:10 슬롯)
            (datetime(2026, 12, 24, 9, 0, tzinfo=KST), "intraday"),    # 개장
            (datetime(2026, 12, 24, 15, 29, tzinfo=KST), "intraday"),  # 장중 마지막 분
            (datetime(2026, 12, 24, 15, 30, tzinfo=KST), "close"),     # 장마감
            (datetime(2026, 12, 24, 16, 40, tzinfo=KST), "close"),     # 16:40 슬롯
            (datetime(2026, 12, 26, 10, 0, tzinfo=KST), "close"),      # 토요일
        ]
        for now, expected in cases:
            with self.subTest(now=now.isoformat()):
                session, basis = mod.session_basis(now)
                self.assertEqual(session, expected)
                self.assertIn("장중" if expected == "intraday" else "종가", basis)


class IndexHtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_schedule_copy_matches_workflow(self):
        self.assertIn("08:10·16:40", self.html)
        self.assertNotIn("평일 장중 15분 자동 갱신", self.html)

    def test_freshness_markers_present(self):
        self.assertIn("function isStale()", self.html)
        self.assertIn("예약 갱신", self.html)
        self.assertIn("종가 기준", self.html)
        self.assertIn('id="basis"', self.html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
