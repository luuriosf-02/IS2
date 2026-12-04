import os
import sys
import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'global_exchange.settings')
django.setup()

import random
import uuid
from decimal import Decimal
from datetime import timedelta
from django.utils import timezone
from django.db.models import Min
from django.contrib.auth.models import User
from apps.users.models import Profile
from apps.clientes.models import Cliente
from apps.divisas.models import Moneda, TasaCambio
from apps.transacciones.models import Transaccion
from apps.facturacion.models import FacturaElectronica
from apps.cajas.models import Caja, SaldoCaja

# Cuántos días hacia atrás salta desde la fecha más antigua existente (mínimo 10 días)
SALTO_DIAS = int(os.environ.get('SEED_SALTO_DIAS', '10'))
if SALTO_DIAS < 10:
    SALTO_DIAS = 10

# Ventana extra hacia atrás dentro de esa tanda
VENTANA_DIAS = int(os.environ.get('SEED_VENTANA_DIAS', '9'))
CANTIDAD_TX = int(os.environ.get('SEED_CANTIDAD_TX', '40'))

# Tasas predeterminadas de respaldo si la divisa no tiene TasaCambio en la base
TASAS_PREDETERMINADAS = {
    'USD': (Decimal('7100'), Decimal('7250')),
    'EUR': (Decimal('7700'), Decimal('7900')),
    'BRL': (Decimal('1350'), Decimal('1420')),
    'ARS': (Decimal('7'), Decimal('8')),
}


def resolver_tasas(moneda, tipo_operacion):
    """
    Devuelve (tasa_base, tasa_aplicada, origen).
    - TASA_ACTUAL_BD: toma el último TasaCambio registrado para la moneda.
    - PREDETERMINADA_FALLBACK: completa con valores predeterminados si no hay tasa en BD.
    """
    codigo = moneda.codigo if moneda else 'USD'
    ultima_tasa = (
        TasaCambio.objects.filter(moneda=moneda).order_by('-id').first()
        if moneda
        else None
    )

    if (
        ultima_tasa is not None
        and getattr(ultima_tasa, 'tasa_compra', None) is not None
        and getattr(ultima_tasa, 'tasa_venta', None) is not None
    ):
        base = Decimal(str(ultima_tasa.tasa_compra))
        aplicada = (
            Decimal(str(ultima_tasa.tasa_venta))
            if tipo_operacion == 'venta'
            else base
        )
        return base, aplicada, 'TASA_ACTUAL_BD'

    base_def, aplicada_def = TASAS_PREDETERMINADAS.get(
        codigo, (Decimal('7000'), Decimal('7100'))
    )
    return base_def, aplicada_def, 'PREDETERMINADA_FALLBACK'


def completar_tasas_existentes():
    """Completa tasas faltantes en transacciones existentes sin borrar ni sobrescribir otras."""
    actualizadas = 0
    conteo_actual = 0
    conteo_pred = 0

    pendientes = (
        Transaccion.objects.filter(tasa_aplicada__isnull=True)
        | Transaccion.objects.filter(tasa_base_aplicada__isnull=True)
    ).select_related('divisa')

    for tx in pendientes:
        base, aplicada, origen = resolver_tasas(tx.divisa, tx.tipo_operacion)
        tx.tasa_base_aplicada = base
        tx.tasa_aplicada = aplicada
        tx.save(update_fields=['tasa_base_aplicada', 'tasa_aplicada'])
        actualizadas += 1
        if origen == 'TASA_ACTUAL_BD':
            conteo_actual += 1
        else:
            conteo_pred += 1
        cod = tx.divisa.codigo if tx.divisa else 'USD'
        print(
            f"[EXISTENTE -> TASAS] tx={tx.id} ref={tx.referencia} divisa={cod} "
            f"base={base} aplicada={aplicada} | origen={origen}"
        )

    print(
        f"Resumen existentes completadas: {actualizadas} "
        f"(TASA_ACTUAL_BD={conteo_actual}, PREDETERMINADA_FALLBACK={conteo_pred})"
    )


completar_tasas_existentes()

now = timezone.now()
fecha_min_actual = Transaccion.objects.aggregate(min_f=Min('fecha_creacion'))['min_f']
base_antigua = fecha_min_actual if fecha_min_actual else now

# Punto de partida: al menos 10 días más atrás que el registro más viejo ya guardado
fin_ventana = base_antigua - timedelta(days=SALTO_DIAS)
inicio_ventana = fin_ventana - timedelta(days=max(VENTANA_DIAS, 1))

print(f"Fecha más antigua actual: {base_antigua}")
print(f"Agregando datos hacia atrás entre: {inicio_ventana} y {fin_ventana} (salto base: {SALTO_DIAS} días)")

admin_user, _ = User.objects.get_or_create(
    username='operador_grafana',
    defaults={'email': 'operador@globalexchange.py', 'is_staff': True}
)
if not admin_user.has_usable_password():
    admin_user.set_password('123456')
    admin_user.save()
Profile.objects.get_or_create(user=admin_user, defaults={'role': 'OPERADOR'})

