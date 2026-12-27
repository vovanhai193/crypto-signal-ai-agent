"""Finds the unpublished condition of Minara's 'Volatility Breakout' from its 69 listed entries (docs/research/daily-breakout.md).

  uv run python -m scripts.research.daily_breakout_fit
"""
import os,sys; from scripts.research.minara_rules import *  # noqa: F403
th="""2025-07-23L 2025-08-02S 2025-08-14L 2025-08-15S 2025-08-23L 2025-08-26S 2025-08-30S 2025-09-03L 2025-09-11L 2025-09-23S 2025-09-30L 2025-10-08S 2025-10-10S 2025-10-14L 2025-10-15L 2025-10-22S 2025-11-04S 2025-11-14S 2025-11-21S 2025-12-02S 2025-12-03L 2025-12-16S 2025-12-18S 2025-12-19S 2025-12-30S 2026-01-03L 2026-01-09S 2026-01-14L 2026-01-21S 2026-01-22S 2026-01-30S 2026-02-05S 2026-02-24S 2026-02-26L 2026-03-03L 2026-03-04L 2026-03-11L 2026-03-17L 2026-03-24L 2026-04-01L 2026-04-08L 2026-04-14L 2026-04-18L 2026-04-23L 2026-05-05L 2026-05-15L 2026-05-27S 2026-06-02S 2026-06-25S 2026-07-02L 2026-07-21L 2026-07-28S 2026-08-01S 2026-08-18L 2026-08-25L 2026-08-29S 2026-09-04L 2026-09-15L 2026-09-16S 2026-09-19L 2026-10-09S 2026-10-15S 2026-10-23S 2026-10-30S 2026-11-05L 2026-11-11S 2026-11-19S 2026-11-20S 2026-12-04S""".split()
th={int(pd.Timestamp(x[:10],tz="UTC").timestamp()*1000):1 if x[-1]=="L" else -1 for x in th}
m=series("BTC"); d=R._agg(m,DAY); c,h,l,o,v=(d[k] for k in("close","high","low","open","volume")); T=d.ts+DAY
rg=(h-l).shift(1); pc=c.shift(1)
def sigs(name):
    k=.4; up=pc+k*rg; dn=pc-k*rg
    L_=c>up; S_=c<dn
    if name=="base": return L_,S_
    if name=="crossover": return L_&~(c.shift(1)>up.shift(1)),S_&~(c.shift(1)<dn.shift(1))
    if name=="tv crossover": return L_&(c.shift(1)<=up.shift(1)),S_&(c.shift(1)>=dn.shift(1))
    if name=="beyond prev hi/lo": return L_&(c>h.shift(1)),S_&(c<l.shift(1))
    if name=="change of side":
        s=pd.Series(np.where(L_,1,np.where(S_,-1,np.nan))).ffill(); return L_&(s.shift(1)!=1),S_&(s.shift(1)!=-1)
    if name.startswith("sma"):
        n=int(name[3:]); q=c.rolling(n).mean(); return L_&(c>q),S_&(c<q)
    if name.startswith("vol"):
        q=v.rolling(20).mean(); x=float(name[3:]); return L_&(v>x*q),S_&(v>x*q)
    if name.startswith("rng"):
        q=(h-l); x=float(name[3:]); return L_&(q>x*q.rolling(14).mean()),S_&(q>x*q.rolling(14).mean())
    if name=="k=.4 on own range": q=h-l; return c>pc+.4*q,c<pc-.4*q
def trade(L_,S_,mm=m,TT=T):
    return run(mm,[(int(t),1 if a else -1,.015,0) for t,a,b in zip(TT,L_,S_) if a or b],DAY,0,0,5)
A=min(th)
if __name__=="__main__":
    base=dict(zip(T,np.where(sigs("base")[0],1,np.where(sigs("base")[1],-1,0))))
    print("their entries that satisfy the published box rule:",sum(base.get(t)==s for t,s in th.items()),"/",len(th))
    print("bad:",[(str(pd.Timestamp(t,unit="ms").date()),s) for t,s in th.items() if base.get(t)!=s])
    for n in["base","crossover","change of side","beyond prev hi/lo","sma10","sma20","sma50","sma100","vol1","vol1.2","rng1","rng1.2"]:
        a,b=sigs(n); got={x[0]:x[1] for x in trade(a,b) if x[0]>=A and x[0]<=max(th)}
        print(f"{n:20s} mine {len(got):3d} match {sum(th.get(t)==s for t,s in got.items())}")
    f=pd.DataFrame(dict(t=T,s=[base[t] for t in T],their=[th.get(t,0) for t in T],prevhl=np.where(c>pc,c>h.shift(1),c<l.shift(1)),mv=((c-pc)/rg).abs(),body=((c-o)/(h-l)).abs(),pct=(c/pc-1).abs()*100,volr=v/v.rolling(20).mean(),rr=(h-l)/(h-l).rolling(14).mean(),d50=(c/c.rolling(50).mean()-1)*100,d20=(c/c.rolling(20).mean()-1)*100,rgpct=rg/pc*100))
    # flat days for them: outside own holding windows
    busy=set()
    for x in run(m,[(t,s,.015,0) for t,s in sorted(th.items())],DAY,0,0,5): busy|={t for t in T if x[0]<t<=x[6]-1}
    g=f[(f.t>=A)&(f.t<=max(th))&(f.s!=0)&~f.t.isin(busy)]
    g["taken"]=g.their==g.s
    for z in("d50","d20"): g[z]*=g.s
    print(g.groupby("taken")[["prevhl","mv","body","pct","volr","rr","d50","d20","rgpct"]].describe(percentiles=[.05,.5,.95]).T.unstack()[["min","5%","50%","95%","max"] if False else [ ]] if False else g.groupby("taken")[["mv","body","pct","volr","rr","d50","d20","rgpct"]].quantile([0,.1,.5,.9,1]).round(2).to_string()); print(g.groupby("taken").prevhl.agg(["mean","size"]))
    # TMS on 1h
    f1=R._agg(m,H); sg={t:(s,sl) for t,s,sl,tp in tms_sig(f1,H)}
    for t,s in(("2026-12-11 15:00",-1),("2026-12-11 04:00",-1),("2026-12-09 08:00",1),("2026-12-05 11:00",-1),("2026-12-04 08:00",-1),("2026-12-03 05:00",-1),("2026-12-02 15:00",-1),("2026-11-28 11:00",-1)):
        z=int(pd.Timestamp(t,tz="UTC").timestamp()*1000); print(t,s,"in my signals:",sg.get(z), "neighbours",[str(pd.Timestamp(q,unit='ms'))[5:16] for q in sg if abs(q-z)<=3*H])
