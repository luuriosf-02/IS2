from decimal import Decimal
import time
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.clientes.models import Cliente
from apps.divisas.models import Moneda, TasaCambio
from apps.facturacion.models import FacturaElectronica
from apps.payments.models import ClienteStripeCustomer, MedioPago
from apps.users.models import Profile

from .models import Transaccion


class TransaccionModelTest(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username="transaccion_test",
            password="password123",
        )
        self.cliente = Cliente.objects.create(
            nombre_razon_social="Cliente de prueba",
            documento="transaccion-123",
            creado_por=usuario,
        )
        self.medio_pago = MedioPago.objects.create(
            cliente=self.cliente,
            tipo="DEBITO",
            alias="Tarjeta principal",
            titular="Cliente Test",
            marca="VISA",
            ultimos_cuatro="4242",
            mes_vencimiento=12,
            anio_vencimiento=2099,
        )
        self.moneda = Moneda.objects.create(
            codigo="USD",
            nombre="Dólar estadounidense",
            simbolo="$",
        )

    def crear_transaccion(self, **kwargs):
        datos = {
            "cliente": self.cliente,
            "medio_pago": self.medio_pago,
            "monto": Decimal("125.50"),
            "moneda": self.moneda,
            "referencia": "TRX-0001",
        }
        datos.update(kwargs)
        return Transaccion.objects.create(**datos)

    def test_crea_transaccion_pendiente(self):
        transaccion = self.crear_transaccion()

        self.assertEqual(transaccion.estado, Transaccion.ESTADO_PENDIENTE)
        self.assertEqual(str(transaccion), "TRX-0001 - 125.50 USD")

    def test_guarda_datos_de_operacion_para_el_historial(self):
        transaccion = self.crear_transaccion(
            cantidad_divisa=Decimal("10.00"),
            divisa=self.moneda,
            tipo_operacion=Transaccion.TIPO_COMPRA,
        )

        self.assertEqual(transaccion.cantidad_divisa, Decimal("10.00"))
        self.assertEqual(transaccion.divisa, self.moneda)
        self.assertEqual(transaccion.get_tipo_operacion_display(), "Compra")

    def test_acepta_todos_los_estados_definidos(self):
        for indice, estado in enumerate(
            dict(Transaccion.ESTADO_CHOICES), start=1
        ):
            transaccion = self.crear_transaccion(
                referencia=f"TRX-000{indice}",
                estado=estado,
            )

            self.assertEqual(transaccion.estado, estado)

    def test_protege_cliente_medio_pago_y_moneda(self):
        self.crear_transaccion()

        with self.assertRaises(ProtectedError):
            self.cliente.delete()
        with self.assertRaises(ProtectedError):
            self.medio_pago.delete()
        with self.assertRaises(ProtectedError):
            self.moneda.delete()


