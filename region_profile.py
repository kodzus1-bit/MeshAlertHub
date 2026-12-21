"""Portable, explicit region and weather settings. No location inferred."""
from dataclasses import dataclass
from pathlib import Path
import json,re,unicodedata,math
from zoneinfo import ZoneInfo
PROVINCES={"02":"Dolnośląskie","04":"Kujawsko-pomorskie","06":"Lubelskie","08":"Lubuskie","10":"Łódzkie","12":"Małopolskie","14":"Mazowieckie","16":"Opolskie","18":"Podkarpackie","20":"Podlaskie","22":"Pomorskie","24":"Śląskie","26":"Świętokrzyskie","28":"Warmińsko-mazurskie","30":"Wielkopolskie","32":"Zachodniopomorskie"}
def normalize(s):
    return "".join(c for c in unicodedata.normalize("NFKD",str(s).lower().replace("ł","l")) if not unicodedata.combining(c))
def text(value,maxlen=80):
    if not isinstance(value,str) or not value.strip() or not value.isprintable() or len(value)>maxlen:raise ValueError("Niepoprawna nazwa profilu")
    return value.strip()
@dataclass(frozen=True)
class Region:
    province: str|None
    counties: dict
    aliases: dict
    local_codes: tuple
    cities: dict
    default_city: str|None
    timezone: str
    @property
    def name(self):return PROVINCES[self.province] if self.province else "Bez polskiego regionu alertów"
    @property
    def slug(self):return normalize(self.name).replace(" ","-") if self.province else ""
    @property
    def whole(self):return "woj. "+self.name.lower()
    @property
    def detail(self):
        return self.name+(" · "+", ".join(self.counties.values()) if self.counties else " · całe województwo") if self.province else self.name
    def match(self,codes):
        if not isinstance(codes,list) or any(not re.fullmatch(r"\d{2}|\d{4}|\d{7}",str(c)) for c in codes):raise ValueError("Kody TERYT")
        if not self.province:return ""
        codes=[str(c) for c in codes if str(c).startswith(self.province)]
        if self.province in codes:return self.whole
        if self.counties:return ", ".join(label for c,label in self.counties.items() if any(x.startswith(c) for x in codes))
        return ", ".join("TERYT "+c for c in sorted({x[:4] for x in codes if len(x)>=4}))
    def city(self,alias):
        alias=normalize(alias or self.default_city or "")
        return alias if alias in self.cities else None
    def local(self,area):
        return area==self.whole or any(self.counties[c] in area.split(", ") for c in self.local_codes)
    def scope(self,lines):
        # RCB only: accept explicit matching province; no inference from a bare ambiguous county name.
        if not self.province:return []
        matches=set()
        province=normalize(self.name)
        stem=province[:-1] if province.endswith("e") else province
        scope_re=r"\bwoj(?:ewodztw\w*|\.)\s*[:.]?\s*"+re.escape(stem)+r"(?:e|ego|im|iem|ie)?\b"
        for line in lines:
            n=normalize(line)
            if not re.search(scope_re,n):continue
            if any(k!=self.province and re.search(r"\b"+re.escape(normalize(v)[:-1])+r"\w*\b",n) for k,v in PROVINCES.items()):continue
            if re.search(r"\b(?:powiat\w*|gmin\w*|miast\w*|czesc\w*)\b",n):
                for code,aliases in self.aliases.items():
                    if any(re.search(r"(?<!\w)"+re.escape(normalize(a))+r"(?!\w)",n) for a in aliases):matches.add(code)
            else: matches.add(self.province)
        return sorted(matches)
    def rso_area(self,content):
        if not self.province:return ""
        n=normalize(content)
        if re.search(r"\bpow(?:iat\w*|\.)\s*[:.]?\s*[a-z]",n):
            selected=[c for c,aliases in self.aliases.items() if any(re.search(r"(?<!\w)"+re.escape(normalize(a))+r"(?!\w)",n) for a in aliases)]
            if self.counties:return ", ".join(self.counties[c] for c in selected)
        return "RSO "+self.name+" (obszar wg treści, nie całe województwo)"
def parse_profile(raw):
    if not isinstance(raw,dict) or set(raw)-{"province","counties","local_codes","weather","default_city","timezone"}:raise ValueError("Nieznany profil regionu")
    province=raw.get("province")
    if province is not None and province not in PROVINCES:raise ValueError("Wybierz dwucyfrowy TERYT województwa")
    counties={};aliases={}
    entries=raw.get("counties",{})
    if not isinstance(entries,dict) or len(entries)>100:raise ValueError("Powiaty")
    for code,value in entries.items():
        if not province or not re.fullmatch(re.escape(province)+r"\d{2}",code) or code.endswith("00"):raise ValueError("Kod powiatu powinien należeć do województwa")
        if not isinstance(value,dict) or set(value)-{"name","aliases"}:raise ValueError("Powiat: name, aliases")
        counties[code]=text(value["name"])
        names=value.get("aliases",[])
        if not isinstance(names,list) or len(names)>20:raise ValueError("Aliasy powiatu")
        aliases[code]=tuple(text(x) for x in names)
    if len(set(counties.values()))!=len(counties):raise ValueError("Powtarzające się nazwy powiatów")
    local=raw.get("local_codes",[])
    if not isinstance(local,list) or any(c not in counties for c in local):raise ValueError("local_codes musi wskazywać wybrane powiaty")
    cities={};weather=raw.get("weather",{})
    if not isinstance(weather,dict) or len(weather)>30:raise ValueError("Lokalizacje pogodowe")
    for alias,value in weather.items():
        key=normalize(alias)
        if not re.fullmatch(r"[a-z0-9][a-z0-9 -]{0,39}",key) or key in cities:raise ValueError("Alias pogody")
        if not isinstance(value,list) or len(value)!=3:raise ValueError("Pogoda: [nazwa, szerokość, długość]")
        name,lat,lon=value
        if type(lat) not in (float,int) or type(lon) not in (float,int) or not math.isfinite(lat) or not math.isfinite(lon) or not -90<=lat<=90 or not -180<=lon<=180:raise ValueError("Współrzędne")
        cities[key]=(text(name),lat,lon)
    default=raw.get("default_city") or next(iter(cities),None)
    if default is not None and normalize(default) not in cities:raise ValueError("Domyślna pogoda")
    tz=text(raw.get("timezone","Europe/Warsaw"))
    ZoneInfo(tz)
    return Region(province,counties,aliases,tuple(local),cities,normalize(default) if default else None,tz)
def load_profile(path):
    p=Path(path)
    if not p.exists():return parse_profile({})
    if p.stat().st_size>100_000:raise ValueError("Za duży profil")
    return parse_profile(json.loads(p.read_text()))
