"""Lecture des tickets de la billetterie externe (réservation -> billets individuels)."""
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

MAX_BILLETS = 60


class TicketErreur(Exception):
    pass


# ---------- Liens et codes ----------

def _segments(texte):
    p = urlparse(texte)
    if p.scheme in ("http", "https") and p.netloc:
        return [s for s in p.path.split("/") if s]
    return None


def analyser_lien(texte):
    """« https://site/billet/CODE/ » -> « CODE ». Un code seul est renvoyé tel quel."""
    texte = (texte or "").strip()
    segs = _segments(texte)
    if segs is not None:
        return segs[-1] if segs else None
    return texte or None


def type_lien(texte):
    """('reservation'|'billet'|None, code)"""
    segs = _segments((texte or "").strip())
    if segs and len(segs) >= 2 and segs[-2] in ("reservation", "billet", "qr", "pdf"):
        return ("reservation" if segs[-2] == "reservation" else "billet"), segs[-1]
    return None, analyser_lien(texte)


def candidats(texte):
    """Valeurs à essayer pour reconnaître un scan : lien complet, code seul, etc."""
    texte = (texte or "").strip()
    if texte.upper().startswith("BP:"):
        return [texte[3:].strip()]
    segs = _segments(texte)
    if segs:
        return segs[::-1][:3] + [texte]
    return [texte]


def hote_autorise(url):
    p = urlparse((url or "").strip())
    hotes = [h.strip().lower() for h in getattr(settings, "TICKETS_HOTES", []) if h.strip()]
    return p.scheme == "https" and (p.hostname or "").lower() in hotes


# ---------- Téléchargement (limité à la billetterie déclarée) ----------

class _SansRedirection(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def telecharger(url, timeout=30):
    if not hote_autorise(url):
        raise TicketErreur("Site de billetterie non autorisé.")
    if not url.endswith("/"):
        url += "/"
    try:
        with build_opener(_SansRedirection).open(Request(url, headers={"User-Agent": "BuffetPass/1.0"}), timeout=timeout) as r:
            return r.read(1_500_000).decode("utf-8", "replace")
    except HTTPError as e:
        raise TicketErreur(f"La billetterie a répondu {e.code}.")
    except Exception as e:  # réseau, délai dépassé, etc.
        raise TicketErreur(f"Billetterie injoignable ({type(e).__name__}).")


# ---------- Lecture d'une page ----------

_BLOCS = re.compile(r"</?(?:p|div|h[1-6]|li|ul|ol|br|tr|td|th|section|article|header|footer|main|nav|table)\b[^>]*>", re.I)


def _lignes(html):
    html = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
    html = _BLOCS.sub("\n", html)
    html = re.sub(r"<[^>]+>", " ", html)
    lignes = [re.sub(r"\s+", " ", ligne).strip() for ligne in unescape(html).split("\n")]
    return [ligne for ligne in lignes if ligne]


def lire_page(html):
    lignes = _lignes(html)
    texte = " ".join(lignes)
    bas = texte.lower()
    ref = re.search(r"VT-[0-9A-Fa-f]{12}", texte)
    num = re.search(r"(VT-[0-9A-Fa-f]{12})\s*/\s*(\d+)", texte)
    if "paiement confirmé" in bas:
        paye = True
    elif re.search(r"expir|annul|en attente|échou|echou", bas):
        paye = False
    else:
        paye = None

    nom = evenement = ""
    for i, ligne in enumerate(lignes):
        if ligne.lower() == "participant" and i + 1 < len(lignes):
            nom = lignes[i + 1]
        if "accès personnel" in ligne.lower() and i + 1 < len(lignes):
            evenement = lignes[i + 1]
        if ligne.lower().startswith("montant de la réservation") and i > 0 and " · " in lignes[i - 1]:
            nom, _, evenement = lignes[i - 1].partition(" · ")
    return {
        "reference": ref.group(0).upper() if ref else "",
        "numero": int(num.group(2)) if num else None,
        "codes": list(dict.fromkeys(re.findall(r"/billet/([A-Za-z0-9_-]{16,})", html))),
        "paye": paye,
        "nom": nom.strip(),
        "evenement": evenement.strip(),
    }


def _ligne(code="", lien="", nom="", reference="", numero=1, total=1, paye=None, evenement="", note=""):
    return dict(code=code, lien=lien, nom=nom, reference=reference, numero=numero, total=total,
                paye=paye, evenement=evenement, note=note)


def _origine(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _lire_billet(origine, code, numero, total, nom_defaut, reference, paye):
    lien = f"{origine}/billet/{code}/"
    try:
        page = lire_page(telecharger(lien))
    except TicketErreur as e:
        return _ligne(code, lien, nom_defaut, reference, numero, total, paye, note=str(e))
    return _ligne(
        code, lien, page["nom"] or nom_defaut, page["reference"] or reference,
        page["numero"] or numero, total, paye if page["paye"] is None else page["paye"], page["evenement"],
    )


def resoudre(saisie):
    """Transforme un lien de réservation, de billet ou un simple code en lignes de billets à inscrire."""
    saisie = (saisie or "").strip()
    genre, code = type_lien(saisie)
    if not saisie.lower().startswith("http") or not hote_autorise(saisie):
        return [_ligne(code or "", "", note="Lien non lu automatiquement : saisissez le nom et vérifiez le paiement vous-même.")]
    origine = _origine(saisie)
    try:
        page = lire_page(telecharger(saisie))
    except TicketErreur as e:
        return [_ligne(code or "", saisie if genre == "billet" else "", note=f"{e} Saisissez les infos à la main.")]

    if genre == "reservation":
        codes = page["codes"][:MAX_BILLETS]
        if not codes:
            note = "Réservation non payée ou expirée : aucun billet." if page["paye"] is not True else "Aucun billet trouvé sur la page."
            return [_ligne("", "", page["nom"], page["reference"], paye=False if page["paye"] is not True else None,
                           evenement=page["evenement"], note=note)]
        with ThreadPoolExecutor(max_workers=5) as pool:
            return list(pool.map(
                lambda it: _lire_billet(origine, it[1], it[0], len(codes), page["nom"], page["reference"], page["paye"]),
                enumerate(codes, 1),
            ))
    return [_ligne(code or "", saisie, page["nom"], page["reference"], page["numero"] or 1, 1,
                   page["paye"], page["evenement"])]
