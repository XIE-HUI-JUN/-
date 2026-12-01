"""Refresh dashboard. Only use authorized data sources; never fabricate missing prices."""
import json, re, math, os, csv, io, time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parent
TZ=ZoneInfo("Asia/Taipei")
S=requests.Session()
S.headers["User-Agent"]="FundMonitor/0.1 research dashboard"
def get(url):
    r=S.get(url,timeout=20)
    r.raise_for_status()
    return r
def number(v):
    try:
        x=float(str(v).replace(",","").replace("%","").strip())
        return x if math.isfinite(x) else None
    except (ValueError,TypeError): return None
def normalize(v): return re.sub(r"\s+","",str(v)).rstrip("*＊").replace("臺","台")
def directory():
    out={}
    for market,url,name,code in [
        ("tse","https://openapi.twse.com.tw/v1/opendata/t187ap03_L","公司簡稱","公司代號"),
        ("otc","https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O","公司簡稱","公司代號")]:
        try:
            for row in get(url).json():
                if row.get(name) and row.get(code):
                    out[normalize(row[name])]=(market,str(row[code]))
                    out[str(row[code])]=(market,str(row[code]))
        except Exception as e: print("Directory",market,e)
    # Official CSV fallback if the issuer directory is unavailable.
    for market,suffix in [("tse","L"),("otc","O")]:
        if any(v[0]==market for v in out.values()): continue
        try:
            raw=get(f"https://mopsfin.twse.com.tw/opendata/t187ap03_{suffix}.csv").content.decode("utf-8-sig")
            for row in csv.DictReader(io.StringIO(raw)):
                name=row.get("公司簡稱"); code=row.get("公司代號")
                if name and code:
                    out[normalize(name)]=(market,code.strip()); out[code.strip()]=(market,code.strip())
        except Exception as e: print("Directory CSV",market,type(e).__name__,str(e)[:240])
    print("Directory counts:", {m:len({v for v in out.values() if v[0]==m}) for m in ("tse","otc")})
    return out
def holdings(url):
    if not url or not os.environ.get("ENABLE_MONEYDJ")=="1":
        raise ValueError("尚未設定持股來源或尚未啟用授權資料擷取")
    if not ((urlparse(url).hostname or "") == "moneydj.com" or (urlparse(url).hostname or "").endswith(".moneydj.com")) or urlparse(url).scheme != "https":
        raise ValueError("不支援的持股來源")
    r=get(url)
    soup=BeautifulSoup(r.content,"html.parser")
    return parse_holdings(soup)

def parse_holdings(soup):
    # Match dates specific to individual holdings, not industry/asset charts.
    date_pattern=re.compile(r"(?:資料月份|持股月份|持股日期|持股明細\s*[（(]\s*資料日期)\s*[:：]?\s*(20\d{2})[年/.-](\d{1,2})(?!\d)")
    name_headers={"股票名稱","持股名稱","投資標的","個股名稱"}
    weight_headers={"比例","比例%","持股比重","持股比例","投資比例","權重","占淨值","佔淨值"}
    def header(v):
        return re.sub(r"[\s()（）]","",v)
    candidates=[]
    for table in soup.find_all("table"):
        rows=[[c.get_text(" ",strip=True) for c in tr.find_all(["td","th"],recursive=False)] for tr in table.find_all("tr") if tr.find_parent("table")==table]
        for i,row in enumerate(rows):
            cols=[header(c) for c in row]
            ns=[j for j,c in enumerate(cols) if c in name_headers]
            ws=[j for j,c in enumerate(cols) if c in weight_headers]
            if not ns or len(ns)!=len(ws): continue
            pairs=list(zip(ns,ws))
            if not all(n<w and (k+1==len(ns) or w<ns[k+1]) for k,(n,w) in enumerate(pairs)): continue
            found={}
            invalid=False
            for vals in rows[i+1:]:
                if not vals or all(not v for v in vals): continue
                if len(vals)<=max(ns+ws):
                    if len(vals)==1 and re.match(r"^(?:自\s*\d+年|註[：:]|備註|合計|總計)",vals[0]): break
                    invalid=True;break
                for n,w in pairs:
                    name=vals[n].strip()
                    value=vals[w].strip()
                    if not name and not value: continue
                    if name in ("合計","總計"): continue
                    weight=number(value)
                    if not name or weight is None or not 0<weight<=100 or name in found:
                        invalid=True;break
                    found[name]=weight
                if invalid: break
            if not invalid and found and sum(found.values())<=100.01:
                candidates.append(found)
    # Desktop and mobile copies must agree, not merely be merged arbitrarily.
    unique={tuple(sorted(c.items())) for c in candidates}
    if len(unique)!=1: raise ValueError("持股表格未能唯一辨識，保留舊資料")
    dates=date_pattern.findall(soup.get_text(" ",strip=True))
    months={f"{y}-{int(m):02d}" for y,m in dates if 1<=int(m)<=12}
    if len(months)!=1: raise ValueError("無法確認持股月份，保留舊資料")
    data=dict(next(iter(unique)))
    return [{"name":n,"weight":w} for n,w in sorted(data.items(),key=lambda p:-p[1])],months.pop()
