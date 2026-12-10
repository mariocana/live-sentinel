# Connettori

Un connettore è il programma che gira **dentro una piattaforma** (MultiCharts, domani altre) e scrive lo stato dei
conti in file che la sentinella legge. Una piattaforma, una cartella: `connectors/<piattaforma>/`. La sentinella non
sa niente delle piattaforme: legge solo questo contratto.

## Il contratto (v2, 10/12/2026; la v1 si legge ancora)

Il connettore scrive nella sua cartella d'ingresso (`<ingresso>/<piattaforma>/`) un file per conto e per giorno,
`<account>_<AAAAMMGG>.jsonl`, aggiungendo **una riga ogni pochi secondi** (MultiCharts: 5) e **una riga subito
quando cambia una posizione** (un simbolo o una quantità, di un conto qualsiasi). Ogni riga è un oggetto JSON
completo, chiuso da un a capo:

```json
{"v":2,"fonte":"mc","account":"LTX12345","ts":"2026-12-02T08:30:05","motivo":"posizione","equity":50120.50,
 "pnl_aperto":-15.00,"posizioni":[{"simbolo":"MNQZ26","qta":2,"prezzo_medio":21050.25,"pnl_aperto":-15.00}]}
```

| campo | cosa |
|---|---|
| `v` | versione del contratto: 2 (la sentinella legge anche la 1, che non ha `motivo`) |
| `motivo` | `tempo` (la riga regolare) o `posizione` (scritta subito perché una posizione è cambiata) |
| `fonte` | la piattaforma: `mc`, ... |
| `account` | il numero del conto sul broker (Rithmic): è il `numero del conto` del conto nel Lab |
| `ts` | l'ora del computer della piattaforma, senza fuso (il fuso è nella config della sentinella) |
| `equity` | saldo più aperti, in dollari |
| `pnl_aperto` | il P&L aperto del conto |
| `posizioni` | le posizioni aperte: `qta` con il segno (+ long, − short), anche vuota |

Una riga che non è JSON completo (scritta a metà) si salta e si rilegge al giro dopo. Una riga con `equity` ≤ 0 vuol
dire "piattaforma non collegata al conto" e non conta come dato.

**I fill** (PIANO-LIVE fase 2) non li scrive il connettore: la sentinella li ricava da due righe valide una dopo
l'altra dello stesso conto (`sentinella/fill.py`), e il Lab li attribuisce alle strategie. Per questo con la v2 la
riga di un cambio di posizione arriva subito, con l'ora al secondo. La prima riga di un conto è il riferimento:
le posizioni già aperte entrano come `posizioni_iniziali`, non come fill.
