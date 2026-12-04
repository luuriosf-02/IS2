from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0003_mediopago_stripe_payment_method_id"),
    ]

    operations = [
        migrations.AlterField(
            model_name="mediopago",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("TARJETA", "Tarjeta"),
                    ("CREDITO", "Tarjeta de crédito"),
                    ("DEBITO", "Tarjeta de débito"),
                    ("BILLETERA", "Billetera electrónica"),
                    ("BANCO", "Cuenta bancaria"),
                ],
                max_length=20,
                verbose_name="Tipo de medio de pago",
            ),
        ),
        migrations.AlterField(
            model_name="mediopago",
            name="mes_vencimiento",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                verbose_name="Mes de vencimiento",
            ),
        ),
        migrations.AlterField(
            model_name="mediopago",
            name="anio_vencimiento",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                verbose_name="Año de vencimiento",
            ),
        ),
    ]