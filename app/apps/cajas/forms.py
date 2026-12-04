import uuid
from decimal import Decimal
from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from apps.divisas.models import Moneda
from global_exchange.form_fields import DecimalLocalizadoField
from .models import Caja, MovimientoCaja
from apps.clientes.models import Cliente


class ConteoForm(forms.Form):
    observacion = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 3}))
    campo_monto = forms.DecimalField

    def __init__(self, *args, caja=None, **kwargs):
        super().__init__(*args, **kwargs)
        if caja:
            self.monedas = [s.moneda for s in caja.saldos.select_related('moneda').all()]
        else:
            self.monedas = list(Moneda.objects.filter(activa=True).order_by('codigo'))
        for moneda in self.monedas:
            self.fields[f'moneda_{moneda.pk}'] = self.campo_monto(
                label=f'{moneda.nombre} ({moneda.codigo})', min_value=0, max_digits=18, decimal_places=2, initial=0,
            )

    def montos(self):
        return {m.pk: self.cleaned_data[f'moneda_{m.pk}'] for m in self.monedas}


class CierreForm(ConteoForm):
    def campo_monto(self, **kwargs):
        return DecimalLocalizadoField(
            **kwargs, agrupar_miles=True,
            widget=forms.TextInput(attrs={'data-monto-cierre': '', 'placeholder': '1.000.000,50'}),
        )


class EntregaForm(ConteoForm):
    destino = forms.CharField(max_length=150, help_text='Por ejemplo, Tesorería.')

    def __init__(self, *args, caja, **kwargs):
        super().__init__(*args, caja=caja, **kwargs)
        del self.fields['observacion']
        self.order_fields(['destino'])
        for saldo in caja.saldos.all():
            self.fields[f'moneda_{saldo.moneda_id}'].initial = saldo.contado


class RecepcionForm(forms.Form):
    observacion = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, liquidacion, **kwargs):
        super().__init__(*args, **kwargs)
        self.detalles = list(liquidacion.detalles.select_related('moneda'))
        for detalle in self.detalles:
            self.fields[f'moneda_{detalle.moneda_id}'] = forms.DecimalField(
                label=f'Recibido en {detalle.moneda.codigo}', min_value=0, max_digits=18,
                decimal_places=2, help_text=f'Entregado: {detalle.entregado}',
            )
        self.order_fields([f'moneda_{detalle.moneda_id}' for detalle in self.detalles] + ['observacion'])

    def montos(self):
        return {detalle.moneda_id: self.cleaned_data[f'moneda_{detalle.moneda_id}'] for detalle in self.detalles}


class MovimientoForm(forms.Form):
    moneda = forms.ModelChoiceField(queryset=Moneda.objects.none())
    tipo = forms.ChoiceField(choices=MovimientoCaja.TIPOS)
    monto = forms.DecimalField(min_value=Decimal('0.01'), max_digits=18, decimal_places=2)
    concepto = forms.CharField(max_length=255)
    referencia = forms.CharField(max_length=100, required=False)
    clave = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, caja, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['moneda'].queryset = Moneda.objects.filter(pk__in=caja.saldos.values('moneda_id')).order_by('codigo')
        self.fields['clave'].initial = uuid.uuid4()


class AnulacionForm(forms.Form):
    motivo = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={'rows': 3}))


class AperturaForm(ConteoForm):
    numero = forms.TypedChoiceField(
        label='Caja', choices=[('', 'Seleccioná una caja'), *Caja.Numero.choices], coerce=int,
    )
    cajero = forms.ModelChoiceField(queryset=get_user_model().objects.none(), label='Cajero asignado')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cajero'].queryset = get_user_model().objects.filter(is_active=True).filter(
            Q(profile__role='Cajero') | Q(groups__name='Cajero')).distinct().order_by('username')
        self.order_fields(['numero', 'cajero', *[f'moneda_{m.pk}' for m in self.monedas], 'observacion'])


class CambioForm(forms.Form):
    cliente = forms.ModelChoiceField(queryset=Cliente.objects.none(), label='Cliente')
    moneda_recibida = forms.ModelChoiceField(queryset=Moneda.objects.none(), label='Moneda que entrega el cliente')
    moneda_entregada = forms.ModelChoiceField(queryset=Moneda.objects.none(), label='Moneda que recibe el cliente')
    monto = forms.DecimalField(label='Monto que entrega el cliente', min_value=Decimal('0.01'), max_digits=18, decimal_places=2)
    referencia = forms.CharField(max_length=100, required=False)
    clave = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, caja, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cliente'].queryset = Cliente.objects.filter(activo=True).order_by('nombre_razon_social')
        monedas = Moneda.objects.filter(activa=True, pk__in=caja.saldos.values('moneda_id')).order_by('codigo')
        self.fields['moneda_recibida'].queryset = monedas
        self.fields['moneda_entregada'].queryset = monedas
        self.fields['clave'].initial = uuid.uuid4()


class ConfirmarCambioForm(forms.Form):
    cotizacion = forms.CharField(widget=forms.HiddenInput, max_length=4000)
