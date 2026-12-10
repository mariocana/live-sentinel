"""Il giro della sentinella: legge le foto nuove, le passa al motore, manda gli avvisi, scrive il diario e il
battito, ricarica le regole quando il Lab le cambia, salva lo stato (sopravvive a un riavvio)."""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import tomllib
from pathlib import Path

from sentinella.diario import Diario
from sentinella.fill import Fill
from sentinella.lettore import Lettore
from sentinella.motore import UTC, Motore
from sentinella.regole import Regole, RegoleCattive, carica
from sentinella.telegram import Telegram


OROLOGIO = dt.timedelta(minutes=10)     # un'ora del connettore più avanti di così: il fuso del VPS è sbagliato


@dataclasses.dataclass
class Config:
    ingresso: Path
    uscita: Path
    regole: Path
    stato: Path
    fuso_connettori: str = "America/Chicago"
    intervallo_s: float = 2.0
    foto_ogni_s: int = 60
    battito_ogni_s: int = 60
    soglia_fermo_s: int = 120                  # solo finché non arrivano le regole: le soglie le manda il Lab
    soglie: tuple[float, float] = (0.5, 0.25)
    # il bridge (sentinella/trasporto.py): la cartella dei CSV di MultiCharts e ogni quanto guardarla
    dati: Path | None = None
    barre_ogni_s: float = 3600
    storico_fermo_s: float = 600

    @staticmethod
    def da_file(path: Path) -> "Config":
        d = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        base = Path(path).resolve().parent
        for k in ("ingresso", "uscita", "regole", "stato", "dati"):
            if k in d:
                d[k] = (base / d[k]).resolve() if not Path(d[k]).is_absolute() else Path(d[k])
        if "soglie" in d:
            d["soglie"] = tuple(d["soglie"])
        return Config(**d)


