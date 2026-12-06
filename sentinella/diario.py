"""Il diario per il Lab: file JSONL orari (ora UTC) nella cartella `uscita`, che il trasporto manda al bridge. Mai
riscritti: si aggiunge."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path


class Diario:
    def __init__(self, uscita: Path):
        self.uscita = Path(uscita)

    def file_di(self, ts: str) -> Path:
        t = dt.datetime.fromisoformat(ts).astimezone(dt.timezone.utc)
        return self.uscita / t.strftime("%Y-%m-%d") / f"diario_{t.strftime('%Y%m%dT%H')}.jsonl"

    def scrivi(self, eventi: list[dict]) -> None:
        per_file: dict[Path, list[str]] = {}
        for e in eventi:
            per_file.setdefault(self.file_di(e["ts"]), []).append(json.dumps(e, ensure_ascii=False, sort_keys=True))
        for f, righe in per_file.items():
            f.parent.mkdir(parents=True, exist_ok=True)
            with f.open("a", encoding="utf-8", newline="\n") as fh:      # anche su Windows: solo \n
                fh.write("\n".join(righe) + "\n")
