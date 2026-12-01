import json,re,time,asyncio,tempfile,os,contextlib,io
from datetime import datetime
from playwright.async_api import async_playwright
from refresh import directory,resolve,normalize,TZ,quote_sample
from incremental_quotes import merge,view,write_atomic
from pathlib import Path
if os.environ.get("ENABLE_QUOTE_PUBLICATION")!="1":
    raise SystemExit("Live collection disabled: source permissions must be confirmed.")
funds=json.load(open("data/snapshot.json"))["funds"]
names=sorted({h["name"] for f in funds for h in f["holdings"]})
dm=directory()
keys={n:resolve(n,dm) for n in names}
# Prioritize missing stocks from the current session without skipping other stocks.
previous_path=Path("data/quotes.json")
previous=json.loads(previous_path.read_text()) if previous_path.exists() else {}
if previous.get("session_date")==datetime.now(TZ).date().isoformat():
    previous_quotes=previous.get("quotes",{})
    names.sort(key=lambda n: (bool(keys[n] and ":".join(keys[n]) in previous_quotes),n))
print("Funds",len(funds),"unique names",len(names),"unresolved",[n for n in names if not keys[n]],flush=True)
num=r"[+-]?\d[\d,]*(?:\.\d+)?"
quote_pattern=re.compile(r"^("+num+r")\s+("+num+r")\s*\(\s*("+num+r")\s*%\s*\)$")
valid={};fresh=set();failures={}; records={}; blocked=False
started=time.monotonic()
tmp=tempfile.TemporaryDirectory()
store_path=Path(tmp.name)/'quotes.json'
store={}
for f in funds:
    for h in f['holdings']:
        k=keys.get(h['name'])
        h['key']=':'.join(k) if k else 'unresolved:'+h['name']
def checkpoint():
    global store
    now=datetime.now(TZ)
    batch={':'.join(keys[n]):{'timestamp':r['stamp'].isoformat(),'price':r['price'],'previous_close':r['prev'],'source':r['source'],'time_kind':'page_update' if r['source']=='nStock' else 'exchange_quote'} for n,r in records.items() if keys[n]}
    store=merge(store,batch,now)
    write_atomic(store_path,store)
    store=json.loads(store_path.read_text())
    result=view(funds,store,now)
    assert len(result)==len(funds)
    assert len(store['quotes'])==len(batch)
    for fund in result:
        known=[h for h in fund['holdings'] if h['contribution'] is not None]
        if known: assert abs(fund['contribution']-sum(h['weight']*h['change']/100 for h in known))<1e-8
    print('Incremental checkpoint',store['revision'],'valid stocks',len(store['quotes']),'funds calculated',sum(f['contribution'] is not None for f in result),'fresh stocks',sum(0<=(now-datetime.fromisoformat(q['timestamp'])).total_seconds()<=120 for q in store['quotes'].values()),flush=True)
