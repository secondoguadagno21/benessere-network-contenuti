#!/usr/bin/env python3
"""Mette il primo commento (primo-commento.txt) su un video gia' pubblico. Mai due volte.
Uso: python primo_commento.py PROGETTO [--prova]"""
import json, sys
from datetime import datetime

import requests
import auto_video as A


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    prj = A.BASE / "progetti" / sys.argv[1]
    y = json.loads((prj / "youtube.json").read_text(encoding="utf-8"))
    if y.get("primo_commento"):
        raise SystemExit(f"Gia' messo: {y['primo_commento']}")
    testo = (prj / "primo-commento.txt").read_text(encoding="utf-8").strip()
    A.chiavi()
    import carica_youtube as C
    api, h = "https://www.googleapis.com/youtube/v3/", {"Authorization": f"Bearer {C.token()}"}
    r = requests.get(api + "videos", params={"part": "status,snippet", "id": y["id"]}, headers=h, timeout=30)
    r.raise_for_status()
    if not r.json()["items"]:
        raise SystemExit("FERMO: video non trovato.")
    v = r.json()["items"][0]
    if v["status"]["privacyStatus"] != "public":
        raise SystemExit(f"FERMO: il video non e' ancora pubblico ({v['status']['privacyStatus']}, "
                         f"uscita {v['status'].get('publishAt')}).")
    r = requests.get(api + "commentThreads", headers=h, timeout=30,
                     params={"part": "snippet", "videoId": y["id"], "maxResults": 100})
    r.raise_for_status()
    canale = v["snippet"]["channelId"]
    miei = [c for c in r.json().get("items", []) if c["snippet"]["topLevelComment"]["snippet"]
            .get("authorChannelId", {}).get("value") == canale]
    if miei:
        print("Il canale ha gia' commentato: non ne metto un altro.")
        if "--prova" in sys.argv:
            return
    elif "--prova" in sys.argv:
        print("Prova: metterei il commento.\n" + testo)
        return
    else:
        C.commenta(prj, testo)
    y.update(privacy="public", primo_commento=datetime.now(A.ROMA).isoformat(timespec="minutes"))
    A.scrivi_yt(prj, y)


if __name__ == "__main__":
    main()
