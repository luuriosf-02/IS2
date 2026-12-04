from django.db import transaction
from django.utils import timezone

from apps.transacciones.models import Transaccion

from .models import Moneda


@transaction.atomic
def guardar_version(tasa, usuario, version_esperada=None):
    """Guarda una versión nueva. Devuelve None si la versión editada dejó de estar vigente."""
    moneda = Moneda.objects.select_for_update().get(pk=tasa.moneda_id)
    vigente = moneda.tasas.order_by('-fecha_actualizacion', '-pk').first()
    if version_esperada is not None and (vigente is None or vigente.pk != version_esperada):
        return None

    cambio_aplicado = vigente and (
        tasa.tasa_compra != vigente.tasa_compra or tasa.tasa_venta != vigente.tasa_venta
    )
    if version_esperada is not None and not cambio_aplicado and all(
        getattr(tasa, campo) == getattr(vigente, campo)
        for campo in ('tasa_base_compra', 'tasa_base_venta', 'margen_compra', 'margen_venta', 'tasa_referencia')
    ):
        return False

    tasa.pk = None
    tasa.usuario_modificador = usuario
    tasa.save(force_insert=True)
    if cambio_aplicado:
        Transaccion.objects.filter(
            divisa=moneda, estado=Transaccion.ESTADO_PENDIENTE,
        ).update(estado=Transaccion.ESTADO_CANCELADA, fecha_finalizacion=timezone.now())
    return True
