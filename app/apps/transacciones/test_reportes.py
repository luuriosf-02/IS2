from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.clientes.models import Cliente
from apps.cajas import services
from apps.cajas.models import CambioCaja
from apps.divisas.models import Moneda, TasaCambio
from apps.facturacion.models import FacturaElectronica
from apps.users.models import Profile

from .models import Transaccion


class ReportesTest(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(username='reporte')
        self.perfil = Profile.objects.create(user=self.usuario, role='Analista Cambiario')
        self.client.force_login(self.usuario, backend='django.contrib.auth.backends.ModelBackend')

    def test_solo_los_roles_autorizados_pueden_consultar_reportes_y_tablero(self):
        for rol, estado in [('Analista Cambiario', 200), ('Administrador', 200), ('Cliente', 403), ('Cajero', 403)]:
            self.perfil.role = rol
            self.perfil.save()
            for nombre in ('reporte', 'ganancias', 'tablero_ganancias'):
                with self.subTest(rol=rol, reporte=nombre):
                    self.assertEqual(self.client.get(reverse(f'transacciones:{nombre}')).status_code, estado)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('transacciones:ganancias')).status_code, 302)
        self.assertEqual(self.client.get(reverse('transacciones:tablero_ganancias')).status_code, 302)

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

    def test_tablero_comparte_totales_y_distingue_dias_sin_operaciones(self):
        hoy = timezone.now()
        fecha = timezone.localdate(hoy)
        desde = fecha - timedelta(days=3)
        pyg = Moneda.objects.get(codigo='PYG')
        usd = Moneda.objects.create(codigo='USD', nombre='Dólar', simbolo='$')
        cliente = Cliente.objects.create(nombre_razon_social='Prueba', documento='TABLERO', creado_por=self.usuario)
        Transaccion.objects.create(
            cliente=cliente, divisa=usd, moneda=pyg, monto=7400, cantidad_divisa=1,
            referencia='TABLERO-COMPRA', tipo_operacion=Transaccion.TIPO_COMPRA,
            estado=Transaccion.ESTADO_PAGADA, fecha_finalizacion=hoy,
            tasa_aplicada=7400, tasa_base_aplicada=7300,
        )
        Transaccion.objects.create(
            cliente=cliente, divisa=usd, moneda=pyg, monto=7400, cantidad_divisa=1,
            referencia='TABLERO-SIN-DATOS', tipo_operacion=Transaccion.TIPO_COMPRA,
            estado=Transaccion.ESTADO_PAGADA, fecha_finalizacion=hoy - timedelta(days=2),
            tasa_aplicada=7400,
        )
        url = reverse('transacciones:tablero_ganancias')
        inicial = self.client.get(url)
        self.assertEqual(inicial.context['filtros'].cleaned_data['desde'], fecha.replace(day=1))
        self.assertEqual(inicial.context['filtros'].cleaned_data['hasta'], fecha)

        tablero = self.client.get(url, {'desde': desde.isoformat(), 'hasta': fecha.isoformat(), 'divisa': usd.pk})
        self.assertContains(tablero, 'Ver detalle')
        self.assertEqual(tablero.context['con_datos'], 1)
        self.assertEqual(tablero.context['sin_datos'], 1)
        self.assertEqual(
            [punto['total'] for punto in tablero.context['serie']],
            [0, None, 0, Decimal('100')],
        )
        reporte = self.client.get(tablero.context['enlace_detalle'])
        self.assertEqual(reporte.context['total_ganancia'], tablero.context['total_ganancia'])
        self.assertEqual(reporte.context['filtros'].cleaned_data['divisa'], usd)
        self.assertEqual(reporte.context['sin_datos'], tablero.context['sin_datos'])

    def test_reportes_de_caja_conservan_el_margen_y_el_tablero_comparte_total(self):
        admin = get_user_model().objects.create_user(username='asigna_caja', is_staff=True)
        cajero = get_user_model().objects.create_user(username='cajero_reporte')
        cajero.groups.add(Group.objects.create(name='Cajero'))
        pyg = Moneda.objects.get(codigo='PYG')
        usd = Moneda.objects.create(codigo='USD', nombre='Dólar', simbolo='$')
        ars = Moneda.objects.create(codigo='ARS', nombre='Peso argentino', simbolo='$')
        tasa_usd = TasaCambio.objects.create(
            moneda=usd, tasa_compra=7100, tasa_venta=7400, tasa_base_compra=7200, tasa_base_venta=7300,
        )
        TasaCambio.objects.create(
            moneda=ars, tasa_compra=Decimal('4.30'), tasa_venta=Decimal('5.00'),
            tasa_base_compra=Decimal('4.50'), tasa_base_venta=Decimal('4.80'),
        )
        fondos = {pyg.pk: 1000000, usd.pk: 500, ars.pk: 100000}
        caja = services.abrir_caja(admin, cajero, fondos, numero=1)
        services.aceptar_caja(cajero, caja.pk, fondos)

        def confirmar(recibida, entregada, monto, referencia):
            _, token = services.preparar_cambio(
                cajero, caja.pk, recibida.pk, entregada.pk, monto, uuid4(), referencia,
            )
            return services.confirmar_cambio(cajero, caja.pk, token)

        venta = confirmar(pyg, usd, '740000', 'EFECTIVO-VENTA')
        confirmar(usd, pyg, '10', 'EFECTIVO-COMPRA')
        cruce = confirmar(usd, ars, '10', 'EFECTIVO-CRUCE')
        anulado = confirmar(pyg, usd, '74000', 'EFECTIVO-ANULADO')
        services.anular_cambio(cajero, anulado.pk, 'Error de prueba')
        CambioCaja.objects.create(
            caja=caja, moneda_recibida=pyg, moneda_entregada=usd, monto_recibido=7400,
            monto_entregado=1, tasa=7400, tipo_tasa='venta',
            referencia='EFECTIVO-ANTERIOR', creado_por=cajero,
        )
        self.assertEqual(venta.tasa_base_venta, Decimal('7300'))
        self.assertEqual(cruce.tasa_base_compra, Decimal('7200'))
        self.assertEqual(cruce.tasa_base_venta, Decimal('4.80'))
        _, token = services.preparar_cambio(cajero, caja.pk, pyg.pk, usd.pk, '7400', uuid4())
        tasa_usd.tasa_base_venta = Decimal('7350')
        tasa_usd.save()
        with self.assertRaisesMessage(ValidationError, 'La tasa cambió'):
            services.confirmar_cambio(cajero, caja.pk, token)
        services.cerrar_caja(cajero, caja.pk, dict(caja.saldos.values_list('moneda_id', 'actual')))

        transacciones = self.client.get(reverse('transacciones:reporte'), {'canal': 'caja'})
        self.assertContains(transacciones, 'EFECTIVO-ANULADO')
        self.assertContains(transacciones, 'EFECTIVO-ANTERIOR')
        self.assertContains(transacciones, 'Caja 1')
        anuladas = self.client.get(
            reverse('transacciones:reporte'), {'canal': 'caja', 'estado': Transaccion.ESTADO_ANULADA},
        )
        self.assertContains(anuladas, 'EFECTIVO-ANULADO')
        self.assertNotContains(anuladas, 'EFECTIVO-VENTA')

        hoy = timezone.localdate().isoformat()
        tablero = self.client.get(reverse('transacciones:tablero_ganancias'), {'canal': 'caja', 'desde': hoy, 'hasta': hoy})
        ganancias = self.client.get(tablero.context['enlace_detalle'])
        self.assertContains(ganancias, 'EFECTIVO-CRUCE')
        self.assertContains(ganancias, 'EFECTIVO-ANTERIOR')
        self.assertNotContains(ganancias, 'EFECTIVO-ANULADO')
        self.assertEqual(ganancias.context['sin_datos'], 1)
        self.assertEqual(ganancias.context['con_datos'], 3)
        self.assertEqual(ganancias.context['total_ganancia'].quantize(Decimal('0.01')), Decimal('14840.00'))
        self.assertEqual(tablero.context['total_ganancia'], ganancias.context['total_ganancia'])
        self.assertEqual(tablero.context['por_dia'][0]['total'], ganancias.context['total_ganancia'])

        filtro_ars = self.client.get(reverse('transacciones:ganancias'), {'divisa': ars.pk, 'canal': 'caja'})
        self.assertEqual(filtro_ars.context['con_datos'], 1)
        self.assertContains(filtro_ars, 'EFECTIVO-CRUCE')
        self.assertNotContains(filtro_ars, 'EFECTIVO-VENTA')

        cliente = Cliente.objects.create(nombre_razon_social='Prueba', documento='CAJA-Y-CONVERSOR', creado_por=self.usuario)
        Transaccion.objects.create(
            cliente=cliente, divisa=usd, moneda=pyg, monto=7400, cantidad_divisa=1, referencia='CONVERSOR-COMPRA',
            tipo_operacion=Transaccion.TIPO_COMPRA, estado=Transaccion.ESTADO_PAGADA,
            tasa_aplicada=7400, tasa_base_aplicada=7300, fecha_finalizacion=timezone.now(),
        )
        combinado = self.client.get(reverse('transacciones:tablero_ganancias'), {'desde': hoy, 'hasta': hoy})
        detalle_combinado = self.client.get(combinado.context['enlace_detalle'])
        self.assertContains(detalle_combinado, 'CONVERSOR-COMPRA')
        self.assertContains(detalle_combinado, 'EFECTIVO-VENTA')
        self.assertEqual(combinado.context['con_datos'], 4)
        self.assertEqual(combinado.context['total_ganancia'].quantize(Decimal('0.01')), Decimal('14940.00'))
        self.assertContains(combinado, '14.940,00')
        self.assertContains(detalle_combinado, '14.940,00')
        self.assertEqual(combinado.context['por_dia'][0]['total'], combinado.context['total_ganancia'])
