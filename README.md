# live-sentinel

La sentinella dei conti prop e live (02/12/2026). È un progetto a sé, separato dal desk: gira sul **VPS**, accanto
alle piattaforme di trading. Il **Lab** comanda: dice quali conti guardare e con quali regole, e legge quello che la
sentinella scrive. Fra il VPS e il Mac c'è il **bridge** su Railway (`bridge/`, 05/12/2026): una cassetta postale
che porta il diario e le barre di MultiCharts al Mac e le regole del Lab al VPS. Non è un datalake: il datalake e il
Lab restano sul Mac.

```
piattaforma (MultiCharts)          VPS                                 Railway        Mac
  connectors/mc/live_monitoring ──▶ ingresso/mc/<account>_<giorno>.jsonl
                                    sentinella ──▶ verso_mac/<giorno>/diario_<ora UTC>.jsonl
                                        │  └──▶ Telegram (avvisi, subito: non passa dal bridge)
                                        │      trasporto ──diario (5 s)──▶  bridge  ──15 s──▶ il Lab
  ExportBars ──▶ C:/Dati/*_1min.csv, *_recent.csv  trasporto ──(1 h)──▶  bridge  ──10 min─▶ il datalake
                                    dal_lab/regole.json ◀──trasporto (2 min)── bridge ◀── il Lab
```

## Connettori

`connectors/<piattaforma>/`: il programma che gira dentro la piattaforma e scrive lo stato dei conti nel
**contratto v1** (`connectors/README.md`). Oggi c'è MultiCharts (`connectors/mc/live_monitoring.txt`, un indicatore
EasyLanguage). Un'altra piattaforma è un'altra cartella: la sentinella non cambia.

## La sentinella

`python -m sentinella --config config.toml` (Python 3.11 o più; su Windows anche `pip install tzdata`, per i fusi orari). A ogni giro (2 s):
- legge le righe nuove dei connettori (solo righe complete; ricorda fin dove è arrivata);
- applica le regole del Lab a ogni conto: **MLL** con il trailing della prop (EOD, intraday o statico, e il lock:
  limite = min(picco − MLL, conto + lock), come il simulatore del Lab), **DLL** dal saldo d'inizio giornata (aperti
  compresi), **max micro**, **target**; la giornata è quella del CME (dalle 17:00 di Chicago);
- avvisa su **Telegram** quando il margine rimasto scende sotto il 50% (attenzione), il 25% (pericolo) o a zero
  (sfondato); un avviso per conto, giornata, regola e livello, mai ripetuto;
- avvisa se un conto del Lab **non manda dati** da 2 minuti a mercato aperto (Globex), e quando riprendono;
- scrive il **diario** per il Lab: avvio, regole caricate, una foto al minuto per conto (subito se cambiano le
  posizioni o c'è un avviso, con picco, limite e distanza), gli avvisi, un battito al minuto;
- salva lo stato in `stato/` (picchi, avvisi già mandati, fin dove ha letto): un riavvio non rimanda niente.

## Il trasporto (`sentinella/trasporto.py`)

Un thread accanto al giro, con `BRIDGE_URL` e `BRIDGE_TOKEN` (il token del VPS) nel `.env`; se il bridge non
risponde riprova, e gli avvisi su Telegram partono lo stesso:
- **il diario**, ogni 5 secondi: le righe complete nuove, con il file (`AAAA-MM-GG/diario_...jsonl`) e il numero della
  riga, a pacchi di 1000. Ricorda fin dove ha mandato (`stato/bridge.json`): dopo un riavvio o un bridge giù
  riprende da lì, e il bridge non tiene due volte la stessa riga;
- **le regole**, ogni 2 minuti, con l'ETag: se il Lab le ha cambiate si scrivono in `regole` (file a parte, poi
  rinominato) e la sentinella le ricarica;
- **le barre**, ogni ora: i CSV di `dati` (`C:/Dati`) cambiati, tagliati all'ultima riga completa, compressi, con lo
  sha256. Uno storico `_1min` parte solo se non cambia da 10 minuti (ExportBars lo riscrive da capo) e mai se è meno
  della metà dell'ultimo mandato; un file bloccato da MultiCharts si riprova al giro dopo.

## Il bridge (`bridge/`)

Un piccolo servizio FastAPI su Railway con un volume: due token (VPS e Mac), ognuno può solo la sua parte. Vedi
`bridge/README.md`.

I percorsi sono in `config.toml` (da `config.esempio.toml`); le soglie degli avvisi le decide il Lab e arrivano
con `regole.json`. Il token del bot sta solo nel `.env`
accanto alla config (`TELEGRAM_TOKEN`, `TELEGRAM_CHAT`): senza, gli avvisi si stampano. Nello stesso `.env`
`BRIDGE_URL` e `BRIDGE_TOKEN`: senza, il diario resta sul VPS.

## Le regole (`regole.json`, dal Lab)

Le genera il Lab dai conti aperti che hanno un numero di conto, con le regole della prop del giorno d'apertura.
Non si scrivono a mano.

```json
{"v": 1, "generato_il": "...", "da": "lab", "avvisi": {"soglie": [0.5, 0.25], "soglia_fermo_s": 120}, "conti": [
  {"conto": "2026-12-03_lucidflex50k_dpb", "account": "LTX12345", "destinazione": "prop", "nome": "LucidFlex 50k",
   "conto_usd": 50000, "target": 3000, "mll": 2000, "trailing": "eod", "lock_sopra_conto": 100,
   "dll": null, "dll_tipo": "soft", "max_micro": 20, "picco": 50000}]}
```

## Prove

`uv run pytest`: tutto con file finti dei connettori e un bridge finto, senza VPS né conto. Il bridge ha i suoi
(`cd bridge && uv run pytest`). Il giro intero Lab → bridge → sentinella → bridge → Lab è un test del Lab
(`backtest-engine/lab/tests/test_sentinella.py`). La prova dal vivo è su un conto demo Rithmic (PIANO-LIVE fase 0b).

## Sul VPS (Windows) e su Railway

Passo per passo in `GUIDA.md`: i token, il repo su GitHub, il bridge su Railway, il `.env` del Mac, la sentinella
come servizio sul VPS, gli export di MultiCharts. Poi, con i conti, l'indicatore `live_monitoring`
(`connectors/mc/LEGGIMI.md`).
