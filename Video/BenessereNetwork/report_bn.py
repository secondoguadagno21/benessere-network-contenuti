#!/usr/bin/env python3
"""Report Excel dei video BN. I dati stanno in report/dati.json, questo script li scrive in REPORT_VIDEO_BN.xlsx.
Uso:  python report_bn.py                                     rifa' l'Excel dai dati
      python report_bn.py log "azione" "esito" ["dettaglio"]   aggiunge una riga al Log e rifa' l'Excel"""
import json, sys
from datetime import datetime
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

DIR = Path(__file__).resolve().parent / "report"
DATI, XLSX = DIR / "dati.json", DIR / "REPORT_VIDEO_BN.xlsx"
COL_VIDEO = ["Argomento", "Cartella", "Titolo", "Prodotto", "Uscita originale", "Nuova uscita",
             "Mail di riferimento (data)", "Doppioni", "Copione", "SRT", "Montaggio", "YouTube (ID e link)",
             "Stato YouTube", "Primo commento", "Facebook", "Articolo Airtable (stato)",
             "Articolo pubblicato (link)", "Esito", "Cosa manca", "Note"]
COL_MAIL = ["Data", "Oggetto", "Uscita originale", "Cartella", "Prodotto", "Allegati", "Avvisi nella mail",
            "Etichetta applicata", "Esito"]
COL_LOG = ["Data/ora", "Azione", "Esito", "Dettaglio errore"]
COLORI = {"FATTO": "C6EFCE", "IN CORSO": "FFEB9C", "BLOCCATO": "FFC7CE", "DA FARE": "EDEDED"}


def foglio(wb, nome, colonne, righe, larghe=()):
    ws = wb.create_sheet(nome)
    ws.append(colonne)
    for r in righe:
        ws.append([r.get(c, "") for c in colonne])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0F3D3E")
    for i, c in enumerate(colonne, 1):
        ws.column_dimensions[get_column_letter(i)].width = 48 if c in larghe else 22
    for riga in ws.iter_rows():
        for c in riga:
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if c.row > 1 and colonne[c.column - 1] == "Esito":
                for k, v in COLORI.items():
                    if str(c.value).upper().startswith(k):
                        c.fill = PatternFill("solid", fgColor=v)
    ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions


def scrivi():
    d = json.loads(DATI.read_text(encoding="utf-8"))
    wb = Workbook()
    ws = wb.active
    ws.title = "Riepilogo"
    ws.append(["REPORT VIDEO BENESSERE NETWORK"])
    ws.append(["Ultimo aggiornamento", datetime.now().strftime("%d/%m/%Y %H:%M")])
    ws.append([])
    ws.append(["COSA SERVE DA DAVID"])
    for x in d["serve_da_david"] or ["Niente"]:
        ws.append(["•", x])
    rosse = range(4, ws.max_row + 1)
    ws.append([])
    v = d["video"]
    for k, n in [("Mail trovate", len(d["mail"])), ("Argomenti", len(v)),
                 ("Montati", sum(x["Montaggio"].startswith("FATTO") for x in v)),
                 ("Programmati", sum(x["Stato YouTube"] == "programmato" for x in v)),
                 ("Bloccati", sum(x["Esito"].startswith("BLOCCATO") for x in v))]:
        ws.append([k, n])
    for r in ws.iter_rows():
        for c in r:
            c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="left")
    for r in rosse:
        for c in ws[r]:
            c.font = Font(bold=True, color="C00000")
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 30, 110
    foglio(wb, "Video", COL_VIDEO, v, {"Titolo", "Cosa manca", "Note"})
    foglio(wb, "Mail", COL_MAIL, d["mail"], {"Oggetto", "Allegati", "Avvisi nella mail"})
    foglio(wb, "Log", COL_LOG, d["log"], {"Azione", "Dettaglio errore"})
    wb.save(XLSX)
    print(XLSX)


if __name__ == "__main__":
    if sys.argv[1:2] == ["log"]:
        d = json.loads(DATI.read_text(encoding="utf-8"))
        d["log"].append(dict(zip(COL_LOG, [datetime.now().strftime("%d/%m/%Y %H:%M")] + (sys.argv[2:] + [""])[:3])))
        DATI.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    scrivi()
