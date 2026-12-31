"""Temporary (never merged): read each company's live balance-sheet table and print a short hash per field, so the
figures can be compared without printing them."""
import hashlib
import re
import time
import urllib.request
from html.parser import HTMLParser

SITE = "https://finance-terminal-phi.vercel.app/companies/{}/financials"
US = ("aapl amgn amzn axp ba cat crm csco cvx dis googl gs hd hon ibm jnj jpm ko mcd mmm mrk msft nke nvda pg shw trv "
      "unh v wmt").split()
IN = ("adanient adaniports apollohosp asianpaint axisbank bajaj-auto bajajfinsv bajfinance bel bhartiartl bse cipla "
      "coalindia drreddy eichermot eternal grasim hcltech hdfcbank hdfclife hindalco hindunilvr icicibank indigo infy "
      "itc jiofin jswsteel kotakbank lt m-and-m maruti maxhealth nestleind ntpc ongc powergrid reliance sbilife sbin "
      "shriramfin sunpharma tataconsum tatasteel tcs techm titan tmpv trent ultracemco").split()
FIELDS = {"Cash and cash equivalents": "cash", "Borrowings, current": "cur", "Current debt": "cur",
          "Borrowings, non-current": "non", "Long-term debt": "non", "Borrowings, total": "tot", "Debt, total": "tot",
          "Investments, total": "inv", "Advances": "adv"}


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.row, self.cell, self.cap = [], None, None, False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append({"caption": "", "rows": []})
        elif tag == "caption":
            self.cap = True
        elif tag == "tr" and self.tables:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag == "caption":
            self.cap = False
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.tables[-1]["rows"].append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cap and self.tables:
            self.tables[-1]["caption"] += data
        elif self.cell is not None:
            self.cell.append(data)


def value(text):
    if "Not available" in text or text.startswith(("—", "N/A")):
        return "-"
    m = re.search(r"([−-])?\s*[$₹]\s*([\d,]+)\s*(mn|cr)", text)
    return ("-" if m.group(1) else "") + m.group(2).replace(",", "") if m else "?"


def h(text):
    return hashlib.sha1(text.encode()).hexdigest()[:8]


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "live-check"}), timeout=60) as r:
        return r.read().decode("utf-8", "replace")


for slug in [f"us-{t}" for t in US] + IN:
    url = SITE.format(slug)
    try:
        get(url)                       # the first read may be the cached page; it asks for a fresh one
        time.sleep(3)
        page = get(url)
    except Exception as e:  # noqa: BLE001
        print(f"ROW {slug} ERROR {e.__class__.__name__}")
        continue
    p = Tables()
    p.feed(page)
    sheet = next((t for t in p.tables if t["caption"].strip().startswith("Balance sheet")), None)
    if sheet is None:
        print(f"ROW {slug} NOTABLE")
        continue
    date = sheet["rows"][0][1]
    got = []
    for row in sheet["rows"][1:]:
        label = next((k for k in FIELDS if row and row[0].startswith(k)), None)
        if label:
            got.append(f"{FIELDS[label]}={h(value(row[1]))}")
    print(f"ROW {slug} [{date}] {' '.join(got)}")
    time.sleep(1)
