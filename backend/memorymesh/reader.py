"""Reads queued messages with the local model, one at a time, in a background thread of the server."""

from __future__ import annotations

import threading

from .extract import Extractor
from .llm import LocalLLM
from .policy import DomainPack
from .service import MeshService
from .store import Store, connect


class InboxReader:
    """Reads queued messages with the local model, one at a time, in a background thread."""

    OFFLINE = "Waiting for the local model. Start it with scripts/llm-server.sh; queued messages are read then."

    def __init__(self, dsn: str | None, packs: dict[str, DomainPack], llm: LocalLLM | None = None,
                 idle_seconds: float = 1.0, offline_seconds: float = 10.0):
        self.dsn, self.packs = dsn, packs
        self.llm = llm or LocalLLM()
        self.idle_seconds, self.offline_seconds = idle_seconds, offline_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="memorymesh-inbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                with connect(self.dsn) as conn:
                    while not self._stop.is_set():
                        pause = self.read_one(Store(conn))
                        if pause:
                            self._stop.wait(pause)
            except Exception:  # noqa: BLE001 - the reader outlives database restarts: reconnect after a pause
                self._stop.wait(self.offline_seconds)

    def read_one(self, store: Store) -> float:
        """Read the oldest waiting message. Returns how long to pause before the next look."""
        with store.transaction():
            item = store.inbox_claim_next()
            if item is None:
                return self.idle_seconds
            if not self.llm.available():
                store.inbox_waiting(self.OFFLINE)
                store.inbox_set(item["tenant"], item["id"], "waiting", self.OFFLINE)
                return self.offline_seconds
            store.inbox_set(item["tenant"], item["id"], "reading", "The local model is reading this message.")
        tenant = item["tenant"]
        try:
            service = MeshService(store, self.packs)
            pack = service._pack(tenant)
            extractor = Extractor(self.llm, pack, cache=store)
            result, extraction = service.engine.ingest_text(
                tenant, extractor, source=item["source"], text=item["text"], reported_at=item["reported_at"],
                id=item["id"], quotes=item["links"].get("quotes"), amends=item["links"].get("amends"),
            )
            facts = [c.model_dump(mode="json") for c in extraction.claims]
            dropped = [{"quote": d.fact.get("quote"), "reason": d.reason} for d in extraction.dropped]
            note = (f"{len(facts)} fact(s) read; {len(result.decisions)} decision(s)." if facts else
                    "No fact this domain records was found in the message.")
            store.inbox_set(tenant, item["id"], "done", note, observation_id=result.observation_id, facts=facts,
                            dropped=dropped)
        except Exception as exc:  # noqa: BLE001 - a bad message is recorded as failed, never stops the reader
            store.inbox_set(tenant, item["id"], "failed", f"{type(exc).__name__}: {exc}")
        return 0.0
