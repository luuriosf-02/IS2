from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Case, Count, DecimalField, F, Q, Sum, Value, When
from django.db.models.functions import Concat, TruncDate
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from apps.cajas.models import CambioCaja
from apps.divisas.models import Moneda

from .models import Transaccion
from .permissions import puede_ver_reportes


class FiltrosPeriodoForm(forms.Form):
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    divisa = forms.ModelChoiceField(
        queryset=Moneda.objects.exclude(codigo='PYG').order_by('codigo'),
        required=False,
        empty_label='Todas',
    )
    canal = forms.ChoiceField(
        choices=[('', 'Todos'), ('conversor', 'Conversor'), ('caja', 'Caja')],
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'form-control'

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get('desde'), datos.get('hasta')
        if desde and hasta and desde > hasta:
            self.add_error('hasta', 'La fecha final debe ser igual o posterior a la inicial.')
        return datos


class FiltrosReporteForm(FiltrosPeriodoForm):
    tipo_operacion = forms.ChoiceField(
        label='Operación del cliente',
        choices=[('', 'Todas'), *Transaccion.TIPO_OPERACION_CHOICES, ('cruce', 'Cambio entre divisas')],
        required=False,
    )
    estado = forms.ChoiceField(
        choices=[
            ('', 'Todos'),
            (Transaccion.ESTADO_PAGADA, 'Pagada o completada'),
            *[(valor, texto) for valor, texto in Transaccion.ESTADO_CHOICES if valor != Transaccion.ESTADO_PAGADA],
        ],
        required=False,
    )

    def __init__(self, *args, ganancias=False, **kwargs):
        super().__init__(*args, **kwargs)
        if ganancias:
            self.fields.pop('estado')


def filtrar_operaciones(operaciones, filtros, campo_fecha):
    if not filtros.is_valid() or filtros.cleaned_data['canal'] == 'caja':
        return operaciones.none()
    datos = filtros.cleaned_data
    for campo in ('divisa', 'tipo_operacion', 'estado'):
        if datos.get(campo):
            operaciones = operaciones.filter(**{campo: datos[campo]})
    return filtrar_fechas(operaciones, datos, campo_fecha)


def filtrar_fechas(operaciones, datos, campo_fecha):
    if datos['desde']:
        operaciones = operaciones.filter(**{f'{campo_fecha}__date__gte': datos['desde']})
    if datos['hasta']:
        operaciones = operaciones.filter(**{f'{campo_fecha}__date__lte': datos['hasta']})
    return operaciones


def cambios_filtrados(filtros, ganancias):
    cambios = CambioCaja.objects.select_related('caja', 'creado_por', 'moneda_recibida', 'moneda_entregada')
    if not filtros.is_valid() or filtros.cleaned_data['canal'] == 'conversor':
        return cambios.none()

    datos = filtros.cleaned_data
    if datos['divisa']:
        cambios = cambios.filter(Q(moneda_recibida=datos['divisa']) | Q(moneda_entregada=datos['divisa']))
    if datos.get('tipo_operacion'):
        tipo_casa = {'compra': 'venta', 'venta': 'compra', 'cruce': 'cruce'}
        cambios = cambios.filter(tipo_tasa=tipo_casa[datos['tipo_operacion']])
    estado = datos.get('estado')
    if ganancias or estado == Transaccion.ESTADO_PAGADA:
        cambios = cambios.filter(anulado_en__isnull=True)
    elif estado == Transaccion.ESTADO_ANULADA:
        cambios = cambios.filter(anulado_en__isnull=False)
    elif estado:
        cambios = cambios.none()
    return filtrar_fechas(cambios, datos, 'fecha')


def operaciones_con_ganancia(operaciones):
    # El reembolso confirmado queda en el documento sin cambiar el estado de pago.
    operaciones = operaciones.filter(estado=Transaccion.ESTADO_PAGADA).exclude(
        documentos_electronicos__stripe_refund_id__gt='',
    )
    datos_completos = Q(
        tasa_aplicada__isnull=False, tasa_base_aplicada__isnull=False,
        cantidad_divisa__isnull=False, divisa__isnull=False, moneda__codigo='PYG',
    )
    diferencia = F('tasa_aplicada') - F('tasa_base_aplicada')
    return operaciones.annotate(
        ganancia=Case(
            When(datos_completos & Q(tipo_operacion=Transaccion.TIPO_COMPRA),
                 then=diferencia * F('cantidad_divisa')),
            When(datos_completos & Q(tipo_operacion=Transaccion.TIPO_VENTA),
                 then=(F('tasa_base_aplicada') - F('tasa_aplicada')) * F('cantidad_divisa')),
            output_field=DecimalField(max_digits=28, decimal_places=6),
        ),
    )


def cambios_con_ganancia(cambios):
    margen_compra = (F('tasa_base_compra') - F('tasa')) * F('monto_recibido')
    margen_venta = (F('tasa') - F('tasa_base_venta')) * F('monto_entregado')
    margen_venta_cruzada = (F('tasa_venta_cruzada') - F('tasa_base_venta')) * F('monto_entregado')
    return cambios.annotate(
        divisa_reporte=Case(
            When(tipo_tasa='compra', then=F('moneda_recibida__codigo')),
            When(tipo_tasa='venta', then=F('moneda_entregada__codigo')),
            default=Concat('moneda_recibida__codigo', Value(' → '), 'moneda_entregada__codigo'),
        ),
        ganancia=Case(
            When(tipo_tasa='compra', then=margen_compra),
            When(tipo_tasa='venta', then=margen_venta),
            When(tipo_tasa='cruce', then=margen_compra + margen_venta_cruzada),
            output_field=DecimalField(max_digits=32, decimal_places=6),
        ),
    )


def agrupar_ganancias(operaciones, campo):
    return operaciones.values(campo).annotate(
        total=Sum('ganancia'),
        con_datos=Count('ganancia'),
        sin_datos=Count('pk', filter=Q(ganancia__isnull=True)),
    ).order_by(campo)


def agrupar_ambos_canales(operaciones, cambios, campo):
    resumen = {}
    for registros in (operaciones, cambios):
        for fila in agrupar_ganancias(registros, campo):
            clave = fila[campo]
            if clave not in resumen:
                resumen[clave] = fila
                continue
            anterior = resumen[clave]
            if fila['total'] is not None:
                anterior['total'] = (anterior['total'] or Decimal('0')) + fila['total']
            anterior['con_datos'] += fila['con_datos']
            anterior['sin_datos'] += fila['sin_datos']
    return list(resumen.values())


def totales_ganancias(resumen):
    return {
        'total_ganancia': sum((fila['total'] for fila in resumen if fila['total'] is not None), Decimal('0')),
        'con_datos': sum(fila['con_datos'] for fila in resumen),
        'sin_datos': sum(fila['sin_datos'] for fila in resumen),
    }


@login_required
def reporte_transacciones(request, ganancias=False):
    if not puede_ver_reportes(request.user):
        return HttpResponseForbidden('Se requiere el rol de Analista Cambiario o Administrador.')

    filtros = FiltrosReporteForm(request.GET, ganancias=ganancias)
    operaciones = Transaccion.objects.select_related('cliente', 'divisa', 'moneda', 'medio_pago')
    campo_fecha = 'fecha_finalizacion' if ganancias else 'fecha_creacion'
    operaciones = filtrar_operaciones(operaciones, filtros, campo_fecha)
    cambios = cambios_filtrados(filtros, ganancias)

    contexto = {'ganancias': ganancias, 'filtros': filtros}
    if ganancias:
        operaciones = operaciones_con_ganancia(operaciones).annotate(divisa_reporte=F('divisa__codigo'))
        cambios = cambios_con_ganancia(cambios)
        resumen = sorted(
            agrupar_ambos_canales(operaciones, cambios, 'divisa_reporte'),
            key=lambda fila: fila['divisa_reporte'] or '',
        )
        contexto.update(resumen=resumen, **totales_ganancias(resumen))

    parametros = request.GET.copy()
    parametros.pop('page', None)
    parametros_caja = request.GET.copy()
    parametros_caja.pop('page_caja', None)
    contexto.update(
        parametros=parametros.urlencode(),
        parametros_caja=parametros_caja.urlencode(),
        pagina=Paginator(operaciones.order_by(f'-{campo_fecha}', '-pk'), 50).get_page(request.GET.get('page')),
        pagina_caja=Paginator(cambios, 50).get_page(request.GET.get('page_caja')),
    )
    return render(request, 'transacciones/reporte.html', contexto)


def serie_diaria(resumen, desde, hasta):
    """Representa intervalos sin operaciones con sus extremos en cero."""
    serie = []
    siguiente = desde
    for fila in resumen:
        dia = fila['dia']
        if siguiente < dia:
            serie.append({'dia': siguiente, 'total': 0})
            ultimo_dia_sin_operaciones = dia - timedelta(days=1)
            if siguiente < ultimo_dia_sin_operaciones:
                serie.append({'dia': ultimo_dia_sin_operaciones, 'total': 0})
        serie.append({'dia': dia, 'total': fila['total']})
        if dia == hasta:
            return serie
        siguiente = dia + timedelta(days=1)
    serie.append({'dia': siguiente, 'total': 0})
    if siguiente < hasta:
        serie.append({'dia': hasta, 'total': 0})
    return serie


@login_required
def tablero_ganancias(request):
    if not puede_ver_reportes(request.user):
        return HttpResponseForbidden('Se requiere el rol de Analista Cambiario o Administrador.')

    hoy = timezone.localdate()
    periodo_inicial = {'desde': hoy.replace(day=1).isoformat(), 'hasta': hoy.isoformat()}
    filtros = FiltrosPeriodoForm(request.GET or periodo_inicial)
    filtros.fields['desde'].required = True
    filtros.fields['hasta'].required = True
    contexto = {'filtros': filtros}
    if filtros.is_valid():
        datos = filtros.cleaned_data
        operaciones = filtrar_operaciones(Transaccion.objects.all(), filtros, 'fecha_finalizacion')
        operaciones = operaciones_con_ganancia(operaciones).annotate(divisa_reporte=F('divisa__codigo'))
        cambios = cambios_con_ganancia(cambios_filtrados(filtros, ganancias=True))
        por_divisa = agrupar_ambos_canales(operaciones, cambios, 'divisa_reporte')
        por_divisa.sort(key=lambda fila: (fila['total'] is not None, fila['total']), reverse=True)
        por_dia = sorted(
            agrupar_ambos_canales(
                operaciones.annotate(dia=TruncDate('fecha_finalizacion')),
                cambios.annotate(dia=TruncDate('fecha')),
                'dia',
            ),
            key=lambda fila: fila['dia'],
        )
        parametros = {campo: datos[campo].isoformat() for campo in ('desde', 'hasta')}
        if datos['divisa']:
            parametros['divisa'] = datos['divisa'].pk
        if datos['canal']:
            parametros['canal'] = datos['canal']
        contexto.update(
            por_divisa=por_divisa,
            por_dia=por_dia,
            hay_dias_sin_margen=any(fila['total'] is None for fila in por_dia),
            serie=serie_diaria(por_dia, datos['desde'], datos['hasta']),
            maximo_absoluto=max((abs(fila['total']) for fila in por_divisa if fila['total'] is not None), default=0),
            enlace_detalle=f"{reverse('transacciones:ganancias')}?{urlencode(parametros)}",
            **totales_ganancias(por_divisa),
        )
    return render(request, 'transacciones/tablero_ganancias.html', contexto)
