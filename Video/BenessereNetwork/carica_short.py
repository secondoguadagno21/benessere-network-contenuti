#!/usr/bin/env python3
"""Carica su YouTube gli short fatti da short.py e ne pubblica il primo commento.

  python3 carica_short.py PROGETTO s1 --pubblica-alle 2026-12-28T18:30:00+01:00   (programmato)
  python3 carica_short.py PROGETTO s1 --subito                                    (pubblico adesso)
  python3 carica_short.py PROGETTO s1 --commento                                  (primo commento, a video pubblico)

Esiti in PROGETTO/shorts_youtube.json. Descrizione e commento puntano al contatto (regola di David):
WhatsApp per informazioni, prodotti o consulenza, e lo shop. Nessun claim, nessuna promessa di guadagno.
"""
import argparse, json, sys
from datetime import date, datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from carica_youtube import token  # noqa: E402

BASE = Path(__file__).parent
WA = "https://wa.me/393534925348"
SHOP = "https://shop.benesserenetwork.com/"


def testi(prj, c, p):
    titolo = c["titolo"].strip()
    if "#shorts" not in titolo.lower():
        titolo = f"{titolo} #shorts"
    if len(titolo) > 100:
        raise SystemExit(f"{c['id']}: titolo oltre 100 caratteri ({len(titolo)}).")
    kw = p.get("keyword", "benessere").replace(" ", "")
    lungo = ""
    yj = prj / "youtube.json"
    if yj.exists():
        lungo = f"\n▶️ Il video completo: {json.loads(yj.read_text())['url']}"
    desc = c.get("descrizione") or (
        f"{c['titolo'].split('(')[0].strip()}\n\n"
        f"💬 Vuoi informazioni, acquistare i prodotti o una consulenza? Scrivimi su WhatsApp 👉 {WA}\n"
        f"🌿 Lo shop: {p.get('link', SHOP)}{lungo}\n\n"
        f"#{kw} #benessere #shorts\n\n"
        "ℹ️ Chi parla è un Distributore Indipendente Etna Wellness. Le informazioni di questo video non sostituiscono "
        "il parere del medico; gli integratori non sostituiscono una dieta varia ed equilibrata.")
    tag = [c["titolo"].split("(")[0].strip()[:90], p.get("keyword", ""), *p.get("keyword_correlate", [])[:4],
           "benessere", "consigli benessere", "Benessere Network", "shorts"]
    return titolo, desc, [t for t in tag if t]


def commento(c):
    return c.get("commento") or (
        f"{c.get('domanda', 'Ti è stato utile? Scrivimi qui sotto la tua domanda 👇')}\n\n"
        f"💬 Informazioni, prodotti o una consulenza? Scrivimi su WhatsApp 👉 {WA}\n"
        f"🌿 Lo shop: {SHOP}")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("progetto"); a.add_argument("short")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--pubblica-alle"); g.add_argument("--subito", action="store_true"); g.add_argument("--commento", action="store_true")
    x = a.parse_args()
    prj = BASE / "progetti" / x.progetto
    p = json.loads((prj / "progetto.json").read_text(encoding="utf-8"))
    c = next(s for s in json.loads((prj / "shorts.json").read_text(encoding="utf-8")) if s["id"] == x.short)
    esiti_f = prj / "shorts_youtube.json"
    esiti = json.loads(esiti_f.read_text()) if esiti_f.exists() else {}
    h = {"Authorization": f"Bearer {token()}"}

    if x.commento:
        e = esiti[x.short]
        if e.get("commento"):
            print("Commento gia' pubblicato."); return
        r = requests.post("https://www.googleapis.com/youtube/v3/commentThreads", params={"part": "snippet"}, headers=h,
                          json={"snippet": {"videoId": e["id"], "topLevelComment": {"snippet": {"textOriginal": commento(c)}}}}, timeout=60)
        if not r.ok:
            raise SystemExit(f"Commento NON pubblicato ({r.status_code}): {r.text[:300]}")
        e["commento"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
        esiti_f.write_text(json.dumps(esiti, indent=1, ensure_ascii=False))
        print(f"Commento pubblicato su {e['url']}"); return

    if x.short in esiti:
        print(f"Gia' caricato: {esiti[x.short]['url']}"); return
    video = prj / f"short_{x.short}.mp4"
    titolo, desc, tag = testi(prj, c, p)
    st = {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    stato = "pubblico"
    if x.pubblica_alle:
        utc = datetime.fromisoformat(x.pubblica_alle).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        st.update(privacyStatus="private", publishAt=utc); stato = f"programmato {x.pubblica_alle}"
    meta = {"snippet": {"title": titolo, "description": desc, "tags": tag, "categoryId": "26",
                        "defaultLanguage": "it", "defaultAudioLanguage": "it"},
            "status": st,
            "recordingDetails": {"locationDescription": "Italia",
                                 "location": {"latitude": 41.8719, "longitude": 12.5674, "altitude": 0},
                                 "recordingDate": date.today().isoformat() + "T00:00:00Z"}}
    r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos",
                      params={"uploadType": "resumable", "part": "snippet,status,recordingDetails", "notifySubscribers": "true"},
                      headers={**h, "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
                               "X-Upload-Content-Length": str(video.stat().st_size)}, json=meta, timeout=60)
    if not r.ok:
        raise SystemExit(f"YouTube errore {r.status_code}: {r.text[:500]}")
    with open(video, "rb") as fh:
        u = requests.put(r.headers["Location"], data=fh, headers={**h, "Content-Type": "video/mp4"}, timeout=1800)
    if not u.ok:
        raise SystemExit(f"Upload fallito {u.status_code}: {u.text[:500]}")
    vid = u.json()["id"]
    esiti[x.short] = {"id": vid, "url": f"https://www.youtube.com/shorts/{vid}", "stato": stato, "titolo": titolo}
    esiti_f.write_text(json.dumps(esiti, indent=1, ensure_ascii=False))
    print(f"Short caricato ({stato}): https://www.youtube.com/shorts/{vid}")


if __name__ == "__main__":
    main()
