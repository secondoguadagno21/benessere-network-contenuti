#!/usr/bin/env python3
"""
Benessere Network - montaggio automatico video YouTube da copione.

Uso (dalla cartella Video/BenessereNetwork):
  python montaggio.py voci  PROGETTO          -> 3 campioni voce da 10 s in PROGETTO/voci_campioni/
  python montaggio.py scegli-voce NOME        -> salva la voce in config.json per i video successivi
  python montaggio.py tutto PROGETTO          -> voce + visual + montaggio + controllo + miniatura + testi
  python montaggio.py voce|visual|monta|controllo|miniatura|testi PROGETTO   -> singoli passaggi
  python montaggio.py escludi PROGETTO ID [ID...]  -> scarta clip/foto Pexels e rifai visual+monta
  python montaggio.py ia PROGETTO             -> stile mix: elenco delle immagini IA da generare (immagini/ia_N.jpg)
  python montaggio.py audio PROGETTO          -> voce + audio_per_srt_*.mp3 (sola voce, tempi del montaggio) per l'SRT

Stile "mix" ("stile": "mix" in progetto.json): clip, foto, immagini IA e cartelli animati con effetti sonori.
Nel copione, dopo le parole chiave Pexels, ogni frase puo' avere grafiche separate da "||":
  IA: descrizione dell'immagine | TITOLO: testo gigante | NUMERO: +200 | didascalia
  ELENCO: titolo | voce 1; voce 2; voce 3 | BARRATO: frase negata | frase vera | PAROLA: parola gigante
Ogni sezione dopo il gancio (tranne la chiamata finale) si apre con il cartello del capitolo.

PROGETTO e' una cartella in progetti/ con dentro copione.txt e progetto.json.
Ogni passaggio usa la cache in PROGETTO/lavoro/: rilanciare e' sicuro e veloce.
Le chiavi si leggono da .env (o dalle variabili d'ambiente): PEXELS_API_KEY, GEMINI_API_KEY.
"""
import base64, json, math, os, re, shutil, subprocess, sys, time, zlib
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).resolve().parent
ASSETS = BASE / "assets"
FONT_DIR = ASSETS / "font"
FONT_BOLD = FONT_DIR / "Poppins-Bold.ttf"
FONT_XBOLD = FONT_DIR / "Poppins-ExtraBold.ttf"
CONFIG = BASE / "config.json"
FAKE = os.environ.get("BN_FAKE") == "1"   # collaudo senza chiavi: voce e immagini finte

W, H, FPS = 1920, 1080, 30
VERDE, MENTA, BIANCO, SCURO = "#34925a", "#daf5d5", "#fafafa", "#0f2a19"

try:
    from dotenv import load_dotenv
    load_dotenv(BASE / ".env")
except ImportError:
    pass


# ---------------------------------------------------------------- utilita'

def cfg():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def save_cfg(c):
    CONFIG.write_text(json.dumps(c, indent=2, ensure_ascii=False), encoding="utf-8")


def run(cmd, quiet=True):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        raise SystemExit(f"Comando fallito: {cmd[0]} ...")
    return r


def ff(*args):
    if "-filter_complex_script" in args and ffmpeg_versione() >= 8:   # opzione tolta nelle versioni nuove
        args = ["-/filter_complex" if a == "-filter_complex_script" else a for a in args]
    return run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args])


def ffmpeg_versione():
    m = re.search(r"version n?(\d+)", run(["ffmpeg", "-version"]).stdout)
    return int(m.group(1)) if m else 0


def durata(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    return float(r.stdout.strip())


def key(name):
    v = ""
    segreti = BASE / ".secrets" / ".env"   # chiavi di QUESTO canale: vengono prima di quelle generiche del PC
    if segreti.exists():
        from dotenv import dotenv_values
        v = (dotenv_values(segreti).get(name) or "").strip()
    v = v or os.environ.get(name, "").strip()
    if not v and not FAKE:
        raise SystemExit(f"Manca {name}: inseriscila nel file .env (vedi .env.example).")
    return v


def hexass(h, alpha="00"):
    h = h.lstrip("#")
    return f"&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def ts_ass(t):
    t = max(0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def ts_yt(t):
    t = int(round(t))
    return f"{t // 60}:{t % 60:02d}"


# ---------------------------------------------------------------- copione

def leggi_copione(prj):
    frasi, sezione = [], ""
    for line in (prj / "copione.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^---\s*(.+?)\s*---$", line.strip())
        if m:
            sezione = m.group(1).strip()
            continue
        m = re.match(r"^(\d+)\.\s*(.+?)\s*\|\|\s*(.+)$", line.strip())
        if m:
            # dopo il testo: "query pexels, ... || GRAFICA: ... || GRAFICA: ..." (le grafiche valgono nello stile mix)
            campi = [x.strip() for x in m.group(3).split("||")]
            frasi.append({"n": int(m.group(1)), "testo": m.group(2).strip(),
                          "query": [q.strip() for q in campi[0].split(",") if q.strip()],
                          "grafiche": [g for g in (leggi_grafica(x) for x in campi[1:]) if g],
                          "sezione": sezione})
    if not frasi:
        raise SystemExit("copione.txt: nessuna frase nel formato 'N. testo || parole chiave'.")
    for i, f in enumerate(frasi):
        f["fine_sezione"] = i == len(frasi) - 1 or frasi[i + 1]["sezione"] != f["sezione"]
    return frasi


TIPI_GRAFICA = ("IA", "TITOLO", "NUMERO", "ELENCO", "BARRATO", "PAROLA")
CARTELLI = ("TITOLO", "NUMERO", "ELENCO", "BARRATO")   # grafiche a tutto schermo; IA e PAROLA no


def leggi_grafica(campo):
    """'TITOLO: LA LUCE E' IL TUO CAFFE'' -> {"tipo": "TITOLO", "testo": "..."} (anche tra [ ])."""
    m = re.match(r"^\[?\s*([A-Za-z]+)\s*:\s*(.+?)\s*\]?$", campo)
    if not m or m.group(1).upper() not in TIPI_GRAFICA:
        return None
    return {"tipo": m.group(1).upper(), "testo": m.group(2).strip()}


def progetto(prj):
    p = prj / "progetto.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def mix_attivo(prj):
    """Stile "mix" (clip + foto + immagini IA + cartelli animati): "stile": "mix" in progetto.json."""
    return progetto(prj).get("stile") == "mix"


def cfgp(prj):
    """config.json con le regole dello stile del progetto (blocco "mix" sopra le regole base)."""
    c = cfg()
    if mix_attivo(prj):
        c.update(c.get("mix", {}))
    return c


def lavoro(prj, *sub):
    d = prj / "lavoro"
    for s in sub:
        d = d / s
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- voce (Gemini TTS)

def tts_model():
    c = cfg()
    if c.get("tts_model"):
        return c["tts_model"]
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                     headers={"x-goog-api-key": key("GEMINI_API_KEY")}, timeout=30)
    r.raise_for_status()
    nomi = [m["name"].split("/")[-1] for m in r.json().get("models", [])
            if "tts" in m["name"] and "generateContent" in m.get("supportedGenerationMethods", [])]
    if not nomi:
        raise SystemExit("Nessun modello TTS disponibile per questa chiave Gemini.")
    nomi.sort(key=lambda n: (0 if "flash" in n else 1, n))  # flash = piano gratuito
    c["tts_model"] = nomi[0]
    save_cfg(c)
    print(f"Modello TTS: {nomi[0]}")
    return nomi[0]


def tts(testo, voce, out_wav):
    """Genera una frase con Gemini TTS, toglie i silenzi iniziali/finali, salva wav 48 kHz mono."""
    if out_wav.exists():
        return
    raw = out_wav.with_suffix(".pcm")
    if FAKE:
        sec = max(1.2, len(testo.split()) * 0.36)
        ff("-f", "lavfi", "-i", f"sine=frequency=220:duration={sec}", "-ar", "48000", "-ac", "1", out_wav)
        return
    c = cfg()
    # i modelli 2.5 seguono lo stile scritto a parole; i 3.x lo leggerebbero ad alta voce: vogliono tag [..]
    prompt = f"{c['tts_stile']}: {testo}" if "2.5" in tts_model() else f"{c['tts_tag']} {testo}"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voce}}}}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{tts_model()}:generateContent"
    for tentativo in range(8):
        r = requests.post(url, json=body, headers={"x-goog-api-key": key("GEMINI_API_KEY")}, timeout=180)
        if r.status_code == 200:
            break
        if r.status_code in (429, 500, 502, 503, 504):
            m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
            attesa = int(m.group(1)) + 2 if m else 20 * (tentativo + 1)
            if r.status_code == 429 and "PerDay" in r.text:
                (BASE / "ultimo_429.json").write_text(r.text)
                raise SystemExit("Quota giornaliera Gemini TTS esaurita: rilancia domani, "
                                 "le frasi gia' fatte restano in cache.")
            print(f"  Gemini {r.status_code}, riprovo tra {attesa}s...")
            time.sleep(attesa)
            continue
        raise SystemExit(f"Gemini TTS errore {r.status_code}: {r.text[:500]}")
    else:
        raise SystemExit("Gemini TTS non risponde, riprova piu' tardi.")
    parts = r.json()["candidates"][0]["content"]["parts"]
    data = next(p["inlineData"] for p in parts if "inlineData" in p)
    mime = data.get("mimeType", "")
    raw.write_bytes(base64.b64decode(data["data"]))
    trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
            "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse")
    m = re.search(r"rate=(\d+)", mime)
    # PCM grezzo (L16;rate=...) oppure file audio completo (es. audio/wav nei modelli piu' recenti)
    ingresso = ["-f", "s16le", "-ar", m.group(1), "-ac", "1"] if m or not mime.startswith("audio/") else []
    if ingresso and not m:
        ingresso[3] = "24000"
    ff(*ingresso, "-i", raw, "-af", trim, "-ar", "48000", "-ac", "1", out_wav)
    raw.unlink()


def cmd_voci(prj):
    frasi = leggi_copione(prj)
    campione = " ".join(f["testo"] for f in frasi[:3])
    out = prj / "voci_campioni"
    out.mkdir(exist_ok=True)
    for v in cfg()["voci_candidate"]:
        wav = out / f"{v}.wav"
        tts(campione, v, wav)
        ff("-i", wav, "-t", "10", "-af", "afade=t=out:st=9.3:d=0.7", "-b:a", "160k", out / f"{v}.mp3")
        wav.unlink()
        print(f"Campione pronto: {out / (v + '.mp3')}")


def gruppi_mancanti(frasi, d, c):
    """Frasi ancora senza voce, raggruppate (consecutive) per farle in una sola richiesta Gemini:
    la quota gratuita conta le richieste, non le frasi."""
    gruppi, g = [], []
    for f in frasi:
        if (d / f"{f['n']:03d}.wav").exists():
            if g:
                gruppi.append(g)
            g = []
            continue
        parole = sum(len(x["testo"].split()) for x in g) + len(f["testo"].split())
        if g and (len(g) >= c.get("tts_frasi_per_richiesta", 5) or parole > c.get("tts_parole_per_richiesta", 75)):
            gruppi.append(g)
            g = []
        g.append(f)
    if g:
        gruppi.append(g)
    return gruppi


def silenzi(wav, soglia="-40dB", minimo=0.12):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(wav), "-af", f"silencedetect=n={soglia}:d={minimo}",
                        "-f", "null", "-"], capture_output=True, text=True)
    ini = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    fin = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return list(zip(ini, fin))


