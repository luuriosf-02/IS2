from django.db import models
from django.db.models import Q

from apps.transacciones.models import Transaccion


class FacturaElectronica(models.Model):
    TIPO_FACTURA = "factura"
    TIPO_NOTA_CREDITO = "nota_credito"
    TIPOS_DOCUMENTO = [
        (TIPO_FACTURA, "Factura"),
        (TIPO_NOTA_CREDITO, "Nota de crédito"),
    ]

    ESTADO_EMITIENDO = "emitiendo"
    ESTADO_EMITIDA = "emitida"
    ESTADO_PENDIENTE = "pendiente"
    ESTADO_ERROR = "error"
    ESTADOS = [
        (ESTADO_EMITIENDO, "Emitiendo"),
        (ESTADO_EMITIDA, "Emitida"),
        (ESTADO_PENDIENTE, "Pendiente (no legal)"),
        (ESTADO_ERROR, "Error"),
    ]

    transaccion = models.ForeignKey(
        Transaccion,
        on_delete=models.PROTECT,
        related_name="documentos_electronicos",
        null=True,
        blank=True,
    )
    cambio_caja = models.ForeignKey(
        "cajas.CambioCaja",
        on_delete=models.PROTECT,
        related_name="documentos_electronicos",
        null=True,
        blank=True,
    )
    tipo_documento = models.CharField(
        max_length=12,
        choices=TIPOS_DOCUMENTO,
        default=TIPO_FACTURA,
    )
    numero_documento = models.CharField(max_length=7, unique=True)
    motivo = models.TextField(blank=True)
    stripe_refund_id = models.CharField(max_length=255, blank=True)
    cdc = models.CharField(max_length=44, blank=True)
    estado = models.CharField(
        max_length=15,
        choices=ESTADOS,
        default=ESTADO_EMITIENDO,
    )
    documento = models.JSONField(default=dict)
    respuesta = models.JSONField(default=dict)
    error = models.TextField(blank=True)
    aprobacion_notificada = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fecha_creacion"]
        verbose_name = "Factura electrónica"
        verbose_name_plural = "Facturas electrónicas"
        constraints = [
            models.UniqueConstraint(
                fields=["transaccion", "tipo_documento"],
                name="unique_transaction_electronic_document_type",
                condition=Q(transaccion__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["cambio_caja", "tipo_documento"],
                name="unique_cash_exchange_electronic_document_type",
                condition=Q(cambio_caja__isnull=False),
            ),
            models.CheckConstraint(
                check=(
                    Q(transaccion__isnull=False, cambio_caja__isnull=True)
                    | Q(transaccion__isnull=True, cambio_caja__isnull=False)
                ),
                name="electronic_document_exactly_one_source",
            ),
        ]

    def __str__(self):
        referencia = (
            self.transaccion.referencia
            if self.transaccion_id
            else f"Cambio de caja #{self.cambio_caja_id}"
        )
        return f"{self.get_tipo_documento_display()} {self.numero_documento} - {referencia}"


class SecuenciaDocumento(models.Model):
    tipo_documento = models.CharField(
        max_length=12,
        choices=FacturaElectronica.TIPOS_DOCUMENTO,
        unique=True,
    )
    siguiente_numero = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.get_tipo_documento_display()}: {self.siguiente_numero}"
