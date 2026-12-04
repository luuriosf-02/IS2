import re
from decimal import Decimal

from django import forms


class DecimalLocalizadoField(forms.DecimalField):
    widget = forms.TextInput
    default_error_messages = {'invalid': 'Ingresá un número válido. Usá una coma para los decimales.'}

    def __init__(self, *args, agrupar_miles=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.agrupar_miles = agrupar_miles
        self.widget.attrs.setdefault('inputmode', 'decimal')

    def prepare_value(self, value):
        if isinstance(value, (Decimal, int)):
            formato = ',f' if self.agrupar_miles else 'f'
            return format(value, formato).translate(str.maketrans(',.', '.,'))
        return super().prepare_value(value)

    def to_python(self, value):
        if isinstance(value, str) and value.strip():
            value = value.strip()
            entero = r'(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)'
            if re.fullmatch(rf'{entero},[0-9]+', value):
                value = value.replace('.', '').replace(',', '.')
            elif self.agrupar_miles and re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{3})+', value):
                value = value.replace('.', '')
            elif not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value):
                raise forms.ValidationError(self.error_messages['invalid'], code='invalid')
        return super().to_python(value)
