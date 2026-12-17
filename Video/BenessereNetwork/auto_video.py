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

PASSO 2 - video (ogni comando si ferma da solo se un controllo non passa)
  python auto_video.py data                         prima data libera di martedi' o venerdi' (dalla settimana in corso)
  python auto_video.py prepara PROGETTO             voci, sottotitoli, controllo 0,3 s, clip e foglio delle clip da guardare
  python auto_video.py clip PROGETTO [--scarta vID ...]   rifa' le clip senza quelle sbagliate
  python auto_video.py monta PROGETTO               montaggio, controllo tecnico, testi
  python auto_video.py carica PROGETTO --uscita AAAA-MM-GG [--prova]
      Carica NON IN ELENCO, mette subito il primo commento, aggiorna CALENDARIO.md. Con --prova controlla soltanto.
  python auto_video.py pubblica [--prova]           rende pubblici i video non in elenco arrivati al giorno e all'ora di uscita
      (YouTube programma da solo soltanto i video privati: per quelli non in elenco serve questo comando)
"""
import argparse, hashlib, json, os, re, subprocess, sys, tarfile, tempfile, zipfile
from datetime import date, datetime, time, timedelta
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


# ---------------------------------------------------------------- video

def chiavi():
    from dotenv import load_dotenv
    load_dotenv(BASE / ".secrets" / ".env")


def lancia(script, *arg):
    print(f"== {script} {' '.join(arg)}", flush=True)
    r = subprocess.run([sys.executable, str(BASE / script), *arg], cwd=BASE,
                       env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        raise SystemExit(f"FERMO: {script} {' '.join(arg)} non e' passato.")


def programmati():
    """{data di uscita: cartella} dei video caricati da qui (youtube.json con "uscita")."""
    out = {}
    for f in (BASE / "progetti").glob("*/youtube.json"):
        u = json.loads(f.read_text(encoding="utf-8")).get("uscita")
        if u:
            out[datetime.fromisoformat(u).astimezone(ROMA).date()] = f.parent.name
    return out


def data_libera(oggi):
    occupate, g = programmati(), oggi + timedelta(days=1)
    while g.weekday() not in (1, 4) or g in occupate:
        g += timedelta(days=1)
    return g


def prepara(nome):
    prj = BASE / "progetti" / nome
    if not list((prj / "lavoro" / "voce").glob("[0-9][0-9][0-9].wav")):
        lancia("srt_da_voce.py", "allinea", nome, "--taglia-voce")
    lancia("allinea_voce.py", nome)
    lancia("controllo_srt.py", nome)
    (prj / "lavoro" / "srt_ok.txt").write_text(impronta(prj / "sottotitoli.srt"))
    chiavi()
    clip(nome)
    return {"foglio": str(foglio_clip(prj)), "poi": "guarda il foglio, cambia le clip sbagliate, fai la miniatura, poi monta"}


def clip(nome, scarta=()):
    """Sceglie le clip. Quelle scartate (marchi, alcol, fuori tema) valgono per tutti i video: esclusi_comuni.json."""
    comuni, loc = BASE / "esclusi_comuni.json", BASE / "progetti" / nome / "lavoro" / "esclusi.json"
    via = set(scarta) | (set(json.loads(comuni.read_text())) if comuni.exists() else set())
    comuni.write_text(json.dumps(sorted(via)))
    loc.write_text(json.dumps(sorted(via | (set(json.loads(loc.read_text())) if loc.exists() else set()))))
    chiavi()
    lancia("montaggio.py", "visual", nome)
    return foglio_clip(BASE / "progetti" / nome)


def foglio_clip(prj):
    """Due fotogrammi per clip (inizio e fine del pezzo usato): marchi, scritte, alcol e medicinali si vedono qui."""
    from PIL import Image, ImageDraw
    T = [s for s in json.loads((prj / "lavoro" / "timeline.json").read_text(encoding="utf-8")) if s["tipo"] != "cartello"]
    W = Image.new("RGB", (4 * 480, ((len(T) + 3) // 4) * 152))
    with tempfile.TemporaryDirectory() as tmp:
        for i, s in enumerate(T):
            for j, t in enumerate((0.2, max(0.3, s.get("durata", 3) - 0.2)) if s["tipo"] == "video" else (0, 0)):
                o = Path(tmp) / f"{i}_{j}.jpg"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", str(prj / s["file"]), "-frames:v", "1",
                                "-vf", "scale=240:135", str(o)])
                if o.exists():
                    W.paste(Image.open(o), (i % 4 * 480 + j * 240, i // 4 * 152))
            ImageDraw.Draw(W).text((i % 4 * 480 + 4, i // 4 * 152 + 137), f"frase {s['frase']}  {s['id']}", fill="white")
    W.save(prj / "lavoro" / "foglio_clip.jpg")
    return prj / "lavoro" / "foglio_clip.jpg"


def monta(nome):
    chiavi()
    for passo in ("monta", "controllo", "testi"):
        lancia("montaggio.py", passo, nome)
    return {"provini": str(BASE / "progetti" / nome / "lavoro" / "controllo"), "poi": "guarda i provini, poi carica"}


def carica(nome, uscita, prova):
    prj = BASE / "progetti" / nome
    quando = datetime.combine(uscita, ORA_USCITA, ROMA)
    ok, video = prj / "lavoro" / "srt_ok.txt", prj / "video.mp4"
    no = []
    if (prj / "youtube.json").exists():
        no.append("gia' caricato")
    if uscita < datetime.now(ROMA).date():
        no.append("la data di uscita e' passata")
    if uscita in programmati():
        no.append(f"in quella data esce gia' {programmati()[uscita]}")
    if not ok.exists() or ok.read_text() != impronta(prj / "sottotitoli.srt"):
        no.append("sottotitoli non approvati")
    for f in ("video.mp4", "miniatura.jpg", "titolo-descrizione-tag.txt", "primo-commento.txt"):
        if not (prj / f).exists():
            no.append(f"manca {f}")
    if video.exists():
        for f in ("sottotitoli.srt", "copione.txt"):
            if (prj / f).stat().st_mtime > video.stat().st_mtime:
                no.append(f"{f} e' cambiato dopo il montaggio")
    righe = (BASE / "CALENDARIO.md").read_text(encoding="utf-8").split("\n")
    if not any(f"| {nome} |" in r for r in righe):
        no.append("manca la riga in CALENDARIO.md")
    if no:
        raise SystemExit("FERMO, non carico: " + "; ".join(no))
    if prova:
        return {"prova": True, "caricherei": nome, "uscita": quando.isoformat()}
    chiavi()
    lancia("carica_youtube.py", nome, "--privacy", "unlisted")
    y = json.loads((prj / "youtube.json").read_text(encoding="utf-8"))
    y["uscita"] = quando.isoformat()
    scrivi_yt(prj, y)
    import carica_youtube as C
    C.commenta(prj, (prj / "primo-commento.txt").read_text(encoding="utf-8").strip())
    y["primo_commento"] = datetime.now(ROMA).isoformat(timespec="minutes")
    scrivi_yt(prj, y)
    p = BASE / "CALENDARIO.md"
    testo = p.read_bytes().decode("utf-8")
    for r in testo.splitlines():
        if f"| {nome} |" in r:
            celle = r.rstrip().rstrip("|").split("|")
            celle[-1] = f" programmato {uscita:%d/%m/%Y}, YouTube {y['id']} "
            testo = testo.replace(r, "|".join(celle) + "|")
    p.write_bytes(testo.encode("utf-8"))
    return y


def scrivi_yt(prj, y):
    (prj / "youtube.json").write_text(json.dumps(y, indent=1), encoding="utf-8")


def pubblica(prova):
    import requests
    chiavi()
    import carica_youtube as C
    url, esiti = "https://www.googleapis.com/youtube/v3/videos", []
    for giorno, nome in sorted(programmati().items()):
        prj = BASE / "progetti" / nome
        y = json.loads((prj / "youtube.json").read_text(encoding="utf-8"))
        if y.get("pubblico") or datetime.fromisoformat(y["uscita"]) > datetime.now(ROMA):
            continue
        if prova:
            esiti.append({"video": nome, "esito": "lo renderei pubblico"})
            continue
        h = {"Authorization": f"Bearer {C.token()}"}
        r = requests.put(url, params={"part": "status"}, headers=h, timeout=60, json={"id": y["id"], "status": {
            "privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True,
            "embeddable": True, "publicStatsViewable": True, "license": "youtube"}})
        if not r.ok or r.json()["status"]["privacyStatus"] != "public":
            raise SystemExit(f"FERMO: {nome} non e' diventato pubblico ({r.status_code}): {r.text[:300]}")
        y.update(privacy="public", pubblico=datetime.now(ROMA).isoformat(timespec="minutes"))
        scrivi_yt(prj, y)
        esiti.append({"video": nome, "esito": "pubblico", "url": y["url"]})
    return {"pubblicati": esiti}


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
    sub.add_parser("data")
    for c in ("prepara", "monta"):
        sub.add_parser(c).add_argument("progetto")
    c = sub.add_parser("clip")
    c.add_argument("progetto")
    c.add_argument("--scarta", nargs="*", default=[])
    c = sub.add_parser("carica")
    c.add_argument("progetto")
    c.add_argument("--uscita", required=True, type=date.fromisoformat)
    c.add_argument("--prova", action="store_true")
    sub.add_parser("pubblica").add_argument("--prova", action="store_true")
    a = ap.parse_args()
    if a.comando == "data":
        esito = {"data_libera": data_libera(datetime.now(ROMA).date()).isoformat()}
    elif a.comando == "prepara":
        esito = prepara(a.progetto)
    elif a.comando == "clip":
        esito = {"foglio": str(clip(a.progetto, a.scarta))}
    elif a.comando == "monta":
        esito = monta(a.progetto)
    elif a.comando == "carica":
        esito = carica(a.progetto, a.uscita, a.prova)
    elif a.comando == "pubblica":
        esito = pubblica(a.prova)
    elif a.comando == "scegli":
        adesso = (datetime.combine(date.fromisoformat(a.oggi), time(8, 23), ROMA) if a.oggi else datetime.now(ROMA))
        esito = scegli(json.loads(Path(a.mail).read_text(encoding="utf-8")), adesso)
    else:
        esito = importa(a.file, a.nome)
    print(json.dumps(esito, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
