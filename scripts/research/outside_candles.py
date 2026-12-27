"""Engulfing day, three-signal reversal and OBV divergence (docs/research/outside-strategies.md).

  uv run python -m scripts.research.outside_candles run|report

Rules fixed before the first run. LONG space: SHORT is mirrored (negated prices).
A engulfing day (D1 UTC), entry at the close, SL 2 ATR D1:
  body  = body engulfs the prior body, opposite colours, trade with the candle   (primary)
  range = body engulfs the prior full range, same direction
  lw    = Williams' own: outside day closing beyond the prior LOW -> LONG (against the candle)
  exits: fpo = first daily open in profit, max 10 days | 2r = SL beyond the candle, 2R, 10 days
B three signals H4 (SHORT; LONG mirror for information): RSI14 >= 70 in the last 6 bars; MACD(12,26,9) histogram
  falling 2 bars (hist) or line under signal, crossed in the last 3 bars (cross); bearish engulfing now.
  control 'one' = the engulfing alone. SL beyond the last 6 bars + 0.25 ATR, 2R, 72 h.
C OBV divergence H4 / H1: newest confirmed swing (+-3) beyond the previous one (5-60 bars apart), OBV at it not beyond.
  control 'nodiv' = same swings, OBV confirms. Entry when confirmed; SL beyond the swing + 0.25 ATR, 2R, 72 h / 48 h.
All: 0.1% fee, no funding, SL first inside a bar, one open trade per coin+side. rnd = same coin, side, SL% and exit, 1-20 days away."""
import os, sys
from multiprocessing import Pool
import numpy as np, pandas as pd
from scripts.research import review_replay as R, sweep_smc as X
OUT=R.OUT/"outside_candles.pkl"; DAY=R.DAY; M=900_000
def walk(o,h,l,c,ts,s,entry,stop,tp,hold,fpo):
    e=min(s+hold,len(c))
    if s>=e: return None
    risk=entry-stop
    hs=np.flatnonzero(l[s:e]<=stop); a=hs[0] if len(hs) else 10**9
    if fpo:
        t=np.flatnonzero((ts[s+1:e]%DAY==0)&(o[s+1:e]>entry))+1
    else: t=np.flatnonzero(h[s:e]>=tp)
    b=t[0] if len(t) else 10**9
    if a==b==10**9:
        if e<s+hold: return None
        px,k,how=c[e-1],e-1-s,"exp"
    elif (a<b if fpo else a<=b): px,k,how=stop,a,"sl"
    else: px,k,how=(o[s+b] if fpo else tp),b,"tp"
    g=(px-entry)/risk
    return g-R.FEE*abs(entry)/risk,g,int(ts[s+k]),how
def orient(d,s):
    o,h,l,c=(d[k].to_numpy(float) for k in("open","high","low","close"))
    return (o,h,l,c) if s>0 else (-o,-l,-h,-c)
def ATR(h,l,c):
    pc=np.r_[c[0],c[:-1]]; tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc)))
    return pd.Series(tr).ewm(alpha=1/14,adjust=False).mean().to_numpy()
def one(it):
    era,coin=it; d=X.load(era,coin)
    if d is None: return []
    m=d["m15"]; d1=R._agg(m,DAY); ts=m.ts.to_numpy(np.int64); rng=np.random.default_rng(list(coin.encode())); rows=[]
    for side,s in(("LONG",1),("SHORT",-1)):
        o,h,l,c=orient(m,s)
        def add(kind,t,stop,tp_r,hold,fpo,**kw):
            i=int(np.searchsorted(ts,t))
            if i>=len(ts) or ts[i]!=t or i<1: return
            if era=="old" and t>=X.OLD_END: return
            en=c[i-1]; risk=en-stop; pct=risk/abs(en)
            if not .002<pct<.5: return
            r=walk(o,h,l,c,ts,i,en,stop,en+tp_r*risk,hold,fpo)
            if r is None: return
            rr=[]
            for _ in range(5):
                z=i+int(rng.choice([-1,1])*rng.integers(1,21))*96
                if 100<z<len(c)-hold:
                    e2=c[z-1]; k2=pct*abs(e2); q=walk(o,h,l,c,ts,z,e2,e2-k2,e2+tp_r*k2,hold,fpo)
                    if q: rr.append(q[0])
            rows.append(dict(kind=kind,era=era,sym=coin,side=side,ts=int(t),x_r=r[0],x_gross=r[1],x_out=r[2],how=r[3],rnd=np.mean(rr) if rr else np.nan,pct=pct,**kw))
        O,H,L_,C=orient(d1,s); A=ATR(H,L_,C); T=d1.ts.to_numpy()
        for i in range(20,len(C)):
            if T[i]-T[i-1]!=DAY: continue
            t=T[i]+DAY; ks=[]
            if C[i]>O[i] and C[i-1]<O[i-1]:
                if O[i]<=C[i-1] and C[i]>O[i-1]: ks.append("body")
                # 24/7 market: open == prior close, so 'range' asks the close beyond the prior high and the low beyond the prior low
                if C[i]>H[i-1] and L_[i]<L_[i-1]: ks.append("range")
            if H[i]>H[i-1] and L_[i]<L_[i-1] and C[i]<L_[i-1]: ks.append("lw")
            for k in ks:
                add(f"A {k} fpo",t,C[i]-2*A[i],0,960,True)
                add(f"A {k} 2r",t,min(L_[i],L_[i-1])-.1*A[i],2,960,False)
        for tf,ms,hold in(("h4",4*3600_000,288),("h1",3600_000,192)):
            f=d[tf]; O,H,L_,C=orient(f,s); A=ATR(H,L_,C); T=f.ts.to_numpy(); S=pd.Series(C)
            if tf=="h4":
                df=S.diff(); up=df.clip(lower=0).ewm(alpha=1/14,adjust=False).mean(); dn=(-df.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
                rsi=(100*up/(up+dn)).to_numpy(); mac=S.ewm(span=12,adjust=False).mean()-S.ewm(span=26,adjust=False).mean()
                hi=(mac-mac.ewm(span=9,adjust=False).mean()).to_numpy()
                for i in range(60,len(C)):
                    if not(C[i]>O[i] and C[i-1]<O[i-1] and O[i]<=C[i-1]+.02*A[i] and C[i]>O[i-1]): continue
                    stop=L_[i-5:i+1].min()-.25*A[i]; t=T[i]+ms
                    add("B one",t,stop,2,hold,False)
                    os_=rsi[i-5:i+1].min()<=30; hist=hi[i]>hi[i-1]>hi[i-2]; cr=hi[i]>0 and hi[i-3:i].min()<=0
                    if os_: add("B rsi+engulf",t,stop,2,hold,False)
                    if os_ and hist: add("B hist",t,stop,2,hold,False)
                    if os_ and cr: add("B cross",t,stop,2,hold,False)
            obv=np.cumsum(np.sign(np.diff(C,prepend=C[0]))*f.volume.to_numpy(float)); n=3; last=None
            for j in range(60,len(C)-n):
                if L_[j]!=L_[j-n:j+n+1].min(): continue
                if last is not None and 5<=j-last<=60 and L_[j]<L_[last]:
                    i=j+n; k="div" if obv[j]>obv[last] else "nodiv"
                    add(f"C {tf} {k}",T[i]+ms,L_[j]-.25*A[i],2,hold,False)
                last=j
    return rows
def report():
    ev=pd.read_pickle(OUT); per=lambda d:[*X.periods(d),("rec",d[d.era=="recent"])]
    dd=lambda d:pd.concat([R.dedupe(g,"x") for _,g in d.groupby("era")])
    keep={}
    for k in sorted(ev.kind.unique()):
        for sd in("both","LONG","SHORT"):
            d=ev[ev.kind==k]; d=d if sd=="both" else d[d.side==sd]; d=dd(d).reset_index(drop=True)
            if sd=="both": keep[k]=d
            q=d.dropna(subset=["rnd"]); df=q.x_r-q.rnd
            print(f"{k:14s}{sd:6s} n={len(d):6d} all {d.x_r.mean():+.3f}±{R.se_by_day(d.x_r,d.ts):.3f} win {(d.x_gross>0).mean():.0%} avgW {d.x_gross[d.x_gross>0].mean():+.2f} avgL {d.x_gross[d.x_gross<=0].mean():+.2f} d_rnd {df.mean():+.3f}±{R.se_by_day(df,q.ts):.3f} | "+" ".join(f"{p} {g.x_r.mean():+.3f}({len(g)})" for p,g in per(d)))
    for a,b in(("C h4 div","C h4 nodiv"),("C h1 div","C h1 nodiv"),("B hist","B one")):
        print(a,"-",b,"%+.3f ± %.3f"%X.diff(keep[a],keep[b],"x_r"))
        for sd in("LONG","SHORT"): print("  ",sd,"%+.3f ± %.3f"%X.diff(keep[a][keep[a].side==sd],keep[b][keep[b].side==sd],"x_r"))
if __name__=="__main__":
    if sys.argv[1]=="run":
        its=[("hist",c) for c in R._coins()]+[("old",f.stem) for f in sorted(X.OLD_RAW.glob("*.pkl"))]+[("recent",k.split("/")[0]) for k in pd.read_pickle(X.RECENT)]
        with Pool(max(1,os.cpu_count()-3)) as p: pd.DataFrame([x for r in p.imap_unordered(one,its) for x in r]).to_pickle(OUT)
    report()
