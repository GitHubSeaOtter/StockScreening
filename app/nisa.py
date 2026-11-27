"""Public-list NISA classification. Unknown sources remain unknown, never assumed eligible."""
from __future__ import annotations
import datetime as dt
import io
import json
import logging
import re
import unicodedata
from pathlib import Path
from urllib.parse import urljoin
import pandas as pd
import requests
from bs4 import BeautifulSoup
from app.market_calendar import JST

log = logging.getLogger(__name__)
CACHE = Path(__file__).resolve().parent.parent / "cache" / "nisa.json"
JPX = "https://www.jpx.co.jp/equities/products/etfs/issues/01.html"
IMAJ = "https://www.imaj.or.jp/find/nisa_growth_productslist/"
FSA = "https://www.fsa.go.jp/policy/nisa2/products/"
ALERTS = ["https://www.jpx.co.jp/listing/market-alerts/supervision/index.html",
          "https://www.jpx.co.jp/listing/market-alerts/supervision/02.html"]
RULES = "https://www.jsda.or.jp/nisa/faq/"

def norm(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value)).lower())

def code(value):
    text = unicodedata.normalize("NFKC", str(value)).strip().upper()
    text = re.sub(r"\.0$|\.T$", "", text)
    if re.fullmatch(r"[0-9][0-9A-Z]{3}0", text):
        text = text[:-1]
    return text if re.fullmatch(r"[0-9][0-9A-Z]{3}", text) else None

def get(url):
    r = requests.get(url, timeout=45, headers={"User-Agent":"Mozilla/5.0 StockScreening/2.0"})
    r.raise_for_status()
    # These public Japanese pages are UTF-8; Requests otherwise defaults to Latin-1
    # when Content-Type omits a charset, corrupting headings and full-width NISA.
    r.encoding = 'utf-8'
    return r

def workbook_records(content):
    """Detect listing-code and eligibility-start columns rather than fixed row numbers."""
    records, schemas = {}, []
    for sheet, frame in pd.read_excel(io.BytesIO(content), sheet_name=None, header=None).items():
        found = False
        for i, row in frame.head(80).iterrows():
            columns = [norm(x) for x in row]
            code_col = next((j for j, value in enumerate(columns) if "銘柄コード" in value or "証券コード" in value or value == "コード"), None)
            if code_col is None:
                continue
            names = ["".join(norm(frame.iloc[k,j]) for k in range(max(0,i-1),min(len(frame),i+2))) for j in range(len(columns))]
            start_col = next((j for j, value in enumerate(names) if "取扱可能日" in value or "買付可能日" in value or "適用開始日" in value or ("取扱" in value and "開始日" in value)), None)
            for _, item in frame.iloc[i+1:].iterrows():
                c = code(item.iloc[code_col])
                if not c:
                    continue
                start = None
                if start_col is not None:
                    value = item.iloc[start_col]
                    if pd.notna(value) and str(value).strip() not in ("", "-", "－"):
                        if isinstance(value, (dt.date, dt.datetime, pd.Timestamp)):
                            start = value.date() if hasattr(value, "date") else value
                        elif isinstance(value,(int,float)) and 30000<=value<=80000:
                            start = (dt.datetime(1899,12,30)+dt.timedelta(days=value)).date()
                        else:
                            m = re.search(r"(20\d{2})[年/\-.](\d{1,2})[月/\-.](\d{1,2})", str(value)) or re.fullmatch(r"(20\d{2})(\d{2})(\d{2})(?:\.0)?", str(value))
                            if m:
                                start = dt.date(*map(int,m.groups()))
                            else:
                                raise ValueError(f"Unknown NISA start date for {c}: {str(value)[:40]}")
                records[c] = start.isoformat() if start else None
            found = True
            break
        if not found:
            schemas.append((sheet,frame.head(8).fillna("").astype(str).values.tolist()))
    if len(records)<10:
        raise ValueError(f"NISA workbook code columns not found: {schemas[:2]}")
    return records

def linked_workbook(page, predicate):
    soup = BeautifulSoup(get(page).text,"html.parser")
    candidates = [urljoin(page,a["href"]) for a in soup.select("a[href]") if predicate(a)]
    if not candidates:
        raise ValueError("NISA workbook link not found: "+page)
    return candidates[0]

def growth_jpx():
    url = linked_workbook(JPX, lambda a: ".xlsx" in a["href"].lower() and "nisa" in unicodedata.normalize("NFKC",a.get_text()).lower())
    return workbook_records(get(url).content), url

def growth_imaj():
    url = linked_workbook(IMAJ, lambda a: ".xlsx" in a["href"].lower() and a["href"].split("?")[0].rstrip("/").split("/")[-1].lower() == "listed_fund_for_investor.xlsx")
    return workbook_records(get(url).content), url