def quote_sample(keys):
    out={}
    today=datetime.now(TZ).strftime("%Y%m%d")
    print("Requested quote symbols:",keys,"Taipei date:",today)
    for i in range(0,len(keys),10):
        batch=keys[i:i+10]
        try:
            r=S.get("https://mis.twse.com.tw/stock/api/getStockInfo.jsp",params={"ex_ch":"|".join(f"{m}_{c}.tw" for m,c in batch),"json":"1","delay":"0","_":str(int(time.time()*1000))},headers={"Referer":"https://mis.twse.com.tw/stock/index.jsp","Accept":"application/json"},timeout=20)
            r.raise_for_status()
            payload=r.json()
            rows=payload.get("msgArray") or []
            print("MIS response",r.status_code,"rtcode",payload.get("rtcode"),"rows",len(rows))
            for q in rows:
                print("MIS row",{k:q.get(k) for k in ("ex","c","d","t","z","y")})
                price=number(q.get("z")); prev=number(q.get("y"))
                if (q.get("ex"),q.get("c")) in batch and q.get("d")==today and re.fullmatch(r"\d{2}:\d{2}:\d{2}",str(q.get("t",""))) and price is not None and price>0 and prev is not None and prev>0:
                    out[(q.get("ex"),q.get("c"))]={"price":price,"change":(price/prev-1)*100,"quote_time":q["d"]+" "+str(q.get("t","")),"source":"TWSE MIS","previous_close":prev}
        except Exception as e: print("MIS API request failed:",type(e).__name__,str(e)[:350])
    return out
def yahoo_quotes(keys):
    out={}
    for market,code in keys:
        ticker=code+(".TW" if market=="tse" else ".TWO")
        try:
            r=S.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",params={"range":"5d","interval":"1m","includePrePost":"false"},timeout=8,headers={"User-Agent":"Mozilla/5.0"})
            r.raise_for_status()
            data=r.json()["chart"]["result"][0]
            meta=data["meta"]
            now=datetime.now(TZ)
            stamp=datetime.fromtimestamp(int(meta["regularMarketTime"]),TZ)
            price=number(meta.get("regularMarketPrice"))
            prev=number(meta.get("chartPreviousClose"))
            # For a multi-day intraday chart, chartPreviousClose can refer to
            # the first chart day; use the latest preceding session's close.
            series=data["indicators"]["quote"][0]["close"]
            points=[(datetime.fromtimestamp(t,TZ),number(v)) for t,v in zip(data["timestamp"],series)]
            prior=[(t,v) for t,v in points if t.date()<now.date() and v is not None and v>0]
            prev=max(prior,key=lambda x:x[0])[1] if prior else None
            if meta.get("symbol")!=ticker or stamp.date()!=now.date() or stamp>now or not price or price<=0 or not prev or prev<=0:
                print("Yahoo rejected",ticker,"date",stamp.isoformat(),"price",price,"prior",prev,flush=True)
                continue
            age=int((now-stamp).total_seconds())
            out[(market,code)]={"price":price,"previous_close":prev,"change":(price/prev-1)*100,"quote_time":stamp.strftime("%Y%m%d %H:%M:%S"),"source":"Yahoo Finance"}
            print("Yahoo valid",ticker,"time",stamp.isoformat(),"age_seconds",age,"price",price,"previous_close",prev,flush=True)
        except Exception as e:
            print("Yahoo unavailable",ticker,type(e).__name__,str(e)[:180],flush=True)
        time.sleep(0.2)
    return out

