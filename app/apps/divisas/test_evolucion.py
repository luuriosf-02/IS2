from datetime import datetime, timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.users.models import Profile

from .models import Moneda, TasaCambio


class EvolucionTasasTest(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(username='analista_evolucion')
        self.perfil = Profile.objects.create(user=self.usuario, role='Analista Cambiario')
        self.client.force_login(self.usuario, backend='django.contrib.auth.backends.ModelBackend')
        self.url = reverse('evolucion_tasas')

    def test_acceso_por_rol(self):
        for rol, estado in [('Analista Cambiario', 200), ('Administrador', 200), ('Cajero', 403), ('Cliente', 403)]:
            with self.subTest(rol=rol):
                self.perfil.role = rol
                self.perfil.save(update_fields=['role'])
                self.assertEqual(self.client.get(self.url).status_code, estado)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_periodo_incluye_tasa_vigente_al_inicio_y_cambios_de_la_divisa(self):
        usd = Moneda.objects.create(codigo='USD', nombre='Dólar', simbolo='$')
        eur = Moneda.objects.create(codigo='EUR', nombre='Euro', simbolo='€')

        def registrar(moneda, dia, compra, base=None):
            tasa = TasaCambio.objects.create(
                moneda=moneda, tasa_compra=compra, tasa_venta=compra + 200,
                tasa_base_compra=base, usuario_modificador=self.usuario,
            )
            TasaCambio.objects.filter(pk=tasa.pk).update(
                fecha_actualizacion=datetime(2026, 11, dia, 14, tzinfo=timezone.utc),
            )
            return tasa

        registrar(usd, 2, 7000)
        anterior = registrar(usd, 4, 7050)
        cambio = registrar(usd, 6, 7100, 7200)
        registrar(eur, 7, 8000)
        registrar(usd, 9, 7300)

        filtros = {'moneda': usd.pk, 'desde': '2026-11-05', 'hasta': '2026-11-07'}
        respuesta = self.client.get(self.url, filtros)
        self.assertContains(respuesta, 'Mostrar tasas base')
        self.assertEqual(respuesta.context['anterior'], anterior)
        self.assertEqual(list(respuesta.context['pagina']), [cambio])
        puntos = respuesta.context['grafico']['puntos']
        self.assertEqual([p['compra'] for p in puntos], [Decimal('7050'), Decimal('7100'), Decimal('7100')])
        self.assertEqual([p['baseCompra'] for p in puntos], [None, Decimal('7200'), Decimal('7200')])
        self.assertEqual(puntos[0]['fecha'], respuesta.context['grafico']['inicio'])
        self.assertEqual(puntos[-1]['fecha'], respuesta.context['grafico']['fin'])

        invalido = self.client.get(self.url, {**filtros, 'hasta': '2026-11-01'})
        self.assertContains(invalido, 'La fecha final debe ser igual o posterior a la inicial.')
        self.assertNotContains(invalido, 'evolucion-tasas-datos')
