"""Authenticated, bounded remote MeshCore repeater administration.

Only the Companion's remote CLI protocol is used. No shell, no arbitrary CLI,
no stored repeater password, and no automatic login or command retry.
"""
import asyncio
import re
import time
from meshcore import EventType

SESSION_SECONDS = 600
GAP_SECONDS = 30
READS = {
    "version": "ver", "clock": "clock", "name": "get name",
    "repeat": "get repeat", "radio": "get radio", "tx": "get tx",
    "advert": "get advert.interval", "flood": "get flood.advert.interval",
    "lat": "get lat", "lon": "get lon",
}
WRITES = {"name": "name", "advert": "advert.interval", "flood": "flood.advert.interval"}


def write_command(field, value):
    if not isinstance(field, str) or field not in WRITES or not isinstance(value, str):
        raise ValueError("Wybierz dozwolony parametr")
    if field == "name":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,29}", value) or value != value.strip():
            raise ValueError("Nazwa: 1–30 znaków ASCII, litery/cyfry, spacje, _, . lub -")
    else:
        lo, hi = (10, 240) if field == "advert" else (1, 24)
        if not re.fullmatch(r"[0-9]{1,3}", value) or not lo <= int(value) <= hi:
            raise ValueError(f"Wartość musi być liczbą całkowitą {lo}–{hi}")
        value = str(int(value))
    return f"set {WRITES[field]} {value}"


async def cli_request(mc, contact, command, timeout=25):
    """Wait for a CLI_DATA response from the chosen repeater, not MSG_SENT."""
    prefix = contact["public_key"].lower()[:12]
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    async def receive(event):
        p = event.payload
        if (not future.done() and isinstance(p, dict) and
                p.get("pubkey_prefix") == prefix and p.get("txt_type") == 1 and
                isinstance(p.get("text"), str)):
            future.set_result(p["text"][:1500])
    sub = mc.subscribe(EventType.CONTACT_MSG_RECV, receive,
                      {"pubkey_prefix": prefix, "txt_type": 1})
    try:
        # A reply may be dispatched before send_cmd returns.
        result = await mc.commands.send_cmd(contact, command, dst_type=2)
        if not result or result.type != EventType.MSG_SENT:
            raise RuntimeError("Radio nie przyjęło polecenia")
        return await asyncio.wait_for(future, timeout)
    finally:
        if not future.done():
            future.cancel()
        mc.unsubscribe(sub)


