import uuid

from django.db import migrations, models

import core.models


def remplir_tokens(apps, schema_editor):
    Evenement = apps.get_model("core", "Evenement")
    for e in Evenement.objects.all():
        e.lien_token = uuid.uuid4().hex
        e.save(update_fields=["lien_token"])


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.AddField("menu", "libre_service", models.BooleanField(default=False, help_text="Proposé dans le lien d'inscription public (à décocher pour VIP/Premium payants).")),
        migrations.AddField("evenement", "inscription_ouverte", models.BooleanField(default=True, help_text="Autorise l'inscription via le lien public.")),
        migrations.AddField("evenement", "lien_token", models.CharField(max_length=32, null=True, editable=False)),
        migrations.RunPython(remplir_tokens, migrations.RunPython.noop),
        migrations.AlterField("evenement", "lien_token", models.CharField(max_length=32, unique=True, default=core.models.nouveau_token, editable=False)),
    ]