def carica_env(path: Path) -> None:
    """Un .env accanto alla config (TELEGRAM_TOKEN, TELEGRAM_CHAT, BRIDGE_URL, BRIDGE_TOKEN): non sovrascrive
    l'ambiente."""
    if path.exists():
        for riga in path.read_text(encoding="utf-8").splitlines():
            if "=" in riga and not riga.lstrip().startswith("#"):
                k, v = riga.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Sentinella:
    def __init__(self, cfg: Config, telegram: Telegram | None = None):
        self.cfg = cfg
        self.telegram = telegram or Telegram()
        self.diario = Diario(cfg.uscita)
        self.file_stato = cfg.stato / "stato.json"
        s = json.loads(self.file_stato.read_text(encoding="utf-8")) if self.file_stato.exists() else {}
        self.lettore = Lettore(cfg.ingresso, s.get("lettore"))
        self.fill = Fill(s.get("fill"))
        self.orologio_avvisato: set[str] = set()
        self.regole_mtime: float | None | str = "mai"        # "mai": al primo giro si guarda sempre
        self.motore = Motore(Regole.vuote(), cfg.fuso_connettori, cfg.soglie, cfg.soglia_fermo_s, s.get("conti"))
        self.ultima_foto: dict[str, tuple[str, str]] = {}      # account -> (ts scritta, posizioni)
        self.ultimo_battito: dt.datetime | None = None
        self.avviato = False

    def _regole(self, adesso: dt.datetime) -> list[dict]:
        try:
            m = self.cfg.regole.stat().st_mtime
        except OSError:
            m = None
        if m == self.regole_mtime:
            return []
        self.regole_mtime = m
        try:
            if m is None:
                raise RegoleCattive(f"{self.cfg.regole}: non c'è")
            self.motore.regole = carica(self.cfg.regole)
            if self.motore.regole.soglie:
                self.motore.soglie = self.motore.regole.soglie
            if self.motore.regole.soglia_fermo_s:
                self.motore.soglia_fermo = dt.timedelta(seconds=self.motore.regole.soglia_fermo_s)
        except RegoleCattive as e:
            return [{"tipo": "avviso", "ts": adesso.isoformat(timespec="seconds"), "account": None, "conto": None,
                     "livello": "pericolo", "codice": "regole",
                     "testo": f"le regole del Lab non si leggono, resto con quelle di prima: {e}"}]
        r = self.motore.regole
        return [{"tipo": "regole", "ts": adesso.isoformat(timespec="seconds"), "generato_il": r.generato_il,
                 "conti": {a: x.conto for a, x in r.conti.items()}, "soglie": list(self.motore.soglie),
                 "soglia_fermo_s": int(self.motore.soglia_fermo.total_seconds())}]

    def giro(self, adesso: dt.datetime | None = None) -> list[dict]:
        adesso = adesso or dt.datetime.now(UTC)
        ev: list[dict] = []
        if not self.avviato:
            self.avviato = True
            ev.append({"tipo": "avvio", "ts": adesso.isoformat(timespec="seconds"), "telegram": self.telegram.attivo})
        ev += self._regole(adesso)
        for _, f in self.lettore.nuove():
            avvisi = self.motore.foto(f, adesso)
            ev += avvisi
            r = self.motore.regole_di(f.account)
            if r is None:
                continue
            t = f.ts.replace(tzinfo=self.motore.fuso).astimezone(UTC)
            if t - adesso > OROLOGIO and f.account not in self.orologio_avvisato:
                self.orologio_avvisato.add(f.account)
                ev.append({"tipo": "avviso", "ts": adesso.isoformat(timespec="seconds"), "account": f.account,
                           "conto": r.conto, "livello": "pericolo", "codice": "orologio",
                           "testo": f"l'ora del connettore ({f.ts.isoformat()}, letta come {self.cfg.fuso_connettori}) "
                                    f"è nel futuro di {int((t - adesso).total_seconds() // 60)} minuti: il fuso del VPS "
                                    "non è quello di fuso_connettori, e i fill non si attribuiscono"})
            ev += self.fill.da(f, r.conto, t)
            pos = json.dumps([dataclasses.asdict(p) for p in f.posizioni], sort_keys=True)
            prima = self.ultima_foto.get(f.account)
            if (prima is None or prima[1] != pos or avvisi
                    or t - dt.datetime.fromisoformat(prima[0]) >= dt.timedelta(seconds=self.cfg.foto_ogni_s)):
                self.ultima_foto[f.account] = (t.isoformat(timespec="seconds"), pos)
                ev.append({"tipo": "foto", "ts": t.isoformat(timespec="seconds"), "ts_piattaforma": f.ts.isoformat(),
                           "fonte": f.fonte, "account": f.account, "conto": r.conto, "equity": f.equity,
                           "pnl_aperto": f.pnl_aperto, "posizioni": json.loads(pos),
                           **self.motore.misure(r, self.motore.conti[f.account], f.equity)})
        ev += self.motore.controlla(adesso)
        if self.ultimo_battito is None or adesso - self.ultimo_battito >= dt.timedelta(seconds=self.cfg.battito_ogni_s):
            self.ultimo_battito = adesso
            ev.append(self.motore.battito(adesso) | {"righe_cattive": self.lettore.cattive})
        for e in [e for e in ev if e["tipo"] == "avviso"]:
            if (err := self.telegram.manda(e)) is not None:
                ev.append({"tipo": "telegram", "ts": adesso.isoformat(timespec="seconds"), "errore": err,
                           "avviso": e["codice"], "account": e["account"]})
        self.diario.scrivi(ev)
        self._salva()
        return ev

    def _salva(self) -> None:
        self.cfg.stato.mkdir(parents=True, exist_ok=True)
        tmp = self.file_stato.with_suffix(".tmp")
        tmp.write_text(json.dumps({"conti": self.motore.stato(), "lettore": self.lettore.posizioni,
                                   "fill": self.fill.stato}, indent=1),
                       encoding="utf-8")
        tmp.replace(self.file_stato)
