"""
Nodo di riserva (ridondanza della centrale).

Un secondo server Vegl-IO con [replica] nel config.toml copia periodicamente l'intero database dal nodo
principale e resta in sola lettura. Se il principale non risponde per `takeover_after` secondi la riserva
diventa attiva: riceve i messaggi dai ricevitori (che la usano come secondo indirizzo), notifica e permette
di lavorare. Quando il principale torna, la riserva gli restituisce i messaggi ricevuti nel frattempo, con
le prese in carico, le note e le chiusure fatte dagli operatori, poi torna in sola lettura e si ricopia.
"""
from __future__ import annotations

import asyncio
import gzip
import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

import aiohttp

log = logging.getLogger("siaip.replica")


class Replica:
    STANDBY, ACTIVE = "standby", "active"

    def __init__(self, core, url: str, token: str, interval: int = 300, takeover_after: int = 90,
                 verify_tls: bool = True):
        self.core = core
        self.url = url.rstrip("/")
        self.token = token
        self.interval = max(60, int(interval))
        self.takeover_after = max(30, int(takeover_after))
        self.verify_tls = verify_tls
        self.state = self.STANDBY
        self.last_ok = time.monotonic()        # all'avvio si concede il tempo di contattare il principale
        self.last_ok_at: str | None = None
        self.last_copy_at: str | None = None
        self.last_copy: float | None = None    # mai copiato: la prima copia si fa subito
        self.last_error = ""
        self.primary_version = None
        self.kick = asyncio.Event()

    @property
    def writable(self) -> bool:
        return self.state == self.ACTIVE

    def info(self) -> dict:
        return {"enabled": True, "role": "replica", "state": self.state, "primary": self.url,
                "last_contact": self.last_ok_at, "last_copy": self.last_copy_at, "error": self.last_error,
                "pending_handover": self.core.store.count_handover(), "interval": self.interval,
                "takeover_after": self.takeover_after}

    def _headers(self):
        return {"Authorization": f"Bearer {self.token}"}

    async def loop(self):
        timeout = aiohttp.ClientTimeout(total=300, connect=8)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            while True:
                try:
                    await self.step(s)
                except Exception as e:          # noqa: BLE001 - il controllo deve continuare comunque
                    log.exception("riserva: %s", e)
                try:
                    await asyncio.wait_for(self.kick.wait(), timeout=15)
                except asyncio.TimeoutError:
                    pass
                self.kick.clear()

    async def step(self, s: aiohttp.ClientSession):
        st = await self.ping(s)
        now = time.monotonic()
        if st is None:
            if self.state == self.STANDBY and now - self.last_ok > self.takeover_after:
                self.state = self.ACTIVE
                log.warning("il nodo principale non risponde da %d secondi: la riserva è ATTIVA", int(now - self.last_ok))
                self.core.node_event("NODA", "Nodo principale non raggiungibile: la riserva è attiva e riceve gli allarmi",
                                     "fault")
                self.core.broadcast({"type": "node", "node": self.core.node_info()})
            return
        self.last_ok = now
        if self.core.store.count_handover():
            await self.handover(s)
            return
        if self.state == self.ACTIVE:
            self.state = self.STANDBY
            log.warning("il nodo principale è tornato: la riserva torna in sola lettura")
            self.core.broadcast({"type": "node", "node": self.core.node_info()})
        changed = st.get("data_version") != self.primary_version
        ago = None if self.last_copy is None else now - self.last_copy
        if ago is None or ago > self.interval or (changed and ago > 60):
            if await self.copy(s):
                self.primary_version = st.get("data_version")

    async def ping(self, s: aiohttp.ClientSession) -> dict | None:
        try:
            async with s.get(self.url + "/api/replica/status", headers=self._headers(),
                             ssl=None if self.verify_tls else False, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 401:
                    # il principale risponde, rifiuta solo la chiave: è vivo, la riserva non deve subentrare
                    self.last_ok = time.monotonic()
                    self.last_error = "chiave della riserva non valida (rigenerala nel principale)"
                    return None
                if r.status != 200:
                    self.last_error = f"il principale risponde {r.status}"
                    return None
                data = await r.json()
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as e:
            self.last_error = f"principale non raggiungibile: {e.__class__.__name__}"
            return None
        self.last_error = ""
        self.last_ok_at = self.core.now_utc_iso()
        return data

    async def handover(self, s: aiohttp.ClientSession):
        """Restituisce al principale i messaggi ricevuti dalla riserva, con la loro gestione."""
        store = self.core.store
        rows = store.list_handover(100)
        if not rows:
            return
        items = []
        for r in rows:
            it = dict(r["item"])
            it["handled"] = [self.core.handling_of(eid) for eid in r["event_ids"]]
            it["via"] = "riserva"
            items.append(it)
        try:
            async with s.post(self.url + "/api/rx/events", json={"items": items}, headers=self._headers(),
                              ssl=None if self.verify_tls else False) as r:
                if r.status != 200:
                    self.last_error = f"restituzione al principale non riuscita: {r.status}"
                    return
                data = await r.json()
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as e:
            self.last_error = f"restituzione al principale non riuscita: {e.__class__.__name__}"
            return
        ok = set(data.get("accepted") or [])
        done = [r["id"] for r in rows if r["item"].get("uid") in ok]
        store.delete_handover(done)
        log.info("riserva: %d messaggi restituiti al principale", len(done))
        if len(done) == len(rows):
            self.kick.set()

    async def copy(self, s: aiohttp.ClientSession) -> bool:
        """Scarica la copia completa del database del principale e la mette al posto della propria."""
        tmpdir = Path(self.core.cfg.db).parent
        fd, gz = tempfile.mkstemp(prefix="replica-", suffix=".db.gz", dir=tmpdir)
        os.close(fd)
        db = gz[:-3]
        try:
            async with s.get(self.url + "/api/replica/snapshot", headers=self._headers(),
                             ssl=None if self.verify_tls else False) as r:
                if r.status != 200:
                    self.last_error = f"copia dal principale non riuscita: {r.status}"
                    return False
                with open(gz, "wb") as f:
                    async for chunk in r.content.iter_chunked(1 << 16):
                        f.write(chunk)
            loop = asyncio.get_running_loop()

            def unpack_and_load():
                with gzip.open(gz, "rb") as src, open(db, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                self.core.store.replace_from(db, require_empty_handover=True)

            await loop.run_in_executor(None, unpack_and_load)
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as e:
            self.last_error = f"copia dal principale non riuscita: {e}"
            log.warning("riserva: %s", self.last_error)
            return False
        finally:
            for p in (gz, db, db + "-wal", db + "-shm"):
                Path(p).unlink(missing_ok=True)
        self.last_copy = time.monotonic()
        self.last_copy_at = self.core.now_utc_iso()
        self.core.after_restore()
        log.info("riserva: database copiato dal principale")
        return True
