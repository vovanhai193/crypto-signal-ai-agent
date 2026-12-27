"""Minara strategies whose rules can be rebuilt (docs/research/outside-strategies.md).

  uv run python -m scripts.research.minara_rules

Replay of Minara strategies whose rules can be rebuilt. Fee 0.1% round trip, no funding.
VB   D1: close beyond prevClose +- 0.4*prevRange -> next daily open, SL 1.5%, out after 5 days, one position.
     VBatr = same with SL 0.5 ATR14 D1 (what 1.5% is on BTC), for the other coins.
CMP  D1 close vs SMA60, always in, flip at the next open.   ST  H4 SuperTrend(10,3), always in.
TMS  EMA10/20/50 aligned, 3-bar move 0.5-3%, volume >= 1.5x mean20, SL 2.5 / TP 4 ATR, out after 3 bars (ATR filter unknown, left out)."""
import os,sys
from multiprocessing import Pool
import numpy as np,pandas as pd
from scripts.research.outside_candles import *  # noqa: F403
FEE=.001; H=3600_000
rec=pd.read_pickle(X.RECENT)
def series(coin):
    p=[]
    for f in(X.OLD_RAW/f"{coin}.pkl",R.RAW/f"{coin}.pkl"):
        if f.exists(): p.append(pd.read_pickle(f)[["ts","open","high","low","close","volume"]])
    k=f"{coin}/USDT:USDT"
    if k in rec: p.append(rec[k][["ts","open","high","low","close","volume"]])
    return pd.concat(p).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
def run(m,sig,ms,sl,tp,bars,rng=None):
    """sig: list of (entry ts, side, sl distance, tp distance). one position; returns trades"""
    ts=m.ts.to_numpy(np.int64);o,h,l=(m[k].to_numpy(float) for k in("open","high","low"));out=[];busy=-1
    for t,s,sd,td in sig:
        if t<busy: continue
        i=int(np.searchsorted(ts,t))
        if i>=len(ts) or ts[i]!=t: continue
        j=int(np.searchsorted(ts,t+bars*ms))
        if j>=len(ts): continue
        e=o[i]; st=e-s*sd*e
        hit=np.flatnonzero(l[i:j]<=st if s>0 else h[i:j]>=st); a=hit[0] if len(hit) else 10**9
        b=10**9
        if td: 
            q=np.flatnonzero(h[i:j]>=e+td*e if s>0 else l[i:j]<=e-td*e); b=q[0] if len(q) else 10**9
        if a<=b and a<10**9: px,k=st,i+a
        elif b<10**9: px,k=e+s*td*e,i+b
        else: px,k=o[j],j
        out.append((t,s,e,px,s*(px/e-1)-FEE,sd,int(ts[k]))); busy=ts[k]+1
    return out
def vb_sig(d,k,atr):
    C,Hh,Ll=(d[x].to_numpy(float) for x in("close","high","low")); T=d.ts.to_numpy(); A=ATR(Hh,Ll,C); r=[]
    for i in range(15,len(C)):
        if T[i]-T[i-1]!=DAY: continue
        rg=Hh[i-1]-Ll[i-1]; s=1 if C[i]>C[i-1]+k*rg else -1 if C[i]<C[i-1]-k*rg else 0
        if s: r.append((int(T[i]+DAY),s,.5*A[i]/C[i] if atr else .015,0))
    return r
def tms_sig(f,ms):
    c=f.close; e=[c.ewm(span=n,adjust=False).mean().to_numpy() for n in(10,20,50)]; A=ATR(*(f[x].to_numpy(float) for x in("high","low","close")))
    mo=(c/c.shift(3)-1).to_numpy(); rv=(f.volume/f.volume.rolling(20).mean()).to_numpy(); C=c.to_numpy(); T=f.ts.to_numpy(); r=[]
    for i in range(60,len(C)):
        s=1 if e[0][i]>e[1][i]>e[2][i] else -1 if e[0][i]<e[1][i]<e[2][i] else 0
        if s and .005<=s*mo[i]<=.03 and rv[i]>=1.5: r.append((int(T[i]+ms),s,2.5*A[i]/C[i],4*A[i]/C[i]))
    return r
