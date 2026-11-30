import json, os, time, math
from pathlib import Path
from datetime import datetime
from refresh import holdings, directory, resolve, TZ
from requests import HTTPError

def main():
    path=Path("data/snapshot.json")
    data=json.loads(path.read_text())
    today=datetime.now(TZ).date().isoformat()
    if data.get("holdings_check",{}).get("day")==today:
        print("Already checked today"); return
    if os.environ.get("ENABLE_MONEYDJ")!="1":
        print("Holdings source not enabled"); return
    config={c["name"]:c["url"] for c in json.loads(Path("funds.json").read_text())}
    dm=directory()
    results=[]
    for f in data["funds"]:
        try:
            hs,month=holdings(config[f["name"]])
            if not hs or len({h["name"] for h in hs})!=len(hs):
                raise ValueError("Empty holdings or duplicate names")
            if any(not isinstance(h["weight"], (int,float)) or not math.isfinite(h["weight"]) or not 0<h["weight"]<=100 for h in hs) or sum(h["weight"] for h in hs)>100.01:
                raise ValueError("Invalid holding weights")
            if month<f.get("month","") or month>today[:7]:
                raise ValueError("Invalid holdings month")
            for h in hs:
                key=resolve(h["name"],dm)
                if not key: raise ValueError("Unresolved stock: "+h["name"])
                h["key"]=":".join(key)
                h["code"]=key[1]
            if len({h["key"] for h in hs})!=len(hs): raise ValueError("Duplicate stock codes")
            old=sorted((h["name"],h["weight"]) for h in f["holdings"])
            new=sorted((h["name"],h["weight"]) for h in hs)
            changed=old!=new or month!=f.get("month")
            f.update(holdings=hs,month=month,holdings_source=config[f["name"]],weight=sum(h["weight"] for h in hs),warning=None)
            results.append({"name":f["name"],"status":"changed" if changed else "unchanged","previous_count":len(old),"current_count":len(hs)})
        except Exception as e:
            results.append({"name":f["name"],"status":"failed","reason":str(e)[:160]})
            if isinstance(e,HTTPError) and e.response is not None and e.response.status_code in (401,403,429):
                break
        time.sleep(1)
    data["holdings_check"]={"day":today,"checked_at":datetime.now(TZ).isoformat(),"results":results}
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
    print(json.dumps(data["holdings_check"],ensure_ascii=False))

if __name__=="__main__": main()
