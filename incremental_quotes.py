"""Local incremental quote store. No network or publication."""
import json, math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
TZ=ZoneInfo("Asia/Taipei")

def merge(store, batch, now):
    if now.tzinfo is None: raise ValueError("timezone required")
    day=now.astimezone(TZ).date().isoformat()
    if store.get("session_date")!=day:
        store={"session_date":day,"quotes":{},"revision":0}
    for key,row in batch.items():
        try:
            stamp=datetime.fromisoformat(row["timestamp"])
            if stamp.tzinfo is None or stamp.astimezone(TZ).date().isoformat()!=day or stamp>now: continue
            price=float(row["price"]); prev=float(row["previous_close"])
            if not all(math.isfinite(v) and v>0 for v in (price,prev)): continue
            old=store["quotes"].get(key)
            if old and (stamp<=datetime.fromisoformat(old["timestamp"]) or abs(prev-old["previous_close"])>0.011): continue
            store["quotes"][key]={"price":price,"previous_close":prev,"change":(price/prev-1)*100,"timestamp":stamp.isoformat(),"source":row["source"],"time_kind":row["time_kind"]}
        except (ValueError,TypeError,KeyError,OverflowError): continue
    store["revision"]+=1
    store["generated_at"]=now.isoformat()
    return store

def write_atomic(path,store):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)

def view(funds,store,now):
    day=now.astimezone(TZ).date().isoformat()
    quotes=store.get("quotes",{}) if store.get("session_date")==day else {}
    output=[]
    for fund in funds:
        holdings=[]
        for h in fund["holdings"]:
            row=dict(h); q=quotes.get(h["key"])
            row.update(price=None,change=None,contribution=None,age_seconds=None,source=None,timestamp=None,time_kind=None)
            if q:
                age=(now-datetime.fromisoformat(q["timestamp"])).total_seconds()
                if age>=0:
                    row.update(q,age_seconds=int(age),contribution=h["weight"]*q["change"]/100)
            holdings.append(row)
        known=[h for h in holdings if h["contribution"] is not None]
        fresh=[h for h in known if h["age_seconds"]<=120]
        total=sum(h["weight"] for h in holdings)
        output.append({"name":fund["name"],"holdings":holdings,"coverage":100*sum(h["weight"] for h in known)/total if total else None,"fresh_coverage":100*sum(h["weight"] for h in fresh)/total if total else None,"contribution":sum(h["contribution"] for h in known) if known else None})
    return output
