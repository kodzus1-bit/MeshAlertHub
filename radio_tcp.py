"""Explicit TCP Companion; numeric private address only, no discovery."""
import asyncio,ipaddress
def validate_tcp(host,port):
    try:ip=ipaddress.ip_address(host)
    except ValueError:raise ValueError("TCP_HOST: prywatny adres IP, nie domena")
    if ip.version!=4 or not any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","127.0.0.0/8","100.64.0.0/10")) or type(port)!=int or not 1<=port<=65535:raise ValueError("TCP: prywatny IPv4 i port 1–65535")
async def connect_tcp(cfg):
    from meshcore import MeshCore,EventType
    validate_tcp(cfg.tcp_host,cfg.tcp_port)
    mc=None;accepted=False
    try:
        mc=await asyncio.wait_for(MeshCore.create_tcp(cfg.tcp_host,cfg.tcp_port,auto_reconnect=False),30)
        if not mc:raise RuntimeError("Brak Companion TCP")
        ch=await asyncio.wait_for(mc.commands.get_channel(0),12)
        if ch.type!=EventType.CHANNEL_INFO or not isinstance(ch.payload,dict) or not isinstance(ch.payload.get("channel_name"),str):raise RuntimeError("Nie potwierdzono Companion TCP")
        accepted=True
        return mc,f"{cfg.tcp_host}:{cfg.tcp_port}"
    finally:
        if mc is not None and not accepted:
            try:await asyncio.wait_for(mc.disconnect(),10)
            except Exception:pass
