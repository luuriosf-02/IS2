import logging
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

import stripe
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.dashboard.views import (
    PYG_CODE,
    calculate_conversion,
    get_currencies,
    get_currency,
)
from apps.divisas.models import Moneda
from apps.payments.models import ClienteStripeCustomer, MedioPago
from apps.stripe.services import (
    PaymentNotSucceeded,
    charge_transaction,
    issue_invoice_for_paid_transaction,
    stripe_payment_error_details,
    sync_customer_payment_methods,
)
from apps.users.client_selection import get_selected_client
from apps.facturacion import services as facturacion_services
from apps.cajas.models import CambioCaja

from .models import Transaccion

logger = logging.getLogger(__name__)


def _notificar_factura(request, transaccion):
    factura = issue_invoice_for_paid_transaction(transaccion)
    if factura is not None and factura.estado == "emitida":
        messages.info(
            request,
            f"Factura electrónica solicitada con CDC {factura.cdc}; "
            "queda pendiente de aprobación por SIFEN.",
        )
    else:
        messages.warning(
            request,
            "El pago se confirmó, pero la factura electrónica no pudo emitirse. "
            "Contacta con soporte para revisar el registro de facturación.",
        )


def _mensaje_error_pago(exc, medio_pago):
    metodo = medio_pago.get_tipo_display()
    if isinstance(exc, stripe.error.StripeError):
        payment_details = stripe_payment_error_details(exc)
        detalle = (
            payment_details.get("payment_error_message")
            or getattr(exc, "user_message", None)
            or str(exc)
        )
        codigo = (
            payment_details.get("payment_decline_code")
            or payment_details.get("payment_error_code")
            or getattr(exc, "decline_code", None)
            or getattr(exc, "code", None)
        )
        request_id = getattr(exc, "request_id", None)
        referencias = []
        if codigo:
            referencias.append(f"código {codigo}")
        if request_id:
            referencias.append(f"referencia {request_id}")
        sufijo = f" ({'; '.join(referencias)})" if referencias else ""
        return f"Stripe rechazó el pago con {metodo}: {detalle}{sufijo}"
    if isinstance(exc, PaymentNotSucceeded):
        return f"Stripe no confirmó el pago con {metodo} (estado: {exc.status})."
    return f"No se pudo procesar el pago con {metodo}. Verifica la configuración de Stripe."


@login_required
def cancelar_transaccion(request, transaccion_id):
   
    transaccion = get_object_or_404(Transaccion, id=transaccion_id)
    
    
    if transaccion.estado == 'Pendiente' or transaccion.estado == 'pendiente':
        transaccion.estado = 'Cancelada'  
        transaccion.fecha_finalizacion = timezone.now() 
        transaccion.save()
        
    return redirect('historial_transacciones') 


