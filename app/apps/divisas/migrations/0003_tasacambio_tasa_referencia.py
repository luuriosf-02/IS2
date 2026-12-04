from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("divisas", "0002_seed_pyg"),
    ]

    operations = [
        migrations.AddField(
            model_name="tasacambio",
            name="tasa_referencia",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                help_text="Tasa de referencia fijada por el analista para el cálculo de ganancias.",
                max_digits=12,
                null=True,
                verbose_name="Tasa de referencia",
            ),
        ),
    ]