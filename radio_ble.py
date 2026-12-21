"""Explicit MeshCore Companion BLE transport using the pinned SDK and BlueZ."""
import asyncio
import re
from pathlib import Path

MAC=re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
UART="6e400001-b5a3-f393-e0a9-e50e24dcca9e"

def validate_ble(address,pin):
    if not isinstance(address,str) or not MAC.fullmatch(address):
        raise ValueError("BLE_ADDRESS musi być adresem MAC radia (XX:XX:XX:XX:XX:XX)")
    if not isinstance(pin,str) or (pin and not re.fullmatch(r"[0-9]{1,6}",pin)):
        raise ValueError("BLE_PIN: 1–6 cyfr lub pusty dla urządzenia już sparowanego")

async def connect_ble(cfg):
    from meshcore import MeshCore,EventType
    validate_ble(cfg.ble_address,cfg.ble_pin)
    mc=None
    accepted=False
    try:
        # Application owns reconnect, not SDK; explicitly selected address only.
        mc=await asyncio.wait_for(MeshCore.create_ble(address=cfg.ble_address.upper(),
                                      pin=cfg.ble_pin or None,auto_reconnect=False),300)
        if mc is None:raise RuntimeError("Brak odpowiedzi Companion BLE")
        ch=await asyncio.wait_for(mc.commands.get_channel(0),12)
        if ch.type!=EventType.CHANNEL_INFO or not isinstance(ch.payload,dict) or not isinstance(ch.payload.get("channel_name"),str):
            raise RuntimeError("Nie potwierdzono protokołu Companion BLE")
        accepted=True
        return mc,cfg.ble_address.upper()
    finally:
        if mc is not None and not accepted:
            try:await asyncio.wait_for(mc.disconnect(),15)
            except Exception:pass

async def scan_ble(seconds=10):
    """No connection/pairing. Run with the bot stopped, not concurrently with BLE traffic."""
    from bleak import BleakScanner
    found=await BleakScanner.discover(timeout=seconds,return_adv=True)
    rows=[]
    for _,(device,adv) in found.items():
        name=adv.local_name or device.name or ""
        uuids=[str(x).lower() for x in (adv.service_uuids or [])]
        candidate=UART in uuids or "meshcore" in name.lower()
        rows.append({"address":device.address,"name":name[:100],"rssi":adv.rssi,"candidate":candidate})
    return sorted(rows,key=lambda x:(not x["candidate"],x["address"]))

def adapters():
    return sorted(p.name for p in Path("/sys/class/bluetooth").glob("hci*") if re.fullmatch(r"hci[0-9]+",p.name))
