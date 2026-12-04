from datetime import datetime, time
from urllib.parse import urlencode

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.utils import timezone

from apps.transacciones.permissions import puede_ver_reportes

from .models import Moneda, TasaCambio


class FiltrosEvolucionForm(forms.Form):
    moneda = forms.ModelChoiceField(
        label='Divisa', queryset=Moneda.objects.exclude(codigo='PYG').order_by('codigo'),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    desde = forms.DateField(widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}))
    hasta = forms.DateField(widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}))

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get('desde'), datos.get('hasta')
        if desde and hasta and desde > hasta:
            self.add_error('hasta', 'La fecha final debe ser igual o posterior a la inicial.')
        return datos


def punto_cotizacion(cotizacion, instante):
    return {
        'fecha': instante.isoformat(timespec='milliseconds'),
        'compra': cotizacion.tasa_compra,
        'venta': cotizacion.tasa_venta,
        'baseCompra': cotizacion.tasa_base_compra,
        'baseVenta': cotizacion.tasa_base_venta,
    }


@login_required
def evolucion_tasas(request):
    if not puede_ver_reportes(request.user):
        return HttpResponseForbidden('Se requiere el rol de Analista Cambiario o Administrador.')

    hoy = timezone.localdate()
    monedas = FiltrosEvolucionForm.base_fields['moneda'].queryset
    por_defecto = monedas.filter(tasas__isnull=False).first() or monedas.first()
    inicial = {'desde': hoy.replace(day=1).isoformat(), 'hasta': hoy.isoformat()}
    filtros = FiltrosEvolucionForm(
        request.GET or ({**inicial, 'moneda': por_defecto.pk} if por_defecto else None),
        initial=inicial,
    )
    contexto = {'filtros': filtros}
    if filtros.is_valid():
        datos = filtros.cleaned_data
        tz = timezone.get_current_timezone()
        inicio = timezone.make_aware(datetime.combine(datos['desde'], time.min), tz)
        fin = timezone.make_aware(datetime.combine(datos['hasta'], time.max), tz)
        historial = TasaCambio.objects.filter(moneda=datos['moneda'])
        anterior = historial.filter(fecha_actualizacion__lt=inicio).order_by('-fecha_actualizacion', '-pk').first()
        cambios = historial.filter(fecha_actualizacion__range=(inicio, fin)).order_by('fecha_actualizacion', 'pk')
        puntos = [punto_cotizacion(anterior, inicio)] if anterior else []
        puntos.extend(punto_cotizacion(tasa, tasa.fecha_actualizacion) for tasa in cambios.iterator())
        if puntos:
            puntos.append({**puntos[-1], 'fecha': fin.isoformat(timespec='milliseconds')})
        contexto.update(
            moneda=datos['moneda'],
            anterior=anterior,
            pagina=Paginator(cambios.select_related('usuario_modificador').reverse(), 25).get_page(request.GET.get('page')),
            parametros=urlencode({'moneda': datos['moneda'].pk, 'desde': datos['desde'], 'hasta': datos['hasta']}),
            grafico={
                'inicio': inicio.isoformat(timespec='milliseconds'), 'fin': fin.isoformat(timespec='milliseconds'),
                'zona': str(tz), 'puntos': puntos,
            },
        )
    return render(request, 'divisas/evolucion_tasas.html', contexto)
