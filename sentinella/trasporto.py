"""Il trasporto fra il VPS e il bridge su Railway (05/12/2026, PIANO-LIVE fase 0a). Gira in un thread suo, accanto al
giro della sentinella: se il bridge non risponde, gli avvisi su Telegram vanno lo stesso e niente si perde.

- **Il diario** (la cartella `uscita`): le righe complete nuove, ogni `diario_ogni_s`, a pacchi. Il file è il
  percorso relativo con le barre `/` (`AAAA-MM-GG/diario_...jsonl`), la riga è il numero della riga completa da 1, il
  testo è la riga com'è: le stesse chiavi che il Lab usava leggendo la cartella. Si ricorda fin dove è arrivato
  (`stato/bridge.json`): se il bridge non risponde, riparte da lì.
- **Le regole del Lab**: ogni `regole_ogni_s`, con l'ETag; se sono cambiate si scrivono in `regole` (prima un file a
  parte, poi si rinomina) e la sentinella le ricarica da sola. Senza bridge resta l'ultima copia.
- **Le barre di MultiCharts** (`dati`, di solito `C:/Dati`): ogni `barre_ogni_s` i CSV `SIMBOLO_1min.csv` e
  `SIMBOLO_recent.csv` cambiati, tagliati all'ultima riga completa, compressi, con lo sha256 del grezzo. Lo storico
  (`_1min`) parte solo se non cambia da `storico_fermo_s` secondi (ExportBars lo riscrive da capo quando ricalcola) e
  mai se è molto più piccolo dell'ultimo mandato (una riscrittura a metà).

Variabili (nel `.env` accanto alla config): BRIDGE_URL, BRIDGE_TOKEN (il token del VPS).
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

NOME_CSV = re.compile(r"^[A-Z0-9]{1,12}_(1min|recent)\.csv$")
PACCO = 1000
PEZZO = 1 << 20


class ErroreBridge(Exception):
    pass


class Trasporto:
    def __init__(self, url: str, token: str, uscita: Path, regole: Path, stato: Path, dati: Path | None = None,
                 diario_ogni_s: float = 5, regole_ogni_s: float = 120, barre_ogni_s: float = 3600,
                 storico_fermo_s: float = 600, timeout: float = 20, timeout_barre: float = 1800, log=print):
        self.url, self.token = url_bridge(url), token
        self.uscita, self.regole, self.dati = Path(uscita), Path(regole), Path(dati) if dati else None
        self.file_stato = Path(stato) / "bridge.json"
        self.ogni = {"diario": diario_ogni_s, "regole": regole_ogni_s, "barre": barre_ogni_s}
        self.storico_fermo_s, self.timeout, self.timeout_barre = storico_fermo_s, timeout, timeout_barre
        self.log = log
        self.s = json.loads(self.file_stato.read_text(encoding="utf-8")) if self.file_stato.exists() else {}
        self.s.setdefault("diario", {})          # file -> [righe mandate, byte letti]
        self.s.setdefault("barre", {})           # nome -> {mtime, byte, sha256}
        self.ultimo: dict[str, float] = {}
        self.errori: dict[str, str] = {}

    # ---------------------------------------------------------------- http
    def _chiama(self, metodo: str, percorso: str, corpo=None, headers: dict | None = None,
                timeout: float | None = None) -> tuple[int, dict, bytes]:
        h = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        req = urllib.request.Request(self.url + percorso, data=corpo, method=metodo, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            if e.code in (304, 404):
                return e.code, dict(e.headers), b""
            raise ErroreBridge(f"{metodo} {percorso}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}") from None
        except (urllib.error.URLError, OSError) as e:
            raise ErroreBridge(f"{metodo} {percorso}: {e}") from None

    def _salva(self) -> None:
        self.file_stato.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file_stato.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, indent=1), encoding="utf-8")
        tmp.replace(self.file_stato)

    # ---------------------------------------------------------------- diario
    def diario(self, oggi: dt.date | None = None) -> int:
        """Manda le righe complete nuove. Ritorna quante ne ha mandate.

        Le cartelle dei giorni (`AAAA-MM-GG`, UTC) già mandate tutte e più vecchie di due giorni si segnano come
        fatte (`giorni_fatti_fino`) e non si guardano più: lo stato non cresce e il giro resta leggero."""
        mandate = 0
        if not self.uscita.exists():
            return 0
        oggi = oggi or dt.datetime.now(dt.timezone.utc).date()
        vecchio = (oggi - dt.timedelta(days=2)).isoformat()
        fatti = self.s.get("giorni_fatti_fino", "")
        di_fila = True                                  # tutte le cartelle prima di questa sono fatte
        for cartella in sorted(p for p in self.uscita.iterdir() if p.is_dir()):
            if cartella.name <= fatti:
                continue
            completa = True
            for f in sorted(cartella.glob("*.jsonl")):
                n, finito = self._manda_file(f)
                mandate += n
                completa = completa and finito
            if di_fila and completa and cartella.name < vecchio:
                self.s["giorni_fatti_fino"] = fatti = cartella.name
                pre = cartella.name + "/"
                self.s["diario"] = {k: v for k, v in self.s["diario"].items() if not k.startswith(pre)}
                self._salva()
            else:
                di_fila = False
        return mandate

    def _manda_file(self, f: Path) -> tuple[int, bool]:
        """(righe mandate, il file è tutto mandato)."""
        rel = f.relative_to(self.uscita).as_posix()
        fatte, letti = self.s["diario"].get(rel, [0, 0])
        try:
            if f.stat().st_size == letti:
                return 0, True
            dati = f.read_bytes()
        except OSError:
            return 0, False                             # il file è aperto: al giro dopo
        fine = dati.rfind(b"\n") + 1                   # solo righe complete
        righe = dati[:fine].split(b"\n")[:-1]
        nuove = [(n, r.rstrip(b"\r").decode("utf-8", errors="replace"))
                 for n, r in enumerate(righe[fatte:], start=fatte + 1)]
        for i in range(0, len(nuove), PACCO):
            pacco = nuove[i:i + PACCO]
            corpo = json.dumps({"righe": [{"file": rel, "riga": n, "testo": t} for n, t in pacco]}).encode()
            self._chiama("POST", "/diario", corpo, {"Content-Type": "application/json"})
            fatte = pacco[-1][0]
            self.s["diario"][rel] = [fatte, letti]
            self._salva()
        self.s["diario"][rel] = [fatte, fine]
        self._salva()
        return len(nuove), fine == len(dati)

    # ---------------------------------------------------------------- regole
    def regole_dal_lab(self) -> bool:
        """True se sono arrivate regole nuove."""
        etag = self.s.get("regole_etag")
        st, h, corpo = self._chiama("GET", "/regole", headers={"If-None-Match": etag} if etag else None)
        if st in (304, 404):
            return False
        json.loads(corpo)                               # mai un file rotto al posto delle regole buone
        self.regole.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.regole.with_name(self.regole.name + ".tmp")
        tmp.write_bytes(corpo)
        tmp.replace(self.regole)
        self.s["regole_etag"] = h.get("ETag") or h.get("etag")
        self._salva()
        return True

    # ---------------------------------------------------------------- barre
    def barre(self, adesso: float | None = None) -> list[str]:
        """Manda i CSV cambiati. Ritorna i nomi mandati."""
        if not self.dati or not self.dati.exists():
            return []
        adesso = adesso or time.time()
        mandati = []
        for f in sorted(self.dati.iterdir()):
            if not NOME_CSV.match(f.name):
                continue
            prima = self.s["barre"].get(f.name, {})
            try:
                st = f.stat()
            except OSError:
                continue
            if (st.st_mtime, st.st_size) == (prima.get("mtime"), prima.get("byte_file")):
                continue
            storico = f.name.endswith("_1min.csv")
            if storico and adesso - st.st_mtime < self.storico_fermo_s:
                continue                                # lo sta ancora scrivendo
            if storico and prima.get("byte") and st.st_size < prima["byte"] * 0.5:
                self.errori["barre"] = f"{f.name}: {st.st_size} byte contro {prima['byte']} dell'ultimo: non lo mando"
                continue
            try:
                sha, byte, gz = self._comprimi(f)
            except OSError:
                continue                                # aperto da MultiCharts: al giro dopo
            try:
                if sha != prima.get("sha256"):
                    with open(gz, "rb") as fh:
                        self._chiama("PUT", f"/barre/{f.name}", fh,
                                     {"X-Sha256": sha, "X-Byte": str(byte), "Content-Type": "application/gzip",
                                      "Content-Length": str(os.path.getsize(gz))}, timeout=self.timeout_barre)
                    mandati.append(f.name)
            finally:
                os.unlink(gz)
            self.s["barre"][f.name] = {"mtime": st.st_mtime, "byte_file": st.st_size, "byte": byte, "sha256": sha}
            self._salva()
        return mandati

    def _comprimi(self, f: Path) -> tuple[str, int, str]:
        """Il CSV fino all'ultima riga completa: (sha256, byte, file gzip temporaneo)."""
        with open(f, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            n = fh.tell()
            coda = max(0, n - 65536)
            fh.seek(coda)
            fine = coda + fh.read().rfind(b"\n") + 1
            if fine <= coda:
                fine = 0 if coda == 0 else n            # una riga lunghissima: improbabile, si manda tutto
            h = hashlib.sha256()
            fd, tmp = tempfile.mkstemp(suffix=".gz")
            with os.fdopen(fd, "wb") as out, gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:
                fh.seek(0)
                resto = fine
                while resto > 0:
                    pezzo = fh.read(min(PEZZO, resto))
                    if not pezzo:
                        break
                    h.update(pezzo)
                    gz.write(pezzo)
                    resto -= len(pezzo)
        return h.hexdigest(), fine, tmp

    # ---------------------------------------------------------------- il giro
    def giro(self, adesso: float | None = None) -> dict:
        adesso = adesso or time.time()
        fatto = {}
        for nome, f in (("diario", self.diario), ("regole", self.regole_dal_lab), ("barre", self.barre)):
            if adesso - self.ultimo.get(nome, 0) < self.ogni[nome]:
                continue
            try:
                fatto[nome] = f()
                self.ultimo[nome] = adesso
                if nome in self.errori and nome != "barre":
                    self.log(f"bridge: {nome} di nuovo a posto", flush=True)
                self.errori.pop(nome, None)
            except Exception as e:                      # il bridge giù non ferma niente: si riprova
                msg = f"{type(e).__name__}: {e}"
                if self.errori.get(nome) != msg:
                    self.log(f"bridge: {nome} fallito: {msg}", flush=True)
                self.errori[nome] = msg
                self.ultimo[nome] = adesso
        return fatto

    def avvia(self) -> threading.Thread:
        def ciclo():
            while True:
                self.giro()
                time.sleep(1)
        t = threading.Thread(target=ciclo, name="bridge", daemon=True)
        t.start()
        return t


def url_bridge(u: str) -> str:
    """L'indirizzo del bridge; senza schema (`xxx.up.railway.app`, come lo copia Railway) vale https."""
    u = u.strip().rstrip("/")
    return u if "://" in u or not u else "https://" + u


def da_ambiente(cfg) -> Trasporto | None:
    url, token = os.environ.get("BRIDGE_URL"), os.environ.get("BRIDGE_TOKEN")
    if not (url and token):
        return None
    return Trasporto(url, token, cfg.uscita, cfg.regole, cfg.stato, cfg.dati,
                     barre_ogni_s=cfg.barre_ogni_s, storico_fermo_s=cfg.storico_fermo_s)
