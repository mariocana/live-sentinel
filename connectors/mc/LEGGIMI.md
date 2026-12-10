# MultiCharts: `live_monitoring.txt`

L'indicatore che scrive i file del contratto v2 (`../README.md`) dal MultiCharts del VPS: la riga ogni 5 secondi e,
subito, quella di un cambio di posizione. **Prima di installarlo aggiorna la sentinella**: quella vecchia legge
solo la v1 e scarterebbe tutte le righe.

**Installazione:** PowerLanguage Editor → New Indicator `live_monitoring` → incolla → Compile. Su un grafico
qualsiasi in tempo reale (MNQ 1 minuto va bene), Format Study → Properties → *Update on every tick* acceso. Input
`Cartella` = la cartella d'ingresso della sentinella più `mc\` (con la barra finale).

**Da verificare sul VPS al primo avvio (`Prova = true`, finestra Output):** le funzioni dei conti di PowerLanguage
(`GetNumAccounts`, `GetAccount`, `GetRTAccountEquity`, `GetRTUnrealizedPL`, `GetNumPositions`, `GetPositionSymbol`,
`GetPositionQuantity`, `GetPositionAveragePrice`, `GetPositionOpenPL`) sono documentate dal forum e dalla wiki di
MultiCharts, non da un manuale per l'ultima versione. Controlla che:
1. escano tutti i conti Rithmic (l'indice di `GetAccount` può partire da 0 o da 1: l'indicatore li prova tutti);
2. `equity` sia il saldo del conto più gli aperti, come nella dashboard della prop (con i conti Rithmic dei
   sottoconti il nome del conto va scritto esattamente come lo mostra MultiCharts);
3. le posizioni abbiano il segno giusto (short negativo);
4. a un cambio di posizione esca subito una riga con `"motivo":"posizione"` (e non a ogni tick: se escono righe
   "posizione" di continuo senza fill, la chiave cambia da sola, ed è da correggere qui);
5. l'ora `ts` sia nel fuso di `fuso_connettori` della sentinella (di solito Chicago: il fuso del VPS): se il VPS è
   in un altro fuso, la sentinella manda l'avviso `orologio` e i fill non si attribuiscono.

Secondo il forum alcune funzioni rispondono solo con l'automazione accesa su quel conto: se un conto esce con
`equity` 0, è quello. Se qualcosa non torna, si corregge qui: la sentinella non cambia.
