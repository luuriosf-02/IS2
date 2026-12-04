Documentación de Global Exchange
================================

Global Exchange es una aplicación web para casas de cambio. Permite
consultar cotizaciones, simular la compra y venta de divisas, gestionar
clientes y medios de pago, registrar operaciones de caja y emitir
facturas electrónicas.

La documentación siguiente fue generada a partir de los docstrings
del código fuente.

Aplicación de medios de pago
----------------------------

Modelos
~~~~~~~

.. automodule:: apps.payments.models
   :members:
   :undoc-members:
   :show-inheritance:

Formularios
~~~~~~~~~~~

.. automodule:: apps.payments.forms
   :members:
   :undoc-members:
   :show-inheritance:

Vistas
~~~~~~

.. automodule:: apps.payments.views
   :members:
   :undoc-members:
   :show-inheritance:

Administración
~~~~~~~~~~~~~~

.. automodule:: apps.payments.admin
   :members:
   :undoc-members:
   :show-inheritance:

Aplicación de clientes
----------------------

Modelos
~~~~~~~

.. automodule:: apps.clientes.models
   :members:
   :undoc-members:
   :show-inheritance:

Formularios
~~~~~~~~~~~

.. automodule:: apps.clientes.forms
   :members:
   :undoc-members:
   :show-inheritance:

Vistas
~~~~~~

.. automodule:: apps.clientes.views
   :members:
   :undoc-members:
   :show-inheritance:

Aplicación de usuarios
----------------------

Modelos
~~~~~~~

.. automodule:: apps.users.models
   :members:
   :undoc-members:
   :show-inheritance:

Formularios
~~~~~~~~~~~

.. automodule:: apps.users.forms
   :members:
   :undoc-members:
   :show-inheritance:

Vistas
~~~~~~

.. automodule:: apps.users.views
   :members:
   :undoc-members:
   :show-inheritance:

Aplicación de cajas
-------------------

Permite abrir y aceptar cajas, registrar movimientos y operaciones de cambio,
anular operaciones y realizar el cierre con el conteo de los importes por moneda.

.. automodule:: apps.cajas.models
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: apps.cajas.forms
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: apps.cajas.services
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: apps.cajas.views
   :members:
   :undoc-members:
   :show-inheritance:

Facturación electrónica
-----------------------

Integra Factura Segura para solicitar la emisión de facturas electrónicas de
las transacciones pagadas y registrar su CDC y estado. Desde el historial de
transacciones se pueden consultar los documentos asociados y descargar el
KuDE en PDF o el XML, una vez aprobados por SIFEN. Los documentos cancelados
o inutilizados no están disponibles para descarga.

Modelos
~~~~~~~

.. automodule:: apps.facturacion.models
   :members:
   :undoc-members:
   :show-inheritance:

Servicios de integración
~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: apps.facturacion.services
   :members:
   :undoc-members:
   :show-inheritance:

Vistas y descarga de documentos
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: apps.facturacion.views
   :members:
   :undoc-members:
   :show-inheritance:

Simulación y gestión de transacciones
-------------------------------------

El conversor permite simular la compra o venta de divisas y calcular el importe
según la cotización vigente. Con un cliente activo, la operación puede guardarse
como pendiente o confirmarse con un medio de pago activo. Al confirmar, se
verifica la cotización, se procesa el pago mediante Stripe y se solicita la
factura electrónica. El historial permite consultar las operaciones y sus
documentos asociados, retomar pagos pendientes y cancelar operaciones pendientes.

Conversor y cálculo de cotizaciones
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: apps.dashboard.views
   :members:
   :undoc-members:
   :show-inheritance:

Modelos de transacciones
~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: apps.transacciones.models
   :members:
   :undoc-members:
   :show-inheritance:

Vistas e historial de transacciones
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: apps.transacciones.views
   :members:
   :undoc-members:
   :show-inheritance:

Reportes de transacciones y ganancias
-------------------------------------

Los reportes y el tablero están disponibles para usuarios con el rol
Analista Cambiario o Administrador.

Reporte de transacciones
~~~~~~~~~~~~~~~~~~~~~~~~

Muestra las operaciones del conversor y los cambios de caja en listados
separados. Se puede filtrar por rango de fechas, divisa, canal, tipo de
operación y estado. Para el conversor se usa la fecha de creación y para
los cambios de caja, la fecha del movimiento.

Reporte y tablero de ganancias
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

El reporte de ganancias muestra el detalle y los totales en guaraníes
(PYG). Para el conversor toma las transacciones pagadas por fecha de
finalización y excluye las reembolsadas. Para caja toma los cambios
vigentes por fecha del movimiento. El margen se calcula a partir de las
tasas base y aplicadas y la cantidad de divisa. En un cambio cruzado de
caja se suman los márgenes de compra y venta.

El tablero abre con el período comprendido entre el primer día del mes y
la fecha actual. Permite cambiar el rango, la divisa y el canal. Muestra
la ganancia total, la cantidad de operaciones con margen calculado y la
cantidad de operaciones sin datos de margen. El enlace al reporte de
detalle conserva los filtros.

El gráfico de línea muestra la ganancia diaria en PYG y se acompaña de
una tabla con los datos por día. Los días sin operaciones se representan
con cero. Una × marca los días con operaciones cuyo margen no pudo
calcularse. Las barras por divisa muestran el margen acumulado del
período seleccionado por divisa o par de divisas.

Grafana y datos de prueba del hito 8
------------------------------------

El botón **Ver en Grafana · Más reportes** abre el tablero **Ganancias**
en ``localhost:3002`` con el rango inicial de los últimos 60 días.
El tablero se incluye en
``grafana/dashboards/global_exchange_hito8.json`` y la configuración
de la fuente de datos, en
``grafana/provisioning/datasources/postgres.yml``. La fuente
**PostgreSQL Global Exchange** apunta a la base ``gblex`` en
``db:5432`` y utiliza la variable ``GF_DB_PASSWORD`` para la contraseña.

Los paneles muestran la ganancia total estimada por margen cambiario,
la evolución diaria de ganancias por divisa, las tasas de compra y
venta, el volumen diario de compras y ventas, la distribución de
operaciones por estado y divisa y el detalle de transacciones y ganancias.

El script ``app/scripts/seed_mas_atras.py`` genera transacciones de prueba
anteriores al registro más antiguo y facturas de prueba para las
operaciones pagadas. ``SEED_SALTO_DIAS`` controla el salto hacia atrás
(10 días como mínimo y por defecto), ``SEED_VENTANA_DIAS`` la amplitud
de la ventana (9 días por defecto) y ``SEED_CANTIDAD_TX`` la cantidad
de transacciones (40 por defecto).

Al ejecutarse, el script también recalcula y guarda ambas tasas en
transacciones existentes que tengan al menos una tasa faltante. Registra
la referencia, la divisa, las tasas y su origen en la salida. El origen
``TASA_ACTUAL_BD`` indica que se usó el último registro de tasa de la
divisa y ``PREDETERMINADA_FALLBACK`` indica que se usaron valores
predeterminados. Las cifras generadas sirven para probar los reportes.

Índices
-------

* :ref:`genindex`
* :ref:`modindex`
