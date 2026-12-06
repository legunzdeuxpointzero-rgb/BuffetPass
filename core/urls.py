from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("connexion/", auth_views.LoginView.as_view(template_name="core/login.html"), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("scanner/", views.scanner, name="scanner"),
    path("tableau-de-bord/", views.dashboard, name="dashboard"),
    path("historique/", views.historique, name="historique"),
    path("historique/<int:evenement_id>.csv", views.historique_csv, name="historique_csv"),
    path("badges/<int:evenement_id>/", views.badges, name="badges"),
    path("qr/<int:inscription_id>.png", views.qr_png, name="qr_png"),
    path("inscrire/", views.inscrire_ticket, name="inscrire_ticket"),
    path("billet/<str:token>/", views.billet, name="billet"),
    path("billet/<str:token>/qr.png", views.billet_qr, name="billet_qr"),
    path("api/verifier/", views.api_verifier, name="api_verifier"),
    path("api/confirmer/", views.api_confirmer, name="api_confirmer"),
    path("api/stats/<int:evenement_id>/", views.api_stats, name="api_stats"),
]
