"""Il bridge fra il VPS e il Mac (05/12/2026, PIANO-LIVE fase 0a): un servizio piccolo su Railway, sempre acceso.

È una cassetta postale, non un datalake: tiene solo quello che è in viaggio e non elabora niente.
- **Barre di MultiCharts:** il VPS carica i CSV compressi (gzip) con lo sha256 del file grezzo; il Mac li scarica
  quando cambia l'ETag (= quello sha) e controlla lo sha. Di ogni file resta solo l'ultima versione.
- **Diario della sentinella:** il VPS manda le righe (file, numero di riga, testo grezzo); il Mac prende quelle dopo
  l'ultima che ha (`dopo=N`) in questo archivio (`archivio`, un nome nato con il database). Chiedere `dopo=N` conferma di avere tutto fino a N: si cancellano solo righe confermate
  e più vecchie di BRIDGE_GIORNI giorni. Una riga che il Mac non ha preso non sparisce mai.
- **`regole.json`:** lo carica il Mac (solo quando cambia), lo legge il VPS con l'ETag.
- **`/stato`:** l'età dell'ultima riga e dell'ultimo file, per la spia del desk.

Due token (BRIDGE_TOKEN_VPS, BRIDGE_TOKEN_MAC, almeno 32 caratteri, diversi): il VPS scrive barre e diario e legge
le regole, il Mac il contrario; tutti e due leggono lo stato. Solo `/health` è pubblico. I dati stanno in BRIDGE_DATA
(il volume di Railway, `/data`).

    uvicorn bridge:app --host 0.0.0.0 --port $PORT
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

NOME_CSV = re.compile(r"^[A-Z0-9]{1,12}_(1min|recent)\.csv$")
SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_RIGHE = 2000                     # righe del diario per richiesta, nei due versi
MAX_TESTO = 100_000                  # una riga del diario
MAX_REGOLE = 1_000_000


def _ora() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Archivio:
    """Il volume: `barre/<nome>.gz` con `<nome>.json` accanto, `regole.json`, e il diario in SQLite."""

    def __init__(self, cartella: Path, giorni: int = 30):
        self.base = Path(cartella)
        self.barre = self.base / "barre"
        self.barre.mkdir(parents=True, exist_ok=True)
        self.giorni = giorni
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.base / "diario.sqlite", check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS riga (seq INTEGER PRIMARY KEY AUTOINCREMENT, file TEXT NOT NULL,
                riga INTEGER NOT NULL, testo TEXT NOT NULL, arrivata TEXT NOT NULL, UNIQUE (file, riga));
            CREATE TABLE IF NOT EXISTS chiave (k TEXT PRIMARY KEY, v TEXT NOT NULL);
        """)
        # il nome di questo archivio: se il volume si perde e il diario riparte da seq 1, il Lab lo vede cambiare e
        # riprende da capo invece di aspettare righe dopo un seq che non arriverà più
        self.db.execute("INSERT OR IGNORE INTO chiave (k, v) VALUES ('archivio', ?)", (uuid.uuid4().hex,))
        self.archivio = self._prendi("archivio")

    # -- diario
    def aggiungi(self, righe: list["Riga"]) -> dict:
        ora = _ora()
        with self.lock:
            prima = self.db.total_changes
            self.db.execute("BEGIN")
            self.db.executemany("INSERT OR IGNORE INTO riga (file, riga, testo, arrivata) VALUES (?,?,?,?)",
                                [(r.file, r.riga, r.testo, ora) for r in righe])
            self.db.execute("COMMIT")
            nuove = self.db.total_changes - prima
            if nuove:
                self._metti("ultima_arrivata", ora)
        return {"ricevute": len(righe), "nuove": nuove}

    def dopo(self, n: int, limite: int) -> list[dict]:
        with self.lock:
            if n > int(self._prendi("confermato") or 0):
                self._metti("confermato", str(n))
            limite_t = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=self.giorni)).isoformat(timespec="seconds")
            self.db.execute("DELETE FROM riga WHERE seq <= ? AND arrivata < ?", (int(self._prendi("confermato") or 0),
                                                                                 limite_t))
            rr = self.db.execute("SELECT seq, file, riga, testo FROM riga WHERE seq > ? ORDER BY seq LIMIT ?",
                                 (n, limite)).fetchall()
        return [{"seq": s, "file": f, "riga": r, "testo": t} for s, f, r, t in rr]

    def _metti(self, k: str, v: str) -> None:
        self.db.execute("INSERT INTO chiave (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", (k, v))

    def _prendi(self, k: str) -> str | None:
        r = self.db.execute("SELECT v FROM chiave WHERE k = ?", (k,)).fetchone()
        return r[0] if r else None

    # -- barre
    def meta(self, nome: str) -> dict | None:
        p = self.barre / f"{nome}.json"
        return json.loads(p.read_text()) if p.exists() else None

    def elenco_barre(self) -> list[dict]:
        return [json.loads(p.read_text()) for p in sorted(self.barre.glob("*.json"))]

    # -- regole
    def regole(self) -> tuple[bytes, str] | None:
        p = self.base / "regole.json"
        if not p.exists():
            return None
        b = p.read_bytes()
        return b, hashlib.sha256(b).hexdigest()

    def stato(self) -> dict:
        with self.lock:
            n, ultimo = self.db.execute("SELECT count(*), max(seq) FROM riga").fetchone()
            out = {"ora": _ora(), "archivio": self.archivio,
                   "diario": {"righe": n, "ultimo_seq": ultimo or int(self._prendi("confermato") or 0),
                              "ultima_arrivata": self._prendi("ultima_arrivata"),
                              "confermato": int(self._prendi("confermato") or 0)}}
        r = self.regole()
        p = self.base / "regole.json"
        out["regole"] = {"sha256": r[1], "caricate_il": dt.datetime.fromtimestamp(
            p.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")} if r else None
        out["barre"] = self.elenco_barre()
        return out


class Riga(BaseModel):
    file: str = Field(min_length=1, max_length=200, pattern=r"^[0-9A-Za-z_-]+(/[0-9A-Za-z_-]+)*\.jsonl$")
    riga: int = Field(ge=1)
    testo: str = Field(max_length=MAX_TESTO)


class Righe(BaseModel):
    righe: list[Riga] = Field(max_length=MAX_RIGHE)


def _token(nome: str) -> str:
    t = os.environ.get(nome, "")
    if len(t) < 32:
        raise RuntimeError(f"{nome}: serve un token di almeno 32 caratteri")
    return t


@asynccontextmanager
async def ciclo(app: FastAPI):
    vps, mac = _token("BRIDGE_TOKEN_VPS"), _token("BRIDGE_TOKEN_MAC")
    if vps == mac:
        raise RuntimeError("BRIDGE_TOKEN_VPS e BRIDGE_TOKEN_MAC devono essere diversi")
    app.state.tokens = {"vps": vps, "mac": mac}
    app.state.archivio = Archivio(Path(os.environ.get("BRIDGE_DATA", "/data")), int(os.environ.get("BRIDGE_GIORNI", "30")))
    yield


app = FastAPI(title="bridge", version="1", lifespan=ciclo)


def chi(request: Request, authorization: Annotated[str | None, Header()] = None) -> str:
    t = (authorization or "").removeprefix("Bearer ").strip()
    for nome, giusto in request.app.state.tokens.items():
        if t and hmac.compare_digest(t.encode(), giusto.encode()):
            return nome
    raise HTTPException(401, "token mancante o non valido", headers={"WWW-Authenticate": "Bearer"})


def solo(*chi_puo: str):
    def controlla(c: Annotated[str, Depends(chi)]) -> str:
        if c not in chi_puo:
            raise HTTPException(403, f"il {c} non può farlo")
        return c
    return controlla


def _arch(request: Request) -> Archivio:
    return request.app.state.archivio


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/stato")
def stato(request: Request, c: Annotated[str, Depends(solo("vps", "mac"))]):
    return _arch(request).stato()


# ---------------------------------------------------------------- barre

def _nome(nome: str) -> str:
    if not NOME_CSV.match(nome):
        raise HTTPException(400, f"{nome}: nome non ammesso (SIMBOLO_1min.csv o SIMBOLO_recent.csv)")
    return nome


@app.put("/barre/{nome}")
async def barre_carica(nome: str, request: Request, c: Annotated[str, Depends(solo("vps"))],
                       x_sha256: Annotated[str, Header()], x_byte: Annotated[int, Header(ge=1)]):
    """Il corpo è il CSV compresso con gzip; X-Sha256 e X-Byte sono del CSV grezzo. Si scrive in un file a parte e
    si rinomina solo a fine caricamento: un caricamento interrotto non tocca la versione di prima."""
    _nome(nome)
    if not SHA.match(x_sha256):
        raise HTTPException(400, "X-Sha256: 64 cifre esadecimali")
    a = _arch(request)
    gz, tmp = a.barre / f"{nome}.gz", a.barre / f".{nome}.gz.parziale"
    n = 0
    with open(tmp, "wb") as f:
        async for pezzo in request.stream():
            f.write(pezzo)
            n += len(pezzo)
    if n < 20:                                  # un gzip vuoto ne ha già 20
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "file vuoto")
    meta = {"nome": nome, "sha256": x_sha256, "byte": x_byte, "byte_gz": n, "caricato_il": _ora()}
    tmp.replace(gz)
    (a.barre / f".{nome}.json.parziale").write_text(json.dumps(meta))
    (a.barre / f".{nome}.json.parziale").replace(a.barre / f"{nome}.json")
    return meta


@app.get("/barre")
def barre_elenco(request: Request, c: Annotated[str, Depends(solo("mac", "vps"))]):
    return {"barre": _arch(request).elenco_barre()}


@app.api_route("/barre/{nome}", methods=["GET", "HEAD"])
def barre_scarica(nome: str, request: Request, c: Annotated[str, Depends(solo("mac"))],
                  if_none_match: Annotated[str | None, Header()] = None):
    a = _arch(request)
    m = a.meta(_nome(nome))
    if m is None:
        raise HTTPException(404, f"{nome}: non ancora caricato")
    h = {"ETag": f'"{m["sha256"]}"', "X-Sha256": m["sha256"], "X-Byte": str(m["byte"]),
         "X-Caricato-Il": m["caricato_il"]}
    if if_none_match and if_none_match.strip('"') == m["sha256"]:
        return Response(status_code=304, headers=h)
    return FileResponse(a.barre / f"{nome}.gz", media_type="application/gzip", headers=h)


# ---------------------------------------------------------------- diario

@app.post("/diario")
def diario_manda(body: Righe, request: Request, c: Annotated[str, Depends(solo("vps"))]):
    return _arch(request).aggiungi(body.righe)


@app.get("/diario")
def diario_prendi(request: Request, c: Annotated[str, Depends(solo("mac"))],
                  dopo: Annotated[int, Query(ge=0)] = 0, limite: Annotated[int, Query(ge=1, le=MAX_RIGHE)] = MAX_RIGHE):
    """Le righe dopo `dopo` (seq). Chiederle conferma di avere tutte quelle fino a `dopo`."""
    a = _arch(request)
    return {"archivio": a.archivio, "righe": a.dopo(dopo, limite)}


# ---------------------------------------------------------------- regole

@app.put("/regole")
async def regole_carica(request: Request, c: Annotated[str, Depends(solo("mac"))]):
    b = await request.body()
    if not b or len(b) > MAX_REGOLE:
        raise HTTPException(400, "regole.json vuoto o troppo grande")
    try:
        json.loads(b)
    except ValueError:
        raise HTTPException(400, "regole.json non è JSON") from None
    a = _arch(request)
    prima = a.regole()
    sha = hashlib.sha256(b).hexdigest()
    if prima is None or prima[1] != sha:
        tmp = a.base / ".regole.json.parziale"
        tmp.write_bytes(b)
        tmp.replace(a.base / "regole.json")
    return {"sha256": sha, "cambiate": prima is None or prima[1] != sha}


@app.get("/regole")
def regole_leggi(request: Request, c: Annotated[str, Depends(solo("vps", "mac"))],
                 if_none_match: Annotated[str | None, Header()] = None):
    r = _arch(request).regole()
    if r is None:
        raise HTTPException(404, "il Lab non ha ancora mandato le regole")
    b, sha = r
    h = {"ETag": f'"{sha}"'}
    if if_none_match and if_none_match.strip('"') == sha:
        return Response(status_code=304, headers=h)
    return Response(b, media_type="application/json", headers=h)
