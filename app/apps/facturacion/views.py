import logging
from datetime import timedelta

import requests
import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.db.models import Q

from apps.cajas import services as caja_services
from apps.stripe.services import refund_transaction
from apps.transacciones.models import Transaccion
from apps.users.client_selection import get_selected_client

from . import services
from .models import FacturaElectronica


logger = logging.getLogger(__name__)
ESTADOS_SIFEN_APROBADOS = {"Aprobado", "Aprobado con observación"}


def _volver_al_historial_con_aviso(request, factura, motivo):
    textos = {
        "pendiente": "SIFEN todavía no la aprobó; intenta nuevamente más tarde.",
        "cancelada": "SIFEN indica que fue cancelada o inutilizada y no se puede descargar.",
        "error": "no se pudo verificar o descargar desde Factura Segura; intenta nuevamente.",
    }
    referencia = (
        factura.transaccion.referencia
        if factura.transaccion_id
        else f"Cambio de caja #{factura.cambio_caja_id}"
    )
    messages.warning(
        request,
        f"{referencia}: "
        f"{textos[motivo]}",
        extra_tags="invoice-availability",
    )
    if factura.transaccion_id:
        return redirect("transacciones:historial")
    return redirect("cajas:detalle", pk=factura.cambio_caja.caja_id)


def _imprimir_respuesta_rechazo(error):
    respuesta = getattr(error, "response", None)
    if respuesta is None:
        return
    try:
        detalle = respuesta.json()
    except (AttributeError, ValueError):
        detalle = getattr(respuesta, "text", str(respuesta))
    # Temporal: retirar esta impresión cuando termine la depuración del flujo fiscal.
    print(f"Respuesta de rechazo de Factura Segura: {detalle}", flush=True)


def _cancelar_nota_credito(nota):
    try:
        respuesta = services.sol_cancelacion(nota.cdc, settings.FS_D_RUC_EM)
        logger.warning(
            "Se solicitó cancelar la nota de crédito %s tras fallar Stripe: %s",
            nota.cdc,
            respuesta,
        )
        return True
    except (services.FacturaSeguraError, requests.RequestException) as error:
        _imprimir_respuesta_rechazo(error)
        logger.exception(
            "No se pudo solicitar la cancelación de la nota de crédito %s",
            nota.cdc,
        )
        return False