def tts_gruppo(gruppo, voce, d):
    """Una richiesta per piu' frasi (una per riga), poi taglia l'audio nelle pause tra le frasi.
    Il taglio sceglie le pause piu' lunghe vicine al punto atteso (in base ai caratteri) e controlla che
    ogni pezzo abbia un ritmo di lettura plausibile; se qualcosa non torna ritenta, poi frase per frase."""
    testi = [f["testo"] for f in gruppo]
    tmp = d / f"gruppo_{gruppo[0]['n']:03d}.wav"
    for tentativo in range(2):
        tmp.unlink(missing_ok=True)
        tts("\n".join(testi), voce, tmp)
        tot = durata(tmp)
        sil = [(a, b) for a, b in silenzi(tmp) if a > 0.3 and b < tot - 0.3]
        pesi = [len(t) for t in testi]
        attesi = [tot * sum(pesi[:k + 1]) / sum(pesi) for k in range(len(testi) - 1)]
        tagli = scegli_tagli(sil, attesi, tot)
        if tagli:
            bordi = [0.0] + tagli + [tot]
            ritmi = [pesi[i] / max(0.1, bordi[i + 1] - bordi[i]) for i in range(len(testi))]
            medio = sum(pesi) / tot
            if all(0.6 * medio <= r <= 1.6 * medio for r in ritmi):
                trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
                        "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse")
                for i, f in enumerate(gruppo):
                    ff("-ss", f"{bordi[i]:.3f}", "-to", f"{bordi[i + 1]:.3f}", "-i", tmp, "-af", trim,
                       "-ar", "48000", "-ac", "1", d / f"{f['n']:03d}.wav")
                tmp.unlink()
                return True
        print(f"  pause non chiare nel gruppo, {'ritento' if tentativo == 0 else 'passo frase per frase'}...")
    tmp.unlink(missing_ok=True)
    return False


def scegli_tagli(sil, attesi, tot):
    """Programmazione dinamica: un silenzio per ogni confine, in ordine, premiando durata e vicinanza."""
    n, m = len(attesi), len(sil)
    if m < n:
        return None
    punteggio = lambda j, k: (sil[j][1] - sil[j][0]) - 0.15 * abs((sil[j][0] + sil[j][1]) / 2 - attesi[k])
    best = [[-1e9] * m for _ in range(n)]
    da = [[-1] * m for _ in range(n)]
    for j in range(m):
        best[0][j] = punteggio(j, 0)
    for k in range(1, n):
        top, arg = -1e9, -1
        for j in range(m):
            if j > 0 and best[k - 1][j - 1] > top:
                top, arg = best[k - 1][j - 1], j - 1
            if arg >= 0:
                best[k][j], da[k][j] = top + punteggio(j, k), arg
    j = max(range(m), key=lambda x: best[n - 1][x])
    if best[n - 1][j] <= -1e8:
        return None
    scelti = []
    for k in range(n - 1, -1, -1):
        scelti.append(j)
        j = da[k][j]
    return [(sil[x][0] + sil[x][1]) / 2 for x in reversed(scelti)]


def cmd_voce(prj):
    c = cfg()
    if not c.get("voce"):
        raise SystemExit("Nessuna voce scelta: lancia 'voci' e poi 'scegli-voce NOME'.")
    frasi = leggi_copione(prj)
    d = lavoro(prj, "voce")
    for g in gruppi_mancanti(frasi, d, c):
        nomi = ", ".join(str(f["n"]) for f in g)
        print(f"  voce frasi {nomi} (di {len(frasi)})")
        if len(g) > 1 and not FAKE and tts_gruppo(g, c["voce"], d):
            continue
        for f in g:
            tts(f["testo"], c["voce"], d / f"{f['n']:03d}.wav")
    for f in frasi:
        f["durata"] = round(durata(d / f"{f['n']:03d}.wav"), 3)
    (d / "durate.json").write_text(json.dumps({f["n"]: f["durata"] for f in frasi}, indent=1))
    tot = sum(f["durata"] for f in frasi)
    print(f"Voce pronta: {len(frasi)} frasi, {tot:.1f} s di parlato.")


def frasi_con_tempi(prj):
    frasi = leggi_copione(prj)
    dur = json.loads((lavoro(prj, "voce") / "durate.json").read_text())
    c, t = cfg(), 0.0
    extra = {int(k): v for k, v in progetto(prj).get("pause_extra", {}).items()}   # {"15": 2.0}: piu' tempo a schermo
    for f in frasi:
        f["durata"] = dur[str(f["n"])]
        f["pausa"] = (c["pausa_fine_sezione"] if f["fine_sezione"] else c["pausa_frase"]) + extra.get(f["n"], 0.0)
        f["inizio"] = t
        f["scena"] = f["durata"] + f["pausa"]
        t += f["scena"]
    return frasi


# ---------------------------------------------------------------- piano delle scene

def piano_inquadrature(f, gancio):
    """Divide la frase in inquadrature da 2-3 s (gancio) o 3-5 s (max 6), tagliando sulle pause."""
    c = cfg()
    L = f["scena"]
    ideale = c["durata_gancio"] if gancio else c["durata_ideale"]
    massimo = c["max_gancio"] if gancio else c["max_inquadratura"]
    n = max(1, math.ceil(L / ideale - 0.15))
    while L / n > massimo:
        n += 1
    if n == 1:
        return [L]
    testo = f["testo"]
    # punti di taglio candidati: punteggiatura (preferiti) e fine parola, in secondi
    punt = [(m.end() / len(testo) * f["durata"], 0) for m in re.finditer(r"[,.;:?!]", testo)]
    parole = [(m.start() / len(testo) * f["durata"], 1) for m in re.finditer(r"\s\S", testo)]
    tagli, prec = [], 0.0
    for k in range(1, n):
        target = L * k / n
        best = min(punt + parole, key=lambda p: abs(p[0] - target) + p[1] * 0.6)
        x = best[0] if abs(best[0] - target) < 0.9 else target
        x = min(max(x, prec + 1.4), L - 1.4 * (n - k))
        tagli.append(x)
        prec = x
    bordi = [0.0] + tagli + [L]
    pezzi = [round(b - a, 3) for a, b in zip(bordi, bordi[1:])]
    if max(pezzi) > massimo:  # sicurezza: torna a tagli uguali
        pezzi = [L / n] * n
    return pezzi


# ---------------------------------------------------------------- Pexels

VIETATE = {"logo", "brand", "text", "sign", "letter", "word", "words", "typography", "apple", "iphone",
           "macbook", "nike", "adidas", "coca", "starbucks", "mcdonald", "advert", "billboard",
           "neon", "quote", "banner", "label-logo", "screen-text", "green screen", "chroma", "subscribe",
           "pills", "pill", "medicine", "drugs", "beer", "wine", "alcohol", "cocktail", "cigarette"}


def pexels(prj, tipo, query):
    cache = lavoro(prj, "pexels") / f"{tipo}_{re.sub(r'[^a-z0-9]+', '_', query.lower())}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    if FAKE:
        risultati = [{"id": f"{tipo}-{zlib.crc32(query.encode()) % 10**6}-{i}", "fake": True, "duration": 12,
                      "user": {"name": "Demo", "url": ""}, "url": f"https://www.pexels.com/{query}/{i}",
                      "photographer": "Demo", "photographer_url": ""} for i in range(6)]
    else:
        url = ("https://api.pexels.com/videos/search" if tipo == "video" else "https://api.pexels.com/v1/search")
        r = requests.get(url, params={"query": query, "orientation": "landscape", "per_page": 30,
                                      "size": "medium", "locale": "en-US"},
                         headers={"Authorization": key("PEXELS_API_KEY")}, timeout=30)
        if r.status_code == 429:
            raise SystemExit("Limite orario Pexels raggiunto: riprova tra un'ora (la cache resta).")
        r.raise_for_status()
        risultati = r.json().get("videos" if tipo == "video" else "photos", [])
    cache.write_text(json.dumps(risultati))
    return risultati


def pulito(item):
    testo = (item.get("url", "") + " " + (item.get("alt") or "")).lower().replace("-", " ")
    return not any(re.search(rf"\b{re.escape(v)}\b", testo) for v in VIETATE)


def file_video(v):
    files = [f for f in v.get("video_files", []) if f.get("width") and f.get("height")
             and f["width"] > f["height"] and f["height"] >= 720 and f["width"] <= 2600]
    if not files:
        return None
    return min(files, key=lambda f: (abs(f["height"] - 1080), -f.get("fps", 0) or 0))


def scegli_asset(prj, queries, durata_min, usati, esclusi):
    """Prima video HD a velocita' naturale (rallentati al massimo del 20%), poi foto."""
    for q in queries:
        for v in pexels(prj, "video", q):
            vid = f"v{v['id']}"
            if vid in usati or vid in esclusi or not pulito(v):
                continue
            if v.get("duration", 0) * 1.2 < durata_min + 0.3:
                continue
            fv = {"link": None} if v.get("fake") else file_video(v)
            if not fv:
                continue
            return {"id": vid, "tipo": "video", "link": fv["link"], "durata_clip": v["duration"],
                    "autore": v["user"]["name"], "autore_url": v["user"]["url"], "pagina": v["url"],
                    "query": q, "fake": v.get("fake", False)}
    for q in queries:
        for p in pexels(prj, "foto", q):
            pid = f"f{p['id']}"
            if pid in usati or pid in esclusi or not pulito(p):
                continue
            link = None if p.get("fake") else p["src"]["original"] + "?auto=compress&cs=tinysrgb&w=3840"
            return {"id": pid, "tipo": "foto", "link": link, "autore": p["photographer"],
                    "autore_url": p["photographer_url"], "pagina": p["url"], "query": q,
                    "fake": p.get("fake", False)}
    return None


def scarica(prj, a):
    ext = ".mp4" if a["tipo"] == "video" else ".jpg"
    out = lavoro(prj, "media") / f"{a['id']}{ext}"
    if out.exists():
        return out
    if a.get("fake"):
        if a["tipo"] == "video":
            ff("-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=30:duration={a['durata_clip']}",
               "-c:v", "libx264", "-preset", "ultrafast", out)
        else:
            img = Image.new("RGB", (3000, 2000), (60 + zlib.crc32(a["id"].encode()) % 150, 120, 90))
            ImageDraw.Draw(img).text((100, 100), a["id"], fill="white")
            img.save(out)
        return out
    with requests.get(a["link"], stream=True, timeout=120) as r:
        r.raise_for_status()
        tmp = out.with_suffix(".part")
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
        tmp.rename(out)
    return out


# ---------------------------------------------------------------- stile mix: piano delle scene

def immagine_ia(prj, n):
    """Immagine IA della frase n (generata con Canva e salvata dalla sessione): immagini/ia_N.jpg|png|webp."""
    for ext in ("jpg", "jpeg", "png", "webp"):
        p = prj / "immagini" / f"ia_{n}.{ext}"
        if p.exists():
            return p
    return None


def capitoli_mix(frasi, p):
    """Sezioni che si aprono con il cartello di capitolo (tutte tranne il gancio e la chiamata finale).
    -> {sezione: {"numero": "01", "etichetta": "MOSSA 01", "titolo": "LA LUCE DEL MATTINO"}}"""
    titoli = p.get("capitoli", {})
    out, k = {}, 0
    for f in frasi:
        s = f["sezione"]
        if s in out or s == frasi[0]["sezione"] or re.search(r"CHIAMATA|FINALE|CONCLUSIONE|CTA", s, re.I):
            continue
        k += 1
        m = re.match(r"^\s*([A-Za-zÀ-ú' ]+?)\s*(\d+)\s*$", s)
        parola, num = (m.group(1).upper(), int(m.group(2))) if m else ("PARTE", k)
        titolo = re.sub(r"^\s*[A-Za-zÀ-ú]+\s*\d+\s*[:\-–]\s*", "", titoli.get(s, s)).strip()
        out[s] = {"numero": f"{num:02d}", "etichetta": f"{parola} {num:02d}", "titolo": titolo.upper()}
    return out


def dividi(L, gancio, c):
    """Divide L secondi di immagini in inquadrature uguali (2-3 s nel gancio, 3-5 s poi, mai oltre il massimo)."""
    ideale = c["durata_gancio"] if gancio else c["durata_ideale"]
    massimo = c["max_gancio"] if gancio else c["max_inquadratura"]
    n = max(1, math.ceil(L / ideale - 0.15))
    while L / n > massimo:
        n += 1
    return [L / n] * n


