"""Operaciones atómicas de efectivo. No confirman pagos electrónicos."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from apps.clientes.models import Cliente
from apps.divisas.models import Moneda, TasaCambio
from .models import Caja, SaldoCaja, MovimientoCaja, CambioCaja, ConteoInicial, DetalleConteoInicial
from .models import LiquidacionCaja, DetalleLiquidacionCaja

MAXIMO = Decimal('9999999999999999.99')
SALT_CAMBIO = 'cajas.cambio.v1'


def puede_operar(user):
    return bool(user.is_authenticated and user.is_active and (
        user.is_superuser or
        getattr(getattr(user, 'profile', None), 'role', '') == 'Cajero' or
        user.groups.filter(name='Cajero').exists()
    ))


def puede_administrar(user):
    return bool(user.is_authenticated and user.is_active and (
        user.is_staff or user.is_superuser or
        getattr(getattr(user, 'profile', None), 'role', '') == 'Administrador'
    ))


def autorizar_admin(user):
    if not puede_administrar(user):
        raise PermissionDenied('Solo el administrador puede asignar cajas y saldos iniciales.')


def es_cajero(user):
    return bool(user.is_active and (
        getattr(getattr(user, 'profile', None), 'role', '') == 'Cajero' or
        user.groups.filter(name='Cajero').exists()
    ))


def autorizar(user):
    if not puede_operar(user):
        raise PermissionDenied('Necesitás el rol Cajero para operar una caja.')


def importe(value, positivo=False):
    try:
        value = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError('Monto inválido.')
    if not value.is_finite() or value < 0 or value > MAXIMO:
        raise ValidationError('El monto debe ser finito, no negativo y estar dentro del límite.')
    if value != value.quantize(Decimal('0.01')) or (positivo and value == 0):
        raise ValidationError('Usá hasta dos decimales y un monto mayor que cero para movimientos.')
    return value


def bloquear_caja(user, caja_id):
    autorizar(user)
    try:
        caja = Caja.objects.select_for_update().get(pk=caja_id, cajero=user)
    except Caja.DoesNotExist:
        raise PermissionDenied('No podés operar la caja de otro cajero.')
    if caja.cierre is not None:
        raise ValidationError('La caja está cerrada.')
    if not caja.habilitada:
        raise ValidationError('Debés contar y aceptar los fondos asignados antes de operar.')
    return caja


@transaction.atomic
def abrir_caja(user, cajero, montos, observacion='', *, numero):
    autorizar_admin(user)
    if numero not in Caja.Numero.values:
        raise ValidationError('Seleccioná Caja 1 o Caja 2.')
    cajero = get_user_model().objects.select_for_update().get(pk=cajero.pk)
    if not es_cajero(cajero):
        raise ValidationError('Seleccioná un usuario activo con rol Cajero.')
    # El usuario asignado ya está bloqueado para evitar aperturas simultáneas.
    if Caja.objects.filter(cajero=cajero, cierre__isnull=True).exists():
        raise ValidationError('Ese cajero ya tiene una caja abierta o pendiente de aceptación.')
    aperturas_del_numero = Caja.objects.filter(numero=numero, cierre__isnull=True)
    error_numero_ocupado = f'{Caja.Numero(numero).label} ya está abierta o pendiente de aceptación.'
    if aperturas_del_numero.exists():
        raise ValidationError(error_numero_ocupado)
    monedas = list(Moneda.objects.filter(activa=True).order_by('pk'))
    if not monedas:
        raise ValidationError('No hay monedas activas.')
    if set(montos) != {m.pk for m in monedas}:
        raise ValidationError('Las monedas cambiaron. Recargá el formulario.')
    valores = {k: importe(v) for k, v in montos.items()}
    try:
        with transaction.atomic():
            caja = Caja.objects.create(
                numero=numero, cajero=cajero, abierta_por=user, observacion_apertura=observacion,
            )
    except IntegrityError:
        if aperturas_del_numero.exists():
            raise ValidationError(error_numero_ocupado) from None
        raise
    SaldoCaja.objects.bulk_create([SaldoCaja(caja=caja, moneda=m, inicial=valores[m.pk], actual=valores[m.pk]) for m in monedas])
    return caja


@transaction.atomic
def registrar_movimiento(user, caja_id, moneda_id, tipo, monto, concepto, clave, referencia=''):
    caja = bloquear_caja(user, caja_id)
    monto = importe(monto, positivo=True)
    concepto = concepto.strip()
    referencia = referencia.strip()
    if tipo not in dict(MovimientoCaja.TIPOS) or not concepto or len(concepto) > 255 or len(referencia) > 100:
        raise ValidationError('Tipo, concepto o referencia inválidos.')
    anterior = MovimientoCaja.objects.filter(clave=clave).first()
    if anterior:
        if (anterior.caja_id, anterior.moneda_id, anterior.tipo, anterior.monto, anterior.concepto, anterior.referencia) != (caja.pk, moneda_id, tipo, monto, concepto, referencia):
            raise ValidationError('Esta solicitud ya se usó para otro movimiento.')
        return anterior
    try:
        saldo = SaldoCaja.objects.select_for_update().get(caja=caja, moneda_id=moneda_id)
    except SaldoCaja.DoesNotExist:
        raise ValidationError('La moneda no pertenece a esta apertura de caja.')
    nuevo = saldo.actual + (monto if tipo == MovimientoCaja.INGRESO else -monto)
    saldo.actual = importe(nuevo)
    saldo.save(update_fields=['actual'])
    return MovimientoCaja.objects.create(caja=caja, moneda_id=moneda_id, tipo=tipo, monto=monto, concepto=concepto, referencia=referencia, clave=clave, creado_por=user)


@transaction.atomic
def anular_movimiento(user, movimiento_id, motivo):
    autorizar(user)
    movimiento = MovimientoCaja.objects.filter(pk=movimiento_id, caja__cajero=user).first()
    if movimiento is None:
        raise PermissionDenied('No podés anular ese movimiento.')
    caja = bloquear_caja(user, movimiento.caja_id)
    movimiento.refresh_from_db()
    if movimiento.cambio_id:
        return anular_cambio(user, movimiento.cambio_id, motivo)
    if movimiento.anulado_en is not None:
        raise ValidationError('El movimiento ya fue anulado.')
    motivo = motivo.strip()
    if not motivo:
        raise ValidationError('Indicá el motivo de anulación.')
    saldo = SaldoCaja.objects.select_for_update().get(caja=caja, moneda_id=movimiento.moneda_id)
    # Anular un ingreso exige que su importe todavía esté disponible.
    saldo.actual = importe(saldo.actual + (movimiento.monto if movimiento.tipo == MovimientoCaja.EGRESO else -movimiento.monto))
    saldo.save(update_fields=['actual'])
    movimiento.anulado_en = timezone.now()
    movimiento.anulado_por = user
    movimiento.motivo_anulacion = motivo
    movimiento.save(update_fields=['anulado_en', 'anulado_por', 'motivo_anulacion'])
    return movimiento


@transaction.atomic
def cerrar_caja(user, caja_id, montos, observacion=''):
    caja = bloquear_caja(user, caja_id)
    saldos = list(SaldoCaja.objects.select_for_update().filter(caja=caja))
    if set(montos) != {s.moneda_id for s in saldos}:
        raise ValidationError('Debés contar todas las monedas de la caja.')
    valores = {k: importe(v) for k, v in montos.items()}
    if any(valores[s.moneda_id] != s.actual for s in saldos) and not observacion.strip():
        raise ValidationError('Explicá las diferencias de arqueo en la observación.')
    for saldo in saldos:
        saldo.contado = valores[saldo.moneda_id]
        saldo.save(update_fields=['contado'])
    caja.cierre = timezone.now()
    caja.observacion_cierre = observacion
    caja.save(update_fields=['cierre', 'observacion_cierre'])
    return caja


@transaction.atomic
def registrar_entrega(user, caja_id, destino, montos):
    autorizar(user)
    caja = Caja.objects.select_for_update().filter(pk=caja_id, cajero=user).first()
    if caja is None:
        raise PermissionDenied('Solo el cajero asignado puede registrar la entrega.')
    if not caja.cierre:
        raise ValidationError('Cerrá la caja antes de registrar la entrega.')
    if LiquidacionCaja.objects.filter(caja=caja).exists():
        raise ValidationError('La entrega de esta caja ya fue registrada.')
    destino = destino.strip()
    if not destino or len(destino) > 150:
        raise ValidationError('Indicá un destino de hasta 150 caracteres.')
    monedas = set(caja.saldos.values_list('moneda_id', flat=True))
    if not monedas or set(montos) != monedas:
        raise ValidationError('Ingresá los importes de todas las monedas de la caja.')
    valores = {moneda_id: importe(monto) for moneda_id, monto in montos.items()}
    liquidacion = LiquidacionCaja.objects.create(caja=caja, destino=destino, entregado_por=user)
    DetalleLiquidacionCaja.objects.bulk_create([
        DetalleLiquidacionCaja(liquidacion=liquidacion, moneda_id=moneda_id, entregado=monto)
        for moneda_id, monto in valores.items()
    ])
    return liquidacion


@transaction.atomic
def confirmar_recepcion(user, caja_id, montos, observacion=''):
    if not puede_administrar(user):
        raise PermissionDenied('Solo un administrador puede confirmar la recepción.')
    liquidacion = LiquidacionCaja.objects.select_for_update().filter(caja_id=caja_id).first()
    if liquidacion is None or liquidacion.recibido_en:
        raise ValidationError('La caja no tiene una entrega pendiente de recepción.')
    if liquidacion.entregado_por_id == user.pk:
        raise PermissionDenied('Otra persona debe confirmar la recepción.')
    detalles = list(liquidacion.detalles.all())
    if set(montos) != {detalle.moneda_id for detalle in detalles}:
        raise ValidationError('Ingresá los importes recibidos de todas las monedas entregadas.')
    for detalle in detalles:
        detalle.recibido = importe(montos[detalle.moneda_id])
    observacion = observacion.strip()
    if any(detalle.diferencia for detalle in detalles) and not observacion:
        raise ValidationError('Explicá las diferencias entre lo entregado y lo recibido.')
    DetalleLiquidacionCaja.objects.bulk_update(detalles, ['recibido'])
    liquidacion.recibido_por = user
    liquidacion.recibido_en = timezone.now()
    liquidacion.observacion_recepcion = observacion
    liquidacion.save(update_fields=['recibido_por', 'recibido_en', 'observacion_recepcion'])
    return liquidacion



def tasa_vigente(moneda, tipo):
    if moneda.codigo == 'PYG':
        return Decimal(1), None, None
    cotizacion = TasaCambio.objects.filter(moneda=moneda).order_by('-fecha_actualizacion', '-pk').first()
    if cotizacion is None:
        raise ValidationError(f'{moneda.codigo} no tiene una tasa configurada.')
    tasa = getattr(cotizacion, 'tasa_' + tipo)
    if not tasa.is_finite() or tasa <= 0:
        raise ValidationError(f'La tasa de {tipo} de {moneda.codigo} debe ser mayor que cero.')
    return tasa, getattr(cotizacion, 'tasa_base_' + tipo), cotizacion.tasa_referencia


def cotizar_cambio(moneda_recibida_id, moneda_entregada_id, monto):
    monto = importe(monto, positivo=True)
    monedas = {m.pk: m for m in Moneda.objects.filter(pk__in=[moneda_recibida_id, moneda_entregada_id], activa=True)}
    if len(monedas) != 2 or moneda_recibida_id not in monedas or moneda_entregada_id not in monedas:
        raise ValidationError('Seleccioná dos monedas activas diferentes.')
    recibida, entregada = monedas[moneda_recibida_id], monedas[moneda_entregada_id]
    compra, base_compra, referencia_compra = tasa_vigente(recibida, 'compra')
    venta, base_venta, referencia_venta = tasa_vigente(entregada, 'venta')
    tasa_venta_cruzada = None
    tasa_referencia = None
    if recibida.codigo == 'PYG':
        tasa, tipo = venta, 'venta'
        tasa_referencia = referencia_venta
    elif entregada.codigo == 'PYG':
        tasa, tipo = compra, 'compra'
        tasa_referencia = referencia_compra
    else:
        tasa, tipo = compra, 'cruce'
        tasa_venta_cruzada = venta
    with localcontext() as ctx:
        ctx.prec = 40
        resultado = (monto * compra / venta).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    resultado = importe(resultado, positivo=True)
    return {
        'recibida': recibida, 'entregada': entregada, 'monto': monto,
        'resultado': resultado, 'tasa': tasa, 'tipo': tipo,
        'tasa_venta_cruzada': tasa_venta_cruzada,
        'tasa_base_compra': base_compra, 'tasa_base_venta': base_venta,
        'tasa_referencia': tasa_referencia,
    }


def preparar_cambio(user, caja_id, recibida_id, entregada_id, monto, clave, referencia='', cliente_id=None):
    autorizar(user)
    caja = Caja.objects.filter(pk=caja_id, cajero=user, cierre__isnull=True).first()
    if caja is None or not caja.habilitada:
        raise ValidationError('Necesitás tu caja aceptada y abierta para realizar el cambio.')
    c = cotizar_cambio(recibida_id, entregada_id, monto)
    if caja.saldos.filter(moneda_id__in=[recibida_id, entregada_id]).count() != 2:
        raise ValidationError('Ambas monedas deben estar incluidas en la apertura de caja.')
    if cliente_id is not None and not Cliente.objects.filter(pk=cliente_id, activo=True).exists():
        raise ValidationError('Seleccioná un cliente activo para facturar el cambio.')
    payload = {
        'usuario': user.pk, 'caja': caja_id, 'recibida': recibida_id,
        'entregada': entregada_id, 'monto': str(c['monto']),
        'resultado': str(c['resultado']), 'tasa': str(c['tasa']),
        'tipo': c['tipo'], 'clave': str(clave), 'referencia': referencia.strip(),
        'cliente': cliente_id,
    }
    if c['tasa_venta_cruzada'] is not None:
        payload['tasa_venta_cruzada'] = str(c['tasa_venta_cruzada'])
    for campo in ('tasa_base_compra', 'tasa_base_venta', 'tasa_referencia'):
        if c[campo] is not None:
            payload[campo] = str(c[campo])
    return c, signing.dumps(payload, salt=SALT_CAMBIO)


@transaction.atomic
def confirmar_cambio(user, caja_id, token):
    try:
        d = signing.loads(token, salt=SALT_CAMBIO, max_age=600)
    except signing.BadSignature:
        raise ValidationError('La cotización venció o no es válida. Volvé a calcular.')
    if d['usuario'] != user.pk or d['caja'] != caja_id:
        raise PermissionDenied('La cotización no pertenece a tu caja.')
    caja = bloquear_caja(user, caja_id)
    venta_cruzada = Decimal(d['tasa_venta_cruzada']) if 'tasa_venta_cruzada' in d else None
    base_compra = Decimal(d['tasa_base_compra']) if 'tasa_base_compra' in d else None
    base_venta = Decimal(d['tasa_base_venta']) if 'tasa_base_venta' in d else None
    referencia_tasa = Decimal(d['tasa_referencia']) if 'tasa_referencia' in d else None
    anterior = CambioCaja.objects.filter(clave=d['clave']).first()
    if anterior:
        if (anterior.caja_id, anterior.moneda_recibida_id, anterior.moneda_entregada_id,
            anterior.monto_recibido, anterior.monto_entregado, anterior.tasa,
            anterior.tipo_tasa, anterior.referencia, anterior.tasa_venta_cruzada,
            anterior.tasa_base_compra, anterior.tasa_base_venta, anterior.cliente_id, anterior.tasa_referencia) != (
            caja_id, d['recibida'], d['entregada'], Decimal(d['monto']),
            Decimal(d['resultado']), Decimal(d['tasa']), d['tipo'], d['referencia'],
            venta_cruzada, base_compra, base_venta, d.get('cliente'), referencia_tasa):
            raise ValidationError('La solicitud ya se utilizó para otro cambio.')
        return anterior
    c = cotizar_cambio(d['recibida'], d['entregada'], d['monto'])
    if (c['tasa'], c['tasa_venta_cruzada'], c['resultado'], c['tipo'],
        c['tasa_base_compra'], c['tasa_base_venta'], c['tasa_referencia']) != (
        Decimal(d['tasa']), venta_cruzada, Decimal(d['resultado']), d['tipo'], base_compra, base_venta, referencia_tasa
    ):
        raise ValidationError('La tasa cambió. Volvé a calcular antes de confirmar.')
    saldos = {s.moneda_id: s for s in SaldoCaja.objects.select_for_update().filter(
        caja=caja, moneda_id__in=[d['recibida'], d['entregada']]).order_by('moneda_id')}
    if len(saldos) != 2:
        raise ValidationError('Ambas monedas deben estar incluidas en la apertura de caja.')
    cliente_id = d.get('cliente')
    cliente = None
    if cliente_id is not None:
        cliente = Cliente.objects.filter(pk=cliente_id, activo=True).first()
        if cliente is None:
            raise ValidationError('El cliente seleccionado ya no está activo. Volvé a calcular el cambio.')
    entrada, salida = saldos[d['recibida']], saldos[d['entregada']]
    if salida.actual < c['resultado']:
        raise ValidationError('No hay suficiente efectivo en la moneda que debés entregar.')
    entrada.actual = importe(entrada.actual + c['monto'])
    salida.actual = importe(salida.actual - c['resultado'])
    entrada.save(update_fields=['actual'])
    salida.save(update_fields=['actual'])
    cambio = CambioCaja.objects.create(
        caja=caja, cliente=cliente, moneda_recibida=c['recibida'], moneda_entregada=c['entregada'],
        monto_recibido=c['monto'], monto_entregado=c['resultado'], tasa=c['tasa'],
        tasa_venta_cruzada=c['tasa_venta_cruzada'], tipo_tasa=c['tipo'],
        tasa_base_compra=base_compra, tasa_base_venta=base_venta,
        tasa_referencia=referencia_tasa,
        clave=d['clave'], referencia=d['referencia'], creado_por=user)
    for moneda, tipo, monto in [(c['recibida'], 'ingreso', c['monto']), (c['entregada'], 'egreso', c['resultado'])]:
        MovimientoCaja.objects.create(caja=caja, cambio=cambio, moneda=moneda, tipo=tipo,
            monto=monto, concepto=f'Cambio #{cambio.pk}: {c["recibida"].codigo} a {c["entregada"].codigo}',
            referencia=d['referencia'], creado_por=user)
    return cambio


@transaction.atomic
def anular_cambio(user, cambio_id, motivo):
    autorizar(user)
    cambio = CambioCaja.objects.filter(pk=cambio_id, caja__cajero=user).first()
    if cambio is None:
        raise PermissionDenied('No podés anular este cambio.')
    caja = bloquear_caja(user, cambio.caja_id)
    cambio.refresh_from_db()
    if cambio.anulado_en:
        raise ValidationError('El cambio ya fue anulado.')
    motivo = motivo.strip()
    if not motivo or len(motivo) > 2000:
        raise ValidationError('Indicá un motivo de hasta 2000 caracteres.')
    saldos = {s.moneda_id: s for s in SaldoCaja.objects.select_for_update().filter(
        caja=caja, moneda_id__in=[cambio.moneda_recibida_id, cambio.moneda_entregada_id]).order_by('moneda_id')}
    entrada, salida = saldos[cambio.moneda_recibida_id], saldos[cambio.moneda_entregada_id]
    if entrada.actual < cambio.monto_recibido:
        raise ValidationError('No hay saldo suficiente para revertir el ingreso del cambio.')
    entrada.actual = importe(entrada.actual - cambio.monto_recibido)
    salida.actual = importe(salida.actual + cambio.monto_entregado)
    entrada.save(update_fields=['actual'])
    salida.save(update_fields=['actual'])
    cambio.anulado_en = timezone.now()
    cambio.anulado_por = user
    cambio.motivo_anulacion = motivo
    cambio.save(update_fields=['anulado_en', 'anulado_por', 'motivo_anulacion'])
    cambio.movimientos.update(anulado_en=cambio.anulado_en, anulado_por=user, motivo_anulacion=motivo)
    return cambio


@transaction.atomic
def aceptar_caja(user, caja_id, montos, observacion=''):
    autorizar(user)
    try:
        caja = Caja.objects.select_for_update().get(pk=caja_id, cajero=user)
    except Caja.DoesNotExist:
        raise PermissionDenied('Solo el cajero asignado puede aceptar esta caja.')
    if caja.cierre is not None:
        raise ValidationError('La caja está cerrada.')
    if caja.habilitada:
        raise ValidationError('La caja ya está habilitada. No se puede repetir la aceptación.')
    saldos = list(SaldoCaja.objects.select_for_update().filter(caja=caja).order_by('moneda_id'))
    if not saldos or set(montos) != {s.moneda_id for s in saldos}:
        raise ValidationError('Contá todas las monedas asignadas a la caja.')
    valores = {k: importe(v) for k, v in montos.items()}
    coincide = all(valores[s.moneda_id] == s.inicial for s in saldos)
    conteo = ConteoInicial.objects.create(caja=caja, cajero=user, coincide=coincide, observacion=observacion.strip())
    DetalleConteoInicial.objects.bulk_create([
        DetalleConteoInicial(conteo=conteo, moneda_id=s.moneda_id, asignado=s.inicial, contado=valores[s.moneda_id])
        for s in saldos
    ])
    if coincide:
        caja.aceptada_en = timezone.now()
        caja.aceptada_por = user
        caja.save(update_fields=['aceptada_en', 'aceptada_por'])
    # Si hay diferencia se conserva el intento, pero no se habilita ni modifica el saldo.
    return conteo
