from zones import TFS, TF_W, atr, completed, dedupe, detect, resample

HTF = ["Y", "HY", "Q", "M", "W"]
INTRA = ("60m", "15m")
ACT = lambda z: z["status"] != "INVALIDATED"
zkey = lambda tk, z: f"{tk}|{z['tf']}|{z['typ']}|{str(z['conf'])[:16]}"
COLS = ["Zone TF", "Zone", "Status", "Strength", "Zone Low", "Zone High", "Stop", "Target", "Target Src", "RR",
        "Confluence", "Conf TFs", "HTF OK", "Obstacle", "ZoneKey"]


def rel(z, p, near):
    if z["bot"] <= p <= z["top"]:
        return "INSIDE"
    d = (p - z["top"]) / p if z["typ"] == "Demand" else (z["bot"] - p) / p
    return "PIERCED" if d < 0 else "NEAR" if d <= near else "FAR"


def all_zones(frames, tfs, now, keep=8):
    zs = []
    for tf in tfs:
        b = frames.get(tf) if tf in INTRA else resample(frames["D"], tf)
        if b is None or len(b) < 8:
            continue
        b = completed(b, tf, now)
        zs += dedupe(detect(b.tail(1500) if tf == "D" else b, tf, keep=keep))
    return zs


def _close_broken(z, p, tol):
    if z["bot"] <= p <= z["top"]:
        return True
    return (0 < (p - z["top"]) / p <= tol) if z["typ"] == "Supply" else (0 < (z["bot"] - p) / p <= tol)


