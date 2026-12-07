# La messa in opera del bridge (PIANO-LIVE fase 0a)

Passo per passo, nell'ordine: prima Railway, poi il Mac, poi il VPS. Alla fine la spia **BRIDGE** del desk è verde e
le barre di MultiCharts arrivano al Mac da sole. I conti (fase 0b) vengono dopo, con la prop: qui la sentinella gira
anche senza conti, manda solo il battito.

## 1. I due token (sul Mac)

Due stringhe diverse, una per il VPS e una per il Mac:

```
python3 -c "import secrets; print(secrets.token_urlsafe(32))"     # due volte
```

Tienile in un posto sicuro (il gestore delle password). Non vanno mai nei repo.

## 2. Il repo su GitHub (sul Mac)

Railway pubblica da GitHub, e pubblica solo quello che è committato: prima il commit di `bridge/` e del trasporto.
`live-sentinel` oggi non ha un remote:

```
cd ~/Documents/repo/trading-lab/live-sentinel
git status                    # bridge/ e sentinella/trasporto.py devono essere nel commit
gh repo create live-sentinel --private --source . --push
```

(`.env`, `config.toml`, `stato/` e `dati/` sono in `.gitignore`: non partono.) Railway ricostruisce il bridge solo
quando cambia qualcosa in `bridge/` (`watchPatterns` in `railway.json`): un aggiornamento della sentinella non lo
tocca.

## 3. Il bridge su Railway

1. Nel progetto di Railway: **New → GitHub Repo → live-sentinel**.
2. Nel servizio, **Settings → Source → Root Directory**: `bridge`. Railway usa `bridge/Dockerfile` e
   `bridge/railway.json` (healthcheck su `/health`, una sola replica, riparte sempre).
3. **Volume**: clic destro sul servizio → **Attach Volume**, mount path `/data`.
4. **Variables**: `BRIDGE_TOKEN_VPS` = il primo token, `BRIDGE_TOKEN_MAC` = il secondo.
5. **Settings → Networking → Generate Domain**. L'indirizzo (`https://….up.railway.app`) è il `BRIDGE_URL`.
6. Prova dal Mac: `curl https://….up.railway.app/health` risponde `{"ok":true}`; senza token `/stato` risponde 401.

## 4. Il Mac

In `mario-desk/locale/.env`:

```
BRIDGE_URL=https://….up.railway.app
BRIDGE_TOKEN_MAC=<il secondo token>
```

poi `cd mario-desk/locale && docker compose up -d --build lab datalake desk`. Nel desk la spia BRIDGE diventa rossa con
"dal VPS non è ancora arrivato niente": è giusto, il VPS non c'è ancora.

## 5. La sentinella sul VPS (Windows)

1. **Python 3.14** (l'ultima 3.14.x): da https://www.python.org/downloads/windows/, "Windows installer (64-bit)",
   spunta "Add python.exe to PATH"; o `winget install Python.Python.3.14`. Su Windows serve una sola cosa in più, i fusi
   orari (Windows non li ha): `python -m pip install tzdata`. Senza, la sentinella si ferma subito con
   `No time zone found with key America/Chicago`. Va anche la 3.15 (i test passano con 3.12, 3.14 e 3.15).
2. **Il codice**: da GitHub (**Code → Download ZIP**, o `git clone` se sul VPS c'è git) in `C:\live-sentinel\app`.
   Per aggiornarla, la stessa cosa (lasciando `config.toml` e `.env`).
3. **`C:\live-sentinel\app\config.toml`**: copia di `config.esempio.toml`; i percorsi vanno bene così. `dati` è la
   cartella dei CSV di ExportBars (`C:/Dati`).
4. **`C:\live-sentinel\app\.env`**:

   ```
   BRIDGE_URL=https://….up.railway.app
   BRIDGE_TOKEN=<il primo token, quello del VPS>
   TELEGRAM_TOKEN=<il token del bot>
   TELEGRAM_CHAT=<la chat>
   ```

5. **La prima prova**, in un prompt dei comandi:

   ```
   cd C:\live-sentinel\app
   python -m sentinella --config config.toml
   ```

   Deve scrivere `bridge: https://…, barre da C:\Dati`. Entro un minuto la spia BRIDGE del desk diventa verde
   (il battito è arrivato al Lab). Se scrive `bridge: diario fallito: … HTTP 401`, il token non è quello del VPS.
   Chiudi con Ctrl+C.
6. **Come servizio** (riparte da sola dopo un riavvio del VPS): **Utilità di pianificazione → Crea attività**:
   - Generale: "Esegui indipendentemente dalla connessione dell'utente", "Esegui con i privilegi più elevati";
   - Attivazione: **All'avvio**;
   - Azione: programma `python` (o il percorso intero di `python.exe`), argomenti `-m sentinella --config config.toml`,
     "Inizia in" `C:\live-sentinel\app`;
   - Impostazioni: "Se l'attività non riesce, riavvia ogni 1 minuto", fino a 999 volte; togli "Arresta l'attività se
     viene eseguita per più di".

   Avviala a mano una volta (clic destro → Esegui) e controlla la spia.

## 6. Gli export di MultiCharts sul VPS

Tutto in `datalake/applications/MULTICHARTS_EXPORT.md`; in breve:
- l'indicatore `ExportBars` (`datalake/applications/ExportBars_multicharts.txt`) con `FilePath` in `C:\Dati`, nomi
  esatti: `ES_1min.csv`, `NQ_1min.csv`, `GC_1min.csv`, `CL_1min.csv` (storico) e `ES_recent.csv`, `NQ_recent.csv`,
  `GC_recent.csv`, `CL_recent.csv`;
- sessione 17:00–16:00 CT senza pause; ora di **Chicago** (ES/NQ: Exchange; **GC e CL: Local**, perché per COMEX e
  NYMEX Exchange è New York; per tutti e due il template "COMEX Global 18-17 no break");
- lo **storico** una volta, e di nuovo a ogni rollover: a export finito **chiudi il grafico** (aperto, l'indicatore
  riscrive il file da capo a ogni ricalcolo, e il bridge lo rimanderebbe tutto); il **recente** in un workspace
  sempre aperto, "From date" 2 giorni prima della fine dello storico.

Il primo storico parte dopo che il file non cambia da 10 minuti (la sentinella controlla `C:\Dati` all'avvio e poi
ogni ora); il Mac lo prende entro 10 minuti da quando è sul bridge e fa partire «Barre MultiCharts» da solo. Si
vede nella scheda Raccolta (CSV MULTICHARTS: "dal bridge").

## 7. A ogni rollover

Riesporta lo storico sul VPS come prima. Il Mac lo riconosce (non è solo cresciuto): il motore del Lab lo usa
subito, e la spia BRIDGE e la scheda Raccolta dicono "storico nuovo: lancia «sostituisci»". Premi **AVVIA →
sostituisci** su «Barre MultiCharts»; fino ad allora gli aggiornamenti automatici di bronze/silver/gold aspettano.

## Se qualcosa non va

| la spia dice | cosa guardare |
|---|---|
| il bridge non risponde | Railway: il servizio è su? i log del deploy |
| il VPS non manda righe da … | il VPS è acceso? l'attività della sentinella gira? |
| `NQ_recent.csv`: ultimo arrivo … a mercato aperto | il workspace di export è aperto? `C:\Dati` si aggiorna? |
| il datalake non prende le barre | i log del datalake (`docker compose logs datalake`) |
| il Lab non prende il diario | `BRIDGE_TOKEN_MAC` nel `.env` del Mac è quello giusto? |
