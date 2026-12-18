import time
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import backtest as B, data as D, extras as X, scanner as S, zones as Z

st.set_page_config("S&D Scanner", "📊", layout="wide", initial_sidebar_state="collapsed")
st.markdown("<style>.block-container{padding:.8rem .6rem}</style>", unsafe_allow_html=True)
ss, now = st.session_state, D.now_ist()
st.title("📊 Multi-TF Supply & Demand Scanner")

with st.sidebar:
    st.header("Scan settings")
    src = st.radio("Universe", ["NSE (auto list)", "Upload CSV (BSE / custom)"])
    up = st.file_uploader("CSV with ticker/symbol column (BSE scrip codes → .BO)", type="csv") if src.startswith("Upload") else None
    limit = st.number_input("Max stocks (0 = all, slow)", 0, 6000, 150, 50)
    tfs = st.multiselect("Timeframes", Z.TFS[:6], default=Z.TFS[:6])
    intr = st.number_input("Intraday (60m/15m) refinement for top N setups, 0 = off", 0, 100, 25)
    with st.expander("Zone rules"):
        near = st.slider("Near-zone distance %", .5, 8.0, 3.0, .5)
        gap = st.slider("Min gap to opposite zone %", .5, 10.0, 2.0, .5)
        rrm = st.slider("Min room to opposite zone (× risk)", 1.0, 4.0, 1.5, .5)
        strong = st.slider("'Strong' zone = score ≥", 20, 80, 45, 5)
    auto = st.selectbox("Auto-refresh", [0, 5, 15, 30], format_func=lambda m: "Off" if m == 0 else f"every {m} min")
    run = st.button("▶ Run scan", type="primary", use_container_width=True)
P = dict(near=near, gap=gap, rr=rrm, strong=strong)


def universe():
    if up is not None:
        return D.parse_upload(up)
    try:
        return D.nse_universe()
    except Exception as e:
        st.error(f"NSE list unavailable ({e}). Upload a CSV instead.")
        return pd.DataFrame(columns=["Ticker", "Name"])


def do_scan(u):
    tk = list(u.Ticker[:limit] if limit else u.Ticker)
    names = dict(zip(u.Ticker, u["Name"]))
    secs = dict(zip(u.Ticker, u["Sector"])) if "Sector" in u else {}
    rows, zr, keys, bad, last = [], [], [], [], []
    bar = st.progress(0.0, "Scanning…")
    for k, bt in enumerate(D.batches(tk)):
        data = D.fetch(tuple(bt))
        for t in bt:
            if t not in data:
                bad.append(t)
                continue
            try:
                r, z, ks = S.scan_stock(t, {"D": data[t]}, tfs, now, P)
                rows.append(r); zr += z; keys += ks; last.append(data[t].index[-1])
            except Exception:
                bad.append(t)
        bar.progress(min((k + 1) * 80 / len(tk), 1.0), f"Scanned {min((k + 1) * 80, len(tk))}/{len(tk)}")
    if not rows:
        return None
    if intr:
        top = [r["Ticker"] for r in sorted((r for r in rows if r["Setup"] != "—"), key=lambda r: -(r["Strength"] or 0))[:intr]]
        if top:
            bar.progress(1.0, "Intraday refinement…")
            dd, h1, m15 = (D.fetch(tuple(top), *a) for a in (("1d", "10y"), ("60m", "60d"), ("15m", "30d")))
            for t in top:
                if t not in dd:
                    continue
                fr = {"D": dd[t], **{iv: x[t] for iv, x in (("60m", h1), ("15m", m15)) if t in x}}
                try:
                    r, z, ks = S.scan_stock(t, fr, tfs + ["60m", "15m"], now, P)
                except Exception:
                    continue
                rows = [x for x in rows if x["Ticker"] != t] + [r]
                zr = [x for x in zr if x["Ticker"] != t] + z
                keys = [x for x in keys if x.split("|")[0] != t] + ks
    df = pd.DataFrame(rows)
    df.insert(1, "Name", df.Ticker.map(names))
    df["Sector"] = df.Ticker.map(secs).fillna("") if secs else ""
    sc = dict(df=df, z=pd.DataFrame(zr), keys=keys, bad=bad, at=D.now_ist(), last=max(last), n=len(tk))
    X.tag(sc, sc["at"].strftime("%Y-%m-%d"))
    bar.empty()
    return sc


sc = ss.get("scan")
if run or (auto and sc is not None and time.time() - ss.scan_ts >= auto * 60 - 2):
    u = universe()
    if len(u):
        res = do_scan(u)
        if res is None:
            st.error("No data returned (Yahoo may be rate-limiting). Try again shortly.")
        else:
            ss.scan, ss.scan_ts, sc = res, time.time(), res
if sc is None:
    st.info("Open the sidebar (☰ top-left), choose a universe and press **Run scan**.")
    st.stop()
if auto:
    @st.fragment(run_every=auto * 60)
    def _tick():
        if time.time() - ss.scan_ts >= auto * 60 - 2:
            st.rerun()
    _tick()

df = sc["df"]
st.caption(f"🕒 Scanned {sc['at']:%d %b %Y %H:%M} IST · latest bar {sc['last']:%d %b %Y} · Yahoo Finance, **DELAYED ~15 min, not real-time** · "
           + ("market OPEN: today's candle is still forming, zones use completed candles only" if D.market_open(sc["at"]) else "market closed: end-of-day data")
           + f" · {len(df)}/{sc['n']} scanned, {len(sc['bad'])} had no data")
st.caption(f"🆕 New-zone tracking vs scan of {sc['base']}" if sc["base"] else "🆕 First snapshot saved. NEW flags start from the next day's scan.")

with st.expander("🔎 Filters", expanded=True):
    q = st.text_input("Search symbol / name")
    c1, c2 = st.columns(2)
    allset = sorted(df.Setup.unique())
    setups = c1.multiselect("Setup", allset, default=[s for s in allset if s != "—"])
    remarks = c2.multiselect("Remark", sorted(df.Remark.unique()))
    ztype = c1.multiselect("Zone type", ["Demand", "Supply"])
    ztf = c2.multiselect("Zone timeframe", [t for t in Z.TFS if t in set(df["Zone TF"])])
    smin = c1.slider("Min zone strength", 0, 100, 0)
    cmin = c2.slider("Min MTF confluence", 0, 100, 0)
    only_new = st.checkbox("🆕 Only NEW (new zone / new on radar since last scan)")
    only_htf = st.checkbox("HTF-aligned only (a W/M/Q/HY/Y zone agrees)")
    if st.checkbox("Load sectors for setups (slower)"):
        m = df.Setup != "—"
        df.loc[m, "Sector"] = D.sectors(list(df.Ticker[m]))
    secl = sorted(x for x in df.Sector.unique() if x)
    sect = st.multiselect("Sector", secl) if secl else []
    news_on = st.checkbox("📰 Scan news for top filtered stocks")
    compact = st.checkbox("Compact columns (mobile)", True)

f = df[df.Setup.isin(setups)] if setups else df
if q:
    f = f[f.Ticker.str.contains(q, case=False) | f.Name.fillna("").str.contains(q, case=False)]
for col, v in (("Remark", remarks), ("Zone", ztype), ("Zone TF", ztf), ("Sector", sect)):
    if v:
        f = f[f[col].isin(v)]
f = f[(f.Strength.fillna(0) >= smin) & (f.Confluence.fillna(0) >= cmin)]
if only_new:
    f = f[f.New != ""]
if only_htf:
    f = f[f["HTF OK"] == True]
f = f.copy()
f["_n"] = f.New.ne("")
f = f.sort_values(["_n", "Strength"], ascending=False, na_position="last")

