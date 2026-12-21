"""Persistent routing and validation for the local web administrator."""
import hashlib
import json
import os
import re
from tempfile import NamedTemporaryFile

POLICIES={"all","local","test","manual","emergency"}
CHANNEL_FILE="web-routes.json"
COMMAND_KEYS=tuple("!pomoc !test !ping !trasa !radio !uptime !statystyki !heard !repeater !status !alert !rcb !rso !imgw !pogoda !prognoza".split())

def validate_command_keys(keys):
    if not isinstance(keys,(list,tuple)) or len(keys)>len(COMMAND_KEYS) or any(not isinstance(k,str) or k not in COMMAND_KEYS for k in keys) or len(set(keys))!=len(keys):
        raise ValueError("Nieprawidłowa lista komend")
    return tuple(k for k in COMMAND_KEYS if k in keys)


def is_public_route(route):
    return route.index==0 or route.name.casefold()=="public"

def validate_routes(routes,base):
    if len(routes)>40 or len({r.index for r in routes})!=len(routes) or len({r.name.casefold() for r in routes})!=len(routes):
        raise ValueError("Powtarzające się kanały lub zbyt wiele kanałów")
    for r in routes:
        if type(r.index) is not int or not 0<=r.index<=39 or not isinstance(r.name,str) or not r.name or not r.name.isprintable() or len(r.name.encode())>31 or type(r.commands) is not bool or r.policy not in POLICIES:
            raise ValueError("Nieprawidłowy kanał")
        if r.name.casefold()=="#emergency" or r.policy=="emergency":
            if r not in base or r.name!="#emergency" or r.policy!="emergency" or r.commands:
                raise ValueError("#emergency wymaga jawnej konfiguracji poza panelem")
        if r.command_keys is not None:
            if validate_command_keys(r.command_keys)!=r.command_keys or r.commands!=bool(r.command_keys):
                raise ValueError("Niespójna konfiguracja komend")
    return routes

def load_routes(state_dir,base,route_type):
    p=state_dir/CHANNEL_FILE
    if not p.exists():return base
    data=json.loads(p.read_text())
    if not isinstance(data,dict) or data.get("version")!=1 or not isinstance(data.get("routes"),list):
        raise ValueError("Nieprawidłowe web-routes.json")
    return validate_routes([route_type(**r) for r in data["routes"]],base)

def save_routes(state_dir,routes,base):
    validate_routes(routes,base)
    data={"version":1,"routes":[dict(index=r.index,name=r.name,policy=r.policy,commands=r.commands,**({"command_keys":list(r.command_keys)} if r.command_keys is not None else {})) for r in routes]}
    tmp=None
    try:
        with NamedTemporaryFile(mode="w",dir=state_dir,prefix=".web-routes-",delete=False) as f:
            tmp=f.name;os.fchmod(f.fileno(),0o600);json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,state_dir/CHANNEL_FILE)
    finally:
        if tmp and os.path.exists(tmp):os.unlink(tmp)

def add_spec(data):
    if data.get("confirm") is not True:
        raise ValueError("Potwierdź zmianę kanału")
    index,name,policy,commands=(data.get(k) for k in ("index","name","policy","commands"))
    if type(index) is not int or not 0<=index<=39 or not isinstance(name,str) or not name.strip() or not name.isprintable() or len(name.encode())>31:
        raise ValueError("Slot 0–39 i nazwa do 31 bajtów UTF-8")
    if index==0 or name.casefold()=="public":
        raise ValueError("Public / slot 0 jest tylko do odbioru")
    if name.casefold()=="#emergency" or policy not in ("all","local","test","manual"):
        raise ValueError("Kanał emergency nie jest zarządzany z panelu")
    if name.startswith("#") and not re.fullmatch(r"#[a-z0-9_-]{1,30}",name):
        raise ValueError("Nazwy hashtagów: małe litery ASCII, cyfry, _ lub -")
    keys=parse_command_selection(data)
    return index,name,policy,commands if keys is None else bool(keys),keys

def parse_command_selection(data):
    commands=data.get("commands")
    if type(commands) is not bool:
        raise ValueError("Niepoprawny wybór obsługi komend")
    if "command_keys" not in data:
        return None # legacy API and existing route semantics
    keys=validate_command_keys(data["command_keys"])
    if commands!=bool(keys):
        raise ValueError("Niespójna lista komend")
    return keys


def secret_matches(payload,name):
    # For new hashtag channels verify the standard case-sensitive derived key.
    if not name.startswith("#"):return True
    key=payload.get("channel_secret")
    return isinstance(key,bytes) and key==hashlib.sha256(name.encode()).digest()[:16]
