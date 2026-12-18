import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time
from zoneinfo import ZoneInfo
import pandas as pd
import requests
import streamlit as st
import yfinance as yf

UA = {"User-Agent": "Mozilla/5.0"}
NSE_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
_SEC = {}


def now_ist():
    return datetime.now(ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)


def market_open(n):  # weekday/hours only; exchange holidays are not modelled
    return n.weekday() < 5 and time(9, 15) <= n.time() <= time(15, 30)


def batches(x, n=80):
    return [x[i:i + n] for i in range(0, len(x), n)]


@st.cache_data(ttl=86400, show_spinner=False)
def nse_universe():
    try:
        r = requests.get(NSE_URL, headers=UA, timeout=15)
        r.raise_for_status()
        txt = r.text
    except Exception:
        txt = open("EQUITY_L.csv").read()  # manual fallback: save NSE's EQUITY_L.csv next to app.py
    df = pd.read_csv(io.StringIO(txt))
    df.columns = df.columns.str.strip()
    df = df[df["SERIES"].str.strip().isin(["EQ", "BE"])]
    return pd.DataFrame({"Ticker": df["SYMBOL"].str.strip() + ".NS", "Name": df["NAME OF COMPANY"]})


def parse_upload(f, default=".NS"):
    """CSV with ticker/symbol column (6-digit BSE scrip codes become .BO). Optional name, sector columns."""
    df = pd.read_csv(f)
    df.columns = [c.strip().lower() for c in df.columns]
    col = next((c for c in ("ticker", "symbol", "code", "scrip") if c in df.columns), df.columns[0])
    t = df[col].astype(str).str.strip().str.upper()
    t = t.apply(lambda s: s if s.endswith((".NS", ".BO")) else s + (".BO" if s.isdigit() else default))
    out = pd.DataFrame({"Ticker": t, "Name": df["name"] if "name" in df else t})
    if "sector" in df:
        out["Sector"] = df["sector"]
    return out.drop_duplicates("Ticker")


def _naive(d):
    i = pd.DatetimeIndex(d.index)
    if i.tz is not None:
        i = i.tz_convert("Asia/Kolkata").tz_localize(None)
    d = d.copy()
    d.index = i
    return d


@st.cache_data(ttl=600, show_spinner=False)
def fetch(tickers, interval="1d", period="10y"):
    """Yahoo Finance via yfinance (delayed). Returns {ticker: OHLCV}; failed tickers are simply absent."""
    try:
        raw = yf.download(list(tickers), period=period, interval=interval, group_by="ticker",
                          auto_adjust=False, threads=True, progress=False)
    except Exception:
        return {}
    out = {}
    if raw is None or raw.empty:
        return out
    for t in tickers:
        try:
            d = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            d = _naive(d[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]))
            d = d[~d.index.duplicated()]
            if len(d) >= (60 if interval == "1d" else 30):
                out[t] = d
        except Exception:
            continue
    return out


def sectors(ts):
    miss = [t for t in ts if t not in _SEC]

    def g(t):
        try:
            return yf.Ticker(t).info.get("sector") or "Unknown"
        except Exception:
            return "Unknown"
    if miss:
        with ThreadPoolExecutor(8) as ex:
            _SEC.update(zip(miss, ex.map(g, miss)))
    return [_SEC[t] for t in ts]
