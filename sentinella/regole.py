"""Le regole dei conti, come le manda il Lab (regole.json): quali conti guardare e con quali regole della prop."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path


class RegoleCattive(ValueError):
    pass


@dataclass(frozen=True)
class RegoleConto:
    conto: str                       # l'id del conto nel Lab
    account: str                     # il numero sul broker: quello che scrivono i connettori
    destinazione: str                # prop o live
    nome: str
    conto_usd: float | None = None   # il saldo iniziale dell'eval
    target: float | None = None
    mll: float | None = None
    trailing: str = "static"         # eod, intraday, static
    lock_sopra_conto: float | None = None
    dll: float | None = None
    dll_tipo: str = "soft"
    max_micro: int | None = None
    picco: float | None = None       # il picco da cui parte il trailing (di default conto_usd)

    @property
    def lock(self) -> float:
        """Il limite non sale oltre questo: conto + lock (static: conto − MLL), come prop_sim del Lab."""
        if self.conto_usd is None or self.mll is None:
            return math.inf
        if self.trailing == "static":
            return self.conto_usd - self.mll
        return self.conto_usd + self.lock_sopra_conto if self.lock_sopra_conto is not None else math.inf


@dataclass(frozen=True)
class Regole:
    generato_il: str
    conti: dict[str, RegoleConto]    # per account

    @staticmethod
    def vuote() -> "Regole":
        return Regole("", {})


def carica(path: Path) -> Regole:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise RegoleCattive(f"{path}: {e}") from None
    if d.get("v") != 1:
        raise RegoleCattive(f"{path}: versione {d.get('v')!r}, serve 1")
    conti = {}
    for c in d.get("conti", []):
        try:
            r = RegoleConto(**{k: c.get(k) for k in RegoleConto.__dataclass_fields__ if k in c})
        except TypeError as e:
            raise RegoleCattive(f"{path}: {e}") from None
        if not r.account:
            continue                         # un conto senza numero non si può guardare
        if r.trailing not in ("eod", "intraday", "static"):
            raise RegoleCattive(f"{r.conto}: trailing {r.trailing!r}")
        conti[r.account] = r
    return Regole(str(d.get("generato_il", "")), conti)
