from datetime import time
import numpy as np
import pandas as pd

TFS = ["Y", "HY", "Q", "M", "W", "D", "60m", "15m"]
TF_W = {"Y": 15, "HY": 14, "Q": 12, "M": 10, "W": 8, "D": 5, "60m": 3, "15m": 2}


def resample(d, tf):
    if tf == "D":
        return d
    i = d.index
    key = {"W": i.to_period("W-FRI"), "M": i.to_period("M"), "Q": i.to_period("Q"),
           "HY": i.year * 2 + (i.month > 6).astype(int), "Y": i.year}[tf]
    g = d.groupby(key)
    o = pd.DataFrame({"Open": g.Open.first(), "High": g.High.max(), "Low": g.Low.min(),
                      "Close": g.Close.last(), "Volume": g.Volume.sum()})
    o.index = pd.DatetimeIndex(d.index.to_series().groupby(key).last().values)
    return o


def completed(b, tf, now):
    """Drop the still-forming last candle: confirmed zones use closed candles only (no look-ahead)."""
    if b is None or len(b) < 2:
        return b
    t = b.index[-1]
    if tf in ("60m", "15m"):
        forming = t + pd.Timedelta(minutes=60 if tf == "60m" else 15) > now
    elif tf == "D":
        forming = t.date() == now.date() and now.time() < time(15, 30)
    else:
        end = {"W": t.to_period("W-FRI").end_time, "M": t.to_period("M").end_time,
               "Q": t.to_period("Q").end_time, "Y": pd.Timestamp(t.year, 12, 31),
               "HY": pd.Timestamp(t.year, 6, 30) if t.month <= 6 else pd.Timestamp(t.year, 12, 31)}[tf]
        forming = now.date() <= end.date()
    return b.iloc[:-1] if forming else b


def atr(b, n=14):
    pc = b.Close.shift()
    tr = pd.concat([b.High - b.Low, (b.High - pc).abs(), (b.Low - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=3).mean()


def detect(b, tf, k=1.5, max_base=4, keep=8):
    """Base (1-4 small-body candles) + displacement candle (body >= k*ATR, closes beyond base).
    Zone is confirmed at the displacement candle's close. Lifecycle is walked forward bar by bar."""
    n = len(b)
    if n < 8:
        return []
    o, h, l, c = (b[x].values.astype(float) for x in ("Open", "High", "Low", "Close"))
    a = atr(b).values
    body, rng = np.abs(c - o), h - l
    out = []
    for i in range(2, n):
        A = a[i - 1]
        if not A > 0 or body[i] < k * A or body[i] < .55 * rng[i]:
            continue
        s = i
        while s > 0 and i - s < max_base and body[s - 1] < .6 * A:
            s -= 1
        if s == i:
            continue
        up, sl = c[i] > o[i], slice(s, i)
        if up:
            top, bot = max(o[sl].max(), c[sl].max()), l[sl].min()
            if c[i] <= h[sl].max():
                continue
        else:
            bot, top = min(o[sl].min(), c[sl].min()), h[sl].max()
            if c[i] >= l[sl].min():
                continue
        if top <= bot or top - bot > 2.5 * A:
            continue
        fc, fl, fh = c[i + 1:], l[i + 1:], h[i + 1:]
        brk = np.flatnonzero(fc < bot) if up else np.flatnonzero(fc > top)
        e = int(brk[0]) if len(brk) else len(fc)
        bi = i + 1 + e if len(brk) else None
        if bi is not None and n - bi > keep:
            continue
        inz = (fl[:e] <= top) if up else (fh[:e] >= bot)
        touches = int(inz[:1].sum()) + int((~inz[:-1] & inz[1:]).sum())
        held = int((inz[:-1] & ~inz[1:]).sum())
        ft = i + 1 + int(np.argmax(inz)) if inz.any() else None
        nb, w = i - s, top - bot
        d_ = 25 * min(body[i] / A / 3, 1)
        b_ = 15 if nb <= 2 else 10 if nb == 3 else 6
        w_ = 5 * (1 - min(w / (2.5 * A), 1))
        ts = "FRESH" if touches == 0 else "TESTED" if touches == 1 else "WEAKENED"
        life = {"FRESH": 40, "TESTED": 20 + 10 * min(held, 1), "WEAKENED": 8 + 5 * min(held, 1)}[ts]
        out.append(dict(tf=tf, typ="Demand" if up else "Supply", top=top, bot=bot, start=b.index[s],
                        conf=b.index[i], touches=touches, held=held, ft=ft, bi=bi, atr=A,
                        q=round(d_ + b_ + w_, 1), disp=round(d_, 1), basep=b_, width=round(w_, 1),
                        life=life, tfw=TF_W[tf], score=round(d_ + b_ + w_ + life + TF_W[tf], 1),
                        tstat=ts, status="INVALIDATED" if bi is not None else ts))
    return out


def dedupe(zs):
    keep = []
    for z in sorted(zs, key=lambda z: -z["score"]):
        if all(not (z["typ"] == k["typ"] and (z["status"] == "INVALIDATED") == (k["status"] == "INVALIDATED")
                    and z["bot"] < k["top"] and z["top"] > k["bot"]) for k in keep):
            keep.append(z)
    return keep
