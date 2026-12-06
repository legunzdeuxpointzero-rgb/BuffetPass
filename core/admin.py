from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    Evenement, HistoriqueRegle, Inscription, Menu, Participant, Passage, Prestation, ReglePassage,
)


class MenuInline(admin.TabularInline):
    model = Menu
    extra = 1


class PrestationInline(admin.TabularInline):
    model = Prestation
    extra = 1


@admin.register(Evenement)
class EvenementAdmin(admin.ModelAdmin):
    list_display = ("nom", "date", "lieu", "actif")
    list_filter = ("actif",)
    inlines = [MenuInline, PrestationInline]


class ReglePassageInline(admin.TabularInline):
    model = ReglePassage
    extra = 0

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "prestation":
            menu_id = request.resolver_match.kwargs.get("object_id")
            menu = Menu.objects.filter(pk=menu_id).first() if menu_id else None
            kwargs["queryset"] = Prestation.objects.filter(evenement=menu.evenement) if menu else Prestation.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(Menu)
class MenuAdmin(admin.ModelAdmin):
    list_display = ("nom", "evenement")
    list_filter = ("evenement",)
    inlines = [ReglePassageInline]

    def save_formset(self, request, form, formset, change):
        if formset.model is not ReglePassage:
            return super().save_formset(request, form, formset, change)

        def log(regle, ancien, nouveau):
            HistoriqueRegle.objects.create(
                evenement=regle.menu.evenement, menu_nom=regle.menu.nom, prestation_nom=regle.prestation.nom,
                ancien_max=ancien, nouveau_max=nouveau, modifie_par=request.user,
            )

        instances = formset.save(commit=False)
        for obj in formset.deleted_objects:
            log(obj, obj.max_passages, None)
            obj.delete()
        for obj in instances:
            ancien = ReglePassage.objects.filter(pk=obj.pk).values_list("max_passages", flat=True).first() if obj.pk else None
            obj.save()
            if ancien != obj.max_passages:
                log(obj, ancien, obj.max_passages)
        formset.save_m2m()


@admin.register(Participant)
class ParticipantAdmin(admin.ModelAdmin):
    list_display = ("nom", "prenom", "email", "telephone")
    search_fields = ("nom", "prenom", "email", "telephone")


@admin.register(Inscription)
class InscriptionAdmin(admin.ModelAdmin):
    list_display = ("participant", "evenement", "menu", "reference_externe", "code_externe", "lien_billet")
    list_filter = ("evenement", "menu")
    search_fields = ("participant__nom", "participant__prenom", "code_externe", "reference_externe")
    readonly_fields = ("token", "lien_billet")
    autocomplete_fields = ("participant",)

    @admin.display(description="Lien du billet")
    def lien_billet(self, obj):
        url = reverse("billet", args=[obj.token])
        return format_html('<a href="{0}" target="_blank">{0}</a>', url)


@admin.register(Passage)
class PassageAdmin(admin.ModelAdmin):
    list_display = ("cree_le", "evenement", "inscription", "prestation", "statut", "motif", "agent")
    list_filter = ("evenement", "statut", "prestation")
    date_hierarchy = "cree_le"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(HistoriqueRegle)
class HistoriqueRegleAdmin(admin.ModelAdmin):
    list_display = ("date", "evenement", "menu_nom", "prestation_nom", "ancien_max", "nouveau_max", "modifie_par")
    list_filter = ("evenement",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
