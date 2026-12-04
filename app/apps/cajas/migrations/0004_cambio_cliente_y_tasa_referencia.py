from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("cajas", "0003_conteoinicial_caja_aceptada_en_caja_aceptada_por_and_more"),
        ("clientes", "0009_cliente_es_contribuyente"),
    ]

    operations = [
        migrations.AddField(
            model_name="cambiocaja",
            name="cliente",
            field=models.ForeignKey(
                blank=True,
                help_text="Cliente asociado al cambio, necesario para emitir factura.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="cambios_caja",
                to="clientes.cliente",
            ),
        ),
        migrations.AddField(
            model_name="cambiocaja",
            name="tasa_referencia",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                help_text="Tasa de referencia vigente al momento del cambio, para el cálculo de ganancias.",
                max_digits=12,
                null=True,
            ),
        ),
    ]