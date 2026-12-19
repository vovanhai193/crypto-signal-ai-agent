"""trend-pullback entry confirmations borrowed from trading-skills, on the setups
of the rules chosen on 2026-12-19: a buy-stop at the reaction bar's high/low
(pattern pivot), pocket-pivot volume, ADX(14) > 20, Supertrend(10, 3)
agreement. Research only: ADX/Supertrend live here, not in toolkit/indicators.py.
Results: docs/research/trend-confirmation.md.

  uv run python -m scripts.research.trend_confirmation
"""
import numpy as np, pandas as pd
from multiprocessing import Pool
from scripts.research import review_replay as R
from toolkit.indicators import atr
from toolkit import liquidity as L
CFG=R.CFG; M=CFG.resolve_method("trend-pullback"); MG=M.management; HOLD=M.expire_after_bars*4
ev=R._recompute_crowding(pd.read_pickle(R.OUT/"trend_events.pkl"))
ok=lambda c: ev[c].fillna(False).astype(bool).to_numpy()
mask=ev.touched_new.astype(bool).to_numpy()&ok("c_trend_strength")&ok("c_reaction")&ok("c_volatility")&ok("c_not_crowded")&(ev.new_sl_atr<=3.5).to_numpy()&ev.new_rr1.notna().to_numpy()
EV=ev[mask][["sym","side","ts","new_sl_atr","new_rr1","new_ntp"]].reset_index(drop=True)

def rma(x,n):
    out=np.full(len(x),np.nan); s=np.nansum(x[1:n+1])/n if len(x)>n else np.nan
    if len(x)>n: out[n]=s
    for i in range(n+1,len(x)): out[i]=out[i-1]+(x[i]-out[i-1])/n
    return out
def adx(h,l,c,n=14):
    up=np.diff(h,prepend=h[0]); dn=-np.diff(l,prepend=l[0])
    pdm=np.where((up>dn)&(up>0),up,0.); ndm=np.where((dn>up)&(dn>0),dn,0.)
    tr=np.maximum(h-l,np.maximum(abs(h-np.roll(c,1)),abs(l-np.roll(c,1)))); tr[0]=h[0]-l[0]
    a=rma(tr,n); pdi=100*rma(pdm,n)/a; ndi=100*rma(ndm,n)/a
    dx=100*abs(pdi-ndi)/(pdi+ndi); return rma(np.nan_to_num(dx),n)
def supertrend_dir(h,l,c,a,mult=3.0):
    mid=(h+l)/2; ub=mid+mult*a; lb=mid-mult*a; d=np.ones(len(c)); fu=ub.copy(); fl=lb.copy()
    for i in range(1,len(c)):
        fu[i]=ub[i] if (ub[i]<fu[i-1] or c[i-1]>fu[i-1]) else fu[i-1]
        fl[i]=lb[i] if (lb[i]>fl[i-1] or c[i-1]<fl[i-1]) else fl[i-1]
        d[i]=1 if c[i]>fu[i-1] else -1 if c[i]<fl[i-1] else d[i-1]
    return d

def coin(sym):
    d=R.load_coin(sym); h1=d["h1"]; arr=R._m15_arrays(d["m15"])
    o,hi,lo,c,v=(h1[k].to_numpy(float) for k in ("open","high","low","close","volume"))
    a=atr(h1,CFG.risk.atr_period).to_numpy(); close_ts=h1.ts.to_numpy(np.int64)+L.H1_MS
    ax=adx(hi,lo,c); st=supertrend_dir(hi,lo,c,atr(h1,10).to_numpy())
    trail={"h":hi,"l":lo,"close_ts":close_ts}; out=[]
    for e in EV[EV.sym==sym].itertuples():
        t=int(np.searchsorted(close_ts,e.ts))
        if t>=len(c)-4 or close_ts[t]!=e.ts or t<12: continue
        sg=1 if e.side=="LONG" else -1
        e0=c[t]; stop=e0-sg*e.new_sl_atr*a[t]; risk0=abs(e0-stop)
        tps=[e0+sg*e.new_rr1*risk0]+([e0+sg*3.0*risk0] if e.new_ntp==2 else [])
        downs=[v[i] for i in range(t-10,t) if sg*(c[i]-c[i-1])<0]
        row=dict(sym=sym,side=e.side,ts=int(e.ts),adx=ax[t],st=int(st[t]*sg),
                 pocket=bool(downs and v[t]>max(downs)))
        def go(name,s,entry):
            t2=[x for x in tps if sg*(x-entry)>0]
            if not t2 or sg*(entry-stop)<=0 or s>=len(arr["ts"]): return
            r=R.score(e.side,entry,stop,t2,MG,arr,s,HOLD,trail_src=trail)
            if r: row.update({f"{name}_{k}":x for k,x in r.items()})
        s0=int(np.searchsorted(arr["ts"],e.ts))
        if s0<len(arr["ts"]) and arr["ts"][s0]==e.ts: go("A",s0,e0)
        # pivot = reaction bar's high (LONG) / low (SHORT); stop-entry valid for N H1 bars, cancelled if SL trades first
        piv=hi[t] if sg>0 else lo[t]
        for nb,name in ((1,"P1"),(3,"P3")):
            for s in range(s0,min(s0+4*nb,len(arr["ts"]))):
                if (arr["l"][s]<=stop) if sg>0 else (arr["h"][s]>=stop): break
                if (arr["h"][s]>=piv) if sg>0 else (arr["l"][s]<=piv):
                    op=d["m15"].open.iat[s]; entry=max(piv,op) if sg>0 else min(piv,op)
                    go(name,s,entry); break
        out.append(row)
    return out
if __name__=="__main__":
    with Pool(8) as p: rows=[r for part in p.map(coin,sorted(EV.sym.unique())) for r in part]
    d=pd.DataFrame(rows); d.to_pickle(R.OUT / "trend_confirmation.pkl")
    L_=lambda n,x,col: R.line(n,R.dedupe(x,col,hours=12),col)
    L_("A  enter at reaction close (now)",d,"A")
    L_("P1 buy-stop at reaction high, 1 bar",d,"P1")
    L_("P3 buy-stop at reaction high, 3 bars",d,"P3")
    L_("A + pocket-pivot volume",d[d.pocket],"A")
    L_("A without pocket-pivot volume",d[~d.pocket],"A")
    L_("A + ADX(14) H1 > 20",d[d.adx>20],"A")
    L_("A + ADX(14) H1 <= 20",d[d.adx<=20],"A")
    L_("A + ADX(14) H1 > 25",d[d.adx>25],"A")
    L_("A + Supertrend H1 agrees",d[d.st==1],"A")
    L_("A + Supertrend H1 against",d[d.st==-1],"A")
    L_("P1 + Supertrend agrees",d[d.st==1],"P1")