def piano_mix(prj, f, gancio, capitolo, c):
    """Segmenti di una frase nello stile mix: prima i cartelli (capitolo, titolo, numero, elenco, barrato),
    poi le immagini. La prima immagine e' l'immagine IA della frase, se c'e'; la PAROLA gigante va sopra."""
    L = f["scena"]
    graf = {g["tipo"]: g for g in f.get("grafiche", [])}
    cart = []
    if capitolo:
        cart.append({"tipo": "CAPITOLO", **capitolo, "durata": c["durata_capitolo"]})
    for tipo in ("TITOLO", "NUMERO", "BARRATO", "ELENCO"):
        if tipo in graf:
            d = c["durata_cartello"]
            if tipo == "ELENCO":   # l'elenco resta finche' la voce lo legge tutto
                d = max(3.5, min(c["max_elenco"], L - sum(x["durata"] for x in cart)))
            cart.append({**graf[tipo], "durata": d})
    tot = sum(x["durata"] for x in cart)
    # l'immagine IA (o la parola gigante) deve restare visibile: le tengo almeno 1,8 s se la frase lo permette
    serve = 1.8 if cart and ("IA" in graf or "PAROLA" in graf) and L - 1.8 >= 1.6 * len(cart) else 0.0
    if tot > L - serve:   # frase corta: i cartelli si dividono il tempo che resta
        for x in cart:
            x["durata"] = (L - serve) * x["durata"] / tot
        tot = L - serve
    resto = L - tot
    if cart and 0 < resto < 1.6:   # avanzo troppo corto per un'immagine: lo prende l'ultimo cartello
        cart[-1]["durata"] += resto
        resto = 0
    seg = [{"durata": x.pop("durata"), "cartello": x} for x in cart]
    if resto > 0:
        ia = immagine_ia(prj, f["n"]) if "IA" in graf else None
        if "IA" in graf and not ia:
            print(f"  ATTENZIONE frase {f['n']}: manca immagini/ia_{f['n']}.jpg, uso Pexels.")
        for j, d in enumerate(dividi(resto, gancio, c)):
            seg.append({"durata": d, "ia": ia if j == 0 else None,
                        "parola": graf["PAROLA"]["testo"] if j == 0 and "PAROLA" in graf else None})
    return seg


def cmd_ia(prj):
    """Elenco delle immagini IA richieste dal copione (riga "|| IA: descrizione"): la sessione le genera con
    Canva e le salva come immagini/ia_N.jpg (1920x1080) prima di lanciare visual/tutto."""
    voci = []
    for f in leggi_copione(prj):
        for g in f.get("grafiche", []):
            if g["tipo"] == "IA":
                ia = immagine_ia(prj, f["n"])
                voci.append({"frase": f["n"], "file": str(ia.relative_to(prj)) if ia else f"immagini/ia_{f['n']}.jpg",
                             "presente": bool(ia), "descrizione": g["testo"]})
    print(json.dumps(voci, ensure_ascii=False, indent=1))
    mancano = sum(1 for v in voci if not v["presente"])
    print(f"Immagini IA: {len(voci)} richieste, {mancano} da generare.")


def cmd_visual(prj):
    frasi = frasi_con_tempi(prj)
    esclusi = set(json.loads((lavoro(prj) / "esclusi.json").read_text())) \
        if (lavoro(prj) / "esclusi.json").exists() else set()
    prima_sezione = frasi[0]["sezione"]
    c = cfgp(prj)
    mix = mix_attivo(prj)
    capitoli = capitoli_mix(frasi, progetto(prj)) if mix else {}
    aperti = set()
    usati, timeline = set(), []
    for f in frasi:
        gancio = f["sezione"] == prima_sezione
        if mix:
            cap = capitoli.get(f["sezione"]) if f["sezione"] not in aperti else None
            aperti.add(f["sezione"])
            segmenti = piano_mix(prj, f, gancio, cap, c)
        else:
            segmenti = [{"durata": L} for L in piano_inquadrature(f, gancio)]
        pezzi = [s["durata"] for s in segmenti]
        t = f["inizio"]
        for j, L in enumerate(pezzi):
            sg = segmenti[j]
            if sg.get("cartello"):
                g = sg["cartello"]
                timeline.append({"id": f"c{f['n']}_{j}", "tipo": "cartello", "grafica": g, "frase": f["n"],
                                 "inizio": round(t, 3), "durata": round(L, 3), "query": g["tipo"].lower()})
                t += L
                continue
            if sg.get("ia"):
                timeline.append({"id": f"ia{f['n']}", "tipo": "foto", "ia": True,
                                 "file": str(sg["ia"].relative_to(prj)), "frase": f["n"], "parola": sg.get("parola"),
                                 "inizio": round(t, 3), "durata": round(L, 3), "query": "immagine IA",
                                 "autore": "Immagine generata con IA (Canva)", "autore_url": "", "pagina": ""})
                t += L
                continue
            prod = scena_video_prodotto(prj, f["n"], j, len(pezzi)) or scena_prodotto(prj, f["n"], j, len(pezzi))
            if prod:
                timeline.append({**prod, "frase": f["n"], "inizio": round(t, 3), "durata": round(L, 3),
                                 "parola": sg.get("parola")})
                t += L
                continue
            # query in rotazione: la j-esima parola chiave per la j-esima inquadratura
            qs = f["query"][j % len(f["query"]):] + f["query"][:j % len(f["query"])]
            qs = qs + [" ".join(q.split()[:2]) for q in qs]
            a = scegli_asset(prj, qs, L + c["dissolvenza"], usati, esclusi)
            if a and a["tipo"] == "foto" and L > c["max_foto"]:
                # foto: massimo 4 s, quindi divido in piu' foto diverse
                k = math.ceil(L / c["max_foto"])
                sotto = []
                for _ in range(k):
                    b = scegli_asset(prj, qs, 99, usati, esclusi) if sotto else a  # 99 = solo foto
                    if not b:
                        break
                    usati.add(b["id"])
                    sotto.append(b)
                for k, b in enumerate(sotto):
                    timeline.append({**b, "frase": f["n"], "inizio": round(t, 3),
                                     "durata": round(L / len(sotto), 3),
                                     "parola": sg.get("parola") if k == 0 else None})
                    t += L / len(sotto)
                continue
            if not a:
                raise SystemExit(f"Nessuna immagine adatta per la frase {f['n']} ({qs[0]}): "
                                 "cambia le parole chiave nel copione.")
            usati.add(a["id"])
            timeline.append({**a, "frase": f["n"], "inizio": round(t, 3), "durata": round(L, 3),
                             "parola": sg.get("parola")})
            t += L
    for i, s in enumerate(timeline):
        if s["tipo"] not in ("prodotto", "cartello", "video_locale") and not s.get("ia"):
            s["file"] = str(scarica(prj, s).relative_to(prj))
        print(f"  [{i + 1}/{len(timeline)}] frase {s['frase']}: {s['tipo']} {s['id']} "
              f"{s['durata']:.1f}s  '{s['query']}'")
    import prodotto_schermo
    prodotto_schermo.applica(prj, progetto(prj), timeline)
    (lavoro(prj) / "timeline.json").write_text(json.dumps(timeline, indent=1, ensure_ascii=False))
    scrivi_crediti(prj, timeline)
    print(f"Visual pronto: {len(timeline)} inquadrature, nessuna ripetuta.")


