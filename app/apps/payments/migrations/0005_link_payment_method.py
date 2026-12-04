from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0004_bank_payment_methods"),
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
                    ("LINK", "Stripe Link"),
                ],
                max_length=20,
                verbose_name="Tipo de medio de pago",
            ),
        ),
    ]