"""Daily volatility breakout with the volume condition (docs/research/daily-breakout.md). Data: hist, older and recent.

  uv run python -m scripts.research.daily_breakout report   # periods, neighbours, random entries
  uv run python -m scripts.research.daily_breakout live     # late entry, one trade per side, far TP
"""
import os,sys; from scripts.research.minara_rules import *  # noqa: F403
A,PUB=(int(pd.Timestamp(x,tz="UTC").timestamp()*1000) for x in("2025-07-18","2026-07-18"))
def sg(d,k=.4,vm=1.2,sl=.015,atr=False):
    C,Hh,Ll,V=(d[x].to_numpy(float) for x in("close","high","low","volume"));T=d.ts.to_numpy();At=ATR(Hh,Ll,C);vr=V/pd.Series(V).rolling(20).mean().to_numpy();r=[]
    for i in range(20,len(C)):
        if T[i]-T[i-1]!=DAY or not vr[i]>vm: continue
        rg=Hh[i-1]-Ll[i-1]; s=1 if C[i]>C[i-1]+k*rg else -1 if C[i]<C[i-1]-k*rg else 0
        if s: r.append((int(T[i]+DAY),s,(atr*At[i]/C[i]) if atr else sl,0))
    return r
def one2(c):
    m=series(c)
    if len(m)<9000: return []
    d=R._agg(m,DAY); rng=np.random.default_rng(list(c.encode())); rows=[]
    V={"PUBLISHED":({},5),"k.3":(dict(k=.3),5),"k.5":(dict(k=.5),5),"k.6":(dict(k=.6),5),"vol1.0":(dict(vm=1.),5),"vol1.5":(dict(vm=1.5),5),"vol2":(dict(vm=2.),5),
       "sl1%":(dict(sl=.01),5),"sl2%":(dict(sl=.02),5),"sl3%":(dict(sl=.03),5),"hold3":({},3),"hold10":({},10),"SL.5ATR":(dict(atr=.5),5),"SL1ATR":(dict(atr=1.),5),"SL2ATR":(dict(atr=2.),5)}
    for n,(kw,b) in V.items():
        s=sg(d,**kw); rows+=[(n,c)+x for x in run(m,s,DAY,0,0,b)]
        if n in("PUBLISHED","SL1ATR","SL.5ATR","SL2ATR"):
            for _ in range(5):
                z=sorted((t+int(rng.choice([-1,1])*rng.integers(3,31))*DAY,a,q,e) for t,a,q,e in s); rows+=[(n+"_rnd",c)+x for x in run(m,z,DAY,0,0,b)]
    f=R._agg(m,H); T=f.ts.to_numpy()
    for lo in(0,.4,.6,.8): rows+=[(f"TMS1h atr>{lo}%",c)+x for x in run(m,[q for q in tms_sig(f,H) if q[2]/2.5*100>lo],H,0,0,3)]
    return rows
cs=sorted({f.stem for f in R.RAW.glob("*.pkl")}|{f.stem for f in X.OLD_RAW.glob("*.pkl")}|{k.split("/")[0] for k in rec})
def sem(c,delay=0,per_side=False,tp=None,k=.4):
    m=series(c); d=R._agg(m,DAY); s=[(t+delay*900_000,a,sl,(tp or 0)*sl) for t,a,sl,_ in sg(d,k=k)]
    out=[]
    for side in((1,),(-1,)) if per_side else ((1,-1),):
        q=[x for x in s if x[1] in side]; out+=run(m,q,DAY,0,0,5)
    e=pd.DataFrame(out,columns="ts side entry exit ret sd out".split()); r=e.ret/e.sd
    return f"n={len(e)} {r.mean():+.3f}±{R.se_by_day(r,e.ts):.3f} win {(r>0).mean():.0%} >=.5R {(r>=.5).mean():.0%} maxR {r.max():.1f} before {r[e.ts<A].mean():+.3f}"
def live():
    for c in("BTC","ETH","SOL","BNB"):
        print(c); 
        for n,kw in(("replay",{}),("15 min late",dict(delay=1)),("60 min late",dict(delay=4)),("one per side",dict(per_side=True)),("one per side, TP 6R",dict(per_side=True,tp=6)),("TP 10R",dict(per_side=True,tp=10)),("TP 15R",dict(per_side=True,tp=15))): print("  ",n,sem(c,**kw))
def report():
    with Pool(max(1,os.cpu_count()-3)) as p: ev=pd.DataFrame([x for r in p.imap_unordered(one2,cs) for x in r],columns="kind sym ts side entry exit ret sd out".split())
    def ln(q):
        if len(q)<2: return "n<2"
        w=q.ret>0; rr=q.ret/q.sd; return f"n={len(q):5d} win {w.mean():.0%} avg {100*q.ret.mean():+.2f}%±{100*R.se_by_day(q.ret,q.ts):.2f} PF {q.ret[w].sum()/-q.ret[~w].sum():.2f} R {rr.mean():+.3f}±{R.se_by_day(rr,q.ts):.3f}"
    for k in ev.kind.unique():
        d=ev[ev.kind==k]; print("\n"+k)
        for nm,q in(("BTC",d[d.sym=="BTC"]),("ETH+SOL+BNB",d[d.sym.isin(["ETH","SOL","BNB"])]),("all but BTC",d[d.sym!="BTC"])):
            print(f"  {nm:12s} all {ln(q)}")
            if k in("PUBLISHED","SL1ATR","SL.5ATR","SL2ATR") or nm=="BTC": print("      before {} \n      theirs {} \n      after  {}".format(*[ln(q[(q.ts>=a)&(q.ts<b)]) for a,b in((0,A),(A,PUB),(PUB,10**14))]))
    b=ev[(ev.kind=="PUBLISHED")&(ev.sym=="BTC")]
    y=pd.to_datetime(b.ts,unit="ms").dt.year; print("\nBTC by year, sum of % :",(100*b.groupby(y).ret.agg(["sum"])).round(1).to_dict(),b.groupby(y).size().to_dict())
    q=b[b.ts>=A]; print("top 3 trades",(100*q.ret).nlargest(3).round(1).tolist(),"sum",round(100*q.ret.sum(),1),"| L",round(100*q.ret[q.side>0].sum(),1),"S",round(100*q.ret[q.side<0].sum(),1))
    o=b[b.ts<A]; print("before: L",round(100*o.ret[o.side>0].sum(),1),"S",round(100*o.ret[o.side<0].sum(),1))
if __name__=="__main__":
    {"report":report,"live":live}[sys.argv[1]]()