def scrivi_crediti(prj, timeline):
    righe = ["CREDITI - immagini e video da Pexels (licenza Pexels, uso gratuito)", ""]
    for s in timeline:
        if s["tipo"] in ("prodotto", "cartello", "video_locale"):
            continue
        if s.get("ia"):
            righe.append(f"Frase {s['frase']:>2} | IA    | immagine generata con intelligenza artificiale (Canva)")
            continue
        righe.append(f"Frase {s['frase']:>2} | {s['tipo']:5} | {s['autore']} ({s['autore_url']}) | {s['pagina']}")
    righe += ["", "Font: Poppins (SIL Open Font License)."]
    m = progetto(prj).get("musica_crediti")
    if m:
        righe.append(f"Musica: {m}")
    (prj / "crediti.txt").write_text("\n".join(righe) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- rendering inquadrature

def scena_prodotto(prj, n, j, tot):
    """Inquadratura con l'immagine del prodotto promosso (progetto.json -> "prodotto"):
    {"file": "immagini/x.jpg", "inquadrature": [[18, -1], [19, 0]]}  (frase, indice; -1 = l'ultima)."""
    p = progetto(prj).get("prodotto")
    if not p:
        return None
    for k, (fn, idx) in enumerate(p["inquadrature"]):
        if fn == n and (idx % tot) == j:
            if not (prj / p["file"]).exists():
                raise SystemExit(f"Manca l'immagine del prodotto: {prj / p['file']}")
            return {"id": f"prodotto_{n}_{j}", "tipo": "prodotto", "file": p["file"], "query": "prodotto",
                    "movimento": ["zoom", "scorrimento", "zoom_out"][k % 3]}
    return None


def scena_video_prodotto(prj, n, j, tot):
    """Spezzone di un video del prodotto (es. il "dietro le quinte" verticale da TikTok) al posto della clip:
    progetto.json -> "video_prodotto": {"file": "immagini/x.mp4", "inquadrature": [[14, -1, 0.0], [16, -1, 1.4]]}
    (frase, indice dell'inquadratura con -1 = l'ultima, secondo di partenza nel video)."""
    p = progetto(prj).get("video_prodotto")
    if not p:
        return None
    for fn, idx, da in p["inquadrature"]:
        if fn == n and (idx % tot) == j:
            if not (prj / p["file"]).exists():
                raise SystemExit(f"Manca il video del prodotto: {prj / p['file']}")
            return {"id": f"videoprodotto_{n}_{j}", "tipo": "video_locale", "file": p["file"], "da": da,
                    "query": "video prodotto"}
    return None


def tela_prodotto(src, out):
    """Prodotto nitido al centro con ombra, sopra la stessa immagine sfocata e scurita (2x per lo zoom)."""
    w2, h2 = W * 2, H * 2
    im = Image.open(src).convert("RGB")
    bg = im.copy()
    r = max(w2 / bg.width, h2 / bg.height)
    bg = bg.resize((int(bg.width * r) + 1, int(bg.height * r) + 1))
    bg = bg.crop(((bg.width - w2) // 2, (bg.height - h2) // 2, (bg.width - w2) // 2 + w2, (bg.height - h2) // 2 + h2))
    bg = bg.filter(ImageFilter.GaussianBlur(60))
    bg = Image.blend(bg, Image.new("RGB", (w2, h2), SCURO), 0.45)
    fg = im.copy()
    r = min(w2 * 0.62 / fg.width, h2 * 0.74 / fg.height)
    fg = fg.resize((int(fg.width * r), int(fg.height * r)), Image.LANCZOS)
    x, y = (w2 - fg.width) // 2, int((h2 - fg.height) * 0.42)
    ombra = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(ombra).rounded_rectangle([x + 20, y + 40, x + fg.width + 20, y + fg.height + 40], 40, fill=170)
    bg.paste(Image.new("RGB", (w2, h2), "black"), (0, 0), ombra.filter(ImageFilter.GaussianBlur(45)))
    maschera = Image.new("L", fg.size, 0)
    ImageDraw.Draw(maschera).rounded_rectangle([0, 0, fg.width, fg.height], 36, fill=255)
    bg.paste(fg, (x, y), maschera)
    bg.save(out, quality=95)
    return out


def sfondo_cartello(prj, variante):
    """Fondo dei cartelli dello stile mix (come il video di riferimento): nero profondo con un alone verde
    radiale, piu' acceso nei capitoli, e grana leggera. Il testo animato lo disegnano i sottotitoli ASS."""
    out = lavoro(prj, "media") / f"sfondo2_{variante}.jpg"
    if out.exists():
        return out
    alone = {"capitolo": 0.62, "scuro": 0.42}[variante]
    img = Image.new("RGB", (W, H), (3, 5, 4))
    luce = Image.new("L", (W, H), 0)
    ImageDraw.Draw(luce).ellipse([W * 0.2, H * 0.1, W * 0.8, H * 0.9], fill=int(255 * alone))
    img.paste(Image.new("RGB", (W, H), (0x1B, 0x6F, 0x42)), (0, 0), luce.filter(ImageFilter.GaussianBlur(280)))
    grana = Image.effect_noise((W, H), 20).convert("RGB")
    img = Image.blend(img, grana, 0.04)
    img.save(out, quality=94)
    return out


def render_inquadratura(prj, s, idx, durata_out):
    if s.get("schermo"):   # prodotto scontornato: da solo (vetrina, foto) oppure accanto alla clip
        import prodotto_schermo
        c = s["schermo"]
        out = lavoro(prj, "inquadrature") / f"{idx:03d}_{s['id']}_{c['modo']}_{Path(c['file']).stem}_{durata_out:.2f}.mp4"
        if out.exists():
            return out
        clip = render_inquadratura(prj, {k: v for k, v in s.items() if k != "schermo"}, idx, durata_out) \
            if c["modo"] == "accanto" else None
        return prodotto_schermo.render(prj, c, max(1, round(durata_out * FPS)), FPS, out, clip)
    out = lavoro(prj, "inquadrature") / f"{idx:03d}_{s['id']}_{durata_out:.2f}.mp4"
    if out.exists():
        return out
    if s["tipo"] == "cartello":
        variante = "capitolo" if s["grafica"]["tipo"] == "CAPITOLO" else "scuro"
        s = {**s, "tipo": "foto", "file": str(sfondo_cartello(prj, variante).relative_to(prj)), "zoom": 0.035}
    src = prj / s["file"]
    n = max(1, round(durata_out * FPS))
    c = cfgp(prj)
    zoom = s.get("zoom") or (c["zoom_video"] if s["tipo"] == "video" else c["zoom_foto"])
    # direzione del movimento alternata per non avere tutte le scene uguali
    dx = ["iw/2-(iw/zoom/2)", "(iw-iw/zoom)*on/{n}", "(iw-iw/zoom)*(1-on/{n})"][idx % 3].format(n=n)
    zp = (f"zoompan=z='1+{zoom}*on/{n}':x='{dx}':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}")
    enc = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", FPS]
    if s["tipo"] == "video":
        clip = s["durata_clip"]
        lento = max(1.0, durata_out / max(clip - 0.2, 0.1))
        lento = min(lento, 1.2)                       # mai rallentare oltre il 20%
        serve = durata_out / lento
        start = max(0.0, min((clip - serve) * 0.35, clip - serve - 0.05))
        # tpad: se la clip e' piu' corta di quanto dichiara Pexels (durata arrotondata), allunga l'ultimo
        # fotogramma; senza, la catena di transizioni si interrompe e il resto del video sparisce
        vf = (f"setpts={lento}*(PTS-STARTPTS),fps={FPS},tpad=stop_mode=clone:stop_duration=3,"
              f"scale={int(W * 1.25)}:{int(H * 1.25)}:"
              f"force_original_aspect_ratio=increase,crop={int(W * 1.25)}:{int(H * 1.25)},{zp},setsar=1")
        ff("-ss", f"{start:.2f}", "-t", f"{serve + 0.1:.2f}", "-i", src, "-vf", vf,
           "-frames:v", n, *enc, out)
    elif s["tipo"] == "video_locale":
        fc = (f"[0:v]fps={FPS},tpad=stop_mode=clone:stop_duration=3,split[a][b];"
              f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=40:2,"
              f"eq=brightness=-0.22:saturation=0.8[bg];"
              f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]")
        ff("-ss", f"{s['da']:.2f}", "-i", src, "-filter_complex", fc, "-map", "[v]", "-frames:v", n, *enc, out)
    elif s["tipo"] == "prodotto":
        # movimento lento e morbido (ease in-out) sul prodotto: avvicinamento, scorrimento o allontanamento
        tela = tela_prodotto(src, lavoro(prj, "media") / f"{s['id']}_tela.jpg")
        e = f"(0.5-0.5*cos(PI*on/{n}))"
        mv = s.get("movimento", "zoom")
        z = {"zoom": f"1.0+0.12*{e}", "scorrimento": "1.10", "zoom_out": f"1.12-0.12*{e}"}[mv]
        x = f"(iw-iw/zoom)*(0.15+0.7*{e})" if mv == "scorrimento" else "iw/2-(iw/zoom/2)"
        vf = (f"zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},setsar=1")
        ff("-loop", "1", "-framerate", FPS, "-t", f"{durata_out:.2f}", "-i", tela, "-vf", vf,
           "-frames:v", n, *enc, out)
    else:
        vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},{zp},setsar=1")
        ff("-loop", "1", "-framerate", FPS, "-t", f"{durata_out:.2f}", "-i", src, "-vf", vf,
           "-frames:v", n, *enc, out)
    return out


def schermata_finale(prj):
    """Chiamata all'azione di 5 secondi, nei colori del brand."""
    p, c = progetto(prj), cfg()
    png = lavoro(prj) / "finale.png"
    img = Image.new("RGB", (W, H), VERDE)
    d = ImageDraw.Draw(img)
    for y in range(H):  # sfumatura verde -> verde scuro
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(0x34 * (1 - k * .45)), int(0x92 * (1 - k * .45)), int(0x5a * (1 - k * .45))))
    logo = ASSETS / "logo.png"
    y = 120
    if logo.exists():
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((520, 200))
        img.paste(lg, ((W - lg.width) // 2, y), lg)
        y += lg.height + 50
    else:
        f0 = ImageFont.truetype(str(FONT_BOLD), 46)
        d.text((W / 2, y + 40), "BENESSERE NETWORK", font=f0, fill=MENTA, anchor="mm")
        y += 130
    f1 = ImageFont.truetype(str(FONT_XBOLD), 120)
    d.text((W / 2, y + 80), p.get("finale_titolo", "ISCRIVITI AL CANALE"), font=f1, fill=BIANCO,
           anchor="mm", stroke_width=4, stroke_fill=SCURO)
    # bottone stile "iscriviti"
    f2 = ImageFont.truetype(str(FONT_XBOLD), 54)
    btn = p.get("finale_bottone", "ISCRIVITI  +  CAMPANELLA")
    bw = d.textlength(btn, font=f2) + 120
    by = y + 210
    d.rounded_rectangle([(W - bw) / 2, by, (W + bw) / 2, by + 110], radius=55, fill=MENTA)
    d.text((W / 2, by + 55), btn, font=f2, fill=VERDE, anchor="mm")
    f3 = ImageFont.truetype(str(FONT_BOLD), 50)
    yy = by + 190
    for riga in p.get("finale_righe", ["Scrivi nei commenti la tua esperienza",
                                       "Articolo completo: link in descrizione"]):
        d.text((W / 2, yy), riga, font=f3, fill=BIANCO, anchor="mm")
        yy += 80
    img.save(png)
    return {"id": "finale", "tipo": "foto", "file": str(png.relative_to(prj))}


# ---------------------------------------------------------------- sottotitoli

STOP = set("""il lo la i gli le un uno una di a da in con su per tra fra e ed o che chi non ma se
come al allo alla ai agli alle del dello della dei degli delle dal dalla nel nella nei sul sulla
mi ti si ci vi ne è e' sei sono hai ha ho più piu poi già gia anche solo tutto tutti questo quella
quello questa ogni qui li là cosa mai sempre dopo prima ora oggi te tuo tua tuoi tue suo sua""".split())


def parola_chiave(f, override):
    if str(f["n"]) in override:
        return override[str(f["n"])].lower()
    parole = [re.sub(r"[^\wàèéìòù]", "", w) for w in f["testo"].split()]
    parole = [w for w in parole if w and w.lower() not in STOP]
    return max(parole, key=len).lower() if parole else ""


def blocchi(testo, max_char):
    """Spezza la frase in blocchi brevi da sottotitolo, preferendo la punteggiatura."""
    out, cur = [], []
    for w in testo.split():
        prova = " ".join(cur + [w])
        if cur and len(prova) > max_char:
            out.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
            if re.search(r"[,.;:?!]$", w) and len(prova) > max_char * 0.55:
                out.append(" ".join(cur))
                cur = []
    if cur:
        if out and len(" ".join(cur)) < 10:
            out[-1] += " " + " ".join(cur)
        else:
            out.append(" ".join(cur))
    return out


def evidenzia(blocco, kw, colore=MENTA, maiuscolo=False):
    if not kw:
        return blocco
    pat = re.compile(rf"(?<![\wàèéìòù])({re.escape(kw)}[\wàèéìòù]*)", re.I)
    return pat.sub(lambda m: f"{{\\c{hexass(colore)}}}{m.group(1).upper() if maiuscolo else m.group(1)}{{\\c{hexass(BIANCO)}}}", blocco, count=1)


# ---------------------------------------------------------------- stile mix: grafiche animate (ASS) ed effetti

GIALLO, ROSSO = "#FFE600", "#FF4D4D"


def ass_testo(t):
    return t.replace("\\", "/").replace("{", "(").replace("}", ")")


def a_capo(testo, max_char):
    righe, cur = [], ""
    for w in testo.split():
        if cur and len(cur) + 1 + len(w) > max_char:
            righe.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        righe.append(cur)
    return r"\N".join(ass_testo(r) for r in righe)


def larghezza(testo, size, font=FONT_XBOLD):
    return ImageFont.truetype(str(font), size).getlength(testo)


def numero_animato(testo):
    """'+200' -> ("+", 200.0, "", 0 decimali); None se non c'e' un numero."""
    m = re.match(r"^(\D*?)(\d+(?:[.,]\d+)?)(.*)$", testo.strip())
    if not m:
        return None
    cifra = m.group(2).replace(".", "").replace(",", ".") if re.search(r"\.\d{3}$", m.group(2)) \
        else m.group(2).replace(",", ".")
    dec = len(cifra.split(".")[1]) if "." in cifra else 0
    return m.group(1), float(cifra), m.group(3), dec


def formato_numero(v, dec):
    if dec:
        return f"{v:.{dec}f}".replace(".", ",")
    return f"{int(round(v)):,}".replace(",", ".")


ACCENTO, NERO = "#2ECC71", "#050806"   # verde acceso e nero dello stile mix (dal video di riferimento)
FONT_MBLACK = FONT_DIR / "Montserrat-Black.ttf"
FONT_MXBOLD = FONT_DIR / "Montserrat-ExtraBold.ttf"

STILI_MIX = """Style: Titolo,Montserrat Black,190,{B},{B},{N},&H5A000000,0,0,0,0,100,100,0,0,1,0,7,5,90,90,0,1
Style: Numero,Montserrat Black,380,{A},{A},{N},&H5A000000,0,0,0,0,100,100,0,0,1,0,9,5,90,90,0,1
Style: Didascalia,Montserrat ExtraBold,86,{B},{B},{N},&H5A000000,0,0,0,0,100,100,2,0,1,0,4,5,120,120,0,1
Style: Voce,Montserrat ExtraBold,112,{B},{B},{N},&H5A000000,0,0,0,0,100,100,0,0,1,0,4,4,0,0,0,1
Style: Spunta,DejaVu Sans,68,{B},{B},{N},&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Etichetta,Montserrat ExtraBold,62,{B},{B},{N},&H00000000,0,0,0,0,100,100,4,0,1,0,0,5,0,0,0,1
Style: CapNumero,Montserrat Black,440,{A},{A},{N},&H5A000000,0,0,0,0,100,100,0,0,1,0,10,5,0,0,0,1
Style: CapTitolo,Montserrat Black,118,{B},{B},{N},&H5A000000,0,0,0,0,100,100,0,0,1,0,6,5,100,100,0,1
Style: Parola,Montserrat Black,108,{B},{B},{N},&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Forma,Montserrat ExtraBold,10,{B},{B},{B},&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1"""


def pillola(w, h):
    """Rettangolo con i lati corti a semicerchio (h = w: cerchio), come disegno ASS da centrare con \\an5."""
    r, k = h / 2, h / 2 * 0.552
    x1, y1, cy = w, h, h / 2
    return (f"m {r:.0f} 0 l {x1 - r:.0f} 0 b {x1 - r + k:.0f} 0 {x1:.0f} {cy - k:.0f} {x1:.0f} {cy:.0f} "
            f"b {x1:.0f} {cy + k:.0f} {x1 - r + k:.0f} {y1:.0f} {x1 - r:.0f} {y1:.0f} l {r:.0f} {y1:.0f} "
            f"b {r - k:.0f} {y1:.0f} 0 {cy + k:.0f} 0 {cy:.0f} b 0 {cy - k:.0f} {r - k:.0f} 0 {r:.0f} 0")


EMOJI_FONT = Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf")
if not EMOJI_FONT.exists():   # sul PC di David (Windows)
    EMOJI_FONT = Path("C:/Windows/Fonts/seguiemj.ttf")
RE_EMOJI = re.compile("^([\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2460-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+)\\s*(.*)$")


def separa_emoji(testo):
    """'❄️ PELLE CHE TIRA?' -> ('❄️', 'PELLE CHE TIRA?'). Le emoji a colori le disegna Pillow, non i sottotitoli."""
    m = RE_EMOJI.match(testo.strip())
    return (m.group(1), m.group(2)) if m and m.group(2) else ("", testo.strip())


def png_emoji(prj, emo, lato):
    out = lavoro(prj, "emoji") / f"{'-'.join(f'{ord(c):x}' for c in emo)}_{lato}.png"
    if out.exists() or not EMOJI_FONT.exists():
        return out if out.exists() else None
    font = ImageFont.truetype(str(EMOJI_FONT), 109)
    img = Image.new("RGBA", (160 * max(1, len(emo)), 160), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((10, 10), emo, font=font, embedded_color=True)
    img = img.crop(img.getbbox())
    r = lato / max(img.size)
    img.resize((max(1, int(img.width * r)), max(1, int(img.height * r))), Image.LANCZOS).save(out)
    return out


def eventi_mix(prj, totale):
    """Grafiche dello stile mix sopra le inquadrature: cartelli (capitolo, titolo, numero, elenco, barrato),
    parole giganti su pillola verde, barra di avanzamento. Restituisce eventi ASS, intervalli dei cartelli
    ed effetti sonori."""
    timeline = json.loads((lavoro(prj) / "timeline.json").read_text())
    ev, cartelli, sfx, emoji = [], [], [], []
    col, T = hexass, ts_ass

    def metti_emoji(emo, t0, t1, x, y, lato):   # emoji a colori come immagine, centrata in (x, y)
        if emo:
            emoji.append({"emoji": emo, "inizio": round(t0, 3), "fine": round(t1, 3), "x": round(x), "y": round(y),
                          "lato": lato})
    forma = lambda layer, t0, t1, x, y, w, h, colore, fx="": ev.append(
        f"Dialogue: {layer},{T(t0)},{T(t1)},Forma,,0,0,0,,{{\\an5\\pos({x:.0f},{y:.0f})\\1c{col(colore)}{fx}\\p1}}"
        f"{pillola(w, h)}{{\\p0}}")
    for s in timeline:
        a, d = s["inizio"], s["durata"]
        e = a + d
        if s.get("schermo") and s["schermo"]["modo"] != "foto":
            sfx += [[a, "whoosh", 0.45], [a + 0.45, "pop", 0.6]]
        if s["tipo"] == "cartello":
            g = s["grafica"]
            tipo = g["tipo"]
            cartelli.append((a, e, tipo))
            if tipo == "NUMERO" and not numero_animato(g["testo"].split("|")[0]):
                tipo = "TITOLO"
            if tipo == "CAPITOLO":   # "MOSSA" su pillola, numero enorme verde, titolo sotto (come i "GRUPO 01")
                parola = g["etichetta"].rsplit(" ", 1)[0]
                w = larghezza(parola, 62, FONT_MXBOLD) + 62 * 0.04 * len(parola) + 90
                forma(4, a + 0.05, e, 960, 235, w, 100, ACCENTO, "\\fad(120,200)")
                ev.append(f"Dialogue: 5,{T(a + 0.05)},{T(e)},Etichetta,,0,0,0,,{{\\pos(960,235)\\fad(120,200)}}"
                          f"{ass_testo(parola)}")
                ev.append(f"Dialogue: 5,{T(a + 0.1)},{T(e)},CapNumero,,0,0,0,,{{\\pos(960,505)\\fad(80,200)"
                          f"\\fscx140\\fscy140\\t(0,260,\\fscx100\\fscy100)}}{g['numero']}")
                ev.append(f"Dialogue: 5,{T(a + 0.25)},{T(e)},CapTitolo,,0,0,0,,{{\\move(960,880,960,830,0,300)"
                          f"\\fad(150,200)}}{a_capo(g['titolo'], 22)}")
                sfx += [[a, "whoosh", 0.9], [a + 0.12, "pop", 0.6]]
            elif tipo == "TITOLO":
                emo, testo = separa_emoji(g["testo"])
                txt = a_capo(testo.upper(), 12)
                righe_t = txt.count(r"\N") + 1
                metti_emoji(emo, a + 0.1, e, 960, 540 - righe_t * 100 - 110, 190)
                ev.append(f"Dialogue: 5,{T(a)},{T(e)},Titolo,,0,0,0,,{{\\pos(960,540)\\fad(60,200)"
                          f"\\fscx122\\fscy122\\t(0,200,\\fscx100\\fscy100)}}{txt}")
                for t0, t1 in ((a, a + 0.16), (a + 0.55, a + 0.62)):   # piccolo "glitch" verde
                    ev.append(f"Dialogue: 4,{T(t0)},{T(t1)},Titolo,,0,0,0,,{{\\pos(976,530)\\1c{col(ACCENTO)}"
                              f"\\4a&HFF&}}{txt}")
                    ev.append(f"Dialogue: 4,{T(t0)},{T(t1)},Titolo,,0,0,0,,{{\\pos(944,550)\\1c{col(VERDE)}"
                              f"\\4a&HFF&}}{txt}")
                sfx += [[a, "whoosh", 0.5], [a + 0.03, "pop", 0.8]]
            elif tipo == "NUMERO":
                parti = [x.strip() for x in g["testo"].split("|")]
                pre, val, suf, dec = numero_animato(parti[0])
                conta, passi = min(1.3, d * 0.45), 26
                for k in range(passi):
                    x = k / (passi - 1)
                    v = val * (1 - (1 - x) ** 3)
                    t0 = a + 0.1 + conta * k / passi
                    t1 = e if k == passi - 1 else a + 0.1 + conta * (k + 1) / passi
                    fx = "\\t(0,140,\\fscx112\\fscy112)\\t(140,300,\\fscx100\\fscy100)\\fad(0,200)" \
                        if k == passi - 1 else ""
                    ev.append(f"Dialogue: 5,{T(t0)},{T(t1)},Numero,,0,0,0,,{{\\pos(960,450){fx}}}"
                              f"{ass_testo(pre + formato_numero(v, dec) + suf)}")
                    if k % 2 == 0 and k < passi - 1:
                        sfx.append([t0, "tick", 0.35])
                sfx.append([a + 0.1 + conta, "ding", 0.7])
                if len(parti) > 1:
                    ev.append(f"Dialogue: 5,{T(a + 0.35)},{T(e)},Didascalia,,0,0,0,,{{\\pos(960,770)"
                              f"\\fad(200,200)}}{a_capo(parti[1].upper(), 30)}")
            elif tipo == "ELENCO":
                parti = [x.strip() for x in g["testo"].split("|")]
                titolo, voci = (parti[0], parti[1]) if len(parti) > 1 else ("", parti[0])
                voci = [v.strip() for v in voci.split(";") if v.strip()][:6]
                n = len(voci)
                h = 175 if n <= 4 else 138
                yc = 600 if titolo else 540
                y0 = yc - (n - 1) * h / 2
                passo = min(2.2, (d * 0.75 - 0.6) / max(n, 1))   # le spunte seguono la voce, poi la lista resta
                # blocco centrato sulla voce piu' lunga (icona 100 px + 40 px di spazio + testo)
                testo_w = max(larghezza(v, 112, FONT_MXBOLD) for v in voci)
                scala = min(1.0, 1500 / testo_w)
                xc = (W - (140 + testo_w * scala)) / 2 + 50
                xt = xc + 90
                emo, titolo = separa_emoji(titolo)
                if emo:
                    tw = larghezza(titolo.upper(), 86, FONT_MXBOLD)
                    metti_emoji(emo, a + 0.1, e, 960 - tw / 2 - 70, y0 - 150, 90)
                if titolo:
                    ev.append(f"Dialogue: 5,{T(a)},{T(e)},Didascalia,,0,0,0,,{{\\pos(960,{y0 - 150:.0f})"
                              f"\\1c{col(ACCENTO)}\\fad(150,200)}}{a_capo(titolo.upper(), 34)}")
                for i, v in enumerate(voci):
                    y, t0 = y0 + i * h, a + 0.3 + i * passo
                    pop = "\\fad(0,200)\\fscx30\\fscy30\\t(0,180,\\fscx100\\fscy100)"
                    forma(5, t0, e, xc, y, 100, 100, ACCENTO, pop)
                    ev.append(f"Dialogue: 6,{T(t0)},{T(e)},Spunta,,0,0,0,,{{\\pos({xc:.0f},{y:.0f}){pop}}}✓")
                    ev.append(f"Dialogue: 5,{T(t0 + 0.05)},{T(e)},Voce,,0,0,0,,{{\\move({xt + 70:.0f},{y:.0f},{xt:.0f},{y:.0f},0,200)\\fscx{scala * 100:.0f}\\fscy{scala * 100:.0f}"
                              f"\\fad(150,200)}}{ass_testo(v)}")
                    sfx += [[t0, "pop", 0.6], [t0 + 0.08, "ding", 0.35]]
            elif tipo == "BARRATO":
                parti = [x.strip() for x in g["testo"].split("|")]
                r1 = separa_emoji(parti[0])[1].upper()
                w = larghezza(r1, 150, FONT_MBLACK)
                x0, x1, y = 960 - w / 2 - 28, 960 + w / 2 + 28, 410   # a meta' delle maiuscole
                ev.append(f"Dialogue: 5,{T(a)},{T(e)},Titolo,,0,0,0,,{{\\pos(960,410)\\fs150\\fad(60,200)"
                          f"\\fscx115\\fscy115\\t(0,180,\\fscx100\\fscy100)\\t(800,1000,\\alpha&H70&)}}{ass_testo(r1)}")
                ev.append(f"Dialogue: 6,{T(a + 0.5)},{T(e)},Forma,,0,0,0,,{{\\an7\\pos(0,0)\\1c{col(ROSSO)}"
                          f"\\clip({x0:.0f},{y - 30},{x0:.0f},{y + 30})\\t(0,300,\\clip({x0:.0f},{y - 30},{x1:.0f},{y + 30}))"
                          f"\\fad(0,200)\\p1}}m {x0:.0f} {y - 9} l {x1:.0f} {y - 9} {x1:.0f} {y + 9} {x0:.0f} {y + 9}{{\\p0}}")
                sfx += [[a, "pop", 0.7], [a + 0.5, "swish", 0.8]]
                if len(parti) > 1:
                    ev.append(f"Dialogue: 5,{T(a + 1.0)},{T(e)},Titolo,,0,0,0,,{{\\pos(960,680)\\fs150\\1c{col(ACCENTO)}"
                              f"\\fad(80,200)\\fscx60\\fscy60\\t(0,200,\\fscx100\\fscy100)}}{a_capo(parti[1].upper(), 16)}")
                    sfx.append([a + 1.0, "pop", 0.8])
        elif s.get("parola"):   # etichetta gigante su pillola verde sopra l'immagine
            t0, t1 = a + 0.2, min(e - 0.1, a + 3.4)
            if t1 - t0 > 0.6:
                emo, parola = separa_emoji(s["parola"])
                righe = a_capo(parola.upper(), 20).split(r"\N")
                w = max(larghezza(r, 108, FONT_MBLACK) for r in righe) + 110
                h = 150 + (len(righe) - 1) * 118
                pop = "\\fad(120,180)\\fscx70\\fscy70\\t(0,180,\\fscx100\\fscy100)"
                forma(5, t0, t1, 960, 300, w, h, ACCENTO, pop)
                metti_emoji(emo, t0 + 0.1, t1, 960 - w / 2 - 75, 300, 120)
                ev.append(f"Dialogue: 6,{T(t0)},{T(t1)},Parola,,0,0,0,,{{\\pos(960,300){pop}}}{r'\N'.join(righe)}")
                sfx.append([t0, "pop", 0.55])
    # barra di avanzamento in alto: si riempie per tutta la durata del contenuto
    rett = f"m 0 0 l {W} 0 {W} 10 0 10"
    ev.append(f"Dialogue: 2,{ts_ass(0)},{ts_ass(totale)},Forma,,0,0,0,,{{\\an7\\pos(0,0)\\1c&H000000&"
              f"\\1a&H90&\\p1}}{rett}{{\\p0}}")
    ev.append(f"Dialogue: 3,{ts_ass(0)},{ts_ass(totale)},Forma,,0,0,0,,{{\\an7\\pos(0,0)\\1c{hexass(ACCENTO)}"
              f"\\clip(0,0,0,10)\\t(0,{int(totale * 1000)},\\clip(0,0,{W},10))\\p1}}{rett}{{\\p0}}")
    (lavoro(prj) / "sfx_eventi.json").write_text(json.dumps(sorted(sfx)))
    (lavoro(prj) / "emoji_eventi.json").write_text(json.dumps(emoji, ensure_ascii=False))
    stili = STILI_MIX.format(B=hexass(BIANCO), N=hexass(NERO), A=hexass(ACCENTO))
    return stili, ev, cartelli


def leggi_srt(prj, path):
    """SRT con i tempi del video FINALE (gancio + intro + resto) -> blocchi sui tempi del contenuto senza intro.
    Usa lavoro/info.json del montaggio precedente (inizio e durata dell'intro)."""
    if progetto(prj).get("srt_base") == "voce":   # SRT fatto sull'audio di sola voce (comando audio)
        gi, di = 1e9, 0.0
    else:
        info = json.loads((lavoro(prj) / "info.json").read_text())
        gi, di = info["inizio_intro"], info["durata_intro"]
    sec = lambda x: (lambda h, m, rest: int(h) * 3600 + int(m) * 60 + float(rest.replace(",", ".")))(*x.split(":"))
    blocchi = []
    for blocco in re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip()):
        righe = blocco.strip().splitlines()
        m = next((re.match(r"(\S+)\s*-->\s*(\S+)", r) for r in righe if "-->" in r), None)
        if not m:
            continue
        testo = " ".join(r for r in righe[righe.index(m.group(0)) + 1:] if r.strip())
        a, b = sec(m.group(1)), sec(m.group(2))
        if a >= gi + di - 0.05:
            a, b = a - di, b - di
        elif a >= gi:   # dentro l'intro col logo: nessun sottotitolo
            continue
        blocchi.append((a, b, testo))
    return blocchi


def scrivi_ass(prj, frasi, totale):
    c, p = cfgp(prj), progetto(prj)
    override = p.get("parole_evidenziate", {})
    etichette = p.get("etichette_sezioni", {})
    stili_mix, ev_mix, cartelli = eventi_mix(prj, totale) if mix_attivo(prj) else ("", [], [])
    coperto = lambda t: any(a <= t <= b for a, b, _ in cartelli)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{'Montserrat ExtraBold' if stili_mix else 'Poppins'},{c['sottotitoli_size']},{hexass(BIANCO)},{hexass(BIANCO)},{hexass(SCURO)},&H96000000,-1,0,0,0,100,100,0,0,1,6,3,2,160,160,{c['sottotitoli_margine']},1
Style: Sezione,Poppins,44,{hexass(BIANCO)},{hexass(BIANCO)},{hexass(ACCENTO if stili_mix else VERDE)},&H00000000,-1,0,0,0,100,100,1,0,3,16,0,7,70,70,60,1
{stili_mix}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = list(ev_mix)
    srt = p.get("sottotitoli_srt")
    if srt:   # sottotitoli dai tempi reali della voce (SRT sul video finale): niente stime
        frasi_srt = frasi
        frasi = []
        for inizio, fine, testo in leggi_srt(prj, prj / srt):
            fr = next((f for f in frasi_srt if f["inizio"] <= (inizio + fine) / 2 < f["inizio"] + f["scena"]),
                      frasi_srt[-1])
            kw = parola_chiave(fr, override)
            if not coperto((inizio + fine) / 2):
                for a, b, _ in cartelli:   # mai sopra un cartello nemmeno per un attimo: aspetta che esca
                    if a <= inizio < b:
                        inizio = b
                    elif inizio < a < fine:
                        fine = a
                pop = r"{\fscx92\fscy92\t(0,110,\fscx100\fscy100)}"
                b = ass_testo(testo)
                ev.append(f"Dialogue: 1,{ts_ass(inizio)},{ts_ass(fine)},Sub,,0,0,0,,{pop}"
                          f"{evidenzia(b, kw, ACCENTO, True) if stili_mix else evidenzia(b, kw)}")
        frasi = frasi_srt
    for f in ([] if srt else frasi):
        kw = parola_chiave(f, override)
        bl = blocchi(f["testo"], c["sottotitoli_caratteri"])
        tot = sum(len(b) for b in bl)
        t = f["inizio"]
        for b in bl:
            d = f["durata"] * len(b) / tot
            pop = r"{\fscx92\fscy92\t(0,110,\fscx100\fscy100)}"
            if not coperto(t + d / 2):   # sopra i cartelli a tutto schermo il sottotitolo non serve
                ev.append(f"Dialogue: 1,{ts_ass(t)},{ts_ass(t + d - 0.02)},Sub,,0,0,0,,{pop}{evidenzia(b, kw, ACCENTO, True) if stili_mix else evidenzia(b, kw)}")
            t += d
    # etichetta della sezione in alto a sinistra (barra verde del brand)
    sezioni = {}
    for f in frasi:
        s = sezioni.setdefault(f["sezione"], [f["inizio"], 0])
        s[1] = f["inizio"] + f["scena"]
    for nome, (a, b) in sezioni.items():
        lab = etichette.get(nome, nome if nome.upper().startswith("MOSSA") else "")
        # nello stile mix l'etichetta parte dopo il cartello del capitolo
        a = max([a] + [fine for inizio, fine, tipo in cartelli if tipo == "CAPITOLO" and abs(inizio - a) < 0.05])
        if lab:
            ev.append(f"Dialogue: 0,{ts_ass(a + 0.3)},{ts_ass(b)},Sezione,,0,0,0,,{{\\fad(250,250)}}{lab.upper()}")
    out = lavoro(prj) / "sottotitoli.ass"
    out.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    return out


# ---------------------------------------------------------------- montaggio

def musica_continua(brano, durata_min, out):
    """Toglie i silenzi ai bordi del brano e lo ripete con le code sovrapposte (dissolvenza incrociata) fino a coprire il video,
    cosi' non ci sono buchi di musica a ogni giro."""
    trim = ("silenceremove=start_periods=1:start_threshold=-50dB,"
            "areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse")
    base = out.with_name("musica_base.wav")
    ff("-i", brano, "-af", f"aresample=48000,aformat=channel_layouts=stereo,{trim}", base)
    giro = durata(base)
    xf = min(cfg().get("musica_sovrapposizione", 4.0), giro / 4)
    n = max(1, math.ceil((durata_min - xf) / (giro - xf)))
    if n == 1:
        shutil.copy(base, out)
        return out
    ins = [a for _ in range(n) for a in ("-i", base)]
    fc, prec = "", "[0:a]"
    for i in range(1, n):
        fc += f"{prec}[{i}:a]acrossfade=d={xf}:c1=tri:c2=tri[x{i}];"
        prec = f"[x{i}]"
    ff(*ins, "-filter_complex", fc.rstrip(";"), "-map", prec, out)
    return out


MUSICA_COMUNE = next((d / "00 MUSICA" for d in BASE.parents if (d / "00 MUSICA").is_dir()), None)


def musica_mescolata(nomi, durata_min, out):
    """Piu' brani dell'archivio "00 MUSICA" nello stesso video (regola di David del 16/12/2026), uno dopo l'altro
    con le code sovrapposte. Ogni brano e' portato allo stesso volume e tagliato in parti uguali.
    nomi = percorsi dentro "00 MUSICA", es. "4 - CHILL E RITMO/Spoons - Telecasted.mp3"."""
    if not MUSICA_COMUNE:
        raise SystemExit("Cartella '00 MUSICA' non trovata: serve per i brani di 'musica_brani'.")
    xf, n = cfg().get("musica_sovrapposizione", 4.0), len(nomi)
    parte = (durata_min + xf * (n - 1)) / n + 0.5
    pezzi = []
    for k, nome in enumerate(nomi):
        src = MUSICA_COMUNE / nome
        if not src.exists():
            raise SystemExit(f"Brano non trovato in 00 MUSICA: {nome}")
        giro = musica_continua(src, parte, out.with_name(f"musica_{k}.wav"))
        pezzo = out.with_name(f"musica_{k}_pari.wav")
        ff("-i", giro, "-t", f"{parte:.3f}", "-af", "loudnorm=I=-12:TP=-1:LRA=11", "-ar", "48000", pezzo)
        pezzi.append(pezzo)
    if n == 1:
        shutil.copy(pezzi[0], out)
        return out
    fc, prec = "", "[0:a]"
    for i in range(1, n):
        fc += f"{prec}[{i}:a]acrossfade=d={xf}:c1=tri:c2=tri[x{i}];"
        prec = f"[x{i}]"
    ff(*[a for q in pezzi for a in ("-i", q)], "-filter_complex", fc.rstrip(";"), "-map", prec, out)
    return out


def sfx_file(prj, nome):
    """Effetti sonori dello stile mix, sintetizzati con ffmpeg (nessun file da scaricare, nessuna licenza)."""
    out = lavoro(prj, "sfx") / f"{nome}.wav"
    if out.exists():
        return out
    src = {
        "whoosh": "anoisesrc=d=0.7:c=pink:a=0.9:r=48000,highpass=f=300,lowpass=f=6000,"
                  "afade=t=in:d=0.3:curve=exp,afade=t=out:st=0.3:d=0.4",
        "swish": "anoisesrc=d=0.35:c=white:a=0.7:r=48000,highpass=f=2500,afade=t=in:d=0.08,afade=t=out:st=0.12:d=0.23",
        "pop": "aevalsrc='0.9*sin(2*PI*(500+700*exp(-40*t))*t)*exp(-30*t)':d=0.14:s=48000",
        "ding": "aevalsrc='0.5*sin(2*PI*1568*t)*exp(-5*t)+0.25*sin(2*PI*2352*t)*exp(-7*t)':d=1.0:s=48000",
        "tick": "aevalsrc='0.8*sin(2*PI*2400*t)*exp(-150*t)':d=0.04:s=48000",
    }[nome]
    ff("-f", "lavfi", "-i", src, "-ac", "2", "-ar", "48000", out)
    return out


def traccia_sfx(prj, totale):
    """Mette gli effetti sonori (lavoro/sfx_eventi.json, scritto con i sottotitoli) su una traccia lunga quanto il contenuto."""
    f = lavoro(prj) / "sfx_eventi.json"
    eventi = json.loads(f.read_text()) if f.exists() else []
    if not eventi:
        return None
    import numpy as np
    import wave
    sr = 48000
    buf = np.zeros((int(totale * sr) + sr, 2), dtype=np.float32)
    suoni = {}
    for t, nome, gain in eventi:
        if nome not in suoni:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(sfx_file(prj, nome)), "-f", "f32le",
                                  "-ac", "2", "-ar", str(sr), "-"], capture_output=True, check=True).stdout
            suoni[nome] = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)
        x = suoni[nome] * gain
        i = int(max(0.0, t) * sr)
        j = min(len(buf), i + len(x))
        buf[i:j] += x[:j - i]
    pcm = (np.clip(buf[:int(totale * sr)], -1, 1) * 32767).astype(np.int16)
    out = lavoro(prj) / "sfx.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return out


