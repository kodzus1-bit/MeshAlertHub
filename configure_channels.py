#!/usr/bin/env python3
"""Read or create only blank channels, without transmitting."""
import argparse
import asyncio
from meshcore import EventType
from bot import Config
from radio_usb import connect_radio

async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--test-only",action="store_true",help="Tylko #test, bez dotykania pozostalych")
    args=parser.parse_args()
    cfg=Config.from_env()
    slot=cfg.test_channel
    if not 0<=slot<=39:
        raise SystemExit("Niepoprawny TEST_CHANNEL")
    if args.test_only and not cfg.test_enabled:
        raise SystemExit("Najpierw ustaw TEST_CHANNEL_ENABLED=1")
    mc,port=await connect_radio(cfg)
    try:
        targets=[(slot,"#test")] if args.test_only else [(r.index,r.name) for r in cfg.routes()]
        if len({i for i,_ in targets})!=len(targets):
            raise SystemExit("Powtarzajacy sie indeks kanalu")
        failed=False
        for index,name in targets:
            r=await mc.commands.get_channel(index)
            if r.type!=EventType.CHANNEL_INFO:
                print(index,"niedostępny")
                failed=True
                continue
            existing=r.payload.get("channel_name")
            if existing==name:
                print(index,name,"już istnieje")
            elif existing:
                print(index,"zajęty:",existing,"— nie nadpisuję")
                failed=True
            else:
                r=await mc.commands.set_channel(index,name)
                print(index,name,r.type)
                if r.type!=EventType.OK:
                    failed=True
        if failed:
            raise SystemExit("Nie wszystkie kanaly skonfigurowano. Sprawdz wolny indeks, nie nadpisuj.")
    finally:
        await mc.disconnect()

if __name__=="__main__":
    asyncio.run(main())
