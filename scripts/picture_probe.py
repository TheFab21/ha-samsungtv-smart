#!/usr/bin/env python3
"""Sonde les reglages image par IP Control (port 1516), sans SmartThings — v2.

  python3 picture_probe.py IP_DE_LA_TV ["etiquette d'etat"]

La TV doit etre ALLUMEE sur une vraie source (HDMI/TV), PAS en Art Mode.
A chaque reglage : la sonde releve d'abord l'etat (mode image, source, taille,
HDR, mode jeu, Auto Motion Plus), lit la valeur, puis REECRIT la valeur actuelle
et essaie les valeurs du menu Samsung. Elle remet toujours la valeur de depart.

Le but est d'obtenir des faits REELS (quels reglages repondent, avec quelles
vraies valeurs, dans quel etat) sur TES Frames. Relance-la dans plusieurs etats :
  - source HDMI en SDR, puis avec un contenu HDR ;
  - differents modes image (Standard, Film, Dynamique) ;
  - Auto Motion Plus sur Personnalise (pour flou / tremblement).
Donne une etiquette a chaque run, ex. "hdmi sdr standard".

Le jeton reste dans un fichier local prive ; il n'est jamais affiche.
"""

import http.client
import json
import os
import pathlib
import re
import ssl
import sys
import time

# Lecture seule (on releve juste la valeur, on n'ecrit pas) :
READ_ONLY = [
    ("gameModeControl", "gameMode"),
    ("colorSpaceGamutControl", "colorSpaceGamut"),
    ("gammaModeControl", "gammaMode"),
    ("AMP.blurReductionControl", "AMP.blurReduction"),
    ("AMP.judderReductionControl", "AMP.judderReduction"),
    ("autoPowerOffControl", "autoPowerOff"),
]
# Lecture + ecriture : on essaie les valeurs du menu, puis on remet la valeur de depart.
WRITE = [
    ("autoMotionPlusControl", "autoMotionPlus", ["Off", "Auto", "Custom"]),
    ("filmModeControl", "filmMode", ["Off", "Auto"]),
    ("digitalCleanViewControl", "digitalCleanView", ["Off", "Standard", "High"]),
    ("hdmiBlackLevelControl", "hdmiBlackLevel", ["Normal", "Low", "Auto"]),
    ("contrastEnhancerControl", "contrastEnhancer", ["Off", "Low", "High"]),
    ("localDimmingControl", "localDimming", ["Low", "Standard", "High"]),
    ("peakBrightnessControl", "peakBrightness", ["Off", "Medium", "High"]),
    ("colorSpaceControl", "colorSpace", ["Auto", "Normal", "Native", "Custom"]),
    ("HDRToneMappingControl", "HDRToneMapping", ["Static", "Active"]),
]
# Dependent d'Auto Motion Plus = Personnalise : testes a part, dans cet etat.
CUSTOM_MOTION = [
    ("digitalCleanViewControl", "digitalCleanView", ["Off", "Standard", "High"]),
    ("AMP.blurReductionControl", "AMP.blurReduction", [3, 10]),
    ("AMP.judderReductionControl", "AMP.judderReduction", [3, 10]),
    ("AMP.LEDClearMotionControl", "AMP.LEDClearMotion", ["Off", "On"]),
]
PAUSE = 1.0


