from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("facturacion", "0004_cash_exchange_invoices"),
    ]

    operations = [
        migrations.AddField(
            model_name="facturaelectronica",
            name="aprobacion_notificada",
            field=models.BooleanField(default=False),
        ),
    ]
