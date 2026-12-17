#!/usr/bin/env python3
"""
Dalla mail "Audio pronto per l'SRT" al video programmato. Riusa montaggio.py, srt_da_voce.py e carica_youtube.py.

La posta la legge e la etichetta Claude col connettore Gmail (nessun token Gmail sul PC):
questo script decide COSA fare e mette i file al loro posto.

PASSO 1 - posta
  python auto_video.py scegli MAIL.json [--oggi AAAA-MM-GG]
      MAIL.json = [{"id", "subject", "date"}]. Stampa in JSON: da_montare, superate, scadute, non_capite.
      Per la stessa uscita vale solo la mail piu' recente; un'uscita gia' passata non si monta.
  python auto_video.py importa FILE [FILE...] --nome NOME_ALLEGATO [...]
      Mette gli allegati in progetti/<cartella>/ (cartella presa dal nome dell'mp3). Gli archivi .zip e
      .tar.gz vengono aperti. Un file gia' presente e diverso NON viene sovrascritto: lo script si ferma.
"""
import argparse, hashlib, json, re, sys, tarfile, tempfile, zipfile
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
ROMA = ZoneInfo("Europe/Rome")
ORA_USCITA = time(9, 0)
NOME_MP3 = re.compile(r"^audio_per_srt_(\d{4}-\d{2}-\d{2}_[a-z0-9-]+)\.mp3$")
AMMESSI = {".txt", ".json", ".mp3", ".wav", ".flac", ".jpg", ".jpeg", ".png", ".srt"}
MAX_BYTE = 200_000_000


# ---------------------------------------------------------------- scelta delle mail

def leggi_oggetto(oggetto, ricevuta):
    """-> (titolo, data di uscita) oppure None. L'anno non c'e' nell'oggetto: e' quello piu' vicino alla mail."""
    m = re.search(r"Audio pronto per l['’]SRT:\s*(.+?)\s*\(uscita (\d{1,2})/(\d{1,2})\)\s*$", oggetto)
    if not m:
        return None
    candidate = []
    for anno in (ricevuta.year - 1, ricevuta.year, ricevuta.year + 1):
        try:
            candidate.append(date(anno, int(m[3]), int(m[2])))
        except ValueError:
            pass
    if not candidate:
        return None
    return m[1], min(candidate, key=lambda d: abs((d - ricevuta.date()).days))


def scegli(mail, adesso):
    esito = {"da_montare": [], "superate": [], "scadute": [], "non_capite": []}
    per_uscita = {}
    for x in mail:
        ricevuta = datetime.fromisoformat(x["date"].replace("Z", "+00:00")).astimezone(ROMA)
        letto = leggi_oggetto(x["subject"], ricevuta)
        if not letto:
            esito["non_capite"].append({"id": x["id"], "oggetto": x["subject"]})
            continue
        per_uscita.setdefault(letto[1], []).append(
            {"id": x["id"], "titolo": letto[0], "uscita": letto[1].isoformat(), "ricevuta": ricevuta.isoformat()})
    for uscita, gruppo in sorted(per_uscita.items()):
        gruppo.sort(key=lambda v: datetime.fromisoformat(v["ricevuta"]), reverse=True)
        passata = datetime.combine(uscita, ORA_USCITA, ROMA) <= adesso
        esito["scadute" if passata else "da_montare"].append(gruppo[0])
        esito["superate"] += gruppo[1:]
    return esito


# ---------------------------------------------------------------- allegati

def impronta(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def apri_archivio(src, nome, dest, cartella):
    """Estrae solo i file del progetto, con percorsi controllati (niente '..', link o tipi strani)."""
    def percorso(n):
        parti = PurePosixPath(n.replace("\\", "/")).parts
        if cartella in parti:
            parti = parti[parti.index(cartella) + 1:]
        elif len(parti) > 1:
            return None
        if not parti or any(p in ("..", "/") or ":" in p for p in parti):
            return None
        if Path(parti[-1]).suffix.lower() not in AMMESSI:
            return None
        return Path(*parti)

    if nome.endswith(".zip"):
        with zipfile.ZipFile(src) as z:
            voci = [(i.filename, i.file_size, lambda i=i: z.read(i)) for i in z.infolist() if not i.is_dir()]
            _estrai(voci, percorso, dest)
    else:
        with tarfile.open(src) as t:
            voci = [(i.name, i.size, lambda i=i: t.extractfile(i).read()) for i in t.getmembers() if i.isfile()]
            _estrai(voci, percorso, dest)


def _estrai(voci, percorso, dest):
    if sum(v[1] for v in voci) > MAX_BYTE:
        raise SystemExit("Archivio troppo grande: non lo apro.")
    for nome, _, leggi in voci:
        rel = percorso(nome)
        if rel:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_bytes(leggi())


def importa(file, nomi):
    if len(file) != len(nomi):
        raise SystemExit("Serve un --nome per ogni file.")
    trovati = {m[1] for n in nomi if (m := NOME_MP3.match(n))}
    if len(trovati) != 1:
        raise SystemExit(f"Non capisco la cartella del progetto dagli allegati: {nomi}")
    cartella = trovati.pop()
    prj = BASE / "progetti" / cartella
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for f, nome in zip(file, nomi):
            if nome.endswith((".zip", ".tar.gz", ".tgz")):
                apri_archivio(f, nome, tmp, cartella)
        for f, nome in zip(file, nomi):   # gli allegati sciolti valgono piu' di quelli nell'archivio
            if Path(nome).name == nome and Path(nome).suffix.lower() in AMMESSI:
                (tmp / nome).write_bytes(Path(f).read_bytes())
        nuovi = [p.relative_to(tmp) for p in sorted(tmp.rglob("*")) if p.is_file()]
        diversi = [str(r) for r in nuovi if (prj / r).exists() and impronta(prj / r) != impronta(tmp / r)]
        if diversi:
            raise SystemExit(f"FERMO: in {prj.name} ci sono gia' file diversi, non li sovrascrivo: {', '.join(diversi)}")
        for r in nuovi:
            (prj / r).parent.mkdir(parents=True, exist_ok=True)
            (prj / r).write_bytes((tmp / r).read_bytes())
    mancano = [n for n in ("copione.txt", "progetto.json", "primo-commento.txt") if not (prj / n).exists()]
    return {"cartella": cartella, "file": [r.as_posix() for r in nuovi], "da_ricostruire": mancano}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="comando", required=True)
    s = sub.add_parser("scegli")
    s.add_argument("mail")
    s.add_argument("--oggi", help="solo per prove: AAAA-MM-GG")
    i = sub.add_parser("importa")
    i.add_argument("file", nargs="+")
    i.add_argument("--nome", nargs="+", required=True)
    a = ap.parse_args()
    if a.comando == "scegli":
        adesso = (datetime.combine(date.fromisoformat(a.oggi), time(8, 23), ROMA) if a.oggi else datetime.now(ROMA))
        esito = scegli(json.loads(Path(a.mail).read_text(encoding="utf-8")), adesso)
    else:
        esito = importa(a.file, a.nome)
    print(json.dumps(esito, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
