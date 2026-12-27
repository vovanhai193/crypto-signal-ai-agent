"""Arithmetic of Donut's public strategy card, and what picking 7 coins does (run projected_move first).

  uv run python -m scripts.research.projected_move_card
"""
import sys,os; from scripts.research.outside_candles import *  # noqa: F403
n,w,pf,av,tot=489,234/489,1.38,.0129,3.1484
L=av/(pf-1)/(1-w); W=pf*av/(pf-1)/w
print("avg win %.2f%% avg loss %.2f%% payoff %.2f"%(100*W,100*L,W/L))
print("additive on account if 1.29%% is price: %.0f%%; compounding no variance %.0f%%"%(100*n*av*.25,100*((1+.25*av)**n-1)))
print("if 1.29%% is on margin: account compounding %.0f%%; plain sum of 1.29%%: %.0f%%"%(100*((1+.05*av)**n-1),100*n*av))
rng=np.random.default_rng(1)
for cv in(0,.4,.6,.8):   # spread of win/loss sizes (gamma)
    g=lambda m,s:np.full(s,m) if cv==0 else rng.gamma(1/cv**2,m*cv**2,s)
    win=rng.random((4000,n))<w; x=np.where(win,g(W,(4000,n)),-g(L,(4000,n)))
    eq=np.exp(np.log1p(np.maximum(.25*x,-.99)).cumsum(1)); dd=(eq/np.maximum.accumulate(np.c_[np.ones(4000),eq],1)[:,1:]-1).min(1)
    print("cv",cv,"sd %.1f%%"%(100*x.std()),"t %.1f"%(av/x.std()*n**.5),"median return %+.0f%%"%(100*np.median(eq[:,-1]-1)),"median maxDD %.0f%%"%(100*np.median(dd)))
C7=["SUI","TRUMP","PUMP","SOL","ETH","LINK","BNB"]
A=int(pd.Timestamp("2024-12-27",tz="UTC").timestamp()*1000); MID=int(pd.Timestamp("2026-07-01",tz="UTC").timestamp()*1000)
rec=pd.read_pickle(X.RECENT); have=[k.split("/")[0] for k in rec]
print("in recent:",[c for c in C7 if c in have],"in hist:",[c for c in C7 if c in R._coins()])
print("\nprice over the window (first,last bar)")
hold={}
for c in R._coins():
    m=pd.read_pickle(R.RAW/f"{c}.pkl"); m=m[m.ts>=A].sort_values("ts")
    if not len(m): continue
    end=rec[f"{c}/USDT:USDT"].close.iloc[-1] if c in have else m.close.iloc[-1]
    hold[c]=end/m.open.iloc[0]-1
    if c in C7: print(c,pd.Timestamp(m.ts.iloc[0],unit="ms").date(),"%+.0f%%"%(100*hold[c]))
ev=pd.read_pickle(R.OUT/"projected_move.pkl")
for k in(1,.6):
    d=ev[(ev.k==k)&(ev.ts>=A)&(((ev.era=="hist")&(ev.ts<MID))|(ev.era=="recent"))].copy()
    d=R.dedupe(d,"x"); d["mv"]=d.x_r*d.pct
    def st(q): 
        q=q.sort_values("ts"); return len(q),(q.x_gross>0).mean(),q.mv.mean(),q.mv[q.mv>0].sum()/-q.mv[q.mv<=0].sum(),np.prod(1+.25*q.mv)-1
    print("\nk",k,"their 7: n %d win %.1f%% avg %+.2f%% PF %.2f return %+.0f%%"%((lambda a:(a[0],100*a[1],100*a[2],a[3],100*a[4]))(st(d[d.sym.isin(C7)]))))
    print("  other coins: n %d win %.1f%% avg %+.2f%% PF %.2f"%((lambda a:(a[0],100*a[1],100*a[2],a[3]))(st(d[~d.sym.isin(C7)]))))
    for sd in("LONG","SHORT"): print("  their 7",sd,"n %d win %.1f%% avg %+.2f%% PF %.2f ret %+.0f%%"%((lambda a:(a[0],100*a[1],100*a[2],a[3],100*a[4]))(st(d[d.sym.isin(C7)&(d.side==sd)]))))
    per=d.groupby("sym").apply(lambda q:pd.Series(dict(s=np.log1p(.25*q.mv).sum(),n=len(q)))); full=[c for c in per.index if per.n[c]>=60]
    lg=per.s[full].to_numpy(); r=np.array([np.exp(lg[rng.choice(len(lg),7,replace=False)].sum())-1 for _ in range(20000)])
    print("  random 7 of %d coins: median %+.0f%%, 95th %+.0f%%, 99th %+.0f%%, best 7 %+.0f%%"%(len(lg),100*np.median(r),100*np.quantile(r,.95),100*np.quantile(r,.99),100*(np.exp(np.sort(lg)[-7:].sum())-1)))