class TransaccionLifecycleTest(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username="transaccion_flujo",
            password="password123",
        )
        self.cliente = Cliente.objects.create(
            nombre_razon_social="Cliente de flujo",
            documento="transaccion-flujo-123",
            creado_por=usuario,
            activo=True,
        )
        self.medio_pago = MedioPago.objects.create(
            cliente=self.cliente,
            stripe_payment_method_id="pm_transaccion_test",
            tipo="DEBITO",
            alias="Tarjeta principal",
            titular="Cliente Test",
            marca="VISA",
            ultimos_cuatro="4242",
            mes_vencimiento=12,
            anio_vencimiento=2099,
        )
        ClienteStripeCustomer.objects.create(
            cliente=self.cliente,
            stripe_customer_id="cus_transaccion_test",
        )
        self.pyg = Moneda.objects.get(codigo="PYG")
        self.usd = Moneda.objects.create(
            codigo="USD",
            nombre="Dólar estadounidense",
            simbolo="$",
        )
        TasaCambio.objects.create(
            moneda=self.usd,
            tasa_compra=7000,
            tasa_venta=7100,
            tasa_base_compra=7050,
            tasa_base_venta=7000,
            usuario_modificador=usuario,
        )
        self.client.force_login(usuario)
        session = self.client.session
        session["oidc_id_token_expiration"] = time.time() + 3600
        session.save()

    @patch("apps.stripe.services.stripe.PaymentIntent.create")
    @patch("apps.transacciones.views.issue_invoice_for_paid_transaction")
    def test_calculo_no_guarda_hasta_efectuar_y_se_guarda_como_pagada(
        self, emitir_factura, crear_intento
    ):
        crear_intento.return_value = Mock(
            id="pi_transaccion_test",
            status="succeeded",
            latest_charge=Mock(receipt_url="https://stripe.test/receipt"),
        )
        response_calculo = self.client.post(
            reverse("home"),
            {"operation": "compra", "currency": "USD", "amount": "10"},
        )

        self.assertEqual(response_calculo.status_code, 200)
        self.assertFalse(Transaccion.objects.exists())
        self.assertContains(response_calculo, 'value="efectuar"')
        self.assertContains(response_calculo, 'value="guardar_pendiente"')

        response_pago = self.client.post(
            reverse("transacciones:crear"),
            {
                "operation": "compra",
                "amount": "10",
                "currency": "USD",
                "quoted_rate": "7100",
                "medio_pago": self.medio_pago.pk,
                "accion": "efectuar",
            },
        )

        self.assertEqual(response_pago.status_code, 302)
        transaccion = Transaccion.objects.get()
        transaccion.refresh_from_db()
        self.assertEqual(transaccion.estado, Transaccion.ESTADO_PAGADA)
        self.assertEqual(transaccion.tasa_aplicada, Decimal('7100'))
        self.assertEqual(transaccion.tasa_base_aplicada, Decimal('7000'))
        self.assertEqual(transaccion.medio_pago, self.medio_pago)
        self.assertEqual(transaccion.stripe_payment_intent_id, "pi_transaccion_test")
        self.assertIsNotNone(transaccion.fecha_finalizacion)
        self.assertEqual(transaccion.receipt_url, "https://stripe.test/receipt")
        crear_intento.assert_called_once()
        self.assertEqual(crear_intento.call_args.kwargs["payment_method"], "pm_transaccion_test")
        self.assertEqual(crear_intento.call_args.kwargs["amount"], 71000)
        self.assertEqual(crear_intento.call_args.kwargs["currency"], "pyg")
        emitir_factura.assert_called_once_with(transaccion)

    def test_modal_guarda_como_pendiente_sin_medio_de_pago(self):
        self.client.post(
            reverse("home"),
            {"operation": "venta", "currency": "USD", "amount": "12.5"},
        )
        self.assertFalse(Transaccion.objects.exists())

        response_guardado = self.client.post(
            reverse("transacciones:crear"),
            {
                "operation": "venta",
                "amount": "12.5",
                "currency": "USD",
                "quoted_rate": "7000",
                "accion": "guardar_pendiente",
            },
        )

        self.assertEqual(response_guardado.status_code, 302)
        transaccion = Transaccion.objects.get()
        self.assertEqual(transaccion.estado, Transaccion.ESTADO_PENDIENTE)
        self.assertIsNone(transaccion.medio_pago)
        self.assertIsNone(transaccion.fecha_finalizacion)
        self.assertEqual(transaccion.cantidad_divisa, Decimal("12.50"))
        self.assertEqual(transaccion.tasa_aplicada, Decimal('7000'))
        self.assertEqual(transaccion.tasa_base_aplicada, Decimal('7050'))

    @patch("apps.stripe.services.stripe.PaymentIntent.create")
    def test_pago_rechazado_permanece_pendiente(self, crear_intento):
        import stripe

        crear_intento.side_effect = stripe.error.CardError(
            "Pago rechazado",
            "param",
            "card_declined",
        )
        response = self.client.post(
            reverse("transacciones:crear"),
            {
                "operation": "compra",
                "amount": "10",
                "currency": "USD",
                "quoted_rate": "7100",
                "medio_pago": self.medio_pago.pk,
                "accion": "efectuar",
            },
        )

        self.assertEqual(response.status_code, 302)
        transaccion = Transaccion.objects.get()
        self.assertEqual(transaccion.estado, Transaccion.ESTADO_PENDIENTE)
        self.assertIsNone(transaccion.medio_pago)
        self.assertFalse(transaccion.receipt_url)

    def test_historial_separa_operaciones_con_pago_y_sin_pago(self):
        pendiente = self.crear_transaccion("HIST-PENDIENTE")
        cancelada = self.crear_transaccion(
            "HIST-CANCELADA",
            estado=Transaccion.ESTADO_CANCELADA,
        )
        pagada = self.crear_transaccion(
            "HIST-PAGADA",
            estado=Transaccion.ESTADO_PAGADA,
            medio_pago=self.medio_pago,
            receipt_url="https://stripe.test/receipt",
            stripe_payment_intent_id="pi_historial_test",
            fecha_finalizacion=timezone.now(),
        )
        factura = FacturaElectronica.objects.create(
            transaccion=pagada,
            tipo_documento=FacturaElectronica.TIPO_FACTURA,
            numero_documento="0000285",
            cdc="1" * 44,
            estado=FacturaElectronica.ESTADO_EMITIDA,
        )

        response = self.client.get(reverse("transacciones:historial"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'href="https://stripe.test/receipt"')
        self.assertContains(response, "Ver comprobante de pago")
        self.assertContains(response, "popovertarget=\"documentos-")
        self.assertContains(
            response,
            reverse("facturacion:descargar", args=(factura.pk, "kude")),
        )
        self.assertContains(
            response,
            reverse("facturacion:descargar", args=(factura.pk, "xml")),
        )
        self.assertContains(response, "Factura · KuDE (PDF)")
        self.assertContains(response, "Factura · XML")
        self.assertNotContains(response, "Nota de crédito · KuDE (PDF)")
        self.assertNotContains(response, "Nota de crédito · XML")
        self.assertContains(response, "Reembolso y nota de crédito")
        self.assertContains(response, 'name="motivo"')
        self.assertEqual(
            set(response.context["transacciones_sin_pago"].values_list("pk", flat=True)),
            {pendiente.pk, cancelada.pk},
        )
        self.assertEqual(
            list(response.context["transacciones_finalizadas"].values_list("pk", flat=True)),
            [pagada.pk],
        )

    def test_historial_distinguishes_credit_note_download_options(self):
        pagada = self.crear_transaccion(
            "HIST-CON-NOTA",
            estado=Transaccion.ESTADO_PAGADA,
            medio_pago=self.medio_pago,
            stripe_payment_intent_id="pi_historial_nota",
            fecha_finalizacion=timezone.now(),
        )
        factura = FacturaElectronica.objects.create(
            transaccion=pagada,
            tipo_documento=FacturaElectronica.TIPO_FACTURA,
            numero_documento="0000286",
            cdc="2" * 44,
            estado=FacturaElectronica.ESTADO_EMITIDA,
        )
        nota = FacturaElectronica.objects.create(
            transaccion=pagada,
            tipo_documento=FacturaElectronica.TIPO_NOTA_CREDITO,
            numero_documento="0000097",
            cdc="3" * 44,
            estado=FacturaElectronica.ESTADO_EMITIDA,
        )

        response = self.client.get(reverse("transacciones:historial"))

        self.assertContains(response, "Factura · KuDE (PDF)")
        self.assertContains(response, "Factura · XML")
        self.assertContains(response, "Nota de crédito · KuDE (PDF)")
        self.assertContains(response, "Nota de crédito · XML")
        for document, format_name in (
            (factura, "kude"),
            (factura, "xml"),
            (nota, "kude"),
            (nota, "xml"),
        ):
            self.assertContains(
                response,
                reverse("facturacion:descargar", args=(document.pk, format_name)),
            )

    @patch("apps.stripe.services.stripe.PaymentIntent.create")
    @patch("apps.transacciones.views.issue_invoice_for_paid_transaction")
    def test_pendiente_se_completa_desde_historial(self, emitir_factura, crear_intento):
        crear_intento.return_value = Mock(
            id="pi_transaccion_pendiente",
            status="succeeded",
            latest_charge=Mock(receipt_url="https://stripe.test/receipt-pendiente"),
        )
        pendiente = self.crear_transaccion(
            "HIST-COMPLETAR", medio_pago=None, tasa_aplicada=7200, tasa_base_aplicada=7150,
        )

        response = self.client.post(
            reverse("transacciones:crear"),
            {
                "transaccion_id": pendiente.pk,
                "medio_pago": self.medio_pago.pk,
                "return_to": "historial",
            },
        )

        self.assertRedirects(response, reverse("transacciones:historial"))
        pendiente.refresh_from_db()
        self.assertEqual(pendiente.estado, Transaccion.ESTADO_PAGADA)
        self.assertEqual(pendiente.tasa_aplicada, Decimal('7200'))
        self.assertEqual(pendiente.tasa_base_aplicada, Decimal('7150'))
        self.assertEqual(pendiente.medio_pago, self.medio_pago)
        self.assertEqual(
            pendiente.stripe_payment_intent_id,
            "pi_transaccion_pendiente",
        )
        self.assertIsNotNone(pendiente.fecha_finalizacion)
        self.assertEqual(
            pendiente.receipt_url,
            "https://stripe.test/receipt-pendiente",
        )
        emitir_factura.assert_called_once_with(pendiente)

    def crear_transaccion(self, referencia, **kwargs):
        datos = {
            "cliente": self.cliente,
            "monto": Decimal("125.50"),
            "moneda": self.pyg,
            "divisa": self.usd,
            "cantidad_divisa": Decimal("10.00"),
            "tipo_operacion": Transaccion.TIPO_COMPRA,
            "referencia": referencia,
        }
        datos.update(kwargs)
        return Transaccion.objects.create(**datos)
