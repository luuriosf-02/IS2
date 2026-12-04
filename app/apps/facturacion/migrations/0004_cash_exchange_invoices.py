from django.db import migrations, models
from django.db.models import Q
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("cajas", "0004_cambio_cliente_y_tasa_referencia"),
        ("facturacion", "0003_credit_note_reason_and_refund"),
    ]

    operations = [
        migrations.AlterField(
            model_name="facturaelectronica",
            name="transaccion",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="documentos_electronicos",
                to="transacciones.transaccion",
            ),
        ),
        migrations.AddField(
            model_name="facturaelectronica",
            name="cambio_caja",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="documentos_electronicos",
                to="cajas.cambiocaja",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="facturaelectronica",
            name="unique_transaction_electronic_document_type",
        ),
        migrations.AddConstraint(
            model_name="facturaelectronica",
            constraint=models.UniqueConstraint(
                condition=Q(transaccion__isnull=False),
                fields=("transaccion", "tipo_documento"),
                name="unique_transaction_electronic_document_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="facturaelectronica",
            constraint=models.UniqueConstraint(
                condition=Q(cambio_caja__isnull=False),
                fields=("cambio_caja", "tipo_documento"),
                name="unique_cash_exchange_electronic_document_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="facturaelectronica",
            constraint=models.CheckConstraint(
                check=(
                    Q(transaccion__isnull=False, cambio_caja__isnull=True)
                    | Q(transaccion__isnull=True, cambio_caja__isnull=False)
                ),
                name="electronic_document_exactly_one_source",
            ),
        ),
    ]