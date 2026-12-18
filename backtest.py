import pandas as pd
from zones import completed, detect, resample


def run(frames, tf, rr=2.0, hold=20, now=None):
    """Event study on FIRST touches of zones. Zone attributes come from formation-time data only
    (q = displacement + base + tightness). Entry = limit at proximal edge, stop = distal -0.25 ATR,
    stop assumed hit first if stop and target share a bar. Trades without `hold` bars of data are dropped."""
    T, B, inv = [], [], {"invalidated_at_first_contact": 0, "invalidated_after_test": 0}
    for tk, d in frames.items():
        b = completed(resample(d, tf), tf, now)
        if len(b) < 30:
            continue
        o, h, l, c = (b[x].values for x in ("Open", "High", "Low", "Close"))
        n = len(b)
        for z in detect(b, tf, keep=10 ** 9):
            dem, ft, bi = z["typ"] == "Demand", z["ft"], z["bi"]
            if bi is not None:
                inv["invalidated_after_test" if ft is not None else "invalidated_at_first_contact"] += 1
                if bi + hold < n:
                    sc_, A = c[bi + 1:bi + 1 + hold], z["atr"]
                    held = not ((sc_ < z["bot"]).any() if not dem else (sc_ > z["top"]).any())
                    fol = ((h[bi + 1:bi + 1 + hold].max() - z["top"]) if not dem else (z["bot"] - l[bi + 1:bi + 1 + hold].min())) / A >= 1
                    B.append(dict(Break="Supply→breakout" if not dem else "Demand→breakdown", held=held, followed=fol))
            if ft is None or ft + hold > n - 1:
                continue
            if (dem and o[ft] < z["bot"]) or (not dem and o[ft] > z["top"]):
                continue
            e = min(o[ft], z["top"]) if dem else max(o[ft], z["bot"])
            sl = z["bot"] - .25 * z["atr"] if dem else z["top"] + .25 * z["atr"]
            risk = abs(e - sl)
            if risk <= 0:
                continue
            tgt = e + rr * risk if dem else e - rr * risk
            end, R = ft + hold, None
            for k in range(ft, end + 1):
                if (l[k] <= sl) if dem else (h[k] >= sl):
                    R = -1.0
                    break
                if (h[k] >= tgt) if dem else (l[k] <= tgt):
                    R = float(rr)
                    break
            if R is None:
                R = ((c[end] - e) if dem else (e - c[end])) / risk
            mfe = ((h[ft:end + 1].max() - e) if dem else (e - l[ft:end + 1].min())) / risk
            T.append(dict(Ticker=tk, tf=tf, typ=z["typ"], q=z["q"], R=R, win=R > 0, mfe=mfe, date=b.index[ft]))
    tr = pd.DataFrame(T)
    if tr.empty:
        return tr, {}, pd.DataFrame(), inv
    tr["Quality"] = pd.cut(tr.q, [0, 30, 38, 46], labels=["<30", "30-38", "38+"])

    def g(k):
        return tr.groupby(k, observed=True).agg(trades=("R", "size"), win_pct=("win", lambda s: 100 * s.mean()),
                                                avg_R=("R", "mean"), reach_1R_pct=("mfe", lambda s: 100 * (s >= 1).mean())).round(2)
    br = pd.DataFrame(B)
    if not br.empty:
        br = br.groupby("Break").agg(n=("held", "size"), held_pct=("held", lambda s: 100 * s.mean()),
                                     followed_1ATR_pct=("followed", lambda s: 100 * s.mean())).round(1)
    return tr, {"By zone type": g("typ"), "By formation quality": g("Quality")}, br, inv