def always(f,pos):
    """daily returns of a +-1 position decided at bar close, held from the next open"""
    o=f.open.to_numpy(float); r=np.r_[o[1:]/o[:-1]-1,0]; p=np.r_[0,pos[:-1]]; cost=np.abs(np.diff(p,prepend=0))*FEE/2
    return pd.Series(p*r-cost).groupby(f.ts.to_numpy()//DAY*DAY).sum()
def st_pos(f,n=10,k=3):
    H_,L_,C=(f[x].to_numpy(float) for x in("high","low","close")); A=pd.Series(np.maximum(H_-L_,np.maximum(abs(H_-np.r_[C[0],C[:-1]]),abs(L_-np.r_[C[0],C[:-1]])))).ewm(alpha=1/n,adjust=False).mean().to_numpy()
    u=(H_+L_)/2+k*A; d=(H_+L_)/2-k*A; p=np.ones(len(C))
    for i in range(1,len(C)):
        if C[i-1]<=u[i-1]: u[i]=min(u[i],u[i-1])
        if C[i-1]>=d[i-1]: d[i]=max(d[i],d[i-1])
        p[i]=1 if C[i]>u[i-1] else -1 if C[i]<d[i-1] else p[i-1]
    return p
def coin(c):
    m=series(c); 
    if len(m)<9000: return None
    d=R._agg(m,DAY); rows=[]; rng=np.random.default_rng(list(c.encode()))
    ds=set(m.ts)
    def add(n,sig,ms,bars,ctl=True):
        for x in run(m,sig,ms,0,0,bars): rows.append((n,c)+x)
        if ctl:
            for rep in range(3):   # same sides and stops, moved 3-30 days
                z=sorted((t+int(rng.choice([-1,1])*rng.integers(3,31))*DAY,s,a,b) for t,s,a,b in sig)
                for x in run(m,z,ms,0,0,bars): rows.append((n+"_rnd",c)+x)
    for k in(.3,.4,.5,.6): add(f"VB{k}",vb_sig(d,k,False),DAY,5,k==.4)
    add("VBatr",vb_sig(d,.4,True),DAY,5)
    for n,ms in(("1h",H),("2h",2*H),("4h",4*H)): add("TMS"+n,tms_sig(R._agg(m,ms),ms),ms,3)
    c_=d.close; cmpp=np.where(c_.rolling(60).mean().isna(),0,np.where(c_>c_.rolling(60).mean(),1,-1)).astype(float)
    h4=R._agg(m,4*H)
    return rows,c,always(d,cmpp),always(h4,st_pos(h4)),pd.Series(d.close.pct_change().to_numpy(),index=d.ts)
if __name__=="__main__":
    m=series("BTC"); byo=m.set_index("ts").open
    for px,d0 in((44552.8,"2026-12-15"),(43428.9,"2026-12-15"),(45705,"2026-12-11"),(46627.4,"2026-12-10"),(48249.9,"2026-12-08"),(44101.5,"2026-12-04"),(50589.1,"2026-12-03"),(58661.8,"2026-12-02"),(59574.2,"2026-12-01"),(59224.4,"2026-11-27")):
        t0=int(pd.Timestamp(d0,tz="UTC").timestamp()*1000); q=byo[(byo.index>=t0)&(byo.index<t0+3*DAY)&(byo==px)]; print("TMS entry",px,[str(pd.Timestamp(t,unit="ms")) for t in q.index])
    cs=sorted({f.stem for f in R.RAW.glob("*.pkl")}|{f.stem for f in X.OLD_RAW.glob("*.pkl")}|{k.split("/")[0] for k in rec})
    with Pool(max(1,os.cpu_count()-3)) as p: res=[r for r in p.imap_unordered(coin,cs) if r]
    ev=pd.DataFrame([x for r in res for x in r[0]],columns="kind sym ts side entry exit ret sd out".split()); ev.to_pickle(R.OUT/"minara_rules.pkl")
    A=int(pd.Timestamp("2025-07-18",tz="UTC").timestamp()*1000); PUB=int(pd.Timestamp("2026-07-18",tz="UTC").timestamp()*1000)
    b=ev[(ev.kind=="VB0.4")&(ev.sym=="BTC")]; print("\nMY VB trades from 2025-07-18:",(b.ts>=A).sum())
    for x in b[b.ts>=A].itertuples(): print(pd.Timestamp(x.ts,unit="ms").date(),"L" if x.side>0 else "S",x.entry,round(x.exit,1),pd.Timestamp(x.out,unit="ms").date(),end=" | ")
    print()
    per=[("before their year",0,A),("their year",A,PUB),("after publish",PUB,10**14)]
    def ln(d): 
        if not len(d): return "none"
        w=d.ret>0; return f"n={len(d):5d} win {w.mean():.0%} avg {100*d.ret.mean():+.2f}%±{100*R.se_by_day(d.ret,d.ts):.2f} PF {d.ret[w].sum()/-d.ret[~w].sum():.2f} R {(d.ret/d.sd).mean():+.3f}±{R.se_by_day(d.ret/d.sd,d.ts):.3f}"
    for k in sorted(ev.kind.unique()):
        d=ev[ev.kind==k]
        for nm,q in(("BTC",d[d.sym=="BTC"]),("other coins",d[d.sym!="BTC"])):
            print(f"\n{k} {nm}: {ln(q)}"); 
            if not k.endswith("_rnd"): print("   "+"\n   ".join(f"{a}: {ln(q[(q.ts>=u)&(q.ts<v)])}" for a,u,v in per))
    for nm,ix in(("Compass60",2),("SuperTrend4h",3)):
        print("\n"+nm)
        D={r[1]:r[ix] for r in res}; F=pd.DataFrame(D); F.index=pd.to_datetime(F.index,unit="ms"); HOLD=pd.DataFrame({r[1]:r[4] for r in res}); HOLD.index=pd.to_datetime(HOLD.index,unit="ms")
        F=F.where(HOLD.notna())
        for g,s in(("BTC",F["BTC"]),("ETH",F["ETH"]),("SOL",F["SOL"]),("all coins equal weight",F.mean(axis=1))):
            s=s.dropna(); f=lambda x:f"{100*((1+x).prod()-1):+.0f}% (Sharpe {x.mean()/x.std()*365**.5:+.2f}, DD {100*((1+x).cumprod()/(1+x).cumprod().cummax()-1).min():.0f}%)"
            print(f"  {g:24s} all {f(s)} t={s.mean()/s.std()*len(s)**.5:+.1f} | "+" ".join(f"{y}: {f(x)}" for y,x in s.groupby(s.index.year)))
        tot=F.mean()*365/ (F.std()*365**.5); print("  coins with Sharpe>0:",(tot>0).sum(),"/",len(tot),"median",round(tot.median(),2))
