import datetime as dt
import io
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import pandas as pd
from app import nisa

class NisaTest(unittest.TestCase):
    def registry(self):
        return {"growth_jpx":{"1305":None,"1306":None},"growth_imaj":{"1343":None,"1599":"2030-01-01"},"tsumitate":[nisa.norm("iFreeETF TOPIX（年1回決算型）")],"exclusions":["9999"]}
    def row(self,code,cat="stock",name="テスト"):
        return {"code":code,"category":cat,"name":name,"markets":["jpx"]}
    def test_stock_and_exclusion(self):
        self.assertTrue(nisa.classify(self.row("7203"),self.registry())["nisa_growth"])
        self.assertFalse(nisa.classify(self.row("9999"),self.registry())["nisa_growth"])
        self.assertFalse(nisa.classify(self.row("7203"),self.registry())["nisa_tsumitate"])
    def test_future_start_and_reit(self):
        self.assertFalse(nisa.classify(self.row("1599","etf"),self.registry(),dt.date(2026,11,28))["nisa_growth"])
        self.assertTrue(nisa.classify(self.row("1343","trust"),self.registry())["nisa_growth"])
    def test_tsumitate_name_width_and_parentheses(self):
        v=nisa.classify(self.row("1305","etf","ｉＦｒｅｅＥＴＦ　ＴＯＰＩＸ（年１回決算型）"),self.registry())
        self.assertTrue(v["nisa_tsumitate"])
        self.assertTrue(v["nisa_growth"])
    def test_unavailable_is_not_assumed_eligible(self):
        registry={k:None for k in self.registry()}
        self.assertIsNone(nisa.classify(self.row("7203"),registry)["nisa_growth"])
        self.assertIsNone(nisa.classify(self.row("1305","etf"),registry)["nisa_tsumitate"])
    def test_partial_lists_do_not_imply_ineligibility(self):
        registry=self.registry();registry["growth_imaj"]=None
        self.assertIsNone(nisa.classify(self.row("1343","trust"),registry)["nisa_growth"])
        self.assertTrue(nisa.classify(self.row("1305","etf"),registry)["nisa_growth"])
    def test_workbook_headers_dates_and_alphanumeric_codes(self):
        rows=[["銘柄コード","成長投資枠取扱可能日"]]+[[1305+i,dt.datetime(2024,1,1)] for i in range(12)]+[["123A",dt.datetime(2030,1,1)]]
        output=io.BytesIO()
        with pd.ExcelWriter(output,engine="openpyxl") as writer:pd.DataFrame(rows).to_excel(writer,index=False,header=False)
        records=nisa.workbook_records(output.getvalue())
        self.assertEqual(records["1305"],"2024-01-01");self.assertEqual(records["123A"],"2030-01-01")
        self.assertEqual(nisa.code(13050),"1305")
    def test_current_exclusions_and_empty_page(self):
        html="<h2>現在の指定状況</h2><table><tr><th>コード</th><th>銘柄名</th></tr><tr><td>123A</td><td>テスト</td></tr></table>"
        self.assertEqual(nisa.exclusion_codes(html),["123A"])
        self.assertEqual(nisa.exclusion_codes("<h2>現在の指定状況</h2>現在、該当する情報はありません。"),[])
        with self.assertRaises(ValueError):nisa.exclusion_codes("<html>Access denied</html>")
    def test_expired_source_cache_becomes_unknown(self):
        with TemporaryDirectory() as folder,patch.object(nisa,"CACHE",Path(folder)/"cache.json"):
            old={"records":[],"url":nisa.FSA,"checked_at":(dt.datetime.now(nisa.JST)-dt.timedelta(days=4)).isoformat()}
            nisa.CACHE.write_text(__import__("json").dumps({"tsumitate":old}))
            with patch.object(nisa,"growth_jpx",side_effect=RuntimeError("offline")),patch.object(nisa,"growth_imaj",side_effect=RuntimeError("offline")),patch.object(nisa,"exclusions",side_effect=RuntimeError("offline")),patch.object(nisa,"tsumitate_names",side_effect=RuntimeError("offline")):
                records,status=nisa.load_registry()
            self.assertIsNone(records["tsumitate"]);self.assertEqual(status["sources"][-1]["status"],"unavailable")