def cmd_audio(prj):
    """Audio per l'SRT (regola di David): solo la voce, con le stesse pause del montaggio, senza intro e senza
    musica. David lo trascrive e rimanda l'SRT; in progetto.json "sottotitoli_srt" + "srt_base": "voce"."""
    frasi = frasi_con_tempi(prj)
    totale = frasi[-1]["inizio"] + frasi[-1]["scena"]
    vd = lavoro(prj, "voce")
    righe = []
    for f in frasi:
        pad = vd / f"{f['n']:03d}_pad.wav"
        ff("-i", vd / f"{f['n']:03d}.wav", "-af", f"apad=whole_dur={f['scena']:.3f}", "-ar", "48000", "-ac", "1", pad)
        righe.append(f"file '{pad.name}'")
    (vd / "lista.txt").write_text("\n".join(righe))
    out = prj / f"audio_per_srt_{prj.name}.mp3"
    ff("-f", "concat", "-safe", "0", "-i", vd / "lista.txt", "-af", f"apad=whole_dur={totale:.3f}",
       "-ar", "48000", "-ac", "1", "-b:a", "128k", out)
    print(f"Audio per l'SRT: {out} ({totale:.1f} s)")


def cmd_monta(prj):
    c, p = cfgp(prj), progetto(prj)
    frasi = frasi_con_tempi(prj)
    timeline = json.loads((lavoro(prj) / "timeline.json").read_text())
    F = c["dissolvenza"]
    T = frasi[-1]["inizio"] + frasi[-1]["scena"]
    fin = schermata_finale(prj)
    scene = timeline + [fin]
    durate = [s["durata"] for s in timeline] + [c["durata_finale"]]
    # transizione all'ingresso di ogni scena: dissolvenza; nello stile mix il cartello di capitolo entra ed
    # esce scorrendo di lato (come i cambi di gruppo del video di riferimento)
    capitolo = lambda s: s.get("tipo") == "cartello" and s["grafica"]["tipo"] == "CAPITOLO"
    trans = [None] + [("slideleft", c["transizione_capitolo"]) if capitolo(scene[i - 1]) or capitolo(scene[i])
                      else ("fade", F) for i in range(1, len(scene))]
    # 1) inquadrature renderizzate (ognuna allungata della transizione in uscita, tranne la finale)
    files = []
    for i, s in enumerate(scene):
        extra = trans[i + 1][1] if i + 1 < len(scene) else 0
        files.append(render_inquadratura(prj, {**s, "durata_clip": s.get("durata_clip", 0)}, i, durate[i] + extra))
    # 2) catena di transizioni + sottotitoli
    ass = scrivi_ass(prj, frasi, T)
    inp, fc, prev, off = [], [], "0:v", 0.0
    for f in files:
        inp += ["-i", f]
    for i in range(1, len(files)):
        off += durate[i - 1]
        fc.append(f"[{prev}][{i}:v]xfade=transition={trans[i][0]}:duration={trans[i][1]}:offset={off:.3f}[x{i}]")
        prev = f"x{i}"
    fontsdir = str(FONT_DIR).replace("\\", "/").replace(":", "\\:")
    assp = str(ass).replace("\\", "/").replace(":", "\\:")
    ev_emoji = json.loads((lavoro(prj) / "emoji_eventi.json").read_text()) \
        if mix_attivo(prj) and (lavoro(prj) / "emoji_eventi.json").exists() else []
    for k, em in enumerate(ev_emoji):
        png = png_emoji(prj, em["emoji"], em["lato"])
        if not png:
            continue
        pp = str(png).replace("\\", "/").replace(":", "\\:")
        fc.append(f"movie='{pp}',format=rgba[em{k}]")
        fc.append(f"[{prev}][em{k}]overlay=x={em['x']}-w/2:y={em['y']}-h/2:"
                  f"enable='between(t,{em['inizio']},{em['fine']})'[eo{k}]")
        prev = f"eo{k}"
    fc.append(f"[{prev}]ass='{assp}':fontsdir='{fontsdir}',format=yuv420p[v]")
    script = lavoro(prj) / "xfade.txt"
    script.write_text(";\n".join(fc))
    contenuto_v = lavoro(prj) / "contenuto_video.mp4"
    print("  montaggio scene + sottotitoli...")
    ff(*inp, "-filter_complex_script", script, "-map", "[v]", "-c:v", "libx264", "-preset", "medium",
       "-crf", "16", "-r", FPS, contenuto_v)
    totale = T + c["durata_finale"]
    if durata(contenuto_v) < totale - 1.0:   # una scena troppo corta interrompe le transizioni: meglio fermarsi
        raise SystemExit(f"Montaggio troncato: {durata(contenuto_v):.1f} s di immagini su {totale:.1f} s di voce. "
                         "Controlla le inquadrature in lavoro/inquadrature/ (durate nel nome del file).")
    # 3) traccia voce con le pause
    vd = lavoro(prj, "voce")
    lista = vd / "lista.txt"
    righe = []
    for f in frasi:
        pad = vd / f"{f['n']:03d}_pad.wav"
        ff("-i", vd / f"{f['n']:03d}.wav", "-af", f"apad=whole_dur={f['scena']:.3f}", "-ar", "48000", "-ac", "1", pad)
        righe.append(f"file '{pad.name}'")
    lista.write_text("\n".join(righe))
    voce = lavoro(prj) / "voce_completa.wav"
    ff("-f", "concat", "-safe", "0", "-i", lista, "-af", f"apad=whole_dur={totale:.3f}", "-ar", "48000", voce)
    # 4) musica con ducking + loudness -14 LUFS
    brani = sorted([x for x in (BASE / "musiche").glob("*") if x.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")])
    mix = lavoro(prj) / "audio_mix.wav"
    if brani or p.get("musica_brani"):
        if p.get("musica_brani"):   # regola: sottofondi solo da "00 MUSICA", piu' brani nello stesso video
            print(f"  musica da 00 MUSICA: {', '.join(p['musica_brani'])}")
            brano = musica_mescolata(p["musica_brani"], totale, lavoro(prj) / "musica_continua.wav")
        else:
            brano = BASE / "musiche" / p["musica"] if p.get("musica") else brani[zlib.crc32(prj.name.encode()) % len(brani)]
            print(f"  musica: {brano.name} (ATTENZIONE: non viene da 00 MUSICA, usa \"musica_brani\")")
            brano = musica_continua(brano, totale, lavoro(prj) / "musica_continua.wav")
        fcx = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={c['musica_volume']},"
               f"afade=t=in:d=1.5[m];[0:a]aformat=channel_layouts=stereo,asplit=2[v1][v2];"
               f"[m][v1]sidechaincompress=threshold=0.02:ratio=12:attack=20:release=500:makeup=1[md];"
               f"[v2][md]amix=inputs=2:duration=first:normalize=0,"
               f"afade=t=out:st={totale - 2.5:.2f}:d=2.5[a]")
        ff("-i", voce, "-i", brano, "-filter_complex", fcx, "-map", "[a]",
           "-t", f"{totale:.3f}", mix)
    else:
        print("  ATTENZIONE: cartella musiche vuota, video senza musica di sottofondo.")
        ff("-i", voce, "-ac", "2", mix)
    if mix_attivo(prj):   # effetti sonori dei cartelli (pop, whoosh, ding) sotto la voce
        sfx = traccia_sfx(prj, totale)
        if sfx:
            con_sfx = lavoro(prj) / "audio_mix_sfx.wav"
            ff("-i", mix, "-i", sfx, "-filter_complex",
               f"[1:a]volume={c['sfx_volume']}[s];[0:a][s]amix=inputs=2:duration=first:normalize=0[a]",
               "-map", "[a]", con_sfx)
            mix = con_sfx
    audio = lavoro(prj) / "audio_finale.wav"
    loudnorm(mix, audio, c["lufs"])
    contenuto = lavoro(prj) / "contenuto.mp4"
    ff("-i", contenuto_v, "-i", audio, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
       "-b:a", "192k", "-ar", "48000", "-shortest", contenuto)
    # 5) gancio + intro intoccabile + resto (regola di David: il logo arriva DOPO il gancio, verso i 20 s)
    intro = ASSETS / c["intro"]
    out = prj / "video.mp4"
    prima = frasi[0]["sezione"]
    t_gancio = next((f["inizio"] for f in frasi if f["sezione"] != prima), 0.0)
    if intro.exists():
        print(f"  gancio ({t_gancio:.1f} s) + intro + contenuto...")
        ha_audio = bool(run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                             "stream=index", "-of", "csv=p=0", intro]).stdout.strip())
        ia = "[0:a]" if ha_audio else "[ia]"
        pre = "" if ha_audio else f"anullsrc=r=48000:cl=stereo,atrim=0:{durata(intro):.3f}[ia];"
        sf = 0.3  # sfumatura della musica sul taglio (la voce e' gia' in pausa a fine sezione)
        fcx = (pre + f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
               f"fps={FPS},setsar=1,format=yuv420p[iv];{ia}aresample=48000,aformat=channel_layouts=stereo[ia2];"
               f"[1:v]split=2[c1][c2];[1:a]aformat=channel_layouts=stereo,asplit=2[d1][d2];"
               f"[c1]trim=0:{t_gancio:.3f},setpts=PTS-STARTPTS[gv];"
               f"[d1]atrim=0:{t_gancio:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={t_gancio - sf:.3f}:d={sf}[ga];"
               f"[c2]trim=start={t_gancio:.3f},setpts=PTS-STARTPTS[rv];"
               f"[d2]atrim=start={t_gancio:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={sf}[ra];"
               f"[gv][ga][iv][ia2][rv][ra]concat=n=3:v=1:a=1[v][a]")
        ff("-i", intro, "-i", contenuto, "-filter_complex", fcx, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-maxrate", "12M", "-bufsize", "24M",
           "-profile:v", "high", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out)
        durata_intro = durata(intro)
    else:
        print(f"  ATTENZIONE: {intro.name} non trovata in assets/, video senza intro.")
        ff("-i", contenuto, "-c", "copy", "-movflags", "+faststart", out)
        durata_intro = 0.0
    info = {"durata_intro": durata_intro, "inizio_intro": t_gancio, "durata_totale": durata(out),
            "sezioni": {}}
    for f in frasi:
        info["sezioni"].setdefault(f["sezione"], 0.0 if f["sezione"] == prima else durata_intro + f["inizio"])
    (lavoro(prj) / "info.json").write_text(json.dumps(info, indent=1, ensure_ascii=False))
    print(f"Video pronto: {out}  ({info['durata_totale']:.1f} s)")


