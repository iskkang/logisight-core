#!/usr/bin/env python3
import base64, io, os, re, sys, requests
from collections import defaultdict
from datetime import date, datetime
from openpyxl import load_workbook
import xml.etree.ElementTree as ET

BASE="https://circabc.europa.eu/service/api/node/workspace/SpacesStore"
ROOT="64db9d0f-e7c9-4084-afe9-f47e70e53c10"
LIBRARY="https://circabc.europa.eu/ui/group/0e5f18c2-4b2f-42e9-aed4-dfe50ae1263b/library/64db9d0f-e7c9-4084-afe9-f47e70e53c10"
# CIRCABC stopped accepting anonymous guest Basic auth (401 since 2026-12-15).
# Use an EU Login account from secrets when set; otherwise fall back to guest.
_CU=os.environ.get("CIRCABC_USER",""); _CP=os.environ.get("CIRCABC_PASSWORD","")
_AUTH=base64.b64encode(f"{_CU or 'guest'}:{_CP}".encode()).decode()
HEAD={"Authorization":f"Basic {_AUTH}","User-Agent":"Logisight-EU-TARIC-Duty/1.0"}

def _get(url,timeout):
    r=requests.get(url,headers=HEAD,timeout=timeout)
    if r.status_code in (401,403):
        print(f"::warning::CIRCABC returned {r.status_code} for {url}. Keeping the existing snapshot; "
              "set CIRCABC_USER/CIRCABC_PASSWORD secrets (EU Login) to resume ingest.")
        sys.exit(0)
    r.raise_for_status(); return r

MEASURE_TYPE="103"

def children(node):
    r=_get(f"{BASE}/{node}/children",60)
    root=ET.fromstring(r.content)
    ns={"a":"http://www.w3.org/2005/Atom"}
    out=[]
    for e in root.findall("a:entry",ns):
        title=(e.findtext("a:title",default="",namespaces=ns) or "").strip()
        content=e.find("a:content",ns); mime=content.attrib.get("type","") if content is not None else ""
        nid=None
        for link in e.findall("a:link",ns):
            if link.attrib.get("rel")=="self":
                m=re.search(r"SpacesStore/i/([0-9a-f-]{36})",link.attrib.get("href",""))
                if m: nid=m.group(1)
        if nid: out.append({"title":title,"id":nid,"mime":mime})
    return out

def latest_month():
    years=[x for x in children(ROOT) if re.fullmatch(r"20\d\d",x["title"]) and not x["mime"]]
    year=max(years,key=lambda x:x["title"])
    months=[x for x in children(year["id"]) if re.match(r"^\d{2}\s*-",x["title"]) and not x["mime"]]
    month=max(months,key=lambda x:x["title"][:2])
    return year["title"],month

def download(node):
    return _get(f"{BASE}/{node}/content",180).content

def norm_header(v):
    return re.sub(r"[^a-z0-9]+"," ",str(v or "").strip().lower()).strip()

def find_header(ws):
    aliases={
      "code":["goods code","goods nomenclature code","goods nomenclature item id"],
      "start":["validity start date","start date"],
      "end":["validity end date","end date"],
      "type":["measure type code"],
      "duty":["duty"],
      "legal":["legal reference","legal act"],
    }
    for rn,row in enumerate(ws.iter_rows(values_only=True),1):
        vals=[norm_header(x) for x in row]
        if rn>30: break
        idx={}
        for k,names in aliases.items():
            for n in names:
                if n in vals: idx[k]=vals.index(n); break
        if all(k in idx for k in ("code","type","duty")): return rn,idx
    return 0,{"code":0,"start":3,"end":4,"legal":8,"duty":9,"type":11}

def as_date(v):
    if v is None or v=="": return None
    if isinstance(v,datetime): return v.date()
    if isinstance(v,date): return v
    s=str(v).strip()
    for f in ("%Y-%m-%d","%d/%m/%Y","%d.%m.%Y"):
        try:return datetime.strptime(s,f).date()
        except: pass
    return None

PCT=re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*%?\s*$")
def parse_percent(duty):
    s=str(duty or "").strip()
    if s.lower() in {"free","exempt","exemption","exento","exención"}: return 0.0
    m=PCT.match(s)
    return float(m.group(1).replace(",",".")) if m else None

def fetch_cn8(base,key):
    out=[]; offset=0
    h={"apikey":key,"Authorization":f"Bearer {key}"}
    while True:
        q=(f"{base}/rest/v1/customs_nomenclature?select=code"
           f"&market=eq.EU&nomenclature=eq.CN&is_active=eq.true&level=eq.8"
           f"&order=code.asc&offset={offset}&limit=1000")
        r=requests.get(q,headers=h,timeout=60); r.raise_for_status(); batch=r.json()
        out += [re.sub(r"\D","",x["code"])[:8] for x in batch if x.get("code")]
        if len(batch)<1000: break
        offset += 1000
    return sorted(set(x for x in out if len(x)==8 and not x.startswith("00")))

def resolve_targets(source_code, cn8, cn8set):
    code=re.sub(r"\D","",source_code or "")
    if len(code)<4: return []
    if len(code)>=10:
        code=code[:10]
        first8=code[:8]
        if first8 in cn8set:
            return [first8]
        for n,zeros in ((6,4),(4,6),(2,8)):
            if code[n:10]=="0"*zeros:
                p=code[:n]
                hits=[c for c in cn8 if c.startswith(p)]
                if hits: return hits
    for n in (8,6,4,2):
        if len(code)>=n:
            p=code[:n]
            hits=[c for c in cn8 if c.startswith(p)]
            if hits: return hits
    return []