def exclusion_codes(html):
    soup = BeautifulSoup(html,"html.parser")
    if "現在の指定状況" not in soup.get_text():
        raise ValueError("Current supervision list not recognized")
    result = set()
    try:
        tables = pd.read_html(io.StringIO(html),flavor='lxml')
    except ValueError:
        if "該当する情報はありません" in soup.get_text():
            return []
        raise
    matched = False
    for table in tables:
        columns = [norm(" ".join(map(str,c)) if isinstance(c,tuple) else c) for c in table.columns]
        idx = next((i for i,c in enumerate(columns) if c=="コード" or c.endswith("コード")), None)
        if idx is not None:
            matched = True
            result.update(c for c in table.iloc[:,idx].map(code) if c)
    if not matched and "該当する情報はありません" not in soup.get_text():
        raise ValueError("Supervision code column not found")
    return sorted(result)

def exclusions():
    records = set()
    for url in ALERTS:
        records.update(exclusion_codes(get(url).text))
    return sorted(records), ALERTS[0]

def tsumitate_names():
    page = BeautifulSoup(get(FSA).text,"html.parser")
    links = [urljoin(FSA,a["href"]) for a in page.select("a[href]") if re.search(r"\.xlsx?(?:$|\?)",a["href"],re.I)]
    preferred = [url for url in links if url.endswith("/25.xlsx")]
    if not links:
        raise ValueError("FSA product workbook link missing")
    url = (preferred or links)[0]
    names = set()
    for frame in pd.read_excel(io.BytesIO(get(url).content),sheet_name=None,header=None).values():
        for item in frame.to_numpy().flatten():
            if isinstance(item,str) and 5<=len(item)<=250:
                names.add(norm(item))
    if len(names)<20:
        raise ValueError("FSA workbook has too few product names")
    return sorted(names), url

def load_registry():
    now = dt.datetime.now(JST)
    try:
        cached = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    except (OSError,ValueError):
        cached = {}
    data, sources = {}, []
    for label, fetcher in [("growth_jpx",growth_jpx),("growth_imaj",growth_imaj),("exclusions",exclusions),("tsumitate",tsumitate_names)]:
        try:
            records, url = fetcher()
            item = {"records":records,"url":url,"checked_at":now.isoformat(timespec="seconds")}
            cached[label] = item
            state = "fresh"
            log.info("NISA %s: fresh (%d records) %s",label,len(records),url)
        except Exception as error:
            item = cached.get(label)
            try:
                valid = item and now-dt.datetime.fromisoformat(item["checked_at"])<=dt.timedelta(days=3)
            except (KeyError,ValueError,TypeError):
                valid = False
            state = "cached" if valid else "unavailable"
            if not valid:
                item = None
            log.warning("NISA %s: %s (%s)",label,state,str(error)[:300])
        data[label] = item["records"] if item else None
        sources.append({"key":label,"status":state,"url":item["url"] if item else {"growth_jpx":JPX,"growth_imaj":IMAJ,"exclusions":ALERTS[0],"tsumitate":FSA}[label],
                        "checked_at":item["checked_at"] if item else None})
    CACHE.parent.mkdir(parents=True,exist_ok=True)
    CACHE.write_text(json.dumps(cached,ensure_ascii=False),encoding="utf-8")
    return data, {"sources":sources,"rules_url":RULES,"checked_at":now.isoformat(timespec="seconds")}

def classify(row, registry, today=None):
    today = today or dt.datetime.now(JST).date()
    c, cat = str(row["code"]), row["category"]
    jp = "jpx" in row["markets"]
    blocked = registry["exclusions"]
    growth, tsumitate, basis = None, False if cat=="stock" or cat=="trust" else None, ""
    if not jp:
        # Current overseas universe is Dow/Nasdaq-100 ordinary listed equities.
        growth = True if cat=="stock" else None
        basis = "海外上場株式（証券会社の取扱い確認が必要）"
    elif blocked is not None and c in blocked:
        growth, tsumitate, basis = False, False, "監理・整理銘柄"
    elif cat=="stock":
        growth = True if blocked is not None else None
        basis = "上場株式・監理整理指定を確認" if growth else "指定状況を確認できません"
    else:
        lists = [registry["growth_jpx"],registry["growth_imaj"]]
        present = [listing[c] for listing in lists if listing is not None and c in listing]
        if present:
            growth = any(start is None or dt.date.fromisoformat(start)<=today for start in present) if blocked is not None else None
        elif all(listing is not None for listing in lists):
            growth = False
        names = registry["tsumitate"]
        if cat in ("etf","commodity") and names is not None:
            matched = norm(row["name"]) in names
            tsumitate = matched if not matched or blocked is not None else None
        basis = "公表対象リストと監理整理指定を照合"
    return {"nisa_growth":growth,"nisa_tsumitate":tsumitate,"nisa_basis":basis}
