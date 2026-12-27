"""Donut's 'Projected Price Move', as I read its one-line description (docs/research/outside-strategies.md).

  uv run python -m scripts.research.projected_move

My reading of 'prior swing, trendline, volatility -> next move' on H4, fixed before the run. LONG space, SHORT mirrored.
A = lowest low of the 40 bars before B, B = confirmed swing high (+-3), leg >= 3 ATR. Pullback from B retraces 30-90%.
Trendline = B to the newest lower minor high (+-1). Entry: first H4 close above it within 40 bars of B.
SL = pullback low - 0.25 ATR; TP = pullback low + k*leg (k = 1 primary, 0.6), needs >= 1R. Hold 10 days. Fee 0.1%, no funding."""
import os,sys
from multiprocessing import Pool
import numpy as np,pandas as pd
from scripts.research.outside_candles import *  # noqa: F403
def one(it):
    era,coin=it; d=X.load(era,coin)
    if d is None: return []
    m=d["m15"]; ts=m.ts.to_numpy(np.int64); f=d["h4"]; T=f.ts.to_numpy(); rng=np.random.default_rng(list(coin.encode())); rows=[]
    for side,s in(("LONG",1),("SHORT",-1)):
        o,h,l,c=orient(m,s); O,H,L_,C=orient(f,s); A=ATR(H,L_,C)
        for b in range(60,len(C)-4):
            if H[b]!=H[b-3:b+4].max(): continue
            a=L_[b-40:b].min(); leg=H[b]-a
            if leg<3*A[b]: continue
            for i in range(b+4,min(b+41,len(C))):
                if H[b+1:i+1].max()>H[b]: break
                low=L_[b+1:i+1].min(); ret=(H[b]-low)/leg
                if ret>.9: break
                mi=[j for j in range(b+2,i) if H[j]>=H[j-1] and H[j]>=H[j+1]]
                if ret<.3 or not mi: continue
                j=mi[-1]; line=lambda x:H[b]+(H[j]-H[b])*(x-b)/(j-b)
                if not(C[i]>line(i) and C[i-1]<=line(i-1)): continue
                t=T[i]+4*3600_000; k0=int(np.searchsorted(ts,t))
                if k0>=len(ts) or ts[k0]!=t or(era=="old" and t>=X.OLD_END): break
                en=c[k0-1]; stop=low-.25*A[i]; risk=en-stop; pct=risk/abs(en)
                for k in(1,.6):
                    tpr=(low+k*leg-en)/risk
                    if tpr<1 or not .002<pct<.5: continue
                    r=walk(o,h,l,c,ts,k0,en,stop,en+tpr*risk,960,False)
                    if r is None: continue
                    rr=[]
                    for _ in range(5):
                        z=k0+int(rng.choice([-1,1])*rng.integers(1,21))*96
                        if 100<z<len(c)-960:
                            e2=c[z-1]; q=walk(o,h,l,c,ts,z,e2,e2-pct*abs(e2),e2+tpr*pct*abs(e2),960,False)
                            if q: rr.append(q[0])
                    rows.append(dict(k=k,era=era,sym=coin,side=side,ts=int(t),x_r=r[0],x_gross=r[1],x_out=r[2],how=r[3],pct=pct,tpr=tpr,rnd=np.mean(rr) if rr else np.nan))
                break
    return rows
if __name__=="__main__":
    its=[("hist",c) for c in R._coins()]+[("old",f.stem) for f in sorted(X.OLD_RAW.glob("*.pkl"))]+[("recent",k.split("/")[0]) for k in pd.read_pickle(X.RECENT)]
    with Pool(max(1,os.cpu_count()-3)) as p: ev=pd.DataFrame([x for r in p.imap_unordered(one,its) for x in r])
    ev.to_pickle(R.OUT/"projected_move.pkl")
    for k in(1,.6):
        d=pd.concat([R.dedupe(g,"x") for _,g in ev[ev.k==k].groupby("era")]).reset_index(drop=True)
        q=d.dropna(subset=["rnd"]); df=q.x_r-q.rnd
        for sd in("both","LONG","SHORT"):
            g=d if sd=="both" else d[d.side==sd]
            print(k,sd,len(g),"%+.3f±%.3f"%(g.x_r.mean(),R.se_by_day(g.x_r,g.ts)),"win %.0f%%"%(100*(g.x_gross>0).mean()),"avgW %.2f avgL %.2f medTP %.2fR medSL %.1f%%"%(g.x_gross[g.x_gross>0].mean(),g.x_gross[g.x_gross<=0].mean(),g.tpr.median(),100*g.pct.median())," ".join(f"{p} {z.x_r.mean():+.3f}({len(z)})" for p,z in [*X.periods(g),("rec",g[g.era=="recent"])]))
        print("  vs random %+.3f±%.3f"%(df.mean(),R.se_by_day(df,q.ts)))
        h=d[d.era=="hist"].assign(mv=lambda x:x.x_r*x.pct)  # net price move per trade
        g=h.groupby("sym").agg(n=("mv","size"),win=("x_gross",lambda x:(x>0).mean()),summv=("mv","sum"),
            acc25=("mv",lambda x:np.prod(1+.25*x)-1),lev5=("mv",lambda x:5*x.sum()),comp5=("mv",lambda x:np.prod(np.maximum(1+5*x,0))-1))
        print("  coins",len(g),"trades/coin med",g.n.median(),"| net price sum med %.0f%% max %.0f%%"%(100*g.summv.median(),100*g.summv.max()))
        print("  5%%x5 on account: med %+.1f%% max %+.1f%%"%(100*g.acc25.median(),100*g.acc25.max()),"| sum of returns on margin 5x: med %+.0f%% max %+.0f%%, coins >=314.84%%: %d, positive %d"%(100*g.lev5.median(),100*g.lev5.max(),(g.lev5>=3.1484).sum(),(g.lev5>0).sum()))
        print(g.sort_values("lev5",ascending=False).head(6).round(2))
        for s in("BTC","ETH","SOL"): print("  ",s,g.loc[s].round(2).to_dict() if s in g.index else None)
        a=h.sort_values("ts"); print("  whole basket 5%%x5 compounding: %+.0f%% trades %d"%(100*(np.prod(1+.25*a.mv)-1),len(a)))
