import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


from . import tickets


def nouveau_token():
    return uuid.uuid4().hex


class Evenement(models.Model):
    nom = models.CharField(max_length=200)
    date = models.DateField()
    lieu = models.CharField(max_length=200, blank=True)
    actif = models.BooleanField(default=True, help_text="Décochez pour clôturer l'événement.")

    class Meta:
        ordering = ["-date", "nom"]

    def __str__(self):
        return f"{self.nom} ({self.date:%d/%m/%Y})"


class Menu(models.Model):
    evenement = models.ForeignKey(Evenement, on_delete=models.CASCADE, related_name="menus")
    nom = models.CharField(max_length=100)

    class Meta:
        ordering = ["evenement", "nom"]
        constraints = [models.UniqueConstraint(fields=["evenement", "nom"], name="menu_unique_par_evenement")]

    def __str__(self):
        return f"{self.nom} – {self.evenement.nom}"


class Prestation(models.Model):
    class Categorie(models.TextChoices):
        BOISSON = "BOISSON", "Boisson"
        PLAT = "PLAT", "Plat"
        DESSERT = "DESSERT", "Dessert"
        AUTRE = "AUTRE", "Autre"

    evenement = models.ForeignKey(Evenement, on_delete=models.CASCADE, related_name="prestations")
    nom = models.CharField(max_length=100)
    categorie = models.CharField(max_length=10, choices=Categorie.choices, default=Categorie.AUTRE)
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["evenement", "ordre", "nom"]
        constraints = [models.UniqueConstraint(fields=["evenement", "nom"], name="prestation_unique_par_evenement")]

    def __str__(self):
        return f"{self.nom} – {self.evenement.nom}"


class ReglePassage(models.Model):
    menu = models.ForeignKey(Menu, on_delete=models.CASCADE, related_name="regles")
    prestation = models.ForeignKey(Prestation, on_delete=models.CASCADE, related_name="regles")
    max_passages = models.PositiveSmallIntegerField(default=1)

    class Meta:
        verbose_name = "règle de passage"
        verbose_name_plural = "règles de passage"
        constraints = [models.UniqueConstraint(fields=["menu", "prestation"], name="regle_unique")]

    def clean(self):
        if self.menu_id and self.prestation_id and self.menu.evenement_id != self.prestation.evenement_id:
            raise ValidationError("La prestation et le menu doivent appartenir au même événement.")

    def __str__(self):
        return f"{self.menu.nom} / {self.prestation.nom} : {self.max_passages}"


class HistoriqueRegle(models.Model):
    """Trace de chaque modification de limite (règle de gestion n° 7)."""

    evenement = models.ForeignKey(Evenement, null=True, on_delete=models.SET_NULL)
    menu_nom = models.CharField(max_length=100)
    prestation_nom = models.CharField(max_length=100)
    ancien_max = models.PositiveSmallIntegerField(null=True, blank=True)
    nouveau_max = models.PositiveSmallIntegerField(null=True, blank=True)
    modifie_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = "historique des limites"
        verbose_name_plural = "historique des limites"

    def __str__(self):
        return f"{self.menu_nom}/{self.prestation_nom}: {self.ancien_max} → {self.nouveau_max}"


class Participant(models.Model):
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    telephone = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ["nom", "prenom"]

    def __str__(self):
        return f"{self.nom} {self.prenom}".strip()


class Inscription(models.Model):
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name="inscriptions")
    evenement = models.ForeignKey(Evenement, on_delete=models.CASCADE, related_name="inscriptions")
    menu = models.ForeignKey(Menu, on_delete=models.PROTECT, related_name="inscriptions")
    # QR Code unique par participant : valable pour toutes les prestations.
    token = models.CharField(max_length=32, unique=True, default=nouveau_token, editable=False)
    # Numéro d'un ticket externe (billetterie tierce, code-barres ou QR existant).
    code_externe = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    lien_ticket = models.URLField(max_length=500, blank=True, help_text="Lien du ticket envoyé par le participant.")
    reference_externe = models.CharField(max_length=60, blank=True, db_index=True, help_text="Référence de la réservation (ex. VT-0EF67A478C2F).")
    numero_billet = models.PositiveSmallIntegerField(default=1)
    total_billets = models.PositiveSmallIntegerField(default=1, help_text="Nombre de billets de la réservation d'origine.")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["evenement", "participant"]
        constraints = [
            models.UniqueConstraint(fields=["participant", "evenement"], name="inscription_unique"),
            models.UniqueConstraint(
                fields=["evenement", "code_externe"],
                condition=models.Q(code_externe__isnull=False),
                name="code_externe_unique_par_evenement",
            ),
        ]

    def clean(self):
        if self.menu_id and self.evenement_id and self.menu.evenement_id != self.evenement_id:
            raise ValidationError("Le menu choisi n'appartient pas à cet événement.")

    def save(self, *args, **kwargs):
        if self.lien_ticket and not self.code_externe:
            self.code_externe = tickets.analyser_lien(self.lien_ticket)
        if not self.code_externe:
            self.code_externe = None
        super().save(*args, **kwargs)

    @property
    def payload_qr(self):
        return f"BP:{self.token}"

    def __str__(self):
        return f"{self.participant} – {self.evenement.nom} ({self.menu.nom})"


class Passage(models.Model):
    ACCEPTE = "ACCEPTE"
    REFUSE = "REFUSE"
    STATUTS = [(ACCEPTE, "Accepté"), (REFUSE, "Refusé")]

    evenement = models.ForeignKey(Evenement, on_delete=models.CASCADE, related_name="passages")
    inscription = models.ForeignKey(Inscription, null=True, blank=True, on_delete=models.SET_NULL, related_name="passages")
    prestation = models.ForeignKey(Prestation, null=True, blank=True, on_delete=models.SET_NULL, related_name="passages")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    statut = models.CharField(max_length=10, choices=STATUTS)
    motif = models.CharField(max_length=200, blank=True)
    code_scanne = models.CharField(max_length=200, blank=True)
    # Identifiant unique d'une demande de confirmation : un double clic ou un
    # renvoi réseau ne peut jamais créer deux passages.
    request_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le", "-id"]
        indexes = [models.Index(fields=["inscription", "prestation", "statut"])]

    def __str__(self):
        return f"{self.get_statut_display()} – {self.inscription or self.code_scanne} – {self.prestation}"
