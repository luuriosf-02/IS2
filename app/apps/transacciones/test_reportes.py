from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.clientes.models import Cliente
from apps.divisas.models import Moneda
from apps.facturacion.models import FacturaElectronica
from apps.users.models import Profile

from .models import Transaccion


class ReportesTest(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(username='reporte')
        self.perfil = Profile.objects.create(user=self.usuario, role='Analista Cambiario')
        self.client.force_login(self.usuario, backend='django.contrib.auth.backends.ModelBackend')

    def test_solo_los_roles_autorizados_pueden_consultar_ambos_reportes(self):
        for rol, estado in [('Analista Cambiario', 200), ('Administrador', 200), ('Cliente', 403), ('Cajero', 403)]:
            self.perfil.role = rol
            self.perfil.save()
            for nombre in ('reporte', 'ganancias'):
                with self.subTest(rol=rol, reporte=nombre):
                    self.assertEqual(self.client.get(reverse(f'transacciones:{nombre}')).status_code, estado)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('transacciones:ganancias')).status_code, 302)

    def test_ganancia_usa_las_tasas_guardadas_y_la_fecha_de_finalizacion(self):
        hoy = timezone.now()
        ayer = hoy - timedelta(days=1)
        pyg = Moneda.objects.get(codigo='PYG')
        usd = Moneda.objects.create(codigo='USD', nombre='Dólar', simbolo='$')
        cliente = Cliente.objects.create(nombre_razon_social='Prueba', documento='REPORTES', creado_por=self.usuario)
        valores = {
            'cliente': cliente, 'divisa': usd, 'moneda': pyg, 'monto': 74000,
            'cantidad_divisa': 10, 'estado': Transaccion.ESTADO_PAGADA, 'fecha_finalizacion': hoy,
        }
        compra = Transaccion.objects.create(
            **valores, referencia='REPORTE-COMPRA', tipo_operacion=Transaccion.TIPO_COMPRA,
            tasa_base_aplicada=7300, tasa_aplicada=7400,
        )
        venta = Transaccion.objects.create(
            **valores, referencia='REPORTE-VENTA', tipo_operacion=Transaccion.TIPO_VENTA,
            tasa_base_aplicada=7200, tasa_aplicada=7150,
        )
        Transaccion.objects.create(
            **valores, referencia='REPORTE-SIN-BASE', tipo_operacion=Transaccion.TIPO_COMPRA,
            tasa_aplicada=7400,
        )
        Transaccion.objects.create(
            **dict(valores, estado=Transaccion.ESTADO_ANULADA), referencia='REPORTE-ANULADA',
            tipo_operacion=Transaccion.TIPO_COMPRA, tasa_base_aplicada=7300, tasa_aplicada=7400,
        )
        reembolsada = Transaccion.objects.create(
            **valores, referencia='REPORTE-REEMBOLSADA', tipo_operacion=Transaccion.TIPO_COMPRA,
            tasa_base_aplicada=7300, tasa_aplicada=7400,
        )
        FacturaElectronica.objects.create(
            transaccion=reembolsada, tipo_documento=FacturaElectronica.TIPO_NOTA_CREDITO,
            numero_documento='0000001', stripe_refund_id='re_confirmado',
        )
        Transaccion.objects.filter(pk__in=[compra.pk, venta.pk]).update(fecha_creacion=ayer)

        fecha = timezone.localtime(hoy).date().isoformat()
        respuesta = self.client.get(reverse('transacciones:ganancias'), {'desde': fecha, 'hasta': fecha})
        self.assertEqual(respuesta.context['total_ganancia'], Decimal('1500'))
        self.assertEqual(respuesta.context['sin_datos'], 1)
        self.assertContains(respuesta, 'REPORTE-COMPRA')
        self.assertContains(respuesta, 'REPORTE-VENTA')
        self.assertContains(respuesta, 'REPORTE-SIN-BASE')
        self.assertNotContains(respuesta, 'REPORTE-ANULADA')
        self.assertNotContains(respuesta, 'REPORTE-REEMBOLSADA')

        respuesta = self.client.get(reverse('transacciones:reporte'), {'desde': fecha, 'divisa': usd.pk})
        self.assertContains(respuesta, 'REPORTE-ANULADA')
        self.assertContains(respuesta, 'REPORTE-REEMBOLSADA')
        self.assertNotContains(respuesta, 'REPORTE-COMPRA')
