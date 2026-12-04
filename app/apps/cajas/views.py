from functools import wraps
import logging
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from . import services
from .models import Caja, MovimientoCaja
from .forms import ConteoForm, CierreForm, MovimientoForm, AnulacionForm, AperturaForm, CambioForm, ConfirmarCambioForm
from .forms import EntregaForm, RecepcionForm
from apps.facturacion import services as facturacion_services

logger = logging.getLogger(__name__)


def cajero_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not services.puede_administrar(request.user):
            services.autorizar(request.user)
        return view(request, *args, **kwargs)
    return wrapper


@cajero_required
def lista(request):
    cajas = Caja.objects.select_related('cajero', 'abierta_por').all()
    if not services.puede_administrar(request.user):
        cajas = cajas.filter(cajero=request.user)
    return render(request, 'cajas/lista.html', {'caja_abierta': cajas.filter(cierre__isnull=True).first(), 'pagina': Paginator(cajas, 20).get_page(request.GET.get('page'))})


@cajero_required
@require_http_methods(['GET', 'POST'])
def apertura(request):
    services.autorizar_admin(request.user)
    form = AperturaForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            caja = services.abrir_caja(
                request.user, form.cleaned_data['cajero'], form.montos(),
                form.cleaned_data['observacion'], numero=form.cleaned_data['numero'],
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Caja asignada. El cajero debe contar y aceptar los fondos antes de operar.')
            return redirect('cajas:detalle', pk=caja.pk)
    return render(request, 'cajas/form.html', {'form': form, 'titulo': 'Asignar caja y fondos iniciales', 'boton': 'Asignar caja'})


@cajero_required
def detalle(request, pk):
    cajas = Caja.objects.all() if services.puede_administrar(request.user) else Caja.objects.filter(cajero=request.user)
    caja = get_object_or_404(cajas, pk=pk)
    movimientos = caja.movimientos.select_related('moneda')
    moneda = request.GET.get('moneda', '')
    if moneda.isdigit():
        movimientos = movimientos.filter(moneda_id=int(moneda))
    tipo = request.GET.get('tipo', '')
    if tipo in dict(MovimientoCaja.TIPOS):
        movimientos = movimientos.filter(tipo=tipo)
    estado = request.GET.get('estado', '')
    if estado in ('vigente', 'anulado'):
        movimientos = movimientos.filter(anulado_en__isnull=estado == 'vigente')
    cambios = list(caja.cambios.select_related('cliente', 'moneda_recibida', 'moneda_entregada').prefetch_related('documentos_electronicos'))
    for cambio in cambios:
        cambio.factura = next(
            (documento for documento in cambio.documentos_electronicos.all()
             if documento.tipo_documento == 'factura'),
            None,
        )
        if cambio.factura is not None:
            cambio.factura.estado_sifen = facturacion_services.consultar_estado_sifen(
                cambio.factura.cdc
            )
            facturacion_services.notificar_aprobacion_sifen(cambio.factura)
    return render(request, 'cajas/detalle.html', {'caja': caja, 'saldos': caja.saldos.select_related('moneda'), 'pagina': Paginator(movimientos, 25).get_page(request.GET.get('page')), 'filtro_moneda': moneda, 'filtro_tipo': tipo, 'filtro_estado': estado, 'puede_operar_esta_caja': caja.cajero_id == request.user.pk, 'cambios': cambios, 'conteos_iniciales': caja.conteos_iniciales.prefetch_related('detalles__moneda')})


@cajero_required
@require_http_methods(['GET', 'POST'])
def movimiento(request, pk):
    caja = get_object_or_404(Caja, pk=pk, cajero=request.user)
    if caja.cierre:
        messages.error(request, 'La caja está cerrada.')
        return redirect('cajas:detalle', pk=pk)
    if not caja.habilitada:
        return redirect('cajas:aceptacion', pk=pk)
    form = MovimientoForm(request.POST if request.method == 'POST' else None, caja=caja)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        try:
            services.registrar_movimiento(request.user, pk, d['moneda'].pk, d['tipo'], d['monto'], d['concepto'], d['clave'], d['referencia'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Movimiento registrado.')
            return redirect('cajas:detalle', pk=pk)
    return render(request, 'cajas/form.html', {'form': form, 'titulo': 'Registrar movimiento de efectivo', 'boton': 'Guardar'})


@cajero_required
@require_http_methods(['GET', 'POST'])
def anulacion(request, pk):
    mov = get_object_or_404(MovimientoCaja, pk=pk, caja__cajero=request.user)
    form = AnulacionForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            services.anular_movimiento(request.user, pk, form.cleaned_data['motivo'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Anulación registrada; se revirtieron los saldos afectados.')
            return redirect('cajas:detalle', pk=mov.caja_id)
    return render(request, 'cajas/form.html', {'form': form, 'titulo': f'Anular movimiento #{mov.pk}: {mov.monto} {mov.moneda.codigo}', 'boton': 'Anular movimiento'})


@cajero_required
@require_http_methods(['GET', 'POST'])
def cierre(request, pk):
    caja = get_object_or_404(Caja, pk=pk, cajero=request.user)
    if caja.cierre:
        return redirect('cajas:detalle', pk=pk)
    if not caja.habilitada:
        return redirect('cajas:aceptacion', pk=pk)
    form = CierreForm(request.POST if request.method == 'POST' else None, caja=caja)
    if request.method == 'POST' and form.is_valid():
        try:
            services.cerrar_caja(request.user, pk, form.montos(), form.cleaned_data['observacion'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Caja cerrada. Consultá el resultado del arqueo.')
            return redirect('cajas:detalle', pk=pk)
    return render(request, 'cajas/form.html', {'form': form, 'titulo': 'Cerrar caja: ingresá el efectivo contado por moneda', 'boton': 'Confirmar cierre'})


@cajero_required
@require_http_methods(['GET', 'POST'])
def entrega(request, pk):
    services.autorizar(request.user)
    caja = get_object_or_404(Caja, pk=pk, cajero=request.user)
    if not caja.cierre or hasattr(caja, 'liquidacion'):
        return redirect('cajas:detalle', pk=pk)
    form = EntregaForm(request.POST if request.method == 'POST' else None, caja=caja)
    if form.is_valid():
        try:
            services.registrar_entrega(request.user, pk, form.cleaned_data['destino'], form.montos())
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Entrega registrada. Queda pendiente la confirmación de recepción.')
            return redirect('cajas:detalle', pk=pk)
    return render(request, 'cajas/form.html', {
        'form': form, 'titulo': 'Registrar entrega de fondos', 'boton': 'Registrar entrega', 'caja': caja,
    })


@cajero_required
@require_http_methods(['GET', 'POST'])
def recepcion(request, pk):
    if not services.puede_administrar(request.user):
        raise PermissionDenied('Solo un administrador puede confirmar la recepción.')
    caja = get_object_or_404(Caja, pk=pk)
    liquidacion = getattr(caja, 'liquidacion', None)
    if liquidacion is None or liquidacion.recibido_en:
        return redirect('cajas:detalle', pk=pk)
    if liquidacion.entregado_por_id == request.user.pk:
        raise PermissionDenied('Otra persona debe confirmar la recepción.')
    form = RecepcionForm(request.POST if request.method == 'POST' else None, liquidacion=liquidacion)
    if form.is_valid():
        try:
            services.confirmar_recepcion(request.user, pk, form.montos(), form.cleaned_data['observacion'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Recepción de fondos confirmada.')
            return redirect('cajas:detalle', pk=pk)
    return render(request, 'cajas/form.html', {
        'form': form, 'titulo': f'Confirmar recepción de fondos en {liquidacion.destino}',
        'boton': 'Confirmar recepción', 'caja': caja,
    })


@cajero_required
@require_http_methods(['GET', 'POST'])
def cambio(request, pk):
    caja = get_object_or_404(Caja, pk=pk, cajero=request.user)
    if caja.cierre:
        messages.error(request, 'La caja está cerrada.')
        return redirect('cajas:detalle', pk=pk)
    if not caja.habilitada:
        return redirect('cajas:aceptacion', pk=pk)
    form = CambioForm(request.POST if request.method == 'POST' else None, caja=caja)
    if request.method == 'POST' and request.POST.get('accion') == 'confirmar':
        confirmacion = ConfirmarCambioForm(request.POST)
        if confirmacion.is_valid():
            try:
                resultado = services.confirmar_cambio(request.user, pk, confirmacion.cleaned_data['cotizacion'])
            except ValidationError as error:
                messages.error(request, ' '.join(error.messages))
                return redirect('cajas:cambio', pk=pk)
            else:
                if resultado.tipo_tasa == 'cruce':
                    messages.warning(request, f'Cambio #{resultado.pk} registrado. La facturación de cruces entre divisas está pendiente.')
                    return redirect('cajas:detalle', pk=pk)
                try:
                    factura = facturacion_services.emitir_factura_cambio(resultado)
                except Exception:
                    logger.exception('No se pudo emitir la factura del cambio de caja %s', resultado.pk)
                    messages.warning(request, f'Cambio #{resultado.pk} registrado, pero no se pudo emitir la factura electrónica.')
                else:
                    if factura.estado == 'emitida':
                        messages.success(request, f'Cambio #{resultado.pk} registrado. Factura {factura.numero_documento} solicitada a SIFEN (CDC {factura.cdc}).')
                    else:
                        messages.warning(request, f'Cambio #{resultado.pk} registrado. La factura está en estado {factura.get_estado_display()}.')
                return redirect('cajas:detalle', pk=pk)
        form = CambioForm(caja=caja)
        form.add_error(None, 'Confirmación inválida. Volvé a calcular.')
    elif request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        try:
            cotizacion, token = services.preparar_cambio(request.user, pk,
                d['moneda_recibida'].pk, d['moneda_entregada'].pk, d['monto'], d['clave'], d['referencia'], d['cliente'].pk)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            cotizacion['cliente'] = d['cliente']
            return render(request, 'cajas/cambio.html', {'caja': caja, 'cotizacion': cotizacion,
                'confirmacion': ConfirmarCambioForm(initial={'cotizacion': token})})
    return render(request, 'cajas/cambio.html', {'caja': caja, 'form': form})


@cajero_required
@require_http_methods(['GET', 'POST'])
def aceptacion(request, pk):
    services.autorizar(request.user)
    caja = get_object_or_404(Caja, pk=pk, cajero=request.user)
    if caja.cierre or caja.habilitada:
        return redirect('cajas:detalle', pk=pk)
    form = ConteoForm(request.POST if request.method == 'POST' else None, caja=caja)
    if request.method == 'POST' and form.is_valid():
        try:
            conteo = services.aceptar_caja(request.user, pk, form.montos(), form.cleaned_data['observacion'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if conteo.coincide:
                messages.success(request, 'Conteo correcto. Aceptaste la caja y ya podés operar.')
            else:
                messages.error(request, 'El conteo no coincide con los fondos asignados. La caja sigue pendiente. Revisá las diferencias con el administrador y volvé a contar el efectivo real.')
            return redirect('cajas:detalle', pk=pk)
    return render(request, 'cajas/aceptacion.html', {'caja': caja, 'form': form})
