# Il bridge VPS ↔ Mac

Un servizio piccolo su Railway (05/12/2026, PIANO-LIVE fase 0a) fra il VPS (la sentinella, MultiCharts) e il Mac (il
Lab, il datalake). È una **cassetta postale**: tiene solo quello che è in viaggio, non elabora niente, e i dati veri
restano sul Mac. Per questo basta il piano da 5 $ anche quando i dati crescono.

| cosa | chi scrive | chi legge | quanto resta |
|---|---|---|---|
| barre di MultiCharts (`NQ_1min.csv`, `GC_recent.csv`...) | VPS (`PUT /barre/{nome}`) | datalake (`GET /barre`, `GET /barre/{nome}`) | l'ultima versione di ogni file |
| diario della sentinella | VPS (`POST /diario`) | Lab (`GET /diario?dopo=N`) | finché il Lab non l'ha preso, poi 30 giorni |
| `regole.json` | Lab (`PUT /regole`) | VPS (`GET /regole`, con l'ETag) | l'ultima versione |
| stato (età dell'ultima riga e dei file) | — | tutti e due (`GET /stato`) | — |

- **Due token**, `BRIDGE_TOKEN_VPS` e `BRIDGE_TOKEN_MAC` (almeno 32 caratteri, diversi: senza, non parte). Ognuno può
  solo la sua parte: con il token del Mac non si caricano barre, con quello del VPS non si cambiano le regole. Solo
  `/health` è pubblico.
- **Le barre** arrivano compresse (gzip) con lo sha256 e la dimensione del CSV grezzo (`X-Sha256`, `X-Byte`); l'ETag è
  quello sha. Un caricamento interrotto non tocca la versione di prima (si scrive a parte e si rinomina alla fine).
  Nomi ammessi: `SIMBOLO_1min.csv` e `SIMBOLO_recent.csv`.
- **Il diario**: una riga è (file, numero di riga, testo), e la stessa riga mandata due volte resta una. Il Lab chiede
  le righe dopo l'ultima che ha (`dopo=N`), e così conferma di avere tutto fino a N: si cancellano solo righe
  confermate e più vecchie di `BRIDGE_GIORNI` (30). Una riga che il Lab non ha preso non sparisce mai. Il database
  ha un nome (`archivio`, in `/stato` e in ogni risposta di `/diario`): se il volume si perde e i `seq` ripartono da
  1, il Lab vede il nome nuovo e riprende da capo.
- I dati stanno in `BRIDGE_DATA` (`/data`, il volume): i file delle barre e un SQLite per diario e stato.

## Prove

`uv run pytest`: chi può cosa, i nomi, un caricamento interrotto, l'ETag, il diario idempotente, la pulizia. Il giro
intero con la sentinella e il Lab veri è in `backtest-engine/lab/tests/test_sentinella.py`.

In locale: `BRIDGE_TOKEN_VPS=... BRIDGE_TOKEN_MAC=... BRIDGE_DATA=/tmp/bridge uv run uvicorn bridge:app --port 8090`.

## Su Railway

1. Il repo `live-sentinel` su GitHub (privato); su Railway un servizio nuovo dal repo, **Root Directory** `bridge`
   (usa `Dockerfile` e `railway.json`: healthcheck su `/health`, una sola replica).
2. Un **volume** montato su `/data`.
3. Variables: `BRIDGE_TOKEN_VPS`, `BRIDGE_TOKEN_MAC` (`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`,
   due diversi); facoltativa `BRIDGE_GIORNI`.
4. Un dominio pubblico (Settings → Networking → Generate Domain): è `BRIDGE_URL`.
5. Sul VPS, nel `.env` della sentinella: `BRIDGE_URL` e `BRIDGE_TOKEN` = il token del VPS. Sul Mac, in
   `mario-desk/locale/.env`: `BRIDGE_URL` e `BRIDGE_TOKEN_MAC`, poi `docker compose up -d lab datalake`.
