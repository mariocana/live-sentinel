"""Legge i file dei connettori come una coda: ricorda fin dove è arrivato in ogni file e prende solo le righe
complete (chiuse da un a capo). Una riga cattiva si conta e si salta."""
from __future__ import annotations

from pathlib import Path

from sentinella.formato import Foto, RigaCattiva, leggi


class Lettore:
    def __init__(self, ingresso: Path, posizioni: dict[str, int] | None = None):
        self.ingresso = Path(ingresso)
        self.posizioni: dict[str, int] = dict(posizioni or {})     # file (relativo) -> byte già letti
        self.cattive = 0

    def nuove(self) -> list[tuple[str, Foto]]:
        out = []
        if not self.ingresso.exists():
            return out
        for f in sorted(self.ingresso.rglob("*.jsonl")):
            rel = f.relative_to(self.ingresso).as_posix()
            da = self.posizioni.get(rel, 0)
            dim = f.stat().st_size
            if dim < da:                       # il file è stato riscritto: si riparte da capo
                da = 0
            if dim == da:
                continue
            with f.open("rb") as fh:
                fh.seek(da)
                dati = fh.read(dim - da)
            fine = dati.rfind(b"\n")
            if fine < 0:
                continue                       # nessuna riga completa: al giro dopo
            for riga in dati[:fine].split(b"\n"):
                riga = riga.strip()
                if not riga:
                    continue
                try:
                    out.append((rel, leggi(riga.decode("utf-8-sig"))))
                except (RigaCattiva, UnicodeDecodeError):
                    self.cattive += 1
            self.posizioni[rel] = da + fine + 1
        return out