def scan_stock(tk, frames, tfs, now, P):
    d = frames["D"]
    p = float(d.Close.iloc[-1])
    dc = completed(d, "D", now)
    A = float(atr(dc).iloc[-1]) if len(dc) > 15 else p * .02
    near, buf = P["near"] / 100, .25 * A
    zs = all_zones(frames, tfs, now)
    for z in zs:
        z["rel"] = rel(z, p, near)
    act = [z for z in zs if ACT(z)]
    lb = dc.iloc[-1]
    cand = []
    for z in act:
        if z["rel"] in ("INSIDE", "NEAR"):
            hit = (lb.Low <= z["top"] and lb.Close > z["top"] and lb.Close > lb.Open) if z["typ"] == "Demand" \
                else (lb.High >= z["bot"] and lb.Close < z["bot"] and lb.Close < lb.Open)
            cand.append((z["score"] + (10 if hit else 0), "REACT" if hit else z["rel"], z))
    for z in zs:  # recently broken zones are never active; they only feed Break / Retest states
        if not ACT(z) and z["score"] >= P["strong"]:
            beyond = p > z["top"] if z["typ"] == "Supply" else p < z["bot"]
            if _close_broken(z, p, near / 2):
                cand.append((z["score"] + 15, "RETEST", z))
            elif beyond:
                cand.append((z["score"] + 5, "BREAK", z))
    dem = [z for z in act if z["typ"] == "Demand" and z["bot"] <= p]
    sup = [z for z in act if z["typ"] == "Supply" and z["top"] >= p]
    nd = min(dem, key=lambda z: max(p - z["top"], 0), default=None)
    ns = min(sup, key=lambda z: max(z["bot"] - p, 0), default=None)
    srt = sorted(act, key=lambda z: -z["score"])
    ctx = next((f"{z['tf']} {z['typ']} ({z['rel'].title()})" for t in HTF for z in srt
                if z["tf"] == t and z["rel"] in ("INSIDE", "NEAR")), "none near")
    row = {"Ticker": tk, "Price": round(p, 2), "Setup": "—", "State": "—", "Remark": "NO CLEAR SETUP",
           "HTF Context": ctx, "Last Bar": d.index[-1].strftime("%d-%b-%y %H:%M").replace(" 00:00", ""),
           "To Demand %": round(max(p - nd["top"], 0) / p * 100, 2) if nd else None, "Demand TF": nd["tf"] if nd else "",
           "To Supply %": round(max(ns["bot"] - p, 0) / p * 100, 2) if ns else None, "Supply TF": ns["tf"] if ns else ""}
    row.update(dict.fromkeys(COLS))
    if cand:
        _, kind, z = max(cand, key=lambda x: x[0])
        zt, near_k = z["typ"], kind in ("INSIDE", "NEAR", "REACT")
        buy = (zt == "Demand") == near_k
        stop = z["bot"] - buf if buy else z["top"] + buf
        risk = abs(p - stop)
        if buy:
            opp = [o for o in act if o["typ"] == "Supply" and o["top"] >= p and o["score"] >= P["strong"]]
            ob = min(opp, key=lambda o: max(o["bot"] - p, 0), default=None)
            gap = max(ob["bot"] - p, 0) if ob else None
            tz = min([o for o in act if o["typ"] == "Supply" and o["bot"] > p], key=lambda o: o["bot"], default=None)
            tgt = tz["bot"] if tz else p + 3 * risk
        else:
            opp = [o for o in act if o["typ"] == "Demand" and o["bot"] <= p and o["score"] >= P["strong"]]
            ob = min(opp, key=lambda o: max(p - o["top"], 0), default=None)
            gap = max(p - ob["top"], 0) if ob else None
            tz = max([o for o in act if o["typ"] == "Demand" and o["top"] < p], key=lambda o: o["top"], default=None)
            tgt = tz["top"] if tz else p - 3 * risk
        blocked = ob is not None and risk > 0 and (gap / p * 100 < P["gap"] or gap < P["rr"] * risk)
        if near_k and blocked:
            remark = "SUPPLY OBSTACLE – AVOID BUY" if buy else "DEMAND OBSTACLE – AVOID SELL"
            setup = "BLOCKED BUY" if buy else "BLOCKED SELL"
        elif near_k:
            setup = "BUY" if buy else "SELL"
            remark = ("DEMAND REACTION" if buy else "SUPPLY REJECTION") if kind == "REACT" else \
                ("FRESH DEMAND" if z["tstat"] == "FRESH" else "NEAR DEMAND") if buy else "NEAR SUPPLY"
        elif kind == "RETEST":
            remark, setup = "RETEST IN PROGRESS", "RETEST"
        else:
            remark, setup = ("BREAKOUT CONFIRMED", "BREAKOUT") if zt == "Supply" else ("ZONE BROKEN", "ZONE BROKEN")
        state = {"INSIDE": "Inside Zone", "NEAR": "Near Zone", "REACT": "Reacting From Zone", "RETEST": "Retest",
                 "BREAK": "Breakout" if zt == "Supply" else "Broken Zone"}[kind]
        tl = sorted({x["tf"] for x in act if x["typ"] == ("Demand" if buy else "Supply")
                     and rel(x, p, 2 * near) in ("INSIDE", "NEAR")}, key=TFS.index)
        used = [t for t in tfs if t in frames or t not in INTRA]
        row.update({"Setup": setup, "State": state, "Remark": remark, "Zone TF": z["tf"], "Zone": zt,
                    "Status": z["tstat"] if ACT(z) else "BROKEN", "Strength": z["score"],
                    "Zone Low": round(z["bot"], 2), "Zone High": round(z["top"], 2), "Stop": round(stop, 2),
                    "Target": round(tgt, 2), "Target Src": f"{tz['tf']} {tz['typ']} edge" if tz else "3R projection (no zone)",
                    "RR": round(abs(tgt - p) / risk, 2) if risk > 0 else None,
                    "Confluence": round(100 * sum(TF_W[t] for t in tl) / max(sum(TF_W[t] for t in used), 1)),
                    "Conf TFs": ",".join(tl), "HTF OK": any(t in HTF for t in tl),
                    "Obstacle": f"{ob['tf']} {ob['typ']} {ob['bot']:.1f}-{ob['top']:.1f}, {gap / p * 100:.1f}% away (score {ob['score']:.0f})" if ob else "none in path",
                    "ZoneKey": zkey(tk, z)})
    zr = [dict(Ticker=tk, TF=z["tf"], Type=z["typ"], Status=z["tstat"] if ACT(z) else "BROKEN", Low=round(z["bot"], 2),
               High=round(z["top"], 2), Touches=z["touches"], Score=z["score"], Formed=str(z["conf"])[:16], Key=zkey(tk, z))
          for z in zs if z["bot"] < p * 1.15 and z["top"] > p * .85]
    return row, zr, [zkey(tk, z) for z in zs]
