#!/usr/bin/env python3
"""Offline wizard. Only writes the explicitly requested profile, not radio or network settings."""
import argparse,json,os,tempfile
from pathlib import Path
from region_profile import PROVINCES,parse_profile,load_profile
def wizard():
    print("Województwo dla IMGW/RSO/RCB (Enter: bez polskich źródeł)")
    for code,name in PROVINCES.items():print(code,name)
    province=input("Kod województwa: ").strip() or None
    if province and province not in PROVINCES:raise ValueError("Nieznany kod")
    counties={}
    if province:
        print("Powiaty opcjonalne: wpisz czterocyfrowy kod TERYT, Enter = koniec. Pusta lista oznacza całe województwo.")
        while True:
            code=input("TERYT powiatu: ").strip()
            if not code:break
            name=input("Nazwa powiatu lub miasta: ").strip()
            aliases=input("Jednoznaczne formy z komunikatów (oddziel |): ").strip()
            counties[code]={"name":name,"aliases":[a.strip() for a in aliases.split("|") if a.strip()]}
    local=input("Kody powiatów dla kanału local, oddziel przecinkiem (opcjonalne): ").strip()
    weather={}
    print("Pogoda: dodaj punkty dowolnego kraju; użyj aliasu np. centrum. Enter = koniec.")
    while True:
        alias=input("Alias: ").strip()
        if not alias:break
        name=input("Nazwa: ").strip();lat=float(input("Szerokość geogr.: "));lon=float(input("Długość geogr.: "))
        weather[alias]=[name,lat,lon]
    return {"province":province,"counties":counties,"local_codes":[x.strip() for x in local.split(",") if x.strip()],"weather":weather,"default_city":next(iter(weather),None),"timezone":input("Strefa czasowa [Europe/Warsaw]: ").strip() or "Europe/Warsaw"}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--path",type=Path,default=Path("/var/lib/mesh-alert-hub/region.json"));p.add_argument("--import-json",type=Path);p.add_argument("--show",action="store_true");a=p.parse_args()
    if a.show:
        r=load_profile(a.path);print(r.detail);print("Pogoda:",", ".join(r.cities));return
    raw=json.loads(a.import_json.read_text()) if a.import_json else wizard()
    region=parse_profile(raw)
    print("Profil:",region.detail,"; pogoda:",", ".join(region.cities))
    if a.path.exists() and input("Zastąpić poprzedni profil? [tak/N] ").strip().lower()!="tak":return
    a.path.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",dir=a.path.parent,delete=False) as f:
            tmp=Path(f.name);os.fchmod(f.fileno(),0o640)
            if os.geteuid()==0:os.fchown(f.fileno(),0,a.path.parent.stat().st_gid)
            json.dump(raw,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,a.path)
    finally:
        if tmp and tmp.exists():tmp.unlink()
    print("Zapisano. Uruchom ponownie usługę; sprawdź źródła i kanały przed włączeniem nadawania.")
if __name__=="__main__":main()
