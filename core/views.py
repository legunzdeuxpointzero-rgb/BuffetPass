import csv
import io
import json

import qrcode
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpResponse, JsonResponse
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from . import services
from django.contrib import messages

from . import tickets
from .models import Evenement, Inscription, Menu, Participant, Passage

staff_required = user_passes_test(lambda u: u.is_active and u.is_staff, login_url="login")


def _evenement_choisi(request):
    evenements = Evenement.objects.all()
    choisi = None
    if request.GET.get("evenement"):
        choisi = evenements.filter(pk=request.GET["evenement"]).first()
    return evenements, choisi or evenements.filter(actif=True).first() or evenements.first()


@login_required
def home(request):
    return redirect("dashboard" if request.user.is_staff else "scanner")


@login_required
def scanner(request):
    return render(request, "core/scanner.html", {"evenements": Evenement.objects.filter(actif=True)})


@staff_required
def dashboard(request):
    evenements, evenement = _evenement_choisi(request)
    return render(request, "core/dashboard.html", {"evenements": evenements, "evenement": evenement})


@staff_required
def historique(request):
    evenements, evenement = _evenement_choisi(request)
    passages = Passage.objects.none()
    statut = request.GET.get("statut", "")
    if evenement:
        passages = Passage.objects.filter(evenement=evenement).select_related(
            "inscription__participant", "prestation", "agent"
        )
        if statut in (Passage.ACCEPTE, Passage.REFUSE):
            passages = passages.filter(statut=statut)
    return render(
        request,
        "core/historique.html",
        {"evenements": evenements, "evenement": evenement, "passages": passages[:300], "statut": statut},
    )


@staff_required
def historique_csv(request, evenement_id):
    evenement = get_object_or_404(Evenement, pk=evenement_id)
    reponse = HttpResponse(content_type="text/csv; charset=utf-8")
    reponse["Content-Disposition"] = f'attachment; filename="passages_{evenement.pk}.csv"'
    reponse.write("\ufeff")  # BOM pour qu'Excel lise bien les accents
    w = csv.writer(reponse, delimiter=";")
    w.writerow(["Date", "Participant", "Menu", "Prestation", "Statut", "Motif", "Agent", "Code scanné"])
    qs = Passage.objects.filter(evenement=evenement).select_related(
        "inscription__participant", "inscription__menu", "prestation", "agent"
    )
    for p in qs:
        w.writerow([
            p.cree_le.strftime("%Y-%m-%d %H:%M:%S"),
            str(p.inscription.participant) if p.inscription_id else "",
            p.inscription.menu.nom if p.inscription_id else "",
            p.prestation.nom if p.prestation_id else "",
            p.get_statut_display(), p.motif,
            p.agent.get_username() if p.agent_id else "", p.code_scanne,
        ])
    return reponse


@staff_required
def badges(request, evenement_id):
    evenement = get_object_or_404(Evenement, pk=evenement_id)
    inscriptions = evenement.inscriptions.select_related("participant", "menu")
    return render(request, "core/badges.html", {"evenement": evenement, "inscriptions": inscriptions})


@staff_required
def qr_png(request, inscription_id):
    inscription = get_object_or_404(Inscription, pk=inscription_id)
    image = qrcode.make(inscription.payload_qr, box_size=8, border=2)
    tampon = io.BytesIO()
    image.save(tampon, format="PNG")
    return HttpResponse(tampon.getvalue(), content_type="image/png")


# ---------- API JSON ----------

def _json_requete(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


def _non_connecte():
    return JsonResponse({"ok": False, "motif": "Session expirée, reconnectez-vous."}, status=401)


@require_POST
def api_verifier(request):
    if not request.user.is_authenticated:
        return _non_connecte()
    data = _json_requete(request)
    evenement = Evenement.objects.filter(pk=data.get("evenement")).first()
    if not evenement:
        return JsonResponse({"ok": False, "motif": "Choisissez un événement."}, status=400)
    return JsonResponse(services.verifier(data.get("code", ""), evenement, request.user))


@require_POST
def api_confirmer(request):
    if not request.user.is_authenticated:
        return _non_connecte()
    data = _json_requete(request)
    try:
        resultat = services.confirmer(
            int(data.get("inscription")), int(data.get("prestation")), request.user,
            str(data.get("request_id") or "")[:64] or None,
        )
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "motif": "Requête invalide."}, status=400)
    return JsonResponse(resultat)


