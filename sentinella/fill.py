"""I fill dei conti (10/12/2026, PIANO-LIVE fase 2): ogni cambio di quantità di un simbolo fra due foto valide dello
stesso conto. Il connettore v2 scrive una riga appena una posizione cambia, quindi l'ora del fill è quella della
foto, a un secondo; `ts_prima` è la foto valida prima: il fill è avvenuto fra le due. Il prezzo non si sa per
certo: il Lab lo ricava dal prezzo medio (ingressi) o dal saldo chiuso (uscite), e i fill li attribuisce alle
strategie con il modello in avanti.

Regole:
- solo foto valide (equity > 0): una riga "non collegato" non fa da riferimento;
- la prima foto di un conto (primo avvio, conto nuovo) è il riferimento, non un fill: le posizioni già aperte
  vanno nel diario come `posizioni_iniziali`;
- lo stato (l'ultima foto valida di ogni conto) è salvato con quello della sentinella: un riavvio non inventa fill.
"""
from __future__ import annotations

import datetime as dt

from sentinella.formato import Foto


class Fill:
    def __init__(self, stato: dict | None = None):
        self.stato: dict[str, dict] = dict(stato or {})   # account -> {"pos": {simbolo: [qta, prezzo_medio]}, "saldo", "ts"}

    def da(self, f: Foto, conto: str, t: dt.datetime) -> list[dict]:
        """Gli eventi del diario per una foto: i fill (uno per simbolo cambiato) o le posizioni iniziali."""
        if not f.valida:
            return []
        ts = t.isoformat(timespec="seconds")
        ora = {p.simbolo: [p.qta, p.prezzo_medio] for p in f.posizioni if p.qta}
        prima = self.stato.get(f.account)
        self.stato[f.account] = {"pos": ora, "saldo": round(f.saldo_chiuso, 2), "ts": ts}
        base = {"ts": ts, "ts_piattaforma": f.ts.isoformat(), "fonte": f.fonte, "account": f.account, "conto": conto}
        if prima is None:
            return [{"tipo": "posizioni_iniziali", **base,
                     "posizioni": [{"simbolo": s, "qta": q, "prezzo_medio": p} for s, (q, p) in sorted(ora.items())]}] if ora else []
        cambiati = sorted(s for s in set(ora) | set(prima["pos"])
                          if ora.get(s, [0, None])[0] != prima["pos"].get(s, [0, None])[0])
        out = []
        for s in cambiati:
            qp, pp = prima["pos"].get(s, [0, None])
            qd, pd = ora.get(s, [0, None])
            out.append({"tipo": "fill", **base, "ts_prima": prima["ts"], "simbolo": s,
                        "qta_prima": qp, "qta_dopo": qd, "prezzo_medio_prima": pp, "prezzo_medio_dopo": pd,
                        "saldo_chiuso_prima": prima["saldo"], "saldo_chiuso_dopo": round(f.saldo_chiuso, 2),
                        "simboli_cambiati": len(cambiati), "motivo": f.motivo})
        return out
