import json
from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase

from . import services
from .models import Evenement, Inscription, Menu, Participant, Passage, Prestation, ReglePassage


class BuffetPassTests(TestCase):
    def setUp(self):
        self.agent = get_user_model().objects.create_user("agent", password="x")
        self.ev = Evenement.objects.create(nom="Brunch", date=date.today())
        self.dessert = Prestation.objects.create(evenement=self.ev, nom="Dessert", categorie="DESSERT")
        self.boisson = Prestation.objects.create(evenement=self.ev, nom="Boisson", categorie="BOISSON")
        self.menu = Menu.objects.create(evenement=self.ev, nom="Classique")
        ReglePassage.objects.create(menu=self.menu, prestation=self.dessert, max_passages=1)
        self.insc = Inscription.objects.create(
            participant=Participant.objects.create(nom="Doe", prenom="Jane"),
            evenement=self.ev, menu=self.menu, code_externe="EXT-1",
        )

    def test_reconnait_qr_buffetpass_et_ticket_externe(self):
        for code in (self.insc.payload_qr, self.insc.token, "EXT-1", "ext-1"):
            self.assertTrue(services.verifier(code, self.ev, self.agent)["ok"], code)
        self.assertFalse(services.verifier("inconnu", self.ev, self.agent)["ok"])
        self.assertEqual(Passage.objects.filter(statut=Passage.REFUSE, code_scanne="inconnu").count(), 1)

    def test_verification_ne_consomme_rien(self):
        for _ in range(3):
            services.verifier(self.insc.payload_qr, self.ev, self.agent)
        self.assertEqual(Passage.objects.filter(statut=Passage.ACCEPTE).count(), 0)

    def test_quota_respecte_et_refus_historise(self):
        self.assertTrue(services.confirmer(self.insc.id, self.dessert.id, self.agent, "a")["ok"])
        res = services.confirmer(self.insc.id, self.dessert.id, self.agent, "b")
        self.assertFalse(res["ok"])
        self.assertEqual(Passage.objects.filter(statut=Passage.ACCEPTE).count(), 1)
        self.assertEqual(Passage.objects.filter(statut=Passage.REFUSE).count(), 1)

    def test_double_validation_meme_request_id(self):
        r1 = services.confirmer(self.insc.id, self.dessert.id, self.agent, "same")
        r2 = services.confirmer(self.insc.id, self.dessert.id, self.agent, "same")
        self.assertTrue(r1["ok"] and r2["ok"] and r2["doublon"])
        self.assertEqual(Passage.objects.count(), 1)

    def test_prestation_hors_menu_refusee(self):
        self.assertFalse(services.confirmer(self.insc.id, self.boisson.id, self.agent, "x")["ok"])

    def test_api_exige_connexion_puis_fonctionne(self):
        url = "/api/verifier/"
        r = self.client.post(url, json.dumps({}), content_type="application/json")
        self.assertEqual(r.status_code, 401)
        self.client.force_login(self.agent)
        r = self.client.post(url, json.dumps({"code": "EXT-1", "evenement": self.ev.id}), content_type="application/json")
        self.assertTrue(r.json()["ok"])


from unittest import mock

from . import tickets

H = "https://ticket-event-dmqq.onrender.com"
RES = "aUWLqR8lN_zXLP6j1L_v2377Vp8pu0-13VwINcvUzog"
B1, B2 = "CdeFoAZuo-yuzDOeinvyr7btvZ-bSvJBVrN43DaicwE", "ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ"
PAGE_RES = f"""<html><body><h1>Vous y serez !</h1><p>Bellone Bamba · BRUNCH</p>
<p>Montant de la réservation<strong>6000 F CFA</strong>2 × PASS BRUNCH</p><p>Paiement confirmé. Vos billets sont disponibles.</p>
<a href="{H}/billet/{B1}/">Ouvrir le billet 1 / 2 →</a><a href="/billet/{B2}/">Ouvrir le billet 2 / 2 →</a></body></html>"""


def page_billet(nom, num):
    return f"""<html><body><p>Paiement confirmé</p><p>TICKET EVENT / ACCÈS PERSONNEL</p><h2>BRUNCH</h2><p>Participant</p><h3>{nom}</h3>
<p>PASS BRUNCH · 1 personne</p><img src="/qr/x/"><strong>VT-7E115176EF33 / {num}</strong></body></html>"""


