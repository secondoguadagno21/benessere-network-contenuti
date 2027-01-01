# Calendario video Benessere Network (approvato da David il 22/11/2026)

> **PROGETTO IN PAUSA dal 01/01/2027 (decisione di David).** Nessuna routine deve creare, caricare o programmare
> nuovi video o Short di questo canale finche' David non toglie questo avviso. I video gia' pubblicati restano online.

Due video a settimana, MARTEDI e VENERDI, uscita su YouTube alle 9:00 (Europe/Rome) e post Facebook alla stessa ora.
Linea: il catalogo dello shop abbinato al bisogno del periodo. Stile MIX (STILE-MIX.md). Colostro escluso.

## Flusso (regola di David, importanza massima: audio e sottotitoli allineati)
1. Copione + voce: `montaggio.py audio PROGETTO` -> `PROGETTO/audio_per_srt_<progetto>.mp3` (sola voce, tempi del montaggio).
2. L'audio va a David, che rimanda l'SRT. Le pause (`pause_extra`) e il testo NON si cambiano piu' dopo l'audio.
3. Con l'SRT: `sottotitoli.srt` nel progetto, `"sottotitoli_srt": "sottotitoli.srt", "srt_base": "voce"` in progetto.json,
   immagini IA (Canva), `montaggio.py tutto`, controllo provini, miniatura Canva, caricamento programmato alle 9:00
   (`carica_youtube.py PROGETTO --pubblica-alle AAAA-MM-GGT09:00:00+01:00`), sottotitoli CC (stesso SRT),
   post Facebook (Metricool) alla stessa ora, primo commento YouTube dopo l'uscita.

Stati: `da fare` -> `audio pronto` (attesa SRT) -> `SRT ricevuto` -> `programmato` -> `pubblicato`.

| Uscita | Cartella progetto | Tema (bisogno) | Prodotto protagonista | Stato |
|---|---|---|---|---|
| mar 25/11 | 2026-11-25_pelle-secca-inverno | Pelle secca e spenta col freddo | Cofanetto Latte di Cammella e Oro | pubblicato 18/12/2026, YouTube Jx75g2cSDwE |
| ven 28/11 | 2026-11-28_mani-screpolate-aloe-sos | Mani screpolate, pronto soccorso della pelle | Cofanetto Aloe Vera SOS | pubblicato 27/12/2026 ore 9 (non in elenco dal 23/12, nella scheda prodotto 4856, post Facebook del 21/12), YouTube v2ancWa00V8 |
| mar 02/12 | 2026-12-02_energia-dicembre | Arrivare a dicembre senza energie | Vitality Complete Kit | pubblicato 23/12/2026 ore 9:00, YouTube k89niaoO_6w (video nella scheda prodotto 4825; post Facebook gia' uscito il 22/12) |
| ven 05/12 | 2026-12-05_regali-benessere-40-euro | Regali di benessere sotto i 40 euro | Queen Peach / Cofanetto Aloe SOS | da ricollocare (22/12/2026) |
| mar 09/12 | 2026-12-09_quanti-caffe-dicembre | "Quanti caffe' bevi a dicembre?" | Caffe' al Ganoderma | NON SI PUBBLICA (decisione di David del 26/12/2026). YouTube MYIPwjhDUDA resta non in elenco (nella scheda prodotto 6195 e nel post Facebook del 20/12) |
| ven 12/12 | 2026-12-12_regali-per-lui | Regali per lui | Linea Uomo Aloe + profumi | pubblicato 17/12/2026, YouTube y8WgvSmoE-U |
| mar 16/12 | 2026-12-16_pancia-gonfia-cene | Pancia gonfia dopo cene e aperitivi | Enzimi e Paraprobiotici | sostituito dal 27/12 |
| ven 19/12 | 2026-12-19_abbuffate-natale | Le abbuffate di Natale senza perdere il controllo | Total Complete | programmato 19/12 ore 9:00, YouTube a5_HCid9rtw |
| mar 22/12 | 2026-12-22_shake-plus-prezzo | Shake Plus prezzo: quale versione conviene (articolo shop /shake-plus-prezzo/) | Shake Plus (450 g, 750 g, Low Carb, Low Sugar) | pubblicato 22/12/2026, YouTube 5BT-yDvrIno (incorporato nell'articolo shop 6976) |
| mar 23/12 | 2026-12-23_stress-feste | Stress da feste e notti corte | Olii essenziali | da ricollocare (22/12/2026) |
| mar 30/12 | 2026-12-30_rimettersi-in-sesto | Il giorno dopo: rimettersi in sesto | Detox Basic Aloe 98% | sostituito dal 26/12 e dal 02/01 |
| ven 02/01 | 2027-01-02_buoni-propositi | Buoni propositi che durano | Slim Start Pack | da ricollocare (22/12/2026) |
| mar 06/01 | 2027-01-06_detox-gennaio | Detox di gennaio fatto bene | Enjoy Detox | sostituito dal 07/01 |
| ven 09/01 | 2027-01-09_meno-carboidrati | Meno carboidrati senza soffrire | Low Carb Power | da ricollocare (22/12/2026) |
| mar 13/01 | 2027-01-13_ritorno-palestra | Si torna in palestra | Enjoy Detox Sport | da fare |
| ven 16/01 | 2027-01-16_blue-monday | Blue Monday: umore e motivazione | Pack Duo Energia | da fare |
| mar 20/01 | 2027-01-20_viso-freddo | Pelle del viso stressata dal freddo | Vipera Elixir | da fare |
| ven 23/01 | 2027-01-23_pausa-pranzo | Pausa pranzo veloce e sana | Sostituto di pasto | da fare |
| mar 27/01 | 2027-01-27_merenda-17 | Fame nervosa parte 2: la merenda delle 17 | GlyPoint Drops | anticipato all'11/01 |

## Programmazione feste (22/12/2026): fame nervosa, abbuffate, digestione, detox
Dettagli (gancio, scaletta, avvertenze, articolo): `PROGRAMMAZIONE BENESSERE NETWORK - feste 2026-2027.xlsx` nella cartella principale.

| Uscita | Cartella progetto | Tema (bisogno) | Prodotto protagonista | Stato |
|---|---|---|---|---|
| sab 26/12 | 2026-12-26_cosa-fare-dopo-un-abbuffata | Cosa fare dopo un'abbuffata: l'ERRORE del giorno dopo | Aloe Pesca | programmato 26/12 ore 9 (https://www.youtube.com/watch?v=yOsJ2X9ssTk) |
| dom 27/12 | 2026-12-27_pancia-gonfia-dopo-mangiato | Pancia gonfia dopo mangiato? Le 5 ABITUDINI che la gonfiano a tavola | Enzimi e Paraprobiotici | da fare, data da spostare: il 27/12 esce Mani screpolate |
| lun 28/12 | 2026-12-28_fame-nervosa-come-bloccarla | Fame nervosa a Natale: come BLOCCARLA con i dolci ancora in casa | GlyPoint Drops | programmato 28/12/2026 ore 9:00, YouTube YRDbJ8b3Zv0; primo commento da mettere dopo l'uscita |
| mar 29/12 | 2026-12-29_digestione-lenta | Digestione lenta e sonno dopo pranzo: 4 MOSSE per alzarti da tavola | Tea Dren Infuso Forte | da fare |
| mer 30/12 | 2026-12-30_cenone-di-capodanno-senza-esagerare | Cenone di Capodanno: come arrivare a mezzanotte SENZA scoppiare | Shake Plus | programmato 30/12/2026 ore 9:00, YouTube yV6IDA0OiDM; primo commento da mettere dopo l'uscita |
| sab 02/01 | 2027-01-02_detox-dopo-le-feste | Detox dopo le feste: cosa serve davvero e cosa è una BUFALA | Detox Basic (kit) | da fare |
| dom 03/01 | 2027-01-03_come-smettere-di-mangiare-dolci | Come smettere di mangiare dolci dopo le feste (SENZA eliminarli) | GlyPoint Drops | da fare |
| lun 04/01 | 2027-01-04_come-sgonfiare-la-pancia-dopo-le-feste | Come sgonfiare la pancia dopo le feste: 5 GESTI da fare ogni giorno | Tea Dren Mix | da fare |
| mar 05/01 | 2027-01-05_fibre-alimentari | Fibre alimentari: il TREND del 2027 che costa pochissimo (scelto da David il 26/12 dall'analisi dei trend) | Superfibre | programmato mar 05/01/2027 ore 9:00, YouTube pOZq_RTeL_U; post Facebook programmato alle 9:05 (Metricool 486866038); il 05/01 alle 9:10 primo commento e video nella scheda Superfibre |
| gio 07/01 | 2027-01-07_dieta-dopo-le-feste | Dopo l'Epifania: la settimana per RIPARTIRE, giorno per giorno | Enjoy Detox (kit) | da fare |
| sab 09/01 | 2027-01-09_depurare-il-fegato | Depurare il fegato in 3 giorni? Ecco la VERITÀ | Olèo Active | da fare |
| lun 11/01 | 2027-01-11_fame-nervosa-cosa-mangiare | Fame nervosa alle 17: la MERENDA che ti salva la cena | GlyPoint Drops | da fare |

## Regole del copione (dal video GlyPoint del 22/11, approvato)
- Gancio che incuriosisce senza svelare la soluzione; la keyword detta entro i primi 7 secondi.
- Tono umano da networker: consulente, mai venditore. Prodotto come "spalla in piu'", con composizione e modo d'uso
  dalla scheda dello shop; claim solo se autorizzati (Reg. UE 432/2012), avvertenze e invito al medico/dermatologo.
- Grafiche con emoji dove aiutano l'attenzione (❄️ 🔥 ✨ 👇 ✅ ...): TITOLO, PAROLA, ELENCO, NUMERO, BARRATO.
- Chiusura: WhatsApp, poi "Nel primo commento trovi i link: cliente per riceverlo a casa, incaricato se ti piacerebbe
  farlo conoscere e costruirti un'attivita' tutta tua" (mai promesse di guadagno), iscrizione + domanda per i commenti.
- Link: cliente https://etnawellness.com/register?sponsor=159231&tipo=cliente
  incaricato https://etnawellness.com/register?sponsor=6935367&tipo=incaricato
  WhatsApp +39 353 492 5348 https://wa.me/393534925348