t1, t2, t3, t4 = st.tabs(["📋 Scanner", "📈 Chart", "🧪 Backtest", "ℹ️ Method"])
with t1:
    m = st.columns(4)
    m[0].metric("Shown", len(f)); m[1].metric("BUY", int((f.Setup == "BUY").sum()))
    m[2].metric("SELL", int((f.Setup == "SELL").sum())); m[3].metric("🚫 Blocked", int(f.Setup.str.startswith("BLOCKED").sum()))
    cols = ["Ticker", "Price", "Remark", "Zone TF", "Strength", "To Demand %", "To Supply %", "RR", "Confluence", "New"] \
        if compact else [c for c in f.columns if c not in ("ZoneKey", "_n")]
    st.dataframe(f[cols], hide_index=True, use_container_width=True, height=480,
                 column_config={"Strength": st.column_config.ProgressColumn("Strength", min_value=0, max_value=100, format="%.0f")})
    d1, d2 = st.columns(2)
    d1.download_button("⬇ Scan CSV", f.drop(columns=["ZoneKey", "_n"]).to_csv(index=False), f"sd_scan_{sc['at']:%Y%m%d_%H%M}.csv", use_container_width=True)
    d2.download_button("⬇ Zones CSV", sc["z"].to_csv(index=False), f"sd_zones_{sc['at']:%Y%m%d_%H%M}.csv", use_container_width=True)
    if news_on:
        st.subheader("📰 Headlines (top 15 shown)")
        for _, r in f.head(15).iterrows():
            with st.expander(f"{r.Ticker} · {r.Remark}" + (f" · {r.New}" if r.New else "")):
                items = X.news(r.Name or r.Ticker)
                for tt, ll, dd_ in items:
                    st.markdown(f"- [{tt}]({ll}) · {dd_}")
                if not items:
                    st.caption("No headlines found.")

with t2:
    tk = st.selectbox("Stock (type to search)", list(f.Ticker) or list(df.Ticker))
    ctf = st.radio("Chart timeframe", ["D", "W", "M", "60m", "15m"], horizontal=True)
    fr = {"D": D.fetch((tk,)).get(tk)}
    if fr["D"] is None:
        st.warning("No data for this ticker.")
    else:
        for iv, per in (("60m", "60d"), ("15m", "30d")):
            if ctf == iv or st.session_state.get("intr_z"):
                x = D.fetch((tk,), iv, per).get(tk)
                if x is not None:
                    fr[iv] = x
        use = [t for t in Z.TFS if t in tfs or t in fr]
        zs = S.all_zones(fr, use, now)
        p = float(fr["D"].Close.iloc[-1])
        b = (fr[ctf] if ctf in fr else Z.resample(fr["D"], ctf)).tail({"D": 250, "W": 200, "M": 120, "60m": 300, "15m": 400}[ctf])
        lo, hi = b.Low.min(), b.High.max()
        fig = go.Figure(go.Candlestick(x=b.index, open=b.Open, high=b.High, low=b.Low, close=b.Close))
        for z in zs:
            if z["status"] == "INVALIDATED" or z["top"] < lo * .9 or z["bot"] > hi * 1.1:
                continue
            col = "0,160,90" if z["typ"] == "Demand" else "220,50,50"
            fig.add_hrect(y0=z["bot"], y1=z["top"], fillcolor=f"rgba({col},{.10 + z['score'] / 400:.2f})", line_width=1,
                          line_color=f"rgb({col})", line_dash="solid" if z["tf"] in Z.TFS[:4] else "dot",
                          annotation_text=f"{z['tf']} {z['typ'][0]} {z['score']:.0f} {z['tstat'].title()}",
                          annotation_position="top left", annotation_font_size=9)
        fig.add_hline(y=p, line_dash="dash", line_color="gray")
        rb = [dict(bounds=["sat", "mon"])] if ctf in ("D", "60m", "15m") else []
        if ctf in ("60m", "15m"):
            rb.append(dict(bounds=[15.5, 9.25], pattern="hour"))
        fig.update_xaxes(rangebreaks=rb, rangeslider_visible=False)
        fig.update_yaxes(range=[lo * .95, hi * 1.05])
        fig.update_layout(height=520, margin=dict(l=0, r=0, t=10, b=0), showlegend=False)
        st.plotly_chart(fig, use_container_width=True)
        st.caption("Solid = Y/HY/Q/M zones, dotted = W/D/intraday. Green = demand, red = supply. Broken zones are hidden. Label = TF · type · score · status.")
        r = df[df.Ticker == tk].iloc[0]
        st.info(f"**{r.Remark}** · {r.State} · HTF context: {r['HTF Context']} · Obstacle: {r.Obstacle} · Stop {r.Stop} · Target {r.Target} ({r['Target Src']}) · RR {r.RR}")
        zl = [dict(TF=z["tf"], Type=z["typ"], Status=z["tstat"] if z["status"] != "INVALIDATED" else "BROKEN", Low=round(z["bot"], 2),
                   High=round(z["top"], 2), Touches=z["touches"], **{"Displ/25": z["disp"], "Base/15": z["basep"], "Tight/5": z["width"],
                   "Fresh+React/40": z["life"], "TF/15": z["tfw"]}, Score=z["score"], Formed=str(z["conf"])[:10])
              for z in zs if z["bot"] < p * 1.25 and z["top"] > p * .75]
        if zl:
            st.dataframe(pd.DataFrame(zl).sort_values("Score", ascending=False), hide_index=True, use_container_width=True)
        st.checkbox("Also map intraday zones on this chart", key="intr_z")
        if news_on:
            for tt, ll, dd_ in X.news(r.Name or tk):
                st.markdown(f"- [{tt}]({ll}) · {dd_}")

