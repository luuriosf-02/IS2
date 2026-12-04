from decimal import Decimal

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Case, Count, DecimalField, F, Q, Sum, When
from django.http import HttpResponseForbidden
from django.shortcuts import render

from apps.divisas.models import Moneda

from .models import Transaccion
from .permissions import puede_ver_reportes


class FiltrosReporteForm(forms.Form):
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    divisa = forms.ModelChoiceField(
        queryset=Moneda.objects.exclude(codigo='PYG').order_by('codigo'),
        required=False,
        empty_label='Todas',
    )
    tipo_operacion = forms.ChoiceField(
        label='Operación del cliente',
        choices=[('', 'Todas'), *Transaccion.TIPO_OPERACION_CHOICES],
        required=False,
    )
    estado = forms.ChoiceField(
        choices=[('', 'Todos'), *Transaccion.ESTADO_CHOICES],
        required=False,
    )

    def __init__(self, *args, ganancias=False, **kwargs):
        super().__init__(*args, **kwargs)
        if ganancias:
            self.fields.pop('estado')
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'form-control'

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get('desde'), datos.get('hasta')
        if desde and hasta and desde > hasta:
            self.add_error('hasta', 'La fecha final debe ser igual o posterior a la inicial.')
        return datos


@login_required
def reporte_transacciones(request, ganancias=False):
    if not puede_ver_reportes(request.user):
        return HttpResponseForbidden('Se requiere el rol de Analista Cambiario o Administrador.')

    filtros = FiltrosReporteForm(request.GET, ganancias=ganancias)
    operaciones = Transaccion.objects.select_related('cliente', 'divisa', 'moneda', 'medio_pago')
    campo_fecha = 'fecha_finalizacion' if ganancias else 'fecha_creacion'
    if filtros.is_valid():
        datos = filtros.cleaned_data
        for campo in ('divisa', 'tipo_operacion', 'estado'):
            if datos.get(campo):
                operaciones = operaciones.filter(**{campo: datos[campo]})
        if datos['desde']:
            operaciones = operaciones.filter(**{f'{campo_fecha}__date__gte': datos['desde']})
        if datos['hasta']:
            operaciones = operaciones.filter(**{f'{campo_fecha}__date__lte': datos['hasta']})
    else:
        operaciones = operaciones.none()

    contexto = {'ganancias': ganancias, 'filtros': filtros}
    if ganancias:
        # El reembolso confirmado queda en el documento sin cambiar el estado de pago.
        operaciones = operaciones.filter(estado=Transaccion.ESTADO_PAGADA).exclude(
            documentos_electronicos__stripe_refund_id__gt='',
        )
        datos_completos = Q(
            tasa_aplicada__isnull=False, tasa_base_aplicada__isnull=False,
            cantidad_divisa__isnull=False, divisa__isnull=False, moneda__codigo='PYG',
        )
        diferencia = F('tasa_aplicada') - F('tasa_base_aplicada')
        operaciones = operaciones.annotate(
            ganancia=Case(
                When(datos_completos & Q(tipo_operacion=Transaccion.TIPO_COMPRA),
                     then=diferencia * F('cantidad_divisa')),
                When(datos_completos & Q(tipo_operacion=Transaccion.TIPO_VENTA),
                     then=(F('tasa_base_aplicada') - F('tasa_aplicada')) * F('cantidad_divisa')),
                output_field=DecimalField(max_digits=28, decimal_places=6),
            ),
        )
        resumen = list(
            operaciones.values('divisa__codigo')
            .annotate(total=Sum('ganancia'), sin_datos=Count('pk', filter=Q(ganancia__isnull=True)))
            .order_by('divisa__codigo')
        )
        contexto.update(
            resumen=resumen,
            total_ganancia=sum((fila['total'] for fila in resumen if fila['total'] is not None), Decimal('0')),
            sin_datos=sum(fila['sin_datos'] for fila in resumen),
        )

    parametros = request.GET.copy()
    parametros.pop('page', None)
    contexto.update(
        parametros=parametros.urlencode(),
        pagina=Paginator(operaciones.order_by(f'-{campo_fecha}', '-pk'), 50).get_page(request.GET.get('page')),
    )
    return render(request, 'transacciones/reporte.html', contexto)