@login_required
def crear_transaccion(request):
    if request.method != "POST":
        return redirect("/#conversor")

    cliente = get_selected_client(request)
    if cliente is None or not cliente.activo:
        messages.error(request, "Necesitas un cliente activo para efectuar la operación.")
        return redirect("/#conversor")

    destino = (
        "transacciones:historial"
        if request.POST.get("return_to") == "historial"
        else "/#conversor"
    )
    transaccion_id = request.POST.get("transaccion_id")
    accion = request.POST.get("accion")

    if transaccion_id:
        medio_pago = MedioPago.objects.filter(
            pk=request.POST.get("medio_pago"),
            cliente=cliente,
            activo=True,
            stripe_payment_method_id__isnull=False,
            tipo__in=("TARJETA", "CREDITO", "DEBITO", "BANCO", "LINK"),
        ).first()
        if medio_pago is None:
            messages.error(request, "Selecciona un medio de pago activo para continuar.")
            return redirect(destino)

        transaccion = Transaccion.objects.filter(
            pk=transaccion_id,
            cliente=cliente,
            estado=Transaccion.ESTADO_PENDIENTE,
            medio_pago__isnull=True,
        ).first()
        if transaccion is None:
            messages.error(
                request,
                "La operación ya no está pendiente. Vuelve a calcularla con la tasa actual.",
            )
            return redirect(destino)

        try:
            _, receipt_url = charge_transaction(transaccion, medio_pago)
        except (
            stripe.error.StripeError,
            PaymentNotSucceeded,
            ClienteStripeCustomer.DoesNotExist,
        ) as exc:
            logger.warning(
                "No se pudo cobrar transacción %s con %s "
                "(stripe_code=%s, decline_code=%s, pi=%s, pi_error=%s, "
                "pi_decline=%s, request_id=%s): %s",
                transaccion.pk,
                medio_pago.tipo,
                getattr(exc, "code", None),
                getattr(exc, "decline_code", None),
                stripe_payment_error_details(exc).get("payment_intent_id"),
                stripe_payment_error_details(exc).get("payment_error_code"),
                stripe_payment_error_details(exc).get("payment_decline_code"),
                getattr(exc, "request_id", None),
                exc,
            )
            messages.error(request, _mensaje_error_pago(exc, medio_pago))
            return redirect(destino)

        actualizadas = Transaccion.objects.filter(
            pk=transaccion.pk,
            cliente=cliente,
            estado=Transaccion.ESTADO_PENDIENTE,
            medio_pago__isnull=True,
        ).update(
            medio_pago=medio_pago,
            receipt_url=receipt_url or "",
            stripe_payment_intent_id=transaccion.stripe_payment_intent_id,
            estado=Transaccion.ESTADO_PAGADA,
            fecha_finalizacion=timezone.now(),
        )
        if not actualizadas:
            messages.error(request, "El pago se procesó, pero la operación cambió. Contacta con soporte.")
            return redirect(destino)

        transaccion.refresh_from_db()
        _notificar_factura(request, transaccion)
        messages.success(request, "La operación fue registrada y finalizada correctamente.")
        return redirect(destino)

    if accion not in ("guardar_pendiente", "efectuar"):
        messages.error(request, "Selecciona cómo deseas guardar la operación.")
        return redirect(destino)

    if accion == "efectuar":
        medio_pago = MedioPago.objects.filter(
            pk=request.POST.get("medio_pago"),
            cliente=cliente,
            activo=True,
            stripe_payment_method_id__isnull=False,
            tipo__in=("TARJETA", "CREDITO", "DEBITO", "BANCO", "LINK"),
        ).first()
        if medio_pago is None:
            messages.error(request, "Selecciona un medio de pago activo para efectuar la operación.")
            return redirect(destino)
    else:
        medio_pago = None

    try:
        amount = Decimal(request.POST.get("amount", ""))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal("0")

    operation = request.POST.get("operation")
    currencies = [currency for currency in get_currencies() if currency["codigo"] != PYG_CODE]
    currency = get_currency(request.POST.get("currency"), currencies)
    if amount <= 0 or operation not in ("compra", "venta") or currency is None:
        messages.error(request, "Los datos de la operación ya no son válidos. Vuelve a calcularla.")
        return redirect(destino)

    conversion = calculate_conversion(amount, operation, currency)
    try:
        quoted_rate = Decimal(request.POST.get("quoted_rate", ""))
    except (InvalidOperation, TypeError, ValueError):
        quoted_rate = None
    if quoted_rate != conversion["rate"]:
        messages.error(request, "La tasa cambió mientras confirmabas. Vuelve a calcular la operación.")
        return redirect(destino)

    moneda_pyg = Moneda.objects.filter(codigo=PYG_CODE, activa=True).first()
    divisa = Moneda.objects.filter(codigo=conversion["foreign_currency"], activa=True).first()
    if moneda_pyg is None or divisa is None:
        messages.error(request, "La moneda de la operación ya no está disponible.")
        return redirect(destino)

    transaccion = Transaccion.objects.create(
        cliente=cliente,
        medio_pago=None,
        monto=conversion["result"],
        moneda=moneda_pyg,
        cantidad_divisa=conversion["amount"],
        divisa=divisa,
        tipo_operacion=operation,
        tasa_aplicada=conversion["rate"],
        tasa_base_aplicada=conversion["tasa_base"],
        estado=Transaccion.ESTADO_PENDIENTE,
        referencia=f"GE-{uuid.uuid4().hex[:12].upper()}",
        descripcion=(
            f"{operation.capitalize()} de {conversion['amount']} "
            f"{conversion['foreign_currency']}"
        ),
    )

    finalizada = accion == "efectuar"
    if finalizada:
        try:
            _, receipt_url = charge_transaction(transaccion, medio_pago)
        except (
            stripe.error.StripeError,
            PaymentNotSucceeded,
            ClienteStripeCustomer.DoesNotExist,
        ) as exc:
            logger.warning(
                "No se pudo cobrar transacción %s con %s "
                "(stripe_code=%s, decline_code=%s, pi=%s, pi_error=%s, "
                "pi_decline=%s, request_id=%s): %s",
                transaccion.pk,
                medio_pago.tipo,
                getattr(exc, "code", None),
                getattr(exc, "decline_code", None),
                stripe_payment_error_details(exc).get("payment_intent_id"),
                stripe_payment_error_details(exc).get("payment_error_code"),
                stripe_payment_error_details(exc).get("payment_decline_code"),
                getattr(exc, "request_id", None),
                exc,
            )
            messages.error(request, _mensaje_error_pago(exc, medio_pago))
            return redirect(destino)

        transaccion.medio_pago = medio_pago
        transaccion.receipt_url = receipt_url or ""
        transaccion.estado = Transaccion.ESTADO_PAGADA
        transaccion.fecha_finalizacion = timezone.now()
        transaccion.save(update_fields=[
            "medio_pago",
            "receipt_url",
            "stripe_payment_intent_id",
            "estado",
            "fecha_finalizacion",
            "fecha_actualizacion",
        ])
        _notificar_factura(request, transaccion)
        messages.success(request, "La operación fue registrada y finalizada correctamente.")
    else:
        messages.success(request, "La operación se guardó como pendiente de pago.")
    return redirect(destino)


