"""Logique métier du scanner : vérification, confirmation, statistiques."""
from django.db import IntegrityError, transaction
from django.db.models import Count, Q

from .tickets import candidats
from .models import Inscription, Passage, Prestation, ReglePassage


def trouver_inscription(code, evenement):
    """Reconnaît un QR BuffetPass (BP:<token>) ou un ticket externe (lien complet, code, référence VT-…)."""
    base = Inscription.objects.select_related("participant", "menu", "evenement").filter(evenement=evenement)
    for valeur in candidats(code):
        if not valeur:
            continue
        trouve = base.filter(
            Q(token=valeur.lower()) | Q(code_externe=valeur) | Q(code_externe__iexact=valeur) | Q(reference_externe__iexact=valeur)
        ).first()
        if trouve:
            return trouve
    return None


def etat_quotas(inscription):
    """Quota de chaque prestation de l'événement pour ce participant (sans rien consommer)."""
    regles = dict(
        ReglePassage.objects.filter(menu=inscription.menu).values_list("prestation_id", "max_passages")
    )
    utilises = dict(
        Passage.objects.filter(inscription=inscription, statut=Passage.ACCEPTE)
        .order_by()
        .values_list("prestation_id")
        .annotate(n=Count("id"))
    )
    resultat = []
    for p in Prestation.objects.filter(evenement=inscription.evenement):
        maxi = regles.get(p.id, 0)
        used = utilises.get(p.id, 0)
        resultat.append(
            {
                "id": p.id,
                "nom": p.nom,
                "categorie": p.get_categorie_display(),
                "max": maxi,
                "utilises": used,
                "restant": max(maxi - used, 0),
            }
        )
    return resultat


def verifier(code, evenement, agent):
    """Étape 1 : identifie le participant et affiche les quotas. Ne consomme rien."""
    inscription = trouver_inscription(code, evenement)
    if inscription is None:
        Passage.objects.create(
            evenement=evenement,
            agent=agent,
            statut=Passage.REFUSE,
            motif="Code inconnu pour cet événement",
            code_scanne=(code or "")[:200],
        )
        return {"ok": False, "motif": "Code inconnu pour cet événement."}
    if not evenement.actif:
        return {"ok": False, "motif": "Cet événement est clôturé."}
    p = inscription.participant
    return {
        "ok": True,
        "inscription": {
            "id": inscription.id,
            "nom": str(p),
            "email": p.email,
            "telephone": p.telephone,
            "menu": inscription.menu.nom,
            "evenement": inscription.evenement.nom,
            "ticket_externe": inscription.token not in (code or "").lower(),
            "numero_billet": inscription.numero_billet,
            "total_billets": inscription.total_billets,
            "reference": inscription.reference_externe,
        },
        "prestations": etat_quotas(inscription),
    }


def _reponse(passage, doublon):
    return {
        "ok": passage.statut == Passage.ACCEPTE,
        "doublon": doublon,
        "motif": passage.motif or "Remise confirmée.",
        "passage_id": passage.id,
        "prestations": etat_quotas(passage.inscription) if passage.inscription_id else [],
    }


def confirmer(inscription_id, prestation_id, agent, request_id=None):
    """Étape 2 : « Confirmer la remise ». C'est ici, et seulement ici, que le passage est compté."""
    try:
        return _confirmer(inscription_id, prestation_id, agent, request_id)
    except IntegrityError:
        # Deux requêtes avec le même request_id arrivées en même temps.
        if request_id:
            existant = Passage.objects.filter(request_id=request_id).select_related("inscription").first()
            if existant:
                return _reponse(existant, True)
        raise


def _confirmer(inscription_id, prestation_id, agent, request_id):
    with transaction.atomic():
        if request_id:
            existant = Passage.objects.filter(request_id=request_id).select_related("inscription").first()
            if existant:
                return _reponse(existant, True)

        try:
            # Verrou de ligne (PostgreSQL) ; sur SQLite c'est le mode IMMEDIATE qui sérialise.
            inscription = (
                Inscription.objects.select_for_update()
                .select_related("participant", "menu", "evenement")
                .get(pk=inscription_id)
            )
            prestation = Prestation.objects.get(pk=prestation_id)
        except (Inscription.DoesNotExist, Prestation.DoesNotExist):
            return {"ok": False, "doublon": False, "motif": "Inscription ou prestation introuvable.", "prestations": []}

        def creer(statut, motif):
            return Passage.objects.create(
                evenement=inscription.evenement,
                inscription=inscription,
                prestation=prestation,
                agent=agent,
                statut=statut,
                motif=motif,
                request_id=request_id or None,
            )

        if prestation.evenement_id != inscription.evenement_id:
            return _reponse(creer(Passage.REFUSE, "Prestation d'un autre événement"), False)
        if not inscription.evenement.actif:
            return _reponse(creer(Passage.REFUSE, "Événement clôturé"), False)

        regle = ReglePassage.objects.filter(menu=inscription.menu, prestation=prestation).first()
        maxi = regle.max_passages if regle else 0
        utilises = Passage.objects.filter(
            inscription=inscription, prestation=prestation, statut=Passage.ACCEPTE
        ).count()

        if maxi == 0:
            return _reponse(creer(Passage.REFUSE, "Prestation non incluse dans ce menu"), False)
        if utilises >= maxi:
            return _reponse(creer(Passage.REFUSE, f"Quota atteint ({utilises}/{maxi})"), False)
        return _reponse(creer(Passage.ACCEPTE, ""), False)


def statistiques(evenement):
    inscrits = Inscription.objects.filter(evenement=evenement)
    passages = Passage.objects.filter(evenement=evenement)
    acceptes = passages.filter(statut=Passage.ACCEPTE)
    par_menu_inscrits = dict(inscrits.order_by().values_list("menu_id").annotate(n=Count("id")))

    prestations = []
    for p in evenement.prestations.all():
        capacite = sum(
            r.max_passages * par_menu_inscrits.get(r.menu_id, 0) for r in ReglePassage.objects.filter(prestation=p)
        )
        prestations.append(
            {"nom": p.nom, "servis": acceptes.filter(prestation=p).count(), "capacite": capacite}
        )

    menus = [
        {
            "nom": m.nom,
            "inscrits": par_menu_inscrits.get(m.id, 0),
            "servis": acceptes.filter(inscription__menu=m).count(),
        }
        for m in evenement.menus.all()
    ]

    derniers = [
        {
            "heure": timezone_local(x.cree_le),
            "participant": str(x.inscription.participant) if x.inscription_id else (x.code_scanne or "—"),
            "prestation": x.prestation.nom if x.prestation_id else "—",
            "statut": x.statut,
            "motif": x.motif,
            "agent": x.agent.get_username() if x.agent_id else "—",
        }
        for x in passages.select_related("inscription__participant", "prestation", "agent")[:12]
    ]

    return {
        "inscrits": inscrits.count(),
        "presents": acceptes.exclude(inscription__isnull=True).values("inscription").distinct().count(),
        "acceptes": acceptes.count(),
        "refuses": passages.filter(statut=Passage.REFUSE).count(),
        "prestations": prestations,
        "menus": menus,
        "derniers": derniers,
    }


def timezone_local(dt):
    from django.utils import timezone

    return timezone.localtime(dt).strftime("%H:%M:%S")
