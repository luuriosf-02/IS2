from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from global_exchange.form_fields import DecimalLocalizadoField
from .models import Moneda, TasaCambio


class MonedaForm(forms.ModelForm):
    class Meta:
        model = Moneda
        fields = ['codigo', 'nombre', 'simbolo', 'activa']
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'COD'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Divisa'}),
            'simbolo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '$'}),
            'activa': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_codigo(self):
        return self.cleaned_data['codigo'].upper()


class CotizacionInicialForm(forms.ModelForm):
    class Meta:
        model = TasaCambio
        fields = ['tasa_base_compra', 'margen_compra', 'tasa_base_venta', 'margen_venta']
        field_classes = dict.fromkeys(fields, DecimalLocalizadoField)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in CotizacionInicialForm.Meta.fields:
            campo = self.fields[nombre]
            campo.required = True
            campo.min_value = Decimal('0.0001') if nombre.startswith('tasa_base') else Decimal('0')
            campo.validators.append(MinValueValidator(campo.min_value))
            campo.widget.attrs.update({'class': 'form-control', 'data-minimo': str(campo.min_value)})

    def clean(self):
        datos = super().clean()
        for operacion in ('compra', 'venta'):
            base = datos.get(f'tasa_base_{operacion}')
            margen = datos.get(f'margen_{operacion}')
            if base is None or margen is None:
                continue
            tasa = base - margen if operacion == 'compra' else base + margen
            if tasa <= 0:
                self.add_error('margen_compra', 'El margen debe ser menor que la tasa base de compra.')
                continue
            try:
                self._meta.model._meta.get_field(f'tasa_{operacion}').clean(tasa, self.instance)
            except ValidationError as error:
                self.add_error(f'margen_{operacion}', error)
            else:
                setattr(self.instance, f'tasa_{operacion}', tasa)
        return datos


class TasaCambioForm(CotizacionInicialForm):
    class Meta(CotizacionInicialForm.Meta):
        fields = ['moneda', *CotizacionInicialForm.Meta.fields, 'tasa_referencia']
        field_classes = {**CotizacionInicialForm.Meta.field_classes, 'tasa_referencia': DecimalLocalizadoField}
        widgets = {'moneda': forms.Select(attrs={'class': 'form-select'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tasa_referencia'].widget.attrs['class'] = 'form-control'
        if self.instance.pk:
            self.fields['moneda'].disabled = True
