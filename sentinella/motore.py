"""Il motore: dalle foto dei conti agli avvisi, con le regole del Lab.

Per ogni conto tiene il picco (trailing EOD: si aggiorna al cambio di giornata; intraday: a ogni foto; static: non
si muove), il limite del MLL = min(picco − MLL, lock) come prop_sim del Lab, il saldo d'inizio giornata per il DLL
(aperti compresi, come nel simulatore). La giornata è quella del CME: comincia alle 17:00 di Chicago.

Gli avvisi salgono di livello (attenzione → pericolo → sfondato) e non si ripetono: uno per conto, giornata, regola
e livello. Il "file fermo" vale solo a mercato aperto e si riarma quando i dati tornano.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass, field
from zoneinfo import ZoneInfo

from sentinella.formato import Foto
from sentinella.regole import RegoleConto, Regole

CT = ZoneInfo("America/Chicago")
UTC = dt.timezone.utc
MICRO = {"MNQ", "MES", "MYM", "M2K", "MGC", "MCL", "M6E", "MBT", "MET", "SIL", "M6B", "M6A"}
LIVELLI = ("info", "attenzione", "pericolo", "sfondato")


def giorno_cme(t_utc: dt.datetime) -> str:
    """La giornata di trading del CME: dalle 17:00 di Chicago del giorno prima alle 16:00."""
    return (t_utc.astimezone(CT) + dt.timedelta(hours=7)).date().isoformat()


def mercato_aperto(t_utc: dt.datetime) -> bool:
    """Globex: da domenica 17:00 a venerdì 16:00 (Chicago), con la pausa 16:00-17:00. Le feste non le sa."""
    t = t_utc.astimezone(CT)
    wd, h = t.weekday(), t.hour            # lunedì = 0
    if wd == 5 or (wd == 6 and h < 17) or (wd == 4 and h >= 16):
        return False
    return h != 16


def micro_di(simbolo: str) -> float:
    """Quanti micro vale un contratto: 1 per i micro, 10 per gli interi (NQ = 10 MNQ)."""
    s = simbolo.lstrip("@/").upper()
    m = re.match(r"^([A-Z0-9]+?)[FGHJKMNQUVXZ]\d{1,2}$", s)
    radice = m.group(1) if m else s
    return 1.0 if radice in MICRO else 10.0


@dataclass
class StatoConto:
    giorno: str | None = None
    picco: float | None = None
    inizio_giorno: float | None = None
    ultima_equity: float | None = None
    ultimo_visto: str | None = None        # UTC, isoformat
    avvisati: list[str] = field(default_factory=list)
    fermo: bool = False

    def dict(self) -> dict:
        return asdict(self)


def _ts(t: dt.datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds")


class Motore:
    def __init__(self, regole: Regole, fuso: str = "America/Chicago", soglie: tuple[float, float] = (0.5, 0.25),
                 soglia_fermo_s: int = 120, stato: dict | None = None):
        self.regole = regole
        self.fuso = ZoneInfo(fuso)
        self.soglie = soglie                    # quota del margine rimasta: attenzione, pericolo
        self.soglia_fermo = dt.timedelta(seconds=soglia_fermo_s)
        self.conti: dict[str, StatoConto] = {k: StatoConto(**v) for k, v in (stato or {}).items()}
        self.sconosciuti: set[str] = set()
        self.avvio: dt.datetime | None = None

    # ------------------------------------------------------------ helpers
    def _avviso(self, s: StatoConto, r: RegoleConto | None, account: str, chiave: str, livello: str, codice: str,
                testo: str, t: dt.datetime, extra: dict | None = None) -> list[dict]:
        if chiave in s.avvisati:
            return []
        s.avvisati.append(chiave)
        s.avvisati = s.avvisati[-200:]
        return [{"tipo": "avviso", "ts": _ts(t), "account": account, "conto": r.conto if r else None,
                 "livello": livello, "codice": codice, "testo": testo, **(extra or {})}]

    def _livello(self, quota: float) -> str | None:
        if quota <= 0:
            return "sfondato"
        if quota < self.soglie[1]:
            return "pericolo"
        if quota < self.soglie[0]:
            return "attenzione"
        return None

    def limite(self, r: RegoleConto, s: StatoConto) -> float | None:
        if r.mll is None or s.picco is None:
            return None
        return min(s.picco - r.mll, r.lock)

    def regole_di(self, account: str) -> RegoleConto | None:
        return self.regole.conti.get(account)

    # ------------------------------------------------------------ una foto
    def foto(self, f: Foto, ricevuto: dt.datetime | None = None) -> list[dict]:
        t = f.ts.replace(tzinfo=self.fuso).astimezone(UTC)
        r = self.regole_di(f.account)
        if r is None:
            if f.account in self.sconosciuti:
                return []
            self.sconosciuti.add(f.account)
            return [{"tipo": "avviso", "ts": _ts(t), "account": f.account, "conto": None, "livello": "info",
                     "codice": "sconosciuto", "testo": f"il conto {f.account} ({f.fonte}) non è fra quelli del Lab: "
                     "scrivi il numero del conto nel Lab, o ignoralo"}]
        s = self.conti.setdefault(f.account, StatoConto())
        ev: list[dict] = []
        if s.fermo:
            s.fermo = False
            s.avvisati = [a for a in s.avvisati if not a.startswith("fermo|")]
            ev.append({"tipo": "avviso", "ts": _ts(t), "account": f.account, "conto": r.conto, "livello": "info",
                       "codice": "ripreso", "testo": f"{r.nome}: i dati sono ripresi"})
        s.ultimo_visto = _ts(ricevuto or t)
        if not f.valida:
            return ev
        g = giorno_cme(t)
        if s.picco is None:
            s.picco = r.picco or r.conto_usd or f.saldo_chiuso
        elif r.picco is not None and r.picco > s.picco:
            s.picco = r.picco                    # corretto a mano nel Lab
        if s.giorno != g:
            if s.giorno is not None and s.ultima_equity is not None and r.trailing == "eod":
                s.picco = max(s.picco, s.ultima_equity)       # il trailing EOD si aggiorna a fine giornata
            s.inizio_giorno = s.ultima_equity if s.giorno is not None and s.ultima_equity is not None else f.saldo_chiuso
            s.giorno = g
        if r.trailing == "intraday":
            s.picco = max(s.picco, f.equity)
        s.ultima_equity = f.equity
        extra = self.misure(r, s, f.equity)

        lim = extra["limite"]
        if lim is not None and r.mll:
            quota = (f.equity - lim) / r.mll
            if (liv := self._livello(quota)) is not None:
                testo = (f"{r.nome}: MLL SFONDATO, equity ${f.equity:,.2f} sotto il limite ${lim:,.2f}" if liv == "sfondato"
                         else f"{r.nome}: mancano ${f.equity - lim:,.2f} al MLL (limite ${lim:,.2f}, equity ${f.equity:,.2f})")
                ev += self._avviso(s, r, f.account, f"mll|{g}|{liv}", liv, "mll", testo, t, extra)
        if r.dll and s.inizio_giorno is not None:
            perdita = s.inizio_giorno - f.equity
            if (liv := self._livello((r.dll - perdita) / r.dll)) is not None:
                if liv == "sfondato":
                    testo = (f"{r.nome}: DLL toccato (−${perdita:,.2f} oggi): "
                             + ("con il DLL hard il conto è bocciato" if r.dll_tipo == "hard" else "giornata chiusa"))
                else:
                    testo = f"{r.nome}: oggi −${perdita:,.2f}, il DLL è ${r.dll:,.0f} (mancano ${r.dll - perdita:,.2f})"
                ev += self._avviso(s, r, f.account, f"dll|{g}|{liv}", liv, "dll", testo, t, extra)
        if r.target and r.conto_usd and f.equity - r.conto_usd >= r.target:
            ev += self._avviso(s, r, f.account, "target", "info", "target",
                               f"{r.nome}: target raggiunto (+${f.equity - r.conto_usd:,.2f})", t, extra)
        if r.max_micro:
            micro = sum(abs(p.qta) * micro_di(p.simbolo) for p in f.posizioni)
            if micro > r.max_micro:
                ev += self._avviso(s, r, f.account, f"micro|{g}", "pericolo", "max_micro",
                                   f"{r.nome}: {micro:g} micro aperti, il massimo della prop è {r.max_micro}", t, extra)
        return ev

    def misure(self, r: RegoleConto, s: StatoConto, equity: float | None) -> dict:
        lim = self.limite(r, s)
        return {"picco": s.picco, "limite": lim, "mll": r.mll, "distanza": None if lim is None or equity is None else round(equity - lim, 2),
                "inizio_giorno": s.inizio_giorno, "giorno": s.giorno}

    # ------------------------------------------------------------ i file fermi
    def controlla(self, adesso: dt.datetime) -> list[dict]:
        """Un conto del Lab senza foto da più di soglia_fermo, a mercato aperto (dall'avvio, per chi non è mai
        arrivato)."""
        if self.avvio is None:
            self.avvio = adesso
        ev = []
        if not mercato_aperto(adesso):
            return ev
        for account, r in self.regole.conti.items():
            s = self.conti.setdefault(account, StatoConto())
            visto = dt.datetime.fromisoformat(s.ultimo_visto) if s.ultimo_visto else self.avvio
            if adesso - visto > self.soglia_fermo:
                s.fermo = True
                quanto = int((adesso - visto).total_seconds() // 60)
                ev += self._avviso(s, r, account, f"fermo|{giorno_cme(adesso)}", "pericolo", "fermo",
                                   f"{r.nome}: nessun dato da {quanto} minuti a mercato aperto (MultiCharts, "
                                   "l'indicatore o il collegamento al conto)", adesso)
        return ev

    def stato(self) -> dict:
        return {k: v.dict() for k, v in self.conti.items()}

    def battito(self, adesso: dt.datetime) -> dict:
        conti = {}
        for account, r in self.regole.conti.items():
            s = self.conti.get(account) or StatoConto()
            conti[account] = {"conto": r.conto, "ultimo_visto": s.ultimo_visto, "equity": s.ultima_equity,
                              **self.misure(r, s, s.ultima_equity)}
        return {"tipo": "battito", "ts": _ts(adesso), "regole": self.regole.generato_il,
                "mercato_aperto": mercato_aperto(adesso), "conti": conti}