def loudnorm(src, dst, lufs):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-af",
                        f"loudnorm=I={lufs}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
    ff("-i", src, "-af", f"loudnorm=I={lufs}:TP=-1.5:LRA=11:measured_I={m['input_i']}:"
       f"measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
       f"offset={m['target_offset']}:linear=true", "-ar", "48000", dst)


# ---------------------------------------------------------------- controllo qualita'

def cmd_controllo(prj):
    video = prj / "video.mp4"
    d = lavoro(prj, "controllo")
    for x in d.glob("*.jpg"):
        x.unlink()
    ff("-i", video, "-vf", "fps=1/2,scale=384:-2", d / "f_%04d.jpg")
    frame = sorted(d.glob("f_*.jpg"))
    # fogli provini 4x4 (ogni foglio = 32 secondi) per la revisione visiva
    ff("-framerate", "1", "-i", d / "f_%04d.jpg", "-vf",
       "drawtext=fontfile='" + str(FONT_BOLD).replace("\\", "/").replace(":", "\\:") + "':text='%{eif\\:n*2\\:d}s':x=8:y=8:"
       "fontsize=22:fontcolor=white:box=1:boxcolor=black@0.6,tile=4x4:padding=6:color=white",
       d / "provini_%02d.jpg")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf",
                        "blackdetect=d=0.25:pix_th=0.08", "-an", "-f", "null", "-"], capture_output=True, text=True)
    neri = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)
    timeline = json.loads((lavoro(prj) / "timeline.json").read_text())
    ids = [s["id"] for s in timeline]
    doppi = sorted({i for i in ids if ids.count(i) > 1})
    c = cfgp(prj)
    lunghe = [(s["frase"], s["durata"]) for s in timeline if s["tipo"] != "cartello"
              and s["durata"] > (c["max_foto"] if s["tipo"] == "foto" and not s.get("ia") else c["max_inquadratura"]) + 0.01]
    lufs = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "ebur128=peak=true",
                           "-f", "null", "-"], capture_output=True, text=True).stderr
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", lufs)
    rep = [f"Fotogrammi estratti: {len(frame)} (uno ogni 2 s) -> lavoro/controllo/provini_*.jpg",
           f"Fotogrammi neri: {neri or 'nessuno'}",
           f"Clip ripetute: {doppi or 'nessuna'}",
           f"Inquadrature oltre il limite: {lunghe or 'nessuna'}",
           f"Loudness integrata video completo: {m[-1] if m else '?'} LUFS"]
    (d / "report.txt").write_text("\n".join(rep) + "\n")
    print("\n".join(rep))