class RepeaterAdmin:
    def __init__(self, panel):
        self.panel = panel
        self.session = None
        self.job = None
        self.task = None
        self.last = -1e9

    def busy(self):
        return bool(self.task and not self.task.done())

    def expire(self):
        now = time.monotonic()
        if self.session and self.session["until"] <= now:
            self.session = None
        if self.job and not self.busy() and self.job["until"] <= now:
            self.job = None

    def reserved(self):
        self.expire()
        return self.busy() or self.session is not None

    def ready(self):
        p = self.panel
        return bool(p.mc and p.bot.diag.connected and not p.reconnect_requested and not p.bot.cfg.dry)

    def status(self, owner):
        self.expire()
        session = self.session
        mine = bool(session and session["owner"] == owner)
        job = self.job
        telemetry_busy = bool(self.panel.telemetry_task and not self.panel.telemetry_task.done())
        return {
            "connected": self.ready(), "busy": self.busy(),
            "reserved": self.reserved() or telemetry_busy, "telemetry_busy": telemetry_busy,
            "cooldown": max(0, int(GAP_SECONDS - (time.monotonic() - self.last) + .999)),
            "session": {"key": session["key"], "name": session["name"],
                        "seconds": max(0, int(session["until"] - time.monotonic()))} if mine else None,
            "job": {k: v for k, v in job.items() if k not in ("owner", "until")}
                   if job and job["owner"] == owner else None,
        }

    def contact(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("Wybierz zapisany repeater")
        contacts = getattr(self.panel.mc, "contacts", {})
        matches = [c for c in contacts.values() if isinstance(c, dict) and
                   isinstance(c.get("public_key"), str) and c["public_key"].lower()[:12] == key[:12]]
        if len(matches) != 1 or matches[0]["public_key"].lower() != key or matches[0].get("type") != 2:
            raise ValueError("Brak jednoznacznego zapisanego kontaktu RPT (klucz)")
        contact = dict(matches[0])
        contact["public_key"] = key
        return contact

    async def request(self, owner, data):
        if not owner:
            raise ValueError("Wymagane zalogowane HTTPS")
        self.expire()
        action = data.get("admin_action")
        if action == "status":
            return self.status(owner)
        if action == "logout":
            if self.busy():
                raise ValueError("Poczekaj na zakończenie operacji")
            await self.drop_owner(owner)
            return self.status(owner)
        if action not in ("login", "read", "write") or data.get("confirm") is not True:
            raise ValueError("Potwierdź dopuszczoną operację administratora")
        if not self.ready():
            raise ValueError("Radio nie jest gotowe lub jest w trybie podglądu")
        if self.busy() or (self.panel.telemetry_task and not self.panel.telemetry_task.done()):
            raise ValueError("Radio wykonuje już zdalne zapytanie")
        if time.monotonic() - self.last < GAP_SECONDS:
            raise ValueError("Odczekaj 30 sekund między zapytaniami")
        password = ""
        command = ""
        key = data.get("key")
        if action == "login":
            if self.session:
                raise ValueError("Najpierw zakończ aktywną sesję RPT")
            password = data.get("password")
            if not isinstance(password, str) or not password or not password.isprintable() or len(password.encode()) > 64:
                raise ValueError("Podaj hasło administratora (1–64 bajtów)")
        else:
            if not self.session or self.session["owner"] != owner or self.session["key"] != key:
                raise ValueError("Najpierw zaloguj się do tego RPT")
            field = data.get("field")
            if action == "read":
                if not isinstance(field, str) or field not in READS:
                    raise ValueError("Wybierz dozwolony odczyt")
                command = READS[field]
            else:
                command = write_command(field, data.get("value"))
        contact = self.contact(key)
        name = str(contact.get("adv_name", "Repeater"))[:80]
        self.last = time.monotonic()
        self.job = {"owner": owner, "until": self.last + SESSION_SECONDS,
                    "key": key, "name": name, "action": action,
                    "state": "oczekuje na radio", "done": False, "ok": None, "result": ""}
        self.task = asyncio.create_task(self.run(self.panel.mc, contact, action, password, command, self.job))
        return self.status(owner)

    async def run(self, mc, contact, action, password, command, job):
        try:
            if action == "login":
                r = await self.panel.remote_tx(mc, job, "logowanie administratora", mc.commands.send_login_sync, contact, password)
                password = ""
                if (not r or r.type != EventType.LOGIN_SUCCESS or
                        not isinstance(r.payload, dict) or
                        r.payload.get("pubkey_prefix") != job["key"][:12] or r.payload.get("is_admin") is not True):
                    raise RuntimeError("Nie potwierdzono uprawnień administratora")
                self.session = {"owner": job["owner"], "key": job["key"], "name": job["name"],
                                "until": time.monotonic() + SESSION_SECONDS}
                job.update(state="Zalogowano jako administrator", ok=True)
            else:
                # Check that the selected authorization is still current immediately
                # before actual RF send, not just before entering the TX queue.
                async def authorized_cli(contact, command, timeout):
                    self.expire()
                    if not self.session or self.session["owner"] != job["owner"] or self.session["key"] != job["key"]:
                        raise RuntimeError("Sesja RPT wygasła")
                    self.contact(job["key"])
                    return await cli_request(mc, contact, command, timeout)
                response = await self.panel.remote_tx(mc, job, "oczekuje na odpowiedź CLI", authorized_cli, contact, command)
                # CLI has no structured success code. Do not equate any response
                # with a successful setting change. Read back separately.
                job.update(state="Otrzymano odpowiedź RPT; sprawdź jej treść" if action=="read" else
                           "Otrzymano odpowiedź RPT; potwierdź zmianę osobnym odczytem",
                           ok=True, result=response)
        except asyncio.CancelledError:
            self.session = None
            job.update(state="Operacja przerwana; efekt zmiany może być nieznany", ok=False)
            raise
        except Exception:
            self.session = None
            job.update(state="Brak potwierdzenia lub błąd; sprawdź hasło, zasięg i firmware. Zaloguj ponownie. Nie ponawiam automatycznie.",
                       ok=False)
        finally:
            password = ""
            # Spacing is measured from completion; actual RF gap also enforced by Panel.
            self.last = time.monotonic()
            job.update(done=True, until=self.last + SESSION_SECONDS)

    async def drop_owner(self, owner):
        if self.job and self.job["owner"] == owner:
            if self.busy():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            self.job = None
        if self.session and self.session["owner"] == owner:
            self.session = None

    def detach(self):
        if self.busy():
            self.task.cancel()
        self.session = None
        self.job = None

    async def stop(self):
        self.detach()
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)