@login_required
def descargar_documento(request, factura_id, formato):
    if formato not in {"kude", "xml"}:
        return HttpResponse(status=404)

    cliente = get_selected_client(request)
    es_admin_caja = caja_services.puede_administrar(request.user)
    es_cajero = caja_services.es_cajero(request.user)
    puede_ver_caja = es_cajero or es_admin_caja
    if (cliente is None or not cliente.activo) and not puede_ver_caja:
        return HttpResponse(status=403)

    acceso = Q(cambio_caja__caja__cajero=request.user) if es_cajero else Q()
    if es_admin_caja:
        acceso |= Q(cambio_caja__isnull=False)
    if cliente is not None and cliente.activo:
        acceso |= Q(transaccion__cliente=cliente)
        acceso |= Q(cambio_caja__cliente=cliente)

    facturas_accesibles = FacturaElectronica.objects.select_related(
        "transaccion", "cambio_caja"
    ).filter(acceso)
    factura = get_object_or_404(
        facturas_accesibles,
        pk=factura_id,
        estado=FacturaElectronica.ESTADO_EMITIDA,
    )
    if not factura.cdc:
        return _volver_al_historial_con_aviso(request, factura, "error")

    try:
        estado = services.get_estado_sifen(factura.cdc, settings.FS_D_RUC_EM)
        resultados = estado.get("results") or []
        detalle = resultados[0] if resultados and isinstance(resultados[0], dict) else {}
        estado_sifen = detalle.get("estado_sifen")
        evento_final = detalle.get("estado_can") == "Aprobado" or detalle.get("estado_inu") == "Aprobado"
        if estado_sifen not in ESTADOS_SIFEN_APROBADOS or evento_final:
            motivo = "cancelada" if evento_final else "pendiente"
            return _volver_al_historial_con_aviso(request, factura, motivo)

        contenido = (
            services.dwn_kude(settings.FS_D_RUC_EM, factura.cdc)
            if formato == "kude"
            else services.dwn_xml(settings.FS_D_RUC_EM, factura.cdc)
        )
    except (services.FacturaSeguraError, requests.RequestException) as error:
        logger.warning(
            "No se pudo verificar o descargar el documento fiscal %s: %s",
            factura.pk,
            error,
        )
        return _volver_al_historial_con_aviso(request, factura, "error")

    extension = "pdf" if formato == "kude" else "xml"
    content_type = "application/pdf" if formato == "kude" else "application/xml"
    response = HttpResponse(contenido, content_type=content_type)
    response["Content-Disposition"] = (
        f'attachment; filename="{formato}-{factura.numero_documento}.{extension}"'
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_POST
def solicitar_nota_credito(request, transaccion_id):
    cliente = get_selected_client(request)
    if cliente is None or not cliente.activo:
        return HttpResponse(status=403)

    transaccion = get_object_or_404(
        Transaccion.objects
        .select_related("cliente", "medio_pago", "divisa"),
        pk=transaccion_id,
        cliente=cliente,
        estado="pagada",
    )
    motivo = request.POST.get("motivo", "").strip()
    if len(motivo) < 5 or len(motivo) > 500:
        messages.error(request, "Escribe un motivo de entre 5 y 500 caracteres.")
        return redirect("transacciones:historial")

    ahora = timezone.now()
    fecha_pago = transaccion.fecha_finalizacion
    if fecha_pago is None or fecha_pago > ahora or ahora > fecha_pago + timedelta(days=3):
        messages.error(
            request,
            f"La transacción {transaccion.referencia} está fuera del plazo de 3 días para reembolso.",
        )
        return redirect("transacciones:historial")
    if not transaccion.stripe_payment_intent_id:
        messages.error(
            request,
            f"No se puede reembolsar {transaccion.referencia}: no tiene un PaymentIntent de Stripe registrado.",
        )
        return redirect("transacciones:historial")

    factura_original = FacturaElectronica.objects.filter(
        transaccion=transaccion,
        tipo_documento=FacturaElectronica.TIPO_FACTURA,
        estado=FacturaElectronica.ESTADO_EMITIDA,
    ).exclude(cdc="").first()
    if factura_original is None:
        messages.error(
            request,
            f"No se puede reembolsar {transaccion.referencia}: falta una factura electrónica emitida.",
        )
        return redirect("transacciones:historial")

    nota_existente = FacturaElectronica.objects.filter(
        transaccion=transaccion,
        tipo_documento=FacturaElectronica.TIPO_NOTA_CREDITO,
    ).first()
    if nota_existente is not None:
        messages.info(
            request,
            f"Ya existe una nota de crédito para {transaccion.referencia} "
            f"(estado: {nota_existente.get_estado_display()}).",
        )
        return redirect("transacciones:historial")

    nota = None
    try:
        estado = services.get_estado_sifen(
            factura_original.cdc,
            settings.FS_D_RUC_EM,
        )
        results = estado.get("results") or []
        detalle = results[0] if results and isinstance(results[0], dict) else {}
        estado_sifen = detalle.get("estado_sifen")
        evento_final = (
            detalle.get("estado_can") == "Aprobado"
            or detalle.get("estado_inu") == "Aprobado"
        )
        if estado_sifen not in ESTADOS_SIFEN_APROBADOS or evento_final:
            messages.error(
                request,
                f"No se puede reembolsar {transaccion.referencia}: SIFEN todavía no aprobó la factura original.",
            )
            return redirect("transacciones:historial")

        nota = services.emitir_nota_credito(
            transaccion,
            factura_original.cdc,
            motivo,
        )
        refund = refund_transaction(transaccion, motivo)
        if refund.status != "succeeded":
            cancelacion_solicitada = _cancelar_nota_credito(nota)
            messages.error(
                request,
                f"Stripe no confirmó el reembolso de {transaccion.referencia} "
                f"(estado: {refund.status}). "
                + (
                    "Se solicitó cancelar la nota de crédito."
                    if cancelacion_solicitada
                    else "No se pudo cancelar la nota de crédito; contacta con soporte."
                ),
            )
            return redirect("transacciones:historial")
        nota.stripe_refund_id = refund.id
        nota.save(update_fields=["stripe_refund_id", "fecha_actualizacion"])
    except (stripe.error.StripeError, ValueError) as error:
        if nota is not None:
            _cancelar_nota_credito(nota)
        logger.exception("Stripe no pudo reembolsar la transacción %s", transaccion.pk)
        messages.error(
            request,
            f"No se pudo completar el reembolso de {transaccion.referencia}: {error}. "
            "Se intentó cancelar la nota de crédito; contacta con soporte para confirmar el estado.",
        )
        return redirect("transacciones:historial")
    except (services.FacturaSeguraError, requests.RequestException) as error:
        _imprimir_respuesta_rechazo(error)
        logger.exception(
            "No se pudo emitir la nota de crédito de la transacción %s: %s",
            transaccion.pk,
            error,
        )
        messages.error(
            request,
            f"Factura Segura no aceptó la nota de crédito de {transaccion.referencia}; "
            "no se solicitó el reembolso en Stripe.",
        )
        return redirect("transacciones:historial")

    messages.success(
        request,
        f"Reembolso procesado y nota de crédito {nota.numero_documento} solicitada "
        f"para {transaccion.referencia} (CDC {nota.cdc}).",
    )
    return redirect("transacciones:historial")

@login_required
def descargar_comprobante_cambio_no_legal(request, cambio_id):
    from apps.cajas.models import CambioCaja

    cliente = get_selected_client(request)
    es_admin_caja = caja_services.puede_administrar(request.user)
    es_cajero = caja_services.es_cajero(request.user)
    puede_ver_caja = es_cajero or es_admin_caja
    if (cliente is None or not cliente.activo) and not puede_ver_caja:
        return HttpResponse(status=403)

    acceso = Q(caja__cajero=request.user) if es_cajero else Q()
    if es_admin_caja:
        acceso |= Q(pk__isnull=False)
    if cliente is not None and cliente.activo:
        acceso |= Q(cliente=cliente)

    cambio = get_object_or_404(
        CambioCaja.objects.select_related(
            "caja",
            "caja__cajero",
            "cliente",
            "moneda_recibida",
            "moneda_entregada",
            "creado_por",
        ).prefetch_related("documentos_electronicos"),
        acceso,
        pk=cambio_id,
    )

    factura = next(
        (
            doc
            for doc in cambio.documentos_electronicos.all()
            if doc.tipo_documento == FacturaElectronica.TIPO_FACTURA
        ),
        None,
    )
    codigo_comprobante = (
        factura.numero_documento
        if factura is not None and factura.numero_documento
        else f"NL-C{cambio.pk:06d}"
    )
    estado_operacion = "Anulado" if cambio.anulado_en else "Vigente"
    nombre_cliente = (
        cambio.cliente.nombre_razon_social
        if cambio.cliente and getattr(cambio.cliente, "nombre_razon_social", None)
        else "Sin cliente"
    )
    cajero_nombre = (
        cambio.caja.cajero.get_username()
        if cambio.caja and cambio.caja.cajero
        else "No asignado"
    )

    if cambio.tipo_tasa == "cruce":
        detalle_tasa = (
            f"Cruce: Compra {cambio.moneda_recibida.codigo} a {cambio.tasa} "
            f"| Venta {cambio.moneda_entregada.codigo} a {cambio.tasa_venta_cruzada}"
        )
    else:
        detalle_tasa = f"{cambio.tasa} ({cambio.get_tipo_tasa_display()})"

    lineas = [
        "============================================================",
        "COMPROBANTE NO LEGAL - SIN VALIDEZ FISCAL",
        "============================================================",
        f"Comprobante interno : {codigo_comprobante}",
        f"Cambio de efectivo  : #{cambio.pk}",
        f"Estado del cambio   : {estado_operacion}",
        f"Fecha               : {cambio.fecha.strftime('%d/%m/%Y %H:%M') if cambio.fecha else ''}",
        f"Caja                : #{cambio.caja_id} (Cajero: {cajero_nombre})",
        f"Cliente             : {nombre_cliente}",
        f"Recibido            : {cambio.monto_recibido} {cambio.moneda_recibida.codigo}",
        f"Entregado           : {cambio.monto_entregado} {cambio.moneda_entregada.codigo}",
        f"Tasa                : {detalle_tasa}",
    ]
    if cambio.referencia:
        lineas.append(f"Referencia          : {cambio.referencia}")
    if cambio.anulado_en and cambio.motivo_anulacion:
        lineas.append(f"Motivo anulación    : {cambio.motivo_anulacion}")
    lineas.extend([
        "------------------------------------------------------------",
        "AVISO: Documento interno de respaldo operativo. No constituye",
        "factura electrónica ni comprobante fiscal válido ante SIFEN.",
        "============================================================",
    ])

    cuerpo = "\n".join(lineas) + "\n"
    response = HttpResponse(cuerpo.encode("utf-8"), content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="comprobante-no-legal-cambio-{cambio.pk}.txt"'
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
