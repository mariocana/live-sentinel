"""Il contratto v1 dei connettori: una riga JSON per foto del conto (connectors/README.md)."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field


class RigaCattiva(ValueError):
    pass


@dataclass(frozen=True)
class Posizione:
    simbolo: str
    qta: float
    prezzo_medio: float | None = None
    pnl_aperto: float | None = None


@dataclass(frozen=True)
class Foto:
    fonte: str
    account: str
    ts: dt.datetime                   # l'ora della piattaforma, senza fuso
    equity: float
    pnl_aperto: float
    posizioni: tuple[Posizione, ...] = field(default_factory=tuple)

    @property
    def valida(self) -> bool:
        """equity <= 0: la piattaforma non è collegata al conto."""
        return self.equity > 0

    @property
    def saldo_chiuso(self) -> float:
        return self.equity - self.pnl_aperto


def leggi(riga: str) -> Foto:
    try:
        d = json.loads(riga)
    except json.JSONDecodeError as e:
        raise RigaCattiva(f"non è JSON: {e}") from None
    if not isinstance(d, dict) or d.get("v") != 1:
        raise RigaCattiva(f"versione del contratto {d.get('v') if isinstance(d, dict) else None!r}: serve 1")
    try:
        pos = tuple(Posizione(str(p["simbolo"]), float(p["qta"]),
                              None if p.get("prezzo_medio") is None else float(p["prezzo_medio"]),
                              None if p.get("pnl_aperto") is None else float(p["pnl_aperto"]))
                    for p in d.get("posizioni") or [])
        return Foto(str(d["fonte"]), str(d["account"]).strip(), dt.datetime.fromisoformat(d["ts"]).replace(tzinfo=None),
                    float(d["equity"]), float(d.get("pnl_aperto") or 0.0), pos)
    except (KeyError, TypeError, ValueError) as e:
        raise RigaCattiva(f"campo mancante o sbagliato: {e}") from None