def main():
    sb=os.environ["SUPABASE_URL"].rstrip("/"); key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    year,month=latest_month()
    files=[x for x in children(month["id"]) if "duties import" in x["title"].lower() and ("spreadsheet" in x["mime"] or "excel" in x["mime"])]
    if not files: raise RuntimeError(f"No Duties Import XLSX in {year}/{month['title']}")
    cn8=fetch_cn8(sb,key)
    if len(cn8)<9000: raise RuntimeError(f"Only {len(cn8)} active CN8 codes; refusing import")
    today=date.today()

    raw=[]
    for f in files:
        wb=load_workbook(io.BytesIO(download(f["id"])),read_only=True,data_only=True)
        for ws in wb.worksheets:
            hr,idx=find_header(ws)
            for row in ws.iter_rows(min_row=(hr+1 if hr else 1),values_only=True):
                if len(row)<=max(idx.values()): continue
                if str(row[idx["type"]] or "").strip()!=MEASURE_TYPE: continue
                code=re.sub(r"\D","",str(row[idx["code"]] or ""))
                if len(code)<2: continue
                start=as_date(row[idx.get("start",3)]); end=as_date(row[idx.get("end",4)])
                if start and start>today: continue
                if end and end<today: continue
                duty=str(row[idx["duty"]] or "").strip()
                if not duty: continue
                raw.append({
                  "source_code":code,
                  "duty":duty,
                  "rate":parse_percent(duty),
                  "legal":str(row[idx.get("legal",8)] or "").strip(),
                  "start":start.isoformat() if start else None,
                  "end":end.isoformat() if end else None,
                  "file":f["title"],
                })
    if len(raw)<5000: raise RuntimeError(f"Only {len(raw)} active measure-103 rows parsed; refusing mutation")

    cn8set=set(cn8)
    by_cn=defaultdict(list)
    for m in raw:
        for c in resolve_targets(m["source_code"],cn8,cn8set):
            by_cn[c].append(m)

    payload=[]
    for c,items in by_cn.items():
        depth=max(min(len(x["source_code"]),10) for x in items)
        best=[x for x in items if min(len(x["source_code"]),10)==depth]
        duties=sorted(set(x["duty"] for x in best))
        rates=sorted(set(x["rate"] for x in best if x["rate"] is not None))
        uniform=len(duties)==1
        rate=rates[0] if uniform and len(rates)==1 else None
        rate_text=duties[0] if uniform else "Multiple TARIC subline rates: "+" | ".join(duties[:12])
        legal="; ".join(sorted(set(x["legal"] for x in best if x["legal"])))[:1000] or "EU TARIC measure 103"
        payload.append({
          "cn_code":c,"origin_country":None,"destination_country":None,
          "measure_type":"THIRD_COUNTRY_DUTY","rate_percent":rate,"rate_text":rate_text,
          "title":"EU TARIC third-country duty",
          "detail":"Official EU TARIC measure type 103 (third-country duty).",
          "legal_basis":legal,"source_url":LIBRARY,
          "valid_from":min((x["start"] for x in best if x["start"]),default=f"{year}-01-01"),
          "valid_to":max((x["end"] for x in best if x["end"]),default=f"{year}-12-31"),
          "is_active":True,
          "metadata":{"source":"EU TARIC third-country duty","year":int(year),"measure_type":"103",
                      "source_month":month["title"],"source_codes":sorted(set(x["source_code"] for x in best))[:20],
                      "mixed_taric_subline_rates":not uniform}
        })

    mapped=len(payload)
    if mapped<9000: raise RuntimeError(f"Only {mapped}/{len(cn8)} CN8 duty rows resolved; refusing mutation")
    laptop=next((x for x in payload if x["cn_code"]=="84713000"),None)
    if not laptop or laptop["rate_percent"]!=0:
        raise RuntimeError(f"84713000 sanity check failed: {laptop}")

    malformed=[x for x in payload if x["rate_percent"] is None and x["rate_text"].lstrip().startswith(("–","-"))]
    if malformed:
        raise RuntimeError(f"Malformed description-like duty texts remain, sample={malformed[:3]}")

    h={"apikey":key,"Authorization":f"Bearer {key}","Content-Type":"application/json","Prefer":"return=minimal"}
    # Replace the entire third-country-duty snapshot only after all guards pass.
    requests.delete(sb+"/rest/v1/eu_customs_measures?measure_type=eq.THIRD_COUNTRY_DUTY",headers=h,timeout=60).raise_for_status()
    for i in range(0,len(payload),400):
        requests.post(sb+"/rest/v1/eu_customs_measures",headers=h,json=payload[i:i+400],timeout=90).raise_for_status()

    numeric=sum(1 for x in payload if x["rate_percent"] is not None)
    complex_count=sum(1 for x in payload if x["rate_percent"] is None)
    print(f"Ingested {len(payload)} EU CN8 third-country duty rows from official TARIC {year}/{month['title']}; numeric={numeric}; complex={complex_count}; malformed=0")

if __name__=="__main__":
    main()
