"""python -m sentinella [--config config.toml] [--una-volta]"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from sentinella.sentinella import Config, Sentinella, carica_env
from sentinella.trasporto import da_ambiente


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="sentinella", description=__doc__)
    ap.add_argument("--config", type=Path, default=Path("config.toml"))
    ap.add_argument("--una-volta", action="store_true", help="un giro solo (per le prove)")
    a = ap.parse_args(argv)
    carica_env(a.config.resolve().parent / ".env")
    cfg = Config.da_file(a.config)
    s = Sentinella(cfg)
    print(f"sentinella: ingresso {cfg.ingresso}, uscita {cfg.uscita}, regole {cfg.regole}, "
          f"telegram {'acceso' if s.telegram.attivo else 'spento (stampa)'}", flush=True)
    tr = da_ambiente(cfg)
    if tr is None:
        print("bridge: spento (BRIDGE_URL e BRIDGE_TOKEN nel .env): il diario resta qui", flush=True)
    elif not a.una_volta:
        print(f"bridge: {tr.url}, barre da {cfg.dati or '(nessuna cartella)'}", flush=True)
        tr.avvia()
    while True:
        try:
            s.giro()
        except Exception as e:                 # un giro andato male non ferma la sentinella
            print(f"giro fallito: {type(e).__name__}: {e}", flush=True)
        if a.una_volta:
            return
        time.sleep(cfg.intervallo_s)


if __name__ == "__main__":
    main()
