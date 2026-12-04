from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import logging
from collections.abc import Mapping

import stripe
from django.conf import settings

from apps.payments.models import ClienteStripeCustomer, MedioPago


stripe.api_key = settings.STRIPE_SECRET_KEY
logger = logging.getLogger(__name__)

BANK_PAYMENT_TYPES = {
    "acss_debit",
    "au_becs_debit",
    "bank_account",
    "bacs_debit",
    "nz_bank_account",
    "pay_by_bank",
    "sepa_debit",
    "us_bank_account",
}


class PaymentNotSucceeded(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


def stripe_payment_error_details(error):
    """Return safe diagnostic fields from Stripe's PaymentIntent error body."""
    body = getattr(error, "json_body", None) or {}
    if not isinstance(body, Mapping):
        return {}
    error_body = body.get("error") or {}
    if not isinstance(error_body, Mapping):
        return {}
    payment_intent = error_body.get("payment_intent") or {}
    if not isinstance(payment_intent, Mapping):
        payment_intent = {}
    last_error = payment_intent.get("last_payment_error") or {}
    if not isinstance(last_error, Mapping):
        last_error = {}
    return {
        "payment_intent_id": payment_intent.get("id"),
        "payment_error_code": last_error.get("code"),
        "payment_decline_code": last_error.get("decline_code"),
        "payment_error_message": last_error.get("message"),
    }


def issue_invoice_for_paid_transaction(transaction):
    from apps.facturacion.services import emitir_factura

    try:
        return emitir_factura(transaction)
    except Exception:
        logger.exception(
            "No se pudo emitir la factura de la transacción %s",
            transaction.pk,
        )
        return None


def _payment_intent_idempotency_key(transaction, payment_method, parameters):
    payload = json.dumps(parameters, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return (
        f"{transaction.identificador}:"
        f"{payment_method.stripe_payment_method_id}:{fingerprint}"
    )


def charge_transaction(transaction, payment_method):
    stripe_customer = ClienteStripeCustomer.objects.get(
        cliente=transaction.cliente,
    )
    parameters = {
        "amount": int(
            Decimal(transaction.monto).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        ),
        "currency": "pyg",
        "automatic_payment_methods": {
            "enabled": True,
            "allow_redirects": "never",
        },
        "customer": stripe_customer.stripe_customer_id,
        "payment_method": payment_method.stripe_payment_method_id,
        "confirm": True,
        "off_session": payment_method.tipo != "LINK",
        "description": transaction.descripcion or transaction.referencia,
        "metadata": {"referencia": transaction.referencia},
        "expand": ["latest_charge"],
    }
    idempotency_key = _payment_intent_idempotency_key(
        transaction,
        payment_method,
        parameters,
    )
    intent = stripe.PaymentIntent.create(
        **parameters,
        idempotency_key=idempotency_key,
    )
    if intent.status != "succeeded":
        raise PaymentNotSucceeded(intent.status)
    transaction.stripe_payment_intent_id = intent.id

    charge = intent.latest_charge
    if isinstance(charge, str):
        charge = stripe.Charge.retrieve(charge)

    return intent.id, getattr(charge, "receipt_url", None)


def refund_transaction(transaction, reason):
    if transaction.stripe_refund_id:
        if transaction.stripe_refund_reason != reason:
            raise ValueError(
                "El motivo no se puede cambiar después de iniciar el reembolso."
            )
        return stripe.Refund.retrieve(transaction.stripe_refund_id)
    if not transaction.stripe_payment_intent_id:
        raise ValueError(
            "La transacción no tiene un PaymentIntent de Stripe registrado; "
            "no es posible reembolsarla automáticamente."
        )
    refund = stripe.Refund.create(
        payment_intent=transaction.stripe_payment_intent_id,
        reason="requested_by_customer",
        metadata={
            "transaccion": transaction.referencia,
            "motivo_nota_credito": reason[:500],
        },
        idempotency_key=f"refund-credit-note:{transaction.identificador}",
    )
    transaction.stripe_refund_id = refund.id
    transaction.stripe_refund_reason = reason[:500]
    transaction.save(update_fields=["stripe_refund_id", "stripe_refund_reason"])
    return refund


def save_stripe_payment_method(client, payment_method):
    payment_method_data = payment_method.to_dict()
    card = payment_method_data.get("card") or {}
    billing_details = payment_method_data.get("billing_details") or {}
    card_brand = str(card.get("brand", "")).lower()
    card_wallet = card.get("wallet") or {}
    is_link = (
        payment_method_data.get("type") == "link"
        or card_brand == "link"
        or card_wallet.get("type") == "link"
    )
    if is_link:
        last_four = card.get("last4") or ""
        if last_four == "0000":
            last_four = ""
        underlying_brand = card.get("brand", "")
        alias = "Stripe Link"
        if underlying_brand and str(underlying_brand).lower() != "link":
            alias = f"Link · {underlying_brand.title()}"
            if last_four:
                alias += f" ···· {last_four}"
        method_defaults = {
            "tipo": "LINK",
            "alias": alias[:100],
            "marca": "OTRA",
            "ultimos_cuatro": last_four,
            "mes_vencimiento": None,
            "anio_vencimiento": None,
        }
    elif card:
        brand_name = str(card.get("brand", "")).upper()
        brand = {
            "VISA": "VISA",
            "MASTERCARD": "MASTERCARD",
            "AMERICAN EXPRESS": "AMEX",
            "AMEX": "AMEX",
        }.get(brand_name, "OTRA")
        method_defaults = {
            "tipo": "TARJETA",
            "alias": f"{card.get('brand', 'Tarjeta')} **** {card.get('last4', '')}",
            "marca": brand,
            "ultimos_cuatro": card.get("last4", ""),
            "mes_vencimiento": card.get("exp_month"),
            "anio_vencimiento": card.get("exp_year"),
        }
    else:
        payment_type = payment_method_data.get("type", "")
        bank_field = next(
            (
                field
                for field in payment_method_data
                if field in BANK_PAYMENT_TYPES and payment_method_data.get(field)
            ),
            None,
        )
        if payment_type not in BANK_PAYMENT_TYPES and bank_field is None:
            return None
        bank_data = payment_method_data.get(bank_field, {}) if bank_field else {}
        bank_name = (
            bank_data.get("bank_name")
            or bank_data.get("bank")
            or bank_data.get("name")
            or ("Pago por banco" if payment_type == "pay_by_bank" else "Cuenta bancaria")
        )
        last_four = bank_data.get("last4") or ""
        method_defaults = {
            "tipo": "BANCO",
            "alias": f"{bank_name} **** {last_four}"[:100],
            "marca": "OTRA",
            "ultimos_cuatro": last_four,
            "mes_vencimiento": None,
            "anio_vencimiento": None,
        }
    return MedioPago.objects.update_or_create(
        stripe_payment_method_id=payment_method_data["id"],
        defaults={
            "cliente": client,
            "titular": (
                billing_details.get("name") or client.nombre_razon_social
            )[:150],
            **method_defaults,
        },
    )[0]


def sync_customer_payment_methods(client):
    stripe_customer = ClienteStripeCustomer.objects.filter(cliente=client).first()
    if stripe_customer is None:
        return

    stripe_payment_method_ids = []
    payment_methods = stripe.PaymentMethod.list(
        customer=stripe_customer.stripe_customer_id,
        limit=100,
    )
    for payment_method in payment_methods.auto_paging_iter():
        medio_pago = save_stripe_payment_method(client, payment_method)
        if medio_pago:
            stripe_payment_method_ids.append(medio_pago.stripe_payment_method_id)

    local_methods = MedioPago.objects.filter(
        cliente=client,
        stripe_payment_method_id__isnull=False,
    )
    if stripe_payment_method_ids:
        local_methods.exclude(
            stripe_payment_method_id__in=stripe_payment_method_ids
        ).delete()
    else:
        local_methods.delete()