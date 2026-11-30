"""Official daily close quotes. Timestamp denotes session close, not last trade."""
import json, os, re, math
from datetime import datetime, time
from pathlib import Path
import requests
from refresh import directory, resolve, TZ
from incremental_quotes import write_atomic

SOURCES = [
 ("tse", "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", "Code", "ClosingPrice", "TWSE OpenAPI"),
 ("otc", "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes", "SecuritiesCompanyCode", "Close", "TPEx OpenAPI")
]
def day_value(s):
    s=re.sub(r"[^0-9]", "", str(s))
    if len(s)==7: s=str(int(s[:3])+1911)+s[3:]
    return s
def numeric(v):
    s=str(v).strip().replace(",","").replace("−","-")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?",s): raise ValueError("non-numeric")
    n=float(s)
    if not math.isfinite(n): raise ValueError("invalid")
    return n
def parse(rows,market,code_field,close_field,source,keys,now):
    result={}
    day=now.strftime("%Y%m%d")
    stamp=datetime.combine(now.date(),time(13,30),tzinfo=TZ).isoformat()
    for row in rows:
        key=market+":"+str(row.get(code_field,"")).strip()
        if key not in keys or day_value(row.get("Date",""))!=day: continue
        try:
            p=numeric(row[close_field]); delta=numeric(row["Change"])
            prev=p-delta
            if p<=0 or prev<=0: continue
            result[key]={"price":p,"previous_close":prev,"change":(p/prev-1)*100,"timestamp":stamp,"source":source,"time_kind":"official_close"}
        except (KeyError,ValueError,TypeError): continue
    return result
def main():
    if os.getenv("ENABLE_QUOTE_PUBLICATION")!="1": return 2
    now=datetime.now(TZ)
    if now.weekday()>=5 or now.time()<time(14,0): return 2
    funds=json.loads(Path("data/snapshot.json").read_text())["funds"]
    dm=directory()
    names={h["name"] for f in funds for h in f["holdings"]}
    keys={":".join(k) for n in names if (k:=resolve(n,dm))}
    if not keys or len(keys)!=len(names):
        print("Unresolved stock identities; use existing quote process"); return 2
    batch={}
    for market,url,code,close,source in SOURCES:
        try:
            r=requests.get(url,timeout=20);r.raise_for_status()
            rows=r.json()
            if not isinstance(rows,list): raise ValueError("unexpected payload")
            found=parse(rows,market,code,close,source,keys,now)
            batch.update(found)
            print(source,"valid current-day closes",len(found),flush=True)
        except (requests.RequestException,ValueError,TypeError) as e:
            print(source,"unavailable",str(e)[:180],flush=True)
    if not batch: return 2
    target=Path("data/quotes.json")
    prior=json.loads(target.read_text()) if target.exists() else {}
    if prior.get("session_date")!=now.date().isoformat(): prior={"session_date":now.date().isoformat(),"quotes":{},"revision":0}
    q=prior["quotes"]
    # Official close takes precedence even when the intraday snapshot has the same timestamp.
    q.update(batch)
    prior["quotes"]={k:v for k,v in q.items() if k in keys}
    prior["revision"]=prior.get("revision",0)+1
    prior["generated_at"]=datetime.now(TZ).isoformat()
    write_atomic(target,prior)
    confirmed=sum(v.get("time_kind")=="official_close" for v in prior["quotes"].values())
    print("Official close coverage",confirmed,"/",len(keys),"usable quotes",len(prior["quotes"]),flush=True)
    # Preserve partial official results and let the intraday fallback fill missing rows.
    return 0 if len(prior["quotes"])==len(keys) else 2

if __name__=="__main__": raise SystemExit(main())
