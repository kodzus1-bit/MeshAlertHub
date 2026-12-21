"""Conservative discovery for MeshCore USB Companion on Linux.
Only named LoRa boards and a single known USB serial bridge are probed by default.
No on-air TX, no channel writes; the SDK starts the Companion serial session.
"""
import asyncio
import logging
import re
from pathlib import Path

LOG = logging.getLogger("alertbot")
BOARD_WORDS = re.compile(r"xiao|seeed|heltec|wisblock|\brak(?:wireless|[ -]?\d+)?\b|lilygo|t[ -]?beam|t[ -]?echo|t[ -]?deck|sensecap|meshcore|t114|t1000|wio|m5stack|station.g2|station.g1|rnode|elecrow|thinknode|faketec|waveshare",re.I)
MODEM_WORDS = re.compile(r"\b(?:modem|gsm|lte|wwan|quectel|sierra wireless|simcom|fibocom|huawei|telit|mobile broadband|5g|4g|3g|at port|gps|gnss)\b",re.I)
BRIDGE_VIDS = {0x10C4,0x1A86,0x0403,0x067B,0x303A,0x239A,0x1915,0x2E8A,0x1A86,0x0483,0x1209,0x2341,0x2A03,0x2886,0x1B4F}
MODEM_VIDS = {0x2C7C,0x1199,0x12D1,0x1E0E,0x2CB7,0x1BC7,0x19D2}

def candidate_groups(ports, serial_number="", scan_generic=True):
    branded, generic, explicit = [], [], []
    seen=set()
    for p in ports:
        device=str(p.device)
        if not re.fullmatch(r"/dev/tty(?:ACM|USB)\d+",device) or device in seen:
            continue
        seen.add(device)
        if serial_number:
            if getattr(p,"serial_number",None)==serial_number:
                explicit.append(device)
            continue
        desc=" ".join(str(getattr(p,k,"") or "") for k in ("manufacturer","product","description","interface"))
        vid=getattr(p,"vid",None)
        if vid in MODEM_VIDS or MODEM_WORDS.search(desc):
            continue
        if BOARD_WORDS.search(desc) or vid==0x2886:
            branded.append(device)
        elif scan_generic and vid in BRIDGE_VIDS:
            generic.append(device)
    return sorted(branded),sorted(generic),sorted(explicit)

def candidate_ports(ports, serial_number="", scan_generic=True):
    branded,generic,explicit=candidate_groups(ports,serial_number,scan_generic)
    if serial_number:
        if len(explicit)!=1:
            raise RuntimeError(f"USB_SERIAL: znaleziono {len(explicit)} portow; ustaw RADIO_PORT z by-id")
        return explicit
    if branded:
        if len(branded)>8:
            raise RuntimeError("Za wiele kandydatow USB; ustaw RADIO_PORT albo USB_SERIAL")
        return branded
    if len(generic)==1:
        return generic
    if generic:
        raise RuntimeError(f"Znaleziono {len(generic)} ogolnych portow USB; wybierz RADIO_PORT albo USB_SERIAL")
    raise RuntimeError("Brak pasujacych portow Companion USB; sprawdz --list-usb lub ustaw RADIO_PORT")

def select_port(ports, serial_number="", scan_generic=True):
    candidates=candidate_ports(ports,serial_number,scan_generic)
    if len(candidates)!=1:
        raise RuntimeError(f"Znaleziono {len(candidates)} kandydatow; potrzebna weryfikacja Companion")
    return candidates[0]

async def disconnect(mc):
    try:
        await asyncio.wait_for(mc.disconnect(),10)
    except Exception:
        LOG.warning("Nie udalo się zamknac sesji USB")

async def probe(port):
    from meshcore import MeshCore, EventType
    mc=None
    success=False
    try:
        mc=await asyncio.wait_for(MeshCore.create_serial(port,115200),30)
        if not mc:
            return None
        # CMD_APP_START already expects SELF_INFO. Confirm a second read-only command.
        ch=await asyncio.wait_for(mc.commands.get_channel(0),8)
        if ch.type!=EventType.CHANNEL_INFO or not isinstance(ch.payload,dict) or not isinstance(ch.payload.get("channel_name"),str):
            return None
        success=True
        return mc
    finally:
        if mc is not None and not success:
            await disconnect(mc)

async def connect_radio(cfg):
    transport=getattr(cfg,"transport","usb")
    if transport=="ble":
        from radio_ble import connect_ble
        return await connect_ble(cfg)
    if transport=="tcp":
        from radio_tcp import connect_tcp
        return await connect_tcp(cfg)
    if transport!="usb":
        raise ValueError("Nieznany transport")
    # Explicit selection overrides auto classification, by user's choice.
    if cfg.port!="auto":
        if not Path(cfg.port).exists():
            raise RuntimeError("Port nie istnieje")
        candidates=[cfg.port]
    else:
        from serial.tools import list_ports
        candidates=candidate_ports(list_ports.comports(),cfg.serial_number,cfg.scan_generic)
    matched=None
    try:
        for port in candidates:
            LOG.info("Sprawdzanie Companion USB: %s",port)
            try:
                mc=await probe(port)
            except Exception as e:
                LOG.warning("Port %s niepotwierdzony (%s)",port,type(e).__name__)
                continue
            if mc is None:
                LOG.info("Brak potwierdzenia Companion USB na %s",port)
                continue
            if matched is not None:
                await disconnect(mc)
                raise RuntimeError("Wykryto wiecej niz jedno radio Companion USB; ustaw RADIO_PORT lub USB_SERIAL")
            matched=(mc,port)
        if matched is None:
            raise RuntimeError("Nie potwierdzono MeshCore Companion USB; sprawdz firmware/port i dostep")
        LOG.info("MeshCore Companion USB: %s",matched[1])
        result=matched
        matched=None  # caller owns the verified connection
        return result
    finally:
        if matched is not None:
            await disconnect(matched[0])

def describe_usb(cfg):
    """Read OS metadata only. Never open a serial port or expose a USB device key."""
    from serial.tools import list_ports
    ports=list(list_ports.comports())
    branded,generic,explicit=candidate_groups(ports,cfg.serial_number,cfg.scan_generic)
    links={}
    for path in Path("/dev/serial/by-id").glob("*"):
        try:links.setdefault(str(path.resolve(strict=True)),[]).append(str(path))
        except OSError:pass
    selected=None
    if cfg.port!="auto":
        try:selected=str(Path(cfg.port).resolve(strict=True))
        except OSError:pass
    rows=[]
    for p in ports:
        device=str(p.device)
        if not re.fullmatch(r"/dev/tty(?:ACM|USB)\d+",device):continue
        kind=("wybrany ręcznie" if device==selected else "wybrany przez USB_SERIAL" if device in explicit else
              "kandydat LoRa" if device in branded else "kandydat mostek USB" if device in generic else "pomijany")
        rows.append({"port":device,"description":str(getattr(p,"description","") or "")[:120],
                     "manufacturer":str(getattr(p,"manufacturer","") or "")[:120],"kind":kind,
                     "by_id":sorted(links.get(device,[]))[:3] if kind!="pomijany" else []})
    return sorted(rows,key=lambda r:r["port"])