PAGES = {
    f"{H}/reservation/{RES}/": PAGE_RES,
    f"{H}/billet/{B1}/": page_billet("Bellone Bamba", 1),
    f"{H}/billet/{B2}/": page_billet("Invité Deux", 2),
    f"{H}/reservation/expiree/": "<p>Pierre Blake · BRUNCH</p><p>Montant de la réservation 30000</p><h1>Réservation expirée</h1><p>VT-0EF67A478C2F</p>",
}


def faux_telechargement(url, timeout=30):
    if url not in PAGES:
        raise tickets.TicketErreur("introuvable")
    return PAGES[url]


@mock.patch("core.tickets.telecharger", faux_telechargement)
class TicketExterneTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user("chef", password="x", is_staff=True)
        self.ev = Evenement.objects.create(nom="Brunch annuel", date=date.today())
        self.menu = Menu.objects.create(evenement=self.ev, nom="Classique")
        self.dessert = Prestation.objects.create(evenement=self.ev, nom="Dessert")
        ReglePassage.objects.create(menu=self.menu, prestation=self.dessert, max_passages=1)

    def analyser(self, liens):
        self.client.force_login(self.staff)
        return self.client.post("/inscrire/", {"action": "analyser", "menu": self.menu.id, "liens": liens})

    def test_reservation_donne_un_billet_par_personne(self):
        r = self.analyser(f"{H}/reservation/{RES}/")
        b = r.context["billets"]
        self.assertEqual([(x["code"], x["nom"], x["numero"], x["total"], x["paye"]) for x in b],
                         [(B1, "Bellone Bamba", 1, 2, True), (B2, "Invité Deux", 2, 2, True)])
        self.assertEqual(b[0]["reference"], "VT-7E115176EF33")
        self.assertTrue(all(x["inclure"] and not x["autre_evenement"] for x in b))

    def test_reservation_expiree_non_inscriptible(self):
        b = self.analyser(f"{H}/reservation/expiree/").context["billets"]
        self.assertEqual((b[0]["paye"], b[0]["code"], b[0]["inclure"]), (False, "", False))

    def test_site_inconnu_ou_injoignable_saisie_manuelle(self):
        b = self.analyser("https://autre-site.com/billet/ABCDEFGHIJKLMNOPQRST/").context["billets"]
        self.assertEqual((b[0]["code"], b[0]["paye"], b[0]["inclure"]), ("ABCDEFGHIJKLMNOPQRST", None, False))

    def test_inscription_puis_scan_et_doublon(self):
        self.client.force_login(self.staff)
        data = {"action": "inscrire", "menu": self.menu.id, "count": 2}
        for i, (code, nom) in enumerate([(B1, "Bellone Bamba"), (B2, "Invité Deux")]):
            data.update({f"inclure-{i}": "on", f"code-{i}": code, f"nom-{i}": nom, f"reference-{i}": "VT-7E115176EF33",
                         f"numero-{i}": i + 1, f"total-{i}": 2, f"lien-{i}": f"{H}/billet/{code}/"})
        self.client.post("/inscrire/", data)
        self.client.post("/inscrire/", data)  # rejoué : aucun doublon
        self.assertEqual(Inscription.objects.count(), 2)
        for scan in (f"{H}/billet/{B1}/", B1, f"{H}/qr/{B1}/", B1.lower()):
            self.assertTrue(services.verifier(scan, self.ev, self.staff)["ok"], scan)
        v = services.verifier(B2, self.ev, self.staff)
        self.assertEqual((v["inscription"]["nom"], v["inscription"]["numero_billet"], v["inscription"]["total_billets"]), ("Invité Deux", 2, 2))
        # un billet = un quota individuel
        i1 = Inscription.objects.get(code_externe=B1)
        self.assertTrue(services.confirmer(i1.id, self.dessert.id, self.staff, "a")["ok"])
        self.assertFalse(services.confirmer(i1.id, self.dessert.id, self.staff, "b")["ok"])

    def test_acces_reserve_au_staff(self):
        self.assertEqual(self.client.post("/inscrire/", {}).status_code, 302)
        self.assertEqual(Inscription.objects.count(), 0)

    def test_lecture_directe_billet(self):
        b = self.analyser(f"{H}/billet/{B1}/").context["billets"]
        self.assertEqual((b[0]["code"], b[0]["nom"], b[0]["paye"]), (B1, "Bellone Bamba", True))
