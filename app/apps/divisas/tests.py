from decimal import Decimal

from django.test import TestCase, RequestFactory
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.urls import reverse
from apps.clientes.models import Cliente
from apps.divisas.models import Moneda, TasaCambio, Notificacion
from apps.payments.models import MedioPago
from apps.transacciones.models import Transaccion
from apps.divisas.views import gestion_divisas_view
from apps.users.models import Profile

User = get_user_model()

class DivisasTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser', 
            email='test@example.com', 
            password='password123',
            is_active=True
        )
        self.moneda = Moneda.objects.create(
            codigo='USD', 
            nombre='Dólar Estadounidense', 
            simbolo='$', 
            activa=True
        )

    def test_creacion_moneda(self):
        """Verifica la correcta creación de una moneda."""
        self.assertEqual(self.moneda.codigo, 'USD')
        self.assertTrue(self.moneda.activa)

    def test_actualizacion_tasa_y_notificacion(self):
        """Verifica que al guardar una TasaCambio se cree la Notificacion in-app via Signal (SCRUM-67)."""
        tasa = TasaCambio.objects.create(
            moneda=self.moneda,
            tasa_compra=7500.00,
            tasa_venta=7550.00,
            usuario_modificador=self.user
        )
        self.assertEqual(tasa.tasa_compra, 7500.00)
        self.assertTrue(Notificacion.objects.filter(usuario=self.user).exists())

    def test_analista_puede_acceder_por_profile_role(self):
        """El acceso debe validarse con el rol guardado en Profile, no solo con grupos de Django."""
        user = User.objects.create_user(
            username='analista_perfil',
            email='analista@example.com',
            password='password123',
            is_active=True,
        )
        Profile.objects.create(user=user, role='Analista Cambiario')

        self.client.force_login(user, backend='django.contrib.auth.backends.ModelBackend')
        response = self.client.get(reverse('gestion_divisas'))

        self.assertEqual(response.status_code, 200)

    def test_crear_moneda_con_cotizacion_inicial(self):
        user = User.objects.create_user(
            username='analista_crear',
            email='analista.crear@example.com',
            password='password123',
            is_active=True,
        )
        Profile.objects.create(user=user, role='Analista Cambiario')

        self.client.force_login(user, backend='django.contrib.auth.backends.ModelBackend')
        url = reverse('gestion_divisas')
        datos = {
            'action': 'crear_moneda',
            'codigo': 'EUR',
            'nombre': 'Euro',
            'simbolo': '€',
            'activa': 'on',
            'inicial-tasa_base_compra': '7200,1234',
            'inicial-margen_compra': '7200,1234',
            'inicial-tasa_base_venta': '7300,5678',
            'inicial-margen_venta': '100',
        }
        respuesta_invalida = self.client.post(url, datos)
        self.assertContains(respuesta_invalida, 'El margen debe ser menor que la tasa base de compra.')
        self.assertFalse(Moneda.objects.filter(codigo='EUR').exists())

        datos['inicial-margen_compra'] = '50'
        self.assertRedirects(self.client.post(url, datos), url, fetch_redirect_response=False)
        tasa = TasaCambio.objects.get(moneda__codigo='EUR')
        self.assertEqual(tasa.usuario_modificador, user)
        self.assertEqual(tasa.tasa_base_compra, Decimal('7200.1234'))
        self.assertEqual(tasa.margen_compra, Decimal('50'))
        self.assertEqual(tasa.tasa_compra, Decimal('7150.1234'))
        self.assertEqual(tasa.tasa_base_venta, Decimal('7300.5678'))
        self.assertEqual(tasa.margen_venta, Decimal('100'))
        self.assertEqual(tasa.tasa_venta, Decimal('7400.5678'))

    def test_editar_crea_una_version_y_conserva_la_anterior(self):
        factory = RequestFactory()
        user = User.objects.create_user(
            username='analista_crud',
            email='analista.crud@example.com',
            password='password123',
            is_active=True,
        )
        Profile.objects.create(user=user, role='Analista Cambiario')

        moneda = Moneda.objects.create(codigo='BRL', nombre='Real Brasileño', simbolo='R$', activa=True)
        tasa = TasaCambio.objects.create(
            moneda=moneda,
            tasa_compra=7000.00,
            tasa_venta=7100.00,
            usuario_modificador=user,
        )
        fecha_original = tasa.fecha_actualizacion
        cliente = Cliente.objects.create(
            nombre_razon_social='Cliente de prueba',
            documento='divisas-transaccion-123',
            creado_por=user,
        )
        medio_pago = MedioPago.objects.create(
            cliente=cliente,
            tipo='DEBITO',
            alias='Tarjeta principal',
            titular='Cliente Test',
            marca='VISA',
            ultimos_cuatro='4242',
            mes_vencimiento=12,
            anio_vencimiento=2099,
        )
        transaccion_pendiente = Transaccion.objects.create(
            cliente=cliente,
            medio_pago=medio_pago,
            monto=100,
            moneda=moneda,
            divisa=moneda,
            referencia='DIVISAS-PENDIENTE',
        )
        transaccion_otra_divisa = Transaccion.objects.create(
            cliente=cliente,
            medio_pago=medio_pago,
            monto=100,
            moneda=moneda,
            divisa=self.moneda,
            referencia='DIVISAS-OTRA',
        )
        transaccion_no_pendiente = Transaccion.objects.create(
            cliente=cliente,
            medio_pago=medio_pago,
            monto=100,
            moneda=moneda,
            divisa=moneda,
            referencia='DIVISAS-PAGADA',
            estado=Transaccion.ESTADO_PAGADA,
        )

        editar_request = factory.post(
            '/divisas/gestion-tasas/',
            {
                'action': 'editar_tasa',
                'tasa_id': str(tasa.pk),
                'moneda': str(moneda.pk),
                'tasa_base_compra': '7650,5',
                'margen_compra': '50',
                'tasa_base_venta': '7600,75',
                'margen_venta': '100',
            }
        )
        editar_request.user = user
        editar_request.session = {}
        editar_request._messages = FallbackStorage(editar_request)
        response_editar = gestion_divisas_view(editar_request)

        self.assertEqual(response_editar.status_code, 302)
        tasa.refresh_from_db()
        self.assertEqual(tasa.tasa_compra, Decimal('7000'))
        self.assertEqual(tasa.tasa_venta, Decimal('7100'))
        self.assertEqual(tasa.fecha_actualizacion, fecha_original)
        nueva = TasaCambio.objects.filter(moneda=moneda).first()
        self.assertNotEqual(nueva.pk, tasa.pk)
        self.assertEqual(nueva.tasa_compra, Decimal('7600.5'))
        self.assertEqual(nueva.tasa_venta, Decimal('7700.75'))
        self.assertEqual(nueva.usuario_modificador, user)
        self.assertTrue(Notificacion.objects.filter(
            usuario=user, mensaje__contains='7000.0000 → 7600',
        ).exists())
        transaccion_pendiente.refresh_from_db()
        transaccion_otra_divisa.refresh_from_db()
        transaccion_no_pendiente.refresh_from_db()
        self.assertEqual(transaccion_pendiente.estado, Transaccion.ESTADO_CANCELADA)
        self.assertIsNotNone(transaccion_pendiente.fecha_finalizacion)
        self.assertEqual(transaccion_otra_divisa.estado, Transaccion.ESTADO_PENDIENTE)
        self.assertEqual(transaccion_no_pendiente.estado, Transaccion.ESTADO_PAGADA)

        transaccion_sin_cambio = Transaccion.objects.create(
            cliente=cliente,
            medio_pago=medio_pago,
            monto=100,
            moneda=moneda,
            divisa=moneda,
            referencia='DIVISAS-SIN-CAMBIO',
        )
        sin_cambios_request = factory.post(
            '/divisas/gestion-tasas/',
            {
                'action': 'editar_tasa',
                'tasa_id': str(nueva.pk),
                'moneda': str(moneda.pk),
                'tasa_base_compra': '7650.5',
                'margen_compra': '50',
                'tasa_base_venta': '7600.75',
                'margen_venta': '100',
            }
        )
        sin_cambios_request.user = user
        sin_cambios_request.session = {}
        sin_cambios_request._messages = FallbackStorage(sin_cambios_request)
        response_sin_cambios = gestion_divisas_view(sin_cambios_request)

        self.assertEqual(response_sin_cambios.status_code, 302)
        self.assertEqual(moneda.tasas.count(), 2)
        transaccion_sin_cambio.refresh_from_db()
        self.assertEqual(
            transaccion_sin_cambio.estado,
            Transaccion.ESTADO_PENDIENTE,
        )

        self.client.force_login(user, backend='django.contrib.auth.backends.ModelBackend')
        respuesta_edicion_vieja = self.client.post(
            reverse('gestion_divisas'), {**editar_request.POST.dict(), 'tasa_base_compra': '7925'},
            follow=True,
        )
        self.assertContains(respuesta_edicion_vieja, 'Ya hay otra cotización vigente')
        self.assertEqual(moneda.tasas.count(), 2)

    def test_editar_cotizacion_desde_admin_tambien_conserva_la_version(self):
        admin = User.objects.create_superuser(username='admin_tasas', password='password123')
        tasa = TasaCambio.objects.create(moneda=self.moneda, tasa_compra=7000, tasa_venta=7100)
        self.client.force_login(admin, backend='django.contrib.auth.backends.ModelBackend')
        respuesta = self.client.post(
            reverse('admin:divisas_tasacambio_change', args=[tasa.pk]),
            {'tasa_compra': '7020', 'tasa_venta': '7120', '_save': 'Guardar'},
        )
        self.assertEqual(respuesta.status_code, 302)
        tasa.refresh_from_db()
        self.assertEqual(tasa.tasa_venta, Decimal('7100'))
        vigente = self.moneda.tasas.first()
        self.assertEqual(vigente.tasa_venta, Decimal('7120'))
        self.assertEqual(vigente.usuario_modificador, admin)

    def test_nueva_cotizacion_cancela_y_se_visualiza_en_historial(self):
        user = User.objects.create_user(
            username='analista_nueva_cotizacion',
            email='analista.nueva@example.com',
            password='password123',
        )
        Profile.objects.create(user=user, role='Analista Cambiario')
        TasaCambio.objects.create(
            moneda=self.moneda,
            tasa_compra=7000,
            tasa_venta=7100,
            usuario_modificador=user,
        )
        cliente = Cliente.objects.create(
            nombre_razon_social='Cliente historial',
            documento='divisas-historial-123',
            creado_por=user,
            activo=True,
        )
        medio_pago = MedioPago.objects.create(
            cliente=cliente,
            tipo='DEBITO',
            alias='Tarjeta principal',
            titular='Cliente Test',
            marca='VISA',
            ultimos_cuatro='4242',
            mes_vencimiento=12,
            anio_vencimiento=2099,
        )
        transaccion = Transaccion.objects.create(
            cliente=cliente,
            medio_pago=medio_pago,
            monto=100,
            moneda=self.moneda,
            divisa=self.moneda,
            referencia='DIVISAS-HISTORIAL-CANCELADA',
        )

        self.client.force_login(
            user,
            backend='django.contrib.auth.backends.ModelBackend',
        )
        respuesta_tasa = self.client.post(
            reverse('gestion_divisas'),
            {
                'action': 'crear_tasa',
                'moneda': str(self.moneda.pk),
                'tasa_base_compra': '7250',
                'margen_compra': '50',
                'tasa_base_venta': '7200',
                'margen_venta': '100',
            },
        )

        self.assertEqual(respuesta_tasa.status_code, 302)
        transaccion.refresh_from_db()
        self.assertEqual(transaccion.estado, Transaccion.ESTADO_CANCELADA)
        self.assertIsNotNone(transaccion.fecha_finalizacion)

        respuesta_historial = self.client.get(reverse('transacciones:historial'))

        self.assertEqual(respuesta_historial.status_code, 200)
        self.assertContains(respuesta_historial, 'DIVISAS-HISTORIAL-CANCELADA')
        self.assertContains(respuesta_historial, 'transaction-status-cancelada')
        self.assertContains(respuesta_historial, 'Cancelada')