# ---------------------------------------------------------------- miniatura e testi

def cmd_miniatura(prj):
    p = progetto(prj)
    # i cartelli dello stile mix non hanno un'immagine: la miniatura usa la prima immagine vera della frase
    timeline = [s for s in json.loads((lavoro(prj) / "timeline.json").read_text()) if s["tipo"] != "cartello"]
    scelta = next((i for i, s in enumerate(timeline) if s["frase"] == p.get("miniatura_frase", 2)), 0)
    s = timeline[scelta]
    sfondo = lavoro(prj) / "miniatura_sfondo.jpg"
    src = prj / s["file"]
    if s["tipo"] == "video":
        ff("-ss", f"{min(2.0, s['durata_clip'] / 2):.2f}", "-i", src, "-frames:v", "1", sfondo)
    else:
        shutil.copy(src, sfondo)
    TW, TH = 1280, 720
    bg = Image.open(sfondo).convert("RGB")
    r = max(TW / bg.width, TH / bg.height)
    bg = bg.resize((int(bg.width * r) + 1, int(bg.height * r) + 1), Image.LANCZOS)
    ox = int((bg.width - TW) * p.get("miniatura_allineamento", 0.65))
    bg = bg.crop((ox, (bg.height - TH) // 2, ox + TW, (bg.height - TH) // 2 + TH))
    # velatura verde scura a sinistra per far risaltare la scritta
    vel = Image.new("L", (TW, TH))
    dv = ImageDraw.Draw(vel)
    for x in range(TW):
        dv.line([(x, 0), (x, TH)], fill=int(235 * max(0, 1 - x / (TW * 0.72)) ** 0.8))
    bg = Image.composite(Image.new("RGB", (TW, TH), (16, 52, 30)), bg, vel)
    d = ImageDraw.Draw(bg)
    righe = p.get("miniatura_testo", ["SEMPRE", "STANCO?"])
    y = 70
    for i, riga in enumerate(righe):
        size = 150 if len(riga) <= 8 else 118
        fnt = ImageFont.truetype(str(FONT_XBOLD), size)
        col = MENTA if i == len(righe) - 1 else BIANCO
        d.text((60, y), riga, font=fnt, fill=col, stroke_width=8, stroke_fill=SCURO)
        y += int(size * 1.02)
    badge = p.get("miniatura_badge", "7 MOSSE")
    fb = ImageFont.truetype(str(FONT_XBOLD), 72)
    bw = d.textlength(badge, font=fb) + 70
    d.rounded_rectangle([60, y + 25, 60 + bw, y + 145], radius=24, fill=VERDE, outline=MENTA, width=5)
    d.text((60 + bw / 2, y + 85), badge, font=fb, fill=BIANCO, anchor="mm")
    logo = ASSETS / "logo.png"
    if logo.exists():
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((220, 110))
        bg.paste(lg, (TW - lg.width - 30, TH - lg.height - 25), lg)
    bg.save(prj / "miniatura.jpg", quality=92)
    print(f"Miniatura pronta: {prj / 'miniatura.jpg'}")


def cmd_testi(prj):
    p = progetto(prj)
    info = json.loads((lavoro(prj) / "info.json").read_text())
    nomi = p.get("capitoli", {})
    # il video si apre col gancio (l'intro col logo viene dopo): primo capitolo = gancio a 0:00
    cap = [(t, nomi.get(sez, sez.title())) for sez, t in info["sezioni"].items()]
    cap[0] = (0.0, cap[0][1])
    # YouTube: ogni capitolo di almeno 10 secondi
    fine = info["durata_totale"]
    ok = []
    for i, (t, nome) in enumerate(cap):
        nxt = cap[i + 1][0] if i + 1 < len(cap) else fine
        if ok and nxt - t < 10:
            continue  # troppo corto: resta dentro il capitolo precedente
        ok.append((t, nome))
    capitoli = [f"{ts_yt(t)} {nome}" for t, nome in ok]
    desc = p.get("descrizione", "").replace("{CAPITOLI}", "\n".join(capitoli)).replace("{LINK}", p.get("link", ""))
    tag = tag_youtube(p)
    txt = ["TITOLO", p.get("titolo", ""), "", "DESCRIZIONE", desc, "", "TAG", ", ".join(tag), ""]
    (prj / "titolo-descrizione-tag.txt").write_text("\n".join(txt), encoding="utf-8")
    print(f"Testi pronti: {prj / 'titolo-descrizione-tag.txt'}")
    controllo_seo(prj, p, desc, tag)


MARCHI = ["Benessere Network", "Etna Wellness"]


def _pulisci(t):
    return re.sub(r"\s+", " ", re.sub(r"[#\"<>,]", " ", t)).strip(" -:|!?.").strip()


def tag_youtube(p):
    """Tag in ordine di forza: titolo intero, pezzi del titolo, parola chiave, correlate, ricerche reali
    (intento di ricerca), tag del progetto, marchi in fondo. Max 500 caratteri come conta YouTube
    (le frasi con spazi valgono 2 caratteri in piu' per le virgolette, piu' le virgole)."""
    titolo = _pulisci(p.get("titolo", "").lower())
    pezzi = [_pulisci(x.lower()) for x in re.split(r"[:|\-–—]", p.get("titolo", "")) if len(x.strip()) > 3]
    candidati = [titolo] + pezzi + [p.get("keyword", "")] + p.get("keyword_correlate", []) \
        + p.get("ricerche", []) + p.get("tag", []) + MARCHI
    out, visti, tot = [], set(), 0
    for t in candidati:
        t = _pulisci(t)
        k = t.lower()
        if not t or k in visti or len(t) > 100:
            continue
        costo = len(t) + (2 if " " in t else 0) + (1 if out else 0)
        if tot + costo > 500:
            continue
        out.append(t)
        visti.add(k)
        tot += costo
    return out


def controllo_seo(prj, p, desc, tag):
    """Coerenza articolo <-> parlato <-> titolo <-> descrizione <-> tag. Scrive controllo-seo.txt."""
    norm = lambda x: re.sub(r"\s+", " ", x.lower().replace("&", " e ")).strip()
    kw = norm(p.get("keyword", ""))
    parlato = norm(" ".join(f["testo"] for f in leggi_copione(prj)))
    frasi = leggi_copione(prj)
    gancio = [f for f in frasi if f["sezione"] == frasi[0]["sezione"]]
    parole = lambda x: re.sub(r"[^\w&' ]", " ", x).split()
    testo_gancio = " ".join(parole(norm(" ".join(f["testo"] for f in gancio))))
    prime_parole = " ".join(parole(norm(" ".join(f["testo"] for f in frasi)))[:20 + len(kw.split())])
    ultima = frasi[-1]["sezione"]
    corpo = norm(" ".join(f["testo"] for f in frasi if f["sezione"] not in (frasi[0]["sezione"], ultima)))
    titolo, d = norm(p.get("titolo", "")), norm(desc)
    tagl = [norm(t) for t in tag]
    righe, problemi = [], 0

    def check(ok, testo):
        nonlocal problemi
        righe.append(("OK   " if ok else "MANCA") + " " + testo)
        problemi += 0 if ok else 1

    if not kw:
        check(False, "keyword principale in progetto.json (campo \"keyword\", la stessa dell'articolo)")
    else:
        check(kw in titolo, f"keyword '{kw}' nel titolo")
        check(kw in d[:200], f"keyword nelle prime 2 righe della descrizione")
        check(kw in prime_parole, f"keyword detta nelle prime 20 parole del gancio")
        check(parlato.count(kw) >= 2, f"keyword detta almeno 2 volte nel video (ora {parlato.count(kw)})")
        check(kw in tagl, "keyword tra i tag")
        tagkw = "#" + re.sub(r"[^\w]", "", kw)   # l'apostrofo spezzerebbe l'hashtag
        check(tagkw in d, f"hashtag {tagkw} in descrizione")
    check(norm(_pulisci(p.get("titolo", ""))) in tagl, "titolo intero tra i tag")
    for c in p.get("keyword_correlate", []):
        c = norm(c)
        check(c in d or c in parlato, f"correlata '{c}' nella descrizione o nel parlato")
    altre = [norm(x) for x in p.get("keyword_correlate", []) + p.get("ricerche", [])]
    check(any(x in testo_gancio for x in altre), "almeno una correlata o ricerca detta nel gancio")
    info = lavoro(prj) / "info.json"
    if info.exists():
        tg = json.loads(info.read_text()).get("inizio_intro", 0)
        check(12 <= tg <= 28, f"gancio di 15-25 s prima dell'intro col logo (ora {tg:.1f} s)")
    check(bool(re.search(r"comment|scrivimi qui sotto|scrivilo qui sotto", corpo))
          or bool(re.search(r"iscriv", corpo)), "CTA parlata a meta' video (commenta se anche tu... / iscriviti)")
    check("iscriv" in parlato, "invito a iscriversi al canale detto nel video")
    check("comment" in parlato, "invito a commentare detto nel video")
    check(len(p.get("ricerche", [])) >= 3, "almeno 3 ricerche reali (\"come fare a...\", \"come risolvere...\")")
    check(bool(p.get("link")) and p.get("link", "") in desc, "link all'articolo in descrizione")
    tot = sum(len(t) + (2 if " " in t else 0) for t in tag) + max(0, len(tag) - 1)
    righe.append(f"INFO  {len(tag)} tag, {tot}/500 caratteri")
    (prj / "controllo-seo.txt").write_text("\n".join(righe) + "\n", encoding="utf-8")
    print(f"Controllo SEO: {problemi} da sistemare (vedi controllo-seo.txt)")
    for r in righe:
        if r.startswith("MANCA"):
            print("  " + r)


# ---------------------------------------------------------------- main

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "scegli-voce":
        c = cfg()
        c["voce"] = sys.argv[2]
        save_cfg(c)
        print(f"Voce salvata: {sys.argv[2]}")
        return
    prj = Path(sys.argv[2])
    if not prj.is_absolute():
        prj = (BASE / "progetti" / prj) if (BASE / "progetti" / prj).exists() else prj.resolve()
    if cmd == "escludi":
        f = lavoro(prj) / "esclusi.json"
        es = set(json.loads(f.read_text())) if f.exists() else set()
        es.update(sys.argv[3:])
        f.write_text(json.dumps(sorted(es)))
        cmd_visual(prj)
        cmd_monta(prj)
        cmd_controllo(prj)
        return
    passi = {"ia": [cmd_ia], "voci": [cmd_voci], "voce": [cmd_voce], "visual": [cmd_visual], "monta": [cmd_monta],
             "controllo": [cmd_controllo], "miniatura": [cmd_miniatura], "testi": [cmd_testi],
             "tutto": [cmd_voce, cmd_visual, cmd_monta, cmd_controllo, cmd_miniatura, cmd_testi],
             "audio": [cmd_voce, cmd_audio]}
    if cmd not in passi:
        raise SystemExit(__doc__)
    for fn in passi[cmd]:
        print(f"== {fn.__name__[4:]} ==")
        fn(prj)


if __name__ == "__main__":
    main()