def quotes(keys):
    # Bounded sampling; never substitute order-book prices for trades.
    out={}
    deadline=time.monotonic()+65
    for attempt in range(4):
        missing=[key for key in keys if key not in out]
        if not missing or (attempt and time.monotonic()>=deadline): break
        sample=quote_sample(missing)
        out.update(sample)
        print("Sampling attempt",attempt+1,"valid",len(out),"/",len(keys),flush=True)
        if len(out)==len(keys) or attempt==3 or time.monotonic()+8>=deadline: break
        time.sleep(8)
    return out

def resolve(name, directory_map):
    key=directory_map.get(normalize(name))
    if key is None:
        match=re.search(r"(?<!\d)(\d{4,6})(?!\d)",name)
        if match: key=directory_map.get(match.group(1))
    return key

def summarize(f, directory_map, q):
    hs=f.get("holdings",[])
    for h in hs:
        key=resolve(h["name"], directory_map)
        h.update(code=key[1] if key else None,price=None,change=None,quote_time=None,contribution=None,source=None,previous_close=None)
        if key in q:
            h.update(q[key]);h["contribution"]=h["weight"]*h["change"]/100
    total=sum(h["weight"] for h in hs)
    known=[h for h in hs if h["contribution"] is not None]
    f.update(weight=total if hs else None,coverage=100*sum(h["weight"] for h in known)/total if total else None,contribution=sum(h["contribution"] for h in known) if known else None)
    return f
def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--pilot",action="store_true",help="Test three funds without changing production snapshot")
    args=parser.parse_args()
    config=json.loads((ROOT/"funds.json").read_text())
    path=ROOT/"data/snapshot.json"
    old={f["name"]:f for f in json.loads(path.read_text()).get("funds",[])}
    funds=[]
    for c in config:
        f=old.get(c["name"],{"name":c["name"],"holdings":[]})
        try:
            if os.environ.get("ENABLE_MONEYDJ")!="1":
                funds.append(f)
                continue
            hs,month=holdings(c.get("url"))
            if not f.get("month") or month>f["month"] or (month==f["month"] and len(hs)>=len(f.get("holdings",[]))):
                f.update(holdings=hs,month=month,holdings_source=c.get("url"),warning=None)
            else:
                f["warning"]="來源較舊或同月份持股筆數減少，保留原資料待核對"
        except Exception as e: f["warning"]=str(e)
        funds.append(f)
    if args.pilot:
        funds=[f for f in funds if f["name"] in {"元大店頭","元大台灣高股息優質龍頭","安聯台灣科技"}]
    dm=directory()
    keys=sorted({key for f in funds for h in f.get("holdings",[]) if (key:=resolve(h["name"],dm)) is not None})
    print("Unresolved names:", sorted({h["name"] for f in funds for h in f.get("holdings",[]) if resolve(h["name"],dm) is None}))
    if args.pilot:
        q=yahoo_quotes(keys)
        print("Yahoo coverage:",len(q),"/",len(keys),flush=True)
        missing=[key for key in keys if key not in q]
        if missing: q.update(quotes(missing))
    else:
        q=quotes(keys)
    print("Validated quotes:",len(q),"/",len(keys))
    data={"generated_at":datetime.now(TZ).isoformat(timespec="seconds"),"funds":[summarize(f,dm,q) for f in funds]}
    if args.pilot:
        print(json.dumps(data,ensure_ascii=False,indent=2))
        if len(q)!=len(keys) or not keys: raise SystemExit(f"Quote pilot incomplete: {len(q)}/{len(keys)} valid quotes")
        return
    temp=path.with_suffix(".tmp");temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8");temp.replace(path)
if __name__=="__main__":main()
