"""Helper for the optional Chromium integration test; no actual radio or Internet."""
import asyncio,os,tempfile
from pathlib import Path
from unittest.mock import patch
from bot import Bot,Config
async def main():
    with tempfile.TemporaryDirectory() as d:
        b=Bot(Config(state_dir=Path(d),dry=True))
        with patch.dict(os.environ,{"WEB_ENABLED":"1","WEB_SETUP_CODE":"b"*32,"WEB_PORT":"0","WEB_BIND":"127.0.0.1","WEB_ALLOWED_NETWORKS":"127.0.0.0/8","WEB_TLS_ENABLED":"0","WEB_GATEWAY_ENABLED":"0"}):
            b.panel.start()
        assert b.panel.enabled
        print(b.panel.server.server_port,flush=True)
        try:await asyncio.Event().wait()
        finally:await b.panel.close();b.store.close()
asyncio.run(main())