@login_required
def historial_transacciones(request):
    cliente = get_selected_client(request)
    if cliente is None or not cliente.activo:
        messages.error(request, "Necesitas un cliente activo para consultar el historial.")
        return redirect("home")

    try:
        sync_customer_payment_methods(cliente)
    except stripe.error.StripeError:
        logger.warning(
            "No se pudieron sincronizar medios de pago para el cliente %s",
            cliente.pk,
            exc_info=True,
        )

    transacciones = (
        Transaccion.objects
        .filter(cliente=cliente)
        .select_related("medio_pago", "moneda", "divisa")
    )
    sin_pago = transacciones.filter(
        estado__in=(Transaccion.ESTADO_PENDIENTE, Transaccion.ESTADO_CANCELADA)
    )
    finalizadas = transacciones.exclude(
        estado__in=(Transaccion.ESTADO_PENDIENTE, Transaccion.ESTADO_CANCELADA)
    ).prefetch_related("documentos_electronicos")
    from apps.facturacion.models import FacturaElectronica

    now = timezone.now()
    nota_credito_disponible_ids = set()
    notas_credito_existentes = set()
    for transaccion in finalizadas:
        transaccion.documento_factura = None
        transaccion.documento_nota_credito = None
        if transaccion.estado != Transaccion.ESTADO_PAGADA:
            continue
        documentos = list(transaccion.documentos_electronicos.all())
        transaccion.documento_factura = next(
            (
                documento
                for documento in documentos
                if documento.tipo_documento == FacturaElectronica.TIPO_FACTURA
            ),
            None,
        )
        transaccion.documento_nota_credito = next(
            (
                documento
                for documento in documentos
                if documento.tipo_documento == FacturaElectronica.TIPO_NOTA_CREDITO
            ),
            None,
        )
        if transaccion.documento_factura is not None:
            transaccion.documento_factura.estado_sifen = facturacion_services.consultar_estado_sifen(
                transaccion.documento_factura.cdc
            )
            facturacion_services.notificar_aprobacion_sifen(transaccion.documento_factura)
        if transaccion.documento_nota_credito is not None:
            transaccion.documento_nota_credito.estado_sifen = facturacion_services.consultar_estado_sifen(
                transaccion.documento_nota_credito.cdc
            )
        if transaccion.documento_nota_credito is not None:
            notas_credito_existentes.add(transaccion.pk)
            continue
        factura = next(
            (
                documento
                for documento in documentos
                if documento.tipo_documento == FacturaElectronica.TIPO_FACTURA
                and documento.estado == FacturaElectronica.ESTADO_EMITIDA
                and documento.cdc
            ),
            None,
        )
        fecha_pago = transaccion.fecha_finalizacion
        dentro_del_plazo = (
            fecha_pago is not None
            and fecha_pago <= now
            and now <= fecha_pago + timedelta(days=3)
        )
        if (
            factura is not None
            and transaccion.stripe_payment_intent_id
            and dentro_del_plazo
        ):
            nota_credito_disponible_ids.add(transaccion.pk)

    cambios_caja = (
        CambioCaja.objects
        .filter(cliente=cliente)
        .select_related(
            "moneda_recibida",
            "moneda_entregada",
            "creado_por",
        )
        .prefetch_related("documentos_electronicos")
    )
    for cambio in cambios_caja:
        cambio.factura = next(
            (
                documento
                for documento in cambio.documentos_electronicos.all()
                if documento.tipo_documento == FacturaElectronica.TIPO_FACTURA
            ),
            None,
        )
        if cambio.factura is not None:
            cambio.factura.estado_sifen = facturacion_services.consultar_estado_sifen(
                cambio.factura.cdc
            )
            facturacion_services.notificar_aprobacion_sifen(cambio.factura)

    return render(
        request,
        "transacciones/historial.html",
        {
            "cliente": cliente,
            "transacciones_finalizadas": finalizadas,
            "transacciones_sin_pago": sin_pago,
            "nota_credito_disponible_ids": nota_credito_disponible_ids,
            "notas_credito_existentes": notas_credito_existentes,
            "medios_pago": MedioPago.objects.filter(
                cliente=cliente,
                activo=True,
                stripe_payment_method_id__isnull=False,
            ),
            "cambios_caja": cambios_caja,
        },
    )
