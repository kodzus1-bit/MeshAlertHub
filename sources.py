"""Public RSO and RCB sources. Fail closed on unknown scope/structure."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from urllib.parse import urljoin, urlsplit
import json
import re
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from bot import Alert, AREAS, TZ, clean, dt, now, norm, digest, optional_dt

RSO_ROOT = "https://komunikaty.tvp.pl/komunikatyxml/lubelskie/wszystkie/"
RCB_INDEX = "https://www.gov.pl/web/rcb/komunikaty"
MAX_BYTES = 2_000_000

def download(url):
    expected = urlsplit(url)
    if expected.scheme != "https" or expected.hostname not in ("komunikaty.tvp.pl", "www.gov.pl"):
        raise ValueError("Niedozwolony adres źródła")
    with urlopen(Request(url, headers={"User-Agent":"MeshAlertHub/2.2"}),timeout=15) as response:
        actual = urlsplit(response.geturl())
        if actual.scheme != "https" or actual.hostname != expected.hostname:
            raise ValueError("Nieoczekiwane przekierowanie")
        data = response.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:
        raise ValueError("Za duża odpowiedź")
    return data

def plain(value):
    return clean(BeautifulSoup(str(value or ""), "html.parser").get_text(" ",strip=True))

def parse_rso_page(raw, fmt):
    if fmt == "json":
        result=json.loads(raw)
        rows=result["newses"]
        total=int(result["pagination"]["totalitems"])
        per=int(result["pagination"]["itemsperpage"])
    elif fmt == "xml":
        if re.search(rb"<!\s*(DOCTYPE|ENTITY)\b",raw,re.I):
            raise ValueError("DTD niedozwolone")
        root=ET.fromstring(raw)
        if root.tag!="newses":
            raise ValueError("Nieznany XML RSO")
        metadata=root.find("pagination_info")
        total=int(metadata.attrib["totalItems"])
        per=int(metadata.attrib["itemsPerPage"])
        rows=[]
        for item in root.findall("news"):
            r={x.tag:x.text for x in item if x.tag!="provinces"}
            r["provinces"]=[{"slug_name":x.attrib.get("slug"),"name":x.text}
                           for x in item.findall("provinces/province")]
            rows.append(r)
    else:
        raise ValueError("Tryb RSO")
    if not isinstance(rows,list) or per<1 or total<0 or (total and not rows):
        raise ValueError("Błędna lista RSO")
    return rows,total,per

def county_codes(text):
    """Recognize selected counties only in an already identified area clause."""
    t=norm(text)
    result=[]
    if re.search(r"\b(?:lublin|lublina|lublinie)\b",t):
        result.append("0663")
    for code,word in (("0609","lubelsk"),("0620","zamojsk"),("0618","tomaszowsk")):
        if re.search(r"\b"+word+r"(?:i|iego|im|ich|ie|a|iej)\b",t):
            result.append(code)
    return result

def rso_area(text):
    t=norm(text)
    matches=[]
    # Only explicit county/city mentions. Unknown detailed scope is a regional
    # bulletin, not a claim that the entire province is threatened.
    if re.search(r"\bpow(?:iat\w*|\.)\s*[:.]?\s*(?:lubelsk|zamojsk|tomaszowsk)",t):
        matches=county_codes(re.sub(r"\bwoj(?:ewodztw\w*|\.)\s+lubelsk\w*","",t))
    elif re.search(r"\b(?:miast[oaue]|m\.)\s+lublin\b|\bw lublinie\b",t):
        matches=["0663"]
    elif re.search(r"\bpow(?:iat\w*|\.)\s*[:.]?\s*[a-z]",t):
        # explicit other county, or complex unknown list: do not infer coverage
        matches=county_codes(re.sub(r"\bwoj(?:ewodztw\w*|\.)\s+lubelsk\w*","",t))
        if not matches:
            return ""
    return ", ".join(AREAS[c] for c in matches) if matches else "RSO Lubelskie (obszar wg treści)"

def rso_alerts(rows,current=None,profile=None):
    current=current or now()
    out=[]
    for r in rows:
        provinces=r["provinces"]
        if isinstance(provinces,dict):
            provinces=list(provinces.values())
        if not isinstance(provinces,list):
            raise ValueError("Nieznana lista województw RSO")
        if not any(norm(p.get("slug_name") or p.get("name") or "")==(profile.slug if profile is not None and profile.province else "lubelskie" if profile is None else "") for p in provinces):
            continue
        start,end=dt(r["valid_from"]),dt(r["valid_to"])
        if end<=current or end<start:
            continue
        title=plain(r["title"])
        content=plain(r.get("content")) or plain(r.get("shortcut"))
        if not title or not content:
            raise ValueError("Pusty komunikat RSO")
        area=profile.rso_area(title+" "+content) if profile is not None else rso_area(title+" "+content)
        if area:
            out.append(Alert("RSO",area,title,start,end,content, published=optional_dt(r.get("created_at")), rso_alarm=str(r.get("rso_alarm",""))=="1"))
    return list({a.key:a for a in out}.values())

def get_rso(fetcher=download,current=None,profile=None):
    if profile is not None and not profile.province:return [],"brak profilu"
    root=RSO_ROOT if profile is None else "https://komunikaty.tvp.pl/komunikatyxml/"+profile.slug+"/wszystkie/"
    errors=[]
    for fmt in ("json","xml"):
        try:
            rows,total,per=parse_rso_page(fetcher(root+"1?_format="+fmt),fmt)
            pages=max(1,(total+per-1)//per)
            if pages>20:
                raise ValueError("RSO: za dużo stron")
            for page in range(2,pages+1):
                additional,_,_=parse_rso_page(fetcher(root+str(page)+"?_format="+fmt),fmt)
                rows.extend(additional)
            return rso_alerts(rows,current,profile),fmt
        except Exception as e:
            errors.append(f"{fmt}: {type(e).__name__}")
    raise RuntimeError("RSO: nie udało się odczytać JSON ani XML: "+", ".join(errors))

@dataclass(frozen=True)
class Bulletin:
    source: str
    area: str
    title: str
    start: datetime
    end: datetime   # local relay cutoff, NOT official validity
    detail: str
    timed: bool=True
    @property
    def key(self):
        return digest(self.source,self.area,self.start.isoformat(),self.detail)
    @property
    def message(self):
        when=self.start.strftime("%d.%m %H:%M" if self.timed else "%d.%m (godz. nieznana)")
        return f"{self.source}: publikacja/odbiór {when}; {self.area}. {self.detail} Sprawdź aktualność w oficjalnym źródle."

def publication_date(value):
    return datetime.strptime(clean(value),"%d.%m.%Y").replace(tzinfo=TZ)

def rcb_links(html,current=None):
    current=current or now()
    soup=BeautifulSoup(html,"html.parser")
    listing=soup.select_one("article .art-prev")
    if not listing:
        raise ValueError("Brak listy komunikatów gov.pl")
    links=[]
    for li in listing.select("li"):
        anchor=li.select_one(".title a")
        date=li.select_one(".date")
        if not anchor or not date:
            continue
        if not norm(anchor.get_text(" ",strip=True)).startswith("alert rcb"):
            continue
        day=publication_date(date.get_text(" ",strip=True))
        if not (current.date()-timedelta(days=1)<=day.date()<=current.date()):
            continue
        href=urljoin(RCB_INDEX,anchor.get("href",""))
        u=urlsplit(href)
        if u.scheme=="https" and u.hostname=="www.gov.pl" and re.fullmatch(r"/web/rcb/alert-rcb[-a-z0-9]+",u.path):
            links.append(href)
    # top page only; no unbounded crawling
    return list(dict.fromkeys(links))[:12]

def scope_codes(lines):
    t=norm(" ".join(lines))
    if not re.search(r"\b(?:lubelsk\w*|lubelskie|lublin\w*|zamojsk\w*|tomaszowsk\w*)\b",t):
        return []
    # County pattern with adjacent region label, avoiding 'woj. lubelskiego'
    # as a county name. For multiregion lists use only the Lubelskie line.
    matches=set()
    for line in lines:
        n=norm(line)
        if re.search(r"\b(?:woj(?:ewodztw\w*|\.)\s*)?lubelsk\w*\s*[-–:]\s*powiat",n):
            segment=re.split(r"\b(?:podkarpack|mazowieck|podlask|swietokrzysk|malopolsk|slask)\w*",n,maxsplit=1)[0]
            segment=re.split(r"\bpowiat\w*\s*:\s*",segment,maxsplit=1)[-1]
            matches.update(county_codes(segment))
        for code,word in (("0609","lubelsk"),("0620","zamojsk"),("0618","tomaszowsk")):
            if re.search(r"\bpowiat\w*\s+"+word+r"(?:i|iego|im|ich|ie|a|iej)\b",n):
                matches.add(code)
        if re.search(r"\b(?:miast[oaue]|m\.)\s+lublin\b",n):
            matches.add("0663")
        # Single-province explicit county list with region specified in same line.
        if re.search(r"\blubelsk\w*\b",n) and re.search(r"\bpowiat\w*\s*:",n):
            if not re.search(r"\b(?:podkarpack|mazowieck|podlask|swietokrzysk|malopolsk|slask|dolnoslask)\w*",n):
                segment=re.split(r"\bpowiat\w*\s*:\s*",n,maxsplit=1)[-1]
                segment=re.sub(r"\(?\bwoj(?:ewodztw\w*|\.)\s*lubelsk\w*\)?","",segment)
                matches.update(county_codes(segment))
    if matches:
        return [c for c in AREAS if c in matches]
    # whole-province only when explicitly stated without partial/county restriction
    if not re.search(r"\b(?:czesc\w*|powiat\w*|gmin\w*|miast\w*)\b",t) and re.search(r"\bwoj(?:ewodztw\w*|\.)\s*:?\s*lubelsk\w*\b",t):
        return ["06"]
    return []

def rcb_article(raw,current=None,profile=None):
    current=current or now()
    soup=BeautifulSoup(raw,"html.parser")
    article=soup.select_one("article.article-area__article")
    if not article:
        raise ValueError("Brak artykułu RCB")
    date=article.select_one(".event-date")
    title=article.select_one("h2")
    content=article.select_one(".editor-content")
    if not date or not title or not content:
        raise ValueError("Nieznany format szczegółów RCB")
    day=publication_date(date.get_text(" ",strip=True))
    if not (current.date()-timedelta(days=1)<=day.date()<=current.date()):
        return []
    heading=clean(title.get_text(" ",strip=True))
    if not norm(heading).startswith("alert rcb"):
        return []
    groups=[]
    quoted=None; area=[]; stamp=None
    def flush():
        if quoted:
            groups.append((quoted,area[:],stamp))
    for p in content.select("p"):
        line=clean(p.get_text(" ",strip=True))
        if not line:
            continue
        m=re.search(r"\bgodz\.\s*(\d{1,2})[:.](\d{2})\b",norm(line))
        if m and not line.startswith(('"','„','“','»')):
            flush(); quoted=None; area=[]
            stamp=day.replace(hour=int(m[1]),minute=int(m[2]))
            continue
        if re.fullmatch(r"[-–—\s]{5,}",line):
            flush(); quoted=None; area=[]; stamp=None
            continue
        if line.startswith(('"','„','“','»')):
            flush(); quoted=line.strip(' "„“”»«'); area=[]
        elif quoted:
            area.append(line)
    flush()
    candidates=[]
    for msg,area,stamp in groups:
        codes=profile.scope(area) if profile is not None else scope_codes(area)
        if not codes or not msg:
            continue
        # Exercises without verified validity can otherwise be relayed after the exercise.
        if re.search(r"\b(?:cwiczenia|trening|test syren)\b",norm(msg+" "+heading)):
            continue
        start=stamp or day
        end=start+timedelta(hours=3) if stamp else day+timedelta(days=1)
        if start>current or end<=current:
            continue
        candidates.append((codes,Bulletin("RCB gov.pl", "",heading,start,end,msg,stamp is not None)))
    # Latest dated message per area in this article, so old warnings are not
    # relayed AFTER a newer cancellation/update from the same publication.
    area_map=(profile.counties or {profile.province:profile.whole}) if profile is not None else AREAS
    province=profile.province if profile is not None else "06"
    whole=profile.whole if profile is not None else "woj. lubelskie"
    latest={}
    for codes,a in sorted(candidates,key=lambda x:x[1].start,reverse=True):
        for code in (list(area_map) if province in codes else codes):
            latest.setdefault(code,a)
    grouped={}
    for code,a in latest.items():
        grouped.setdefault(a,[]).append(code)
    return [Bulletin(a.source,whole if set(codes)==set(area_map) and any(province in scope and source==a for scope,source in candidates) else ", ".join(area_map[c] for c in area_map if c in codes),
                     a.title,a.start,a.end,a.detail,a.timed) for a,codes in grouped.items()]

def get_rcb(fetcher=download,current=None,profile=None):
    if profile is not None and not profile.province:return []
    area_map=(profile.counties or {profile.province:profile.whole}) if profile is not None else AREAS
    whole=profile.whole if profile is not None else 'woj. lubelskie'
    current=current or now()
    alerts=[]
    links=rcb_links(fetcher(RCB_INDEX),current)
    with ThreadPoolExecutor(max_workers=3) as executor:
        for rows in executor.map(lambda url:rcb_article(fetcher(url),current,profile),links):
            alerts.extend(rows)
    # Identical subject across multiple official articles: keep only newest
    # bulletin per monitored area. Do not equate distinct hazard titles.
    latest={}
    for a in sorted(alerts,key=lambda x:x.start,reverse=True):
        topic=re.sub(r"\s*\([^)]*\)\s*$","",norm(a.title))
        codes=list(area_map) if a.area==whole else [c for c,label in area_map.items() if label in a.area.split(", ")]
        for code in codes:
            latest.setdefault((topic,code),a)
    grouped={}
    for (_,code),a in latest.items():
        grouped.setdefault(a,[]).append(code)
    selected=[]
    for a,codes in grouped.items():
        area=whole if a.area==whole and set(codes)==set(area_map) else ", ".join(area_map[c] for c in area_map if c in codes)
        selected.append(Bulletin(a.source,area,a.title,a.start,a.end,a.detail,a.timed))
    return list({a.key:a for a in selected}.values())
