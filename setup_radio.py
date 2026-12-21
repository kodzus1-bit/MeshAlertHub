#!/usr/bin/env python3
"""Check configured Companion and optional empty-slot hashtag creation. No on-air TX."""
import argparse
import asyncio
from bot import Config
from channel_admin import is_public_route, secret_matches
from meshcore import EventType
from radio_usb import connect_radio

async def check_slots(mc,routes,create=False):
    for route in routes:
        if is_public_route(route) or route.name=="#emergency": raise RuntimeError("Zablokowany kanał")
        result=await asyncio.wait_for(mc.commands.get_channel(route.index),15)
        if result.type!=EventType.CHANNEL_INFO: raise RuntimeError(f"Slot {route.index} niedostępny")
        name=result.payload.get("channel_name")
        if not name:
            if not create: raise RuntimeError(f"Pusty slot {route.index}; wymagana zgoda na utworzenie")
            created=await asyncio.wait_for(mc.commands.set_channel(route.index,route.name),15)
            if created.type!=EventType.OK: raise RuntimeError("Radio odrzuciło nowy kanał")
            result=await asyncio.wait_for(mc.commands.get_channel(route.index),15)
        if result.type!=EventType.CHANNEL_INFO or result.payload.get("channel_name")!=route.name or not secret_matches(result.payload,route.name):
            raise RuntimeError(f"Slot {route.index}: inna nazwa lub klucz; nie nadpisano istniejącego kanału")
        print(f"Kanał {route.index} {route.name}: potwierdzony")
async def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--create",action="store_true",help="Twórz wyłącznie brakujące kanały w pustych slotach")
    a=p.parse_args()
    cfg=Config.from_env()
    mc,endpoint=await connect_radio(cfg)
    try:
        print("MeshCore Companion:",endpoint)
        await check_slots(mc,cfg.routes(),a.create)
        print("Potwierdzono. Nie nadano nic.")
    finally: await mc.disconnect()
if __name__=="__main__": asyncio.run(main())