monedas_data = [
    ('PYG', 'Guaraní Paraguayo', 'Gs.'),
    ('USD', 'Dólar Estadounidense', '$'),
    ('EUR', 'Euro', '€'),
    ('BRL', 'Real Brasileño', 'R$'),
]
monedas = {}
for cod, nom, sim in monedas_data:
    m, _ = Moneda.objects.get_or_create(
        codigo=cod,
        defaults={'nombre': nom, 'simbolo': sim, 'activa': True}
    )
    monedas[cod] = m

categorias = ['A', 'B', 'C']
clientes = []
for i in range(1, 16):
    u_cli, _ = User.objects.get_or_create(
        username=f'cliente_demo_{i}',
        defaults={'email': f'cliente{i}@ejemplo.com'}
    )
    Profile.objects.get_or_create(user=u_cli, defaults={'role': 'CLIENTE'})

    c, _ = Cliente.objects.get_or_create(
        documento=f'800{1000+i}-{i%9}',
        defaults={
            'nombre_razon_social': f'Cliente Demo {i} S.A.' if i % 3 == 0 else f'Usuario Particular {i}',
            'email': f'cliente{i}@ejemplo.com',
            'es_contribuyente': (i % 2 == 0),
            'tipo_persona': 'JURIDICA' if i % 3 == 0 else 'FISICA',
            'categoria': random.choice(categorias),
            'limite_credito': Decimal(random.choice([10000000, 50000000, 150000000])),
            'activo': True,
            'activacion_permitida': True,
            'creado_por': u_cli
        }
    )
    clientes.append(c)

# Reutilizar caja ya abierta del cajero para respetar la restricción única de caja abierta
caja = Caja.objects.filter(cajero=admin_user, cierre__isnull=True).first()
if not caja:
    caja = Caja.objects.create(
        cajero=admin_user,
        abierta_por=admin_user,
        apertura=fin_ventana - timedelta(hours=8)
    )
    for cod, m in monedas.items():
        SaldoCaja.objects.create(
            caja=caja,
            moneda=m,
            inicial=Decimal('50000000') if cod == 'PYG' else Decimal('10000'),
            actual=Decimal('52000000') if cod == 'PYG' else Decimal('10500')
        )

tipos_op = ['compra', 'venta']
estados_tx = ['pagada', 'pagada', 'pagada', 'pendiente', 'cancelada']
divisas_ext = [monedas['USD'], monedas['EUR'], monedas['BRL']]
rango_segundos = max(int((fin_ventana - inicio_ventana).total_seconds()), 3600)

creadas = 0
conteo_actual = 0
conteo_pred = 0

for i in range(CANTIDAD_TX):
    offset_seg = random.randint(0, rango_segundos)
    fecha_tx = inicio_ventana + timedelta(seconds=offset_seg)

    div = random.choice(divisas_ext)
    cant = Decimal(random.randint(100, 2500))
    op = random.choice(tipos_op)
    tasa_base, tasa_aplicada, origen = resolver_tasas(div, op)
    monto_pyg = (cant * tasa_aplicada).quantize(Decimal('0.01'))
    est = random.choice(estados_tx)
    sufijo = uuid.uuid4().hex[:8].upper()

    tx = Transaccion.objects.create(
        identificador=uuid.uuid4(),
        cliente=random.choice(clientes),
        monto=monto_pyg,
        cantidad_divisa=cant,
        divisa=div,
        tipo_operacion=op,
        tasa_base_aplicada=tasa_base,
        tasa_aplicada=tasa_aplicada,
        moneda=monedas['PYG'],
        estado=est,
        referencia=f'OP-H8-{sufijo}-{i}',
        descripcion=f'{op.upper()} de {cant} {div.codigo} ({origen})'
    )
    Transaccion.objects.filter(id=tx.id).update(
        fecha_creacion=fecha_tx,
        fecha_finalizacion=fecha_tx
    )

    if est == 'pagada':
        nro_doc = f"{random.randint(1000000, 9999999)}"
        cdc_unico = f"0180010001001{uuid.uuid4().int % (10**31):031d}"
        fe = FacturaElectronica.objects.create(
            transaccion=tx,
            tipo_documento='factura',
            numero_documento=nro_doc,
            cdc=cdc_unico,
            estado='emitida',
            documento={'total': float(monto_pyg)},
            respuesta={'mensaje': 'Aprobado por SIFEN/DNIT'}
        )
        FacturaElectronica.objects.filter(id=fe.id).update(fecha_creacion=fecha_tx)

    creadas += 1
    if origen == 'TASA_ACTUAL_BD':
        conteo_actual += 1
    else:
        conteo_pred += 1

    print(
        f"[NUEVA] idx={i + 1}/{CANTIDAD_TX} ref=OP-H8-{sufijo}-{i} "
        f"divisa={div.codigo} op={op} cant={cant} base={tasa_base} "
        f"aplicada={tasa_aplicada} -> origen={origen}"
    )

print(
    f"Listo: se agregaron {creadas} transacciones adicionales sin borrar datos existentes "
    f"(TASA_ACTUAL_BD={conteo_actual}, PREDETERMINADA_FALLBACK={conteo_pred})."
)