with t3:
    st.caption("Historical event study on FIRST touches, breakouts and invalidations. Past results do not predict future returns; small samples are noise.")
    c1, c2, c3, c4 = st.columns(4)
    btf = c1.selectbox("Zone TF", ["D", "W", "M"]); nbt = c2.number_input("Stocks", 5, 150, 30)
    rrt = c3.number_input("Target (R)", 1.0, 5.0, 2.0, .5); hold = c4.number_input("Max hold (bars)", 5, 100, 20)
    if st.button("Run backtest"):
        with st.spinner("Backtesting…"):
            tr, summ, brk, inv = B.run(D.fetch(tuple(df.Ticker[:nbt])), btf, rrt, hold, now)
        if tr.empty:
            st.warning("No completed trades in this sample.")
        else:
            st.write(f"**{len(tr)} first-touch trades** " + ("⚠️ fewer than 100: treat as anecdotal." if len(tr) < 100 else ""))
            for k, v in summ.items():
                st.write(f"**{k}**"); st.dataframe(v, use_container_width=True)
            if len(brk):
                st.write("**Breakout / breakdown follow-through**"); st.dataframe(brk, use_container_width=True)
            st.write("**Invalidations**", inv)
            st.download_button("⬇ Trades CSV", tr.to_csv(index=False), "backtest_trades.csv")

with t4:
    st.markdown("""
**Zones.** Base of 1–4 small-body candles followed by a displacement candle (body ≥ 1.5×ATR closing beyond the base). Proximal/distal edges come from the base. A zone exists only after the displacement candle **closes**; forming candles are never used.

**Score (0–100, shown per zone):** displacement 25 + base quality 15 + tightness 5 + freshness/reaction 40 (Fresh 40, Tested 20–30, Weakened 8–13) + timeframe weight 15 (Y 15 → 15m 2). Touches = separate visits; a close beyond the distal edge **invalidates** the zone.

**Opposite-zone filter.** Before BUY (SELL) the nearest *strong* supply (demand) in the path is found. If it is closer than the minimum gap % or closer than *min room × risk*, the setup is **BLOCKED**.

**Confluence** = weight of timeframes with a same-type zone inside/near price ÷ total scanned weight. **HTF OK** means a W/M/Q/HY/Y zone agrees.

**Limits.** Yahoo data is delayed and exchange holidays are not modelled. BSE needs an uploaded list. Target = nearest opposite zone, else a labelled 3R projection. Scores are heuristics until the backtest supports them. Not investment advice.""")
