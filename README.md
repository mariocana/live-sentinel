# live-sentinel

La sentinella dei conti prop e live (02/12/2026). È un progetto a sé, separato dal desk: gira sul **VPS**, accanto
alle piattaforme di trading. Il **Lab** comanda: dice quali conti guardare e con quali regole, e legge quello che la
sentinella scrive.

```
piattaforma (MultiCharts)          VPS                                   Mac
  connectors/mc/live_monitoring ──▶ ingresso/mc/<account>_<giorno>.jsonl
                                    sentinella ──▶ verso_mac/<giorno>/diario_<ora UTC>.jsonl ──Syncthing──▶ il Lab
                                        ▲  └──▶ Telegram (avvisi, subito)
                                        └─ dal_lab/regole.json ◀──────────────────────Syncthing── il Lab
```

## Connettori

`connectors/<piattaforma>/`: il programma che gira dentro la piattaforma e scrive lo stato dei conti nel
**contratto v1** (`connectors/README.md`). Oggi c'è MultiCharts (`connectors/mc/live_monitoring.txt`, un indicatore
EasyLanguage). Un'altra piattaforma è un'altra cartella: la sentinella non cambia.

## La sentinella

`python -m sentinella --config config.toml` (Python 3.11 o più, nessuna dipendenza). A ogni giro (2 s):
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

I percorsi sono in `config.toml` (da `config.esempio.toml`); le soglie degli avvisi le decide il Lab e arrivano
con `regole.json`. Il token del bot sta solo nel `.env`
accanto alla config (`TELEGRAM_TOKEN`, `TELEGRAM_CHAT`): senza, gli avvisi si stampano.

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

`uv run pytest`: tutto con file finti dei connettori, senza VPS né conto. La prova dal vivo è su un conto demo
Rithmic.

## Sul VPS (Windows)

1. Python 3.12 e `uv`; questa cartella in `C:\live-sentinel\app`, `config.toml` e `.env` accanto.
2. Syncthing: `verso_mac` in sola **invio**, `dal_lab` in sola **ricezione**.
3. MultiCharts: l'indicatore `live_monitoring` (`connectors/mc/LEGGIMI.md`).
4. La sentinella come servizio che riparte da sola (Utilità di pianificazione all'avvio, o NSSM).