class Tv:
    def __init__(self, host, port):
        self.host, self.port, self.token, self.legacy, self.n = (
            host,
            port,
            None,
            False,
            0,
        )

    def _post(self, body, timeout):
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        if self.legacy:
            ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        c = http.client.HTTPSConnection(
            self.host, self.port, timeout=timeout, context=ctx
        )
        try:
            c.putrequest("POST", "/", skip_accept_encoding=True)
            c.putheader("Accept", "application/json")
            c.putheader("Content-Type", "application/json")
            c.putheader("Content-Length", str(len(body)))
            c.endheaders()
            c.send(body)
            return json.loads(c.getresponse().read().decode("utf-8", "replace"))
        finally:
            c.close()

    def call(self, method, params=None, timeout=10):
        self.n += 1
        p = dict(params or {})
        if self.token:
            p["AccessToken"] = self.token
        req = {"jsonrpc": "2.0", "method": method, "id": self.n}
        if p:
            req["params"] = p
        body, last = json.dumps(req).encode(), "?"
        for _ in range(1 if method == "createAccessToken" else 4):
            try:
                d = self._post(body, timeout)
            except ssl.SSLError as ex:
                last, self.legacy = f"TLS {ex.reason}", True
            except (OSError, http.client.HTTPException, ValueError) as ex:
                last = type(ex).__name__
                time.sleep(1.5)
            else:
                err = d.get("error") or (
                    d if "code" in d and "result" not in d else None
                )
                if err:
                    return None, str(
                        err.get("code", err) if isinstance(err, dict) else err
                    )
                r = d.get("result")
                return (r if isinstance(r, dict) else {"value": r}), None
        return None, f"reseau:{last}"


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    host = sys.argv[1]
    label = sys.argv[2] if len(sys.argv) > 2 else ""
    tv = Tv(host, int(os.environ.get("TV_PORT", 1516)))
    log = []

    def out(line):
        print(line, flush=True)
        log.append(line)

    store = pathlib.Path.home() / (".picture_probe_" + re.sub(r"\W", "_", host))
    if store.exists():
        tv.token = store.read_text().strip()
    else:
        input(
            "Accepte la demande qui va s'afficher sur la TV. Entree pour commencer..."
        )
        r, e = tv.call("createAccessToken", timeout=60)
        if e or not r.get("AccessToken"):
            sys.exit(
                f"Appairage refuse ou sans reponse ({e}). TV hors Art Mode ? IP Remote actif ?"
            )
        fd = os.open(store, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(r["AccessToken"])
        tv.token = r["AccessToken"]

    r, e = tv.call("artModeControl")
    if e and e.startswith("reseau"):
        sys.exit(f"TV injoignable ({e}).")
    if r and "artModeOn" in r.values():
        sys.exit(
            "La TV est en Art Mode : mets-la sur une source HDMI ou TV, puis relance."
        )

    # --- etat courant, releve automatiquement ---
    st, e = tv.call("getTVStates")
    if e:
        sys.exit(f"La TV ne repond pas normalement (getTVStates : {e}).")
    pm = st.get("pictureMode", "?")
    hdr = "HDR" in str(pm)
    gm = (tv.call("gameModeControl")[0] or {}).get("gameMode", "?")
    amp = (tv.call("autoMotionPlusControl")[0] or {}).get("autoMotionPlus", "?")
    out("# ====== ETAT ======")
    out(f"# etiquette      : {label or '(aucune)'}")
    out(f"# source         : {st.get('inputSource')}")
    out(f"# mode image     : {pm}   (HDR detecte: {'oui' if hdr else 'non'})")
    out(f"# taille image   : {st.get('pictureSize')}")
    out(f"# mode jeu       : {gm}")
    out(f"# auto motion +  : {amp}")
    out("# ==================")

    out("## LECTURE SEULE")
    for method, field in READ_ONLY:
        r, e = tv.call(method)
        if e:
            out(f"{method:28} REFUSE {e}")
        else:
            out(f"{method:28} = {r.get(field)!r}")

    out("## LECTURE + ECRITURE (chaque valeur de depart est remise)")
    not_restored = []

    def essaie(tests):
        for method, field, values in tests:
            r, e = tv.call(method)
            if e:
                out(f"{method:28} lecture REFUSEE {e}")
                continue
            start = r.get(field)
            out(f"{method:28} lecture = {start!r}")
            if start is None:
                continue
            _, e = tv.call(method, {field: start})
            out(f"{'':28}   reecrit valeur actuelle {start!r} -> {e or 'OK'}")
            if e:
                continue
            time.sleep(PAUSE)
            try:
                for v in values:
                    if v == start:
                        continue
                    r, e = tv.call(method, {field: v})
                    time.sleep(PAUSE)
                    got, e2 = tv.call(method)
                    out(
                        f"{'':28}   {v!r:10} ecrit -> {e or 'OK'} ; relu {(got or {}).get(field, e2)!r}"
                    )
            finally:
                for _ in range(3):
                    tv.call(method, {field: start})
                    time.sleep(PAUSE)
                    got, _e = tv.call(method)
                    if got and got.get(field) == start:
                        out(f"{'':28}   remis a {start!r}")
                        break
                else:
                    out(f"{'':28}   !!! PAS REMIS : valeur de depart {start!r}")
                    not_restored.append(f"{field} = {start}")

    essaie(WRITE)
    if amp in ("Off", "Auto", "Custom"):
        out("## AVEC AUTO MOTION PLUS SUR PERSONNALISE (remis ensuite)")
        _, e = tv.call("autoMotionPlusControl", {"autoMotionPlus": "Custom"})
        if e:
            out(f"Personnalise REFUSE {e} : changement rapide de media actif ?")
        else:
            time.sleep(PAUSE)
            try:
                essaie(CUSTOM_MOTION)
            finally:
                for _ in range(3):
                    tv.call("autoMotionPlusControl", {"autoMotionPlus": amp})
                    time.sleep(PAUSE)
                    got, _e = tv.call("autoMotionPlusControl")
                    if got and got.get("autoMotionPlus") == amp:
                        out(f"Auto Motion Plus remis a {amp!r}")
                        break
                else:
                    not_restored.append(f"autoMotionPlus = {amp}")
    if not_restored:
        out("# A REMETTRE A LA MAIN dans le menu Image : " + ", ".join(not_restored))

    tag = re.sub(
        r"[^A-Za-z0-9]+", "_", (host.split(".")[-1] + "_" + (label or "run"))
    ).strip("_")
    name = f"picture_probe_{tag}.txt"
    pathlib.Path(name).write_text("\n".join(log) + "\n", encoding="utf-8")
    print(f"\nTermine. Envoie-moi {name}")


if __name__ == "__main__":
    main()
