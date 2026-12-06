from datetime import date

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from core.models import Evenement, Inscription, Menu, Participant, Prestation, ReglePassage


class Command(BaseCommand):
    help = "Crée des données de démonstration (brunch annuel + comptes admin/agent)."

    def handle(self, *args, **options):
        User = get_user_model()
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", "", "admin12345")
        if not User.objects.filter(username="agent").exists():
            User.objects.create_user("agent", password="agent12345")

        ev, _ = Evenement.objects.get_or_create(nom="Brunch annuel", defaults={"date": date.today(), "lieu": "Abidjan"})
        presta = {}
        for ordre, (nom, cat) in enumerate([("Boissons", "BOISSON"), ("Plat principal", "PLAT"), ("Dessert", "DESSERT")]):
            presta[nom], _ = Prestation.objects.get_or_create(evenement=ev, nom=nom, defaults={"categorie": cat, "ordre": ordre})
        grille = {"Classique": (2, 1, 1), "VIP": (3, 2, 2), "Premium": (4, 2, 3)}
        menus = {}
        for nom, limites in grille.items():
            menus[nom], _ = Menu.objects.get_or_create(evenement=ev, nom=nom)
            for p, n in zip(["Boissons", "Plat principal", "Dessert"], limites):
                ReglePassage.objects.get_or_create(menu=menus[nom], prestation=presta[p], defaults={"max_passages": n})

        invites = [("Kouassi", "Awa", "Classique"), ("Traoré", "Moussa", "VIP"), ("Koné", "Fatou", "Premium"),
                   ("Yao", "Jean", "Classique"), ("Bamba", "Aïcha", "VIP")]
        for i, (nom, prenom, menu) in enumerate(invites, 1):
            part, _ = Participant.objects.get_or_create(nom=nom, prenom=prenom)
            Inscription.objects.get_or_create(
                participant=part, evenement=ev, defaults={"menu": menus[menu], "lien_ticket": f"https://ticket-event-dmqq.onrender.com/billet/DEMO{i}codeDEMO{i}code/"}
            )
        self.stdout.write(self.style.SUCCESS("Données de démo prêtes. admin / admin12345  ·  agent / agent12345"))