async def check(context,name,key):
    global blocked
    if not key:
        failures[name]="unresolved";return
    market,code=key
    page=await context.new_page()
    try:
        response=await page.goto(f"https://www.nstock.tw/{code}",wait_until="domcontentloaded",timeout=30000)
        if not response or response.status>=400:
            if response and response.status in (401,403,429): blocked=True
            failures[name]=f"HTTP {response.status if response else None}";return
        await page.wait_for_function(r'''() => /更新時間[：:]?\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}/.test(document.body.innerText) && /昨收/.test(document.body.innerText) && /\d+(?:\.\d+)?\s*%\)/.test(document.body.innerText)''',timeout=15000)
        lines=[s.strip().replace("−","-") for s in (await page.locator("body").inner_text()).splitlines() if s.strip()]
        i=next((i for i,s in enumerate(lines) if normalize(name) in normalize(s) and re.search(r"(?<!\d)"+re.escape(code)+r"(?!\d)",s)),None)
        if i is None: raise ValueError("identity not matched")
        area=lines[i:i+25]
        expected="上市" if market=="tse" else "上櫃"
        if not any(expected in s for s in area[:4]): raise ValueError("market not matched")
        matches=[quote_pattern.fullmatch(s) for s in area[:7]]
        matches=[m for m in matches if m]
        if len(matches)!=1: raise ValueError("quote row not unique")
        price,delta,pct=(float(v.replace(",","")) for v in matches[0].groups())
        j=area.index("昨收")
        prev=float(area[j+1].replace(",",""))
        stamp=re.search(r"更新時間\s*[：:]?\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})"," ".join(area))
        if not stamp or price<=0 or prev<=0: raise ValueError("missing timestamp or invalid price")
        t=datetime.strptime(stamp.group(1),"%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
        now=datetime.now(TZ)
        age=int((now-t).total_seconds())
        if t.date()!=now.date() or age<0: raise ValueError("not same-day or future timestamp")
        # nStock sometimes renders the direction as an icon/color, leaving an unsigned amount.
        raw_delta=matches[0].group(2)
        computed_delta=price-prev
        computed_pct=(price/prev-1)*100
        # Explicit signs must agree. Unsigned amounts are checked by magnitude,
        # while the signed percent independently confirms the direction.
        delta_error=abs(computed_delta-delta) if raw_delta.startswith(("+","-")) else abs(abs(computed_delta)-abs(delta))
        if delta_error>0.011 or abs(computed_pct-pct)>0.011:
            print("Arithmetic mismatch",code,name,"price",price,"previous_close",prev,"display_delta",delta,"display_pct",pct,"computed_delta",round(price-prev,6),"computed_pct",round((price/prev-1)*100,6),"page_timestamp",t.isoformat(),"raw_row",repr(matches[0].group(0)),flush=True)
            raise ValueError("arithmetic mismatch")
        prior=records.get(name)
        if prior and (t<=prior["stamp"] or abs(prior["prev"]-prev)>0.011): return
        records[name]={"stamp":t,"source":"nStock","prev":prev,"price":price}
        valid[name]=age
        failures.pop(name,None)
        if age<=120: fresh.add(name)
        else: fresh.discard(name)
        print("Validated",code,name,"page age seconds",age,flush=True)
    except Exception as e:
        failures[name]=str(e)[:150]
    finally:
        await page.close()
async def run():
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(locale="zh-TW")
        # Keep conservative concurrency until provider limits are confirmed.
        async def route_assets(route):
            if route.request.resource_type in {"image","font","media"}:
                await route.abort()
            else:
                await route.continue_()
        await context.route("**/*",route_assets)
        async def batches(items):
            for i in range(0,len(items),2):
                if blocked: break
                batch=items[i:i+2]
                await asyncio.gather(*(check(context,n,keys[n]) for n in batch))
                checkpoint()
                await asyncio.sleep(1)
        await batches(names)
        first_end=datetime.now(TZ)
        print("First pass elapsed seconds",round(time.monotonic()-started,1),flush=True)
        retry=[n for n in names if n not in records]
        print("nStock targeted recheck",len(retry),retry,flush=True)
        # At most one extra pass on a bounded subset; no retry of access denials.
        retry=[n for n in retry if not failures.get(n,"").startswith(("HTTP 403","HTTP 429"))]
        retry=retry[:8]
        if not blocked: await batches(retry)
        await browser.close()
asyncio.run(run())
if blocked: raise SystemExit("Source denied or rate limited access; no publication")
print("Validated same-day numeric coverage",len(valid),"/",len(names),flush=True)
print("Fresh at retrieval <=120s",len(fresh),"/",len(names),flush=True)
print("Fresh at retrieval <=60s",sum(a<=60 for a in valid.values()),"/",len(names),flush=True)
print("Page age range seconds",min(valid.values()) if valid else None,max(valid.values()) if valid else None,flush=True)
print("Failures",json.dumps(failures,ensure_ascii=False),flush=True)
for f in funds:
    hs=f["holdings"];total=sum(h["weight"] for h in hs)
    w=sum(h["weight"] for h in hs if h["name"] in fresh)
    print("Fund fresh weight coverage",f["name"],round(100*w/total,2) if total else None,flush=True)
before=datetime.now(TZ)
def age_at(record,now):
    return (now-record["stamp"]).total_seconds()
missing=[n for n in names if n not in records]
print("Final nStock valid before fallback",len(names)-len(missing),"/",len(names),flush=True)
print("MIS fallback requested",len(missing),flush=True)
with contextlib.redirect_stdout(io.StringIO()):
    backup=quote_sample(sorted({keys[n] for n in missing if keys[n]})) if missing else {}
print("MIS valid candidates",len(backup),flush=True)
replaced=[]
for n in missing:
    q=backup.get(keys[n])
    if not q: continue
    try:
        stamp=datetime.strptime(q["quote_time"],"%Y%m%d %H:%M:%S").replace(tzinfo=TZ)
        now=datetime.now(TZ)
        if stamp.date()!=now.date() or stamp>now: continue
        old=records.get(n)
        if old and stamp<=old["stamp"]: continue
        if old and abs(old["prev"]-q["previous_close"])>0.011:
            print("Reference price mismatch",n,flush=True);continue
        records[n]={"stamp":stamp,"source":"TWSE MIS","prev":q["previous_close"],"price":q["price"]}
        replaced.append(n)
    except (ValueError,KeyError,TypeError): continue
checkpoint()
final=datetime.now(TZ)
final_fresh={n for n,r in records.items() if 0<=age_at(r,final)<=120}
print("MIS replacements",len(replaced),replaced,flush=True)
print("Hybrid valid coverage",len(records),"/",len(names),flush=True)
print("Hybrid final <=60s",sum(0<=age_at(r,final)<=60 for r in records.values()),"/",len(names),flush=True)
print("Hybrid final <=120s",len(final_fresh),"/",len(names),flush=True)
print("Final stale or missing",sorted(set(names)-final_fresh),flush=True)
for f in funds:
    hs=f["holdings"];total=sum(h["weight"] for h in hs)
    w=sum(h["weight"] for h in hs if h["name"] in final_fresh)
    print("Hybrid fund fresh weight coverage",f["name"],round(100*w/total,2) if total else None,flush=True)
print("Batch elapsed seconds",round(time.monotonic()-started,1),flush=True)
if not records: raise SystemExit("No valid current-day quotes; retaining previous published file")
target=Path("data/quotes.json")
prior=json.loads(target.read_text()) if target.exists() else {}
now=datetime.now(TZ)
official={k:v for k,v in prior.get("quotes",{}).items() if v.get("time_kind")=="official_close"} if prior.get("session_date")==now.date().isoformat() else {}
combined=merge(prior,store["quotes"],now)
combined["quotes"].update(official)
combined["quotes"]={k:v for k,v in combined["quotes"].items() if k in {":".join(x) for x in keys.values() if x}}
write_atomic(target,combined)
print("Prepared valid quotes",len(combined["quotes"]),"for authorized deployment",flush=True)
tmp.cleanup()
if len(records)!=len(names): print("::warning::Partial new quote coverage; missing records are not zero",flush=True)
if len(final_fresh)!=len(names): print("::warning::120-second freshness target not met; valid coverage reported separately")