@require_GET
def api_stats(request, evenement_id):
    if not (request.user.is_authenticated and request.user.is_staff):
        return _non_connecte()
    evenement = get_object_or_404(Evenement, pk=evenement_id)
    return JsonResponse(services.statistiques(evenement))


@staff_required
def inscrire_ticket(request):
    """Colle les liens de tickets payés (réservation ou billet) -> un participant par billet."""
    menus = Menu.objects.filter(evenement__actif=True).select_related("evenement")
    ctx = {"menus": menus, "menu_id": request.GET.get("menu", "")}
    if request.method == "POST":
        menu = menus.filter(pk=request.POST.get("menu")).first()
        if not menu:
            messages.error(request, "Choisissez un menu.")
            return redirect("inscrire_ticket")
        ctx["menu_id"] = menu.pk
        if request.POST.get("action") == "analyser":
            liens = request.POST.get("liens", "")
            billets = []
            for ligne in [x for x in liens.splitlines() if x.strip()][:20]:
                billets += tickets.resoudre(ligne)
            existants = dict(
                Inscription.objects.filter(evenement=menu.evenement, code_externe__in=[b["code"] for b in billets if b["code"]])
                .values_list("code_externe", "participant__nom")
            )
            nom_ev = menu.evenement.nom.lower()
            for b in billets:
                b["deja"] = existants.get(b["code"])
                ev = b["evenement"].lower()
                b["autre_evenement"] = bool(ev) and ev not in nom_ev and nom_ev not in ev
                b["inclure"] = b["paye"] is True and bool(b["code"]) and not b["deja"]
            ctx.update(billets=billets[:tickets.MAX_BILLETS], liens=liens, menu=menu)
        elif request.POST.get("action") == "inscrire":
            crees = 0
            with transaction.atomic():
                for i in range(int(request.POST.get("count", 0) or 0)):
                    code = request.POST.get(f"code-{i}", "").strip()
                    if not request.POST.get(f"inclure-{i}") or not code:
                        continue
                    if Inscription.objects.filter(evenement=menu.evenement, code_externe=code).exists():
                        continue
                    numero = int(request.POST.get(f"numero-{i}") or 1)
                    nom = request.POST.get(f"nom-{i}", "").strip() or f"Invité {numero}"
                    Inscription.objects.create(
                        participant=Participant.objects.create(nom=nom),
                        evenement=menu.evenement, menu=menu, code_externe=code,
                        lien_ticket=request.POST.get(f"lien-{i}", "").strip(),
                        reference_externe=request.POST.get(f"reference-{i}", "").strip(),
                        numero_billet=numero, total_billets=int(request.POST.get(f"total-{i}") or 1),
                    )
                    crees += 1
            messages.success(request, f"{crees} participant(s) inscrit(s) – menu {menu.nom}.")
            return redirect(f"{reverse('inscrire_ticket')}?menu={menu.pk}")
    ctx["recents"] = (
        Inscription.objects.exclude(code_externe__isnull=True)
        .select_related("participant", "menu", "evenement").order_by("-cree_le")[:10]
    )
    return render(request, "core/inscrire.html", ctx)


# ---------- Billet BuffetPass (QR interne, optionnel) ----------

def _inscription_par_token(token):
    return get_object_or_404(
        Inscription.objects.select_related("participant", "menu", "evenement"), token=token.lower()
    )


def billet(request, token):
    from .services import etat_quotas

    inscription = _inscription_par_token(token)
    return render(
        request,
        "core/billet.html",
        {
            "inscription": inscription,
            "prestations": [q for q in etat_quotas(inscription) if q["max"] > 0],
            "lien_billet": request.build_absolute_uri(),
        },
    )


def billet_qr(request, token):
    inscription = _inscription_par_token(token)
    tampon = io.BytesIO()
    qrcode.make(inscription.payload_qr, box_size=10, border=2).save(tampon, format="PNG")
    return HttpResponse(tampon.getvalue(), content_type="image/png")
