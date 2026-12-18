import json
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote
import requests
import streamlit as st

SNAP = Path("snapshots")


def baseline(today):
    fs = sorted(f for f in SNAP.glob("*.json") if f.stem < today) if SNAP.exists() else []
    return (fs[-1].stem, json.loads(fs[-1].read_text())) if fs else (None, None)


def tag(sc, today):
    """Flag stocks/zones that are new versus the latest snapshot from an EARLIER day, then save today's snapshot."""
    df, (day, base) = sc["df"], baseline(today)
    df["New"] = ""
    if base and not df.empty:
        bz, br, bs = set(base["zones"]), set(base["radar"]), set(base["scanned"])

        def f(r):
            if r.Ticker not in bs or r.Setup == "—":
                return ""
            if r.ZoneKey not in bz:
                return "NEW ZONE"
            return "" if r.Ticker in br else "NEW ON RADAR"
        df["New"] = df.apply(f, axis=1)
    sc["base"] = day
    SNAP.mkdir(exist_ok=True)
    (SNAP / f"{today}.json").write_text(json.dumps(dict(
        zones=sc["keys"], radar=df.loc[df.Setup != "—", "Ticker"].tolist(), scanned=df.Ticker.tolist())))


@st.cache_data(ttl=1800, show_spinner=False)
def news(q, n=4):
    """Headlines only (Google News RSS). No sentiment is inferred."""
    try:
        url = f"https://news.google.com/rss/search?q={quote(q + ' stock India')}&hl=en-IN&gl=IN&ceid=IN:en"
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        return [(i.findtext("title"), i.findtext("link"), (i.findtext("pubDate") or "")[:16])
                for i in ET.fromstring(r.content).iter("item")][:n]
    except Exception:
        return []
