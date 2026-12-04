# Reporte de QA — Sprint 6 (Hito 8): Global Exchange

## 1. Alcance de QA del Sprint 6
Validación funcional y de regresión del sistema **Global Exchange** en el cierre del **Sprint 6 (Hito 8)**, cubriendo:
- Flujo crítico de operaciones de compra/venta y manejo de transacciones (acreditación, cancelación y casos borde).
- Respaldo de operaciones de caja y descarga de comprobante no legal (`descargar_comprobante_cambio_no_legal`).
- Control de roles y permisos (Administrador, Cajero, Analista Cambiario, Cliente y selección de cliente activo).
- Rango de numeración y emisión electrónica (`facturacion`) frente a respuestas externas de Factura Segura.
- Coherencia de historias de usuario y asignación de tareas del Sprint 6 en JIRA.

## 2. Casos de Prueba y Resultados

| ID | Módulo / Escenario | Precondiciones | Resultado Esperado | Estado | Observaciones / Evidencia |
| :--- | :--- | :--- | :--- | :--- | :--- |
| QA-S6-01 | Descarga de comprobante no legal en cambio de caja | Cambio registrado en caja (vigente o anulado, p. ej. cambio `#45`) | Descarga `HTTP 200` de `.txt` con datos del cambio y leyenda de no validez fiscal | APROBADO | Verificado `GET /facturacion/comprobantes/cambio/45/no-legal/` -> `200` (777 bytes) y enlace visible en `cajas/detalle.html`. |
| QA-S6-02 | Control de acceso en descarga de comprobante no legal | Usuario autenticado (cajero de la caja, admin o cliente vinculado) | Permite acceso a usuarios autorizados y bloquea (`403`/`404`) a no autorizados | APROBADO | Validado con filtro de permisos por rol (`es_cajero`, `puede_administrar`, `cliente`). |
| QA-S6-03 | Actualización de rango y secuencia de facturación | Rangos ajustados a `(297, 305)` facturas y `(109, 115)` notas de crédito | Secuencia alineada en `297` / `109` y avance a `298` al emitir correlativo `0000297` | APROBADO | Correlativo `0000297` reservado (`pk=288`); secuencia actualizada a `298`. |
| QA-S6-04 | Emisión electrónica con RUC emisor en Factura Segura | Transacción pagada enviada a `calcular_de` / `generar_de` | Emisión legal si operador ESI está autorizado; manejo controlado si hay rechazo externo | OBSERVADO (EXTERNO) | Factura Segura devuelve `-80001` (`El operador ESI no tiene permiso para generar DE para el RUC 2595733`). Requiere habilitación del operador ESI para el RUC `2595733`. |
| QA-S6-05 | Cobro con Stripe por debajo del monto mínimo | Transacción en PYG con monto equivalente `< USD 0.50` | Rechazo limpio de cobro sin caer en `500` | APROBADO | Stripe reporta `amount_too_small` (`Amount must convert to at least 50 cents`) y el flujo continúa sin error interno de servidor. |
| QA-S6-06 | Límites numéricos en creación de transacción | Ingreso de monto dentro de precisión `numeric(14, 2)` (`< 10^12`) | Creación exitosa de `Transaccion` | OBSERVADO (DEFECTO) | Con valores `>= 10^12` en `POST /transacciones/crear/` se produce `DataError: numeric field overflow` (`precision 14, scale 2`, HTTP `500`). Debe validarse en formulario/modelo o ajustar precisión. |
| QA-S6-07 | Flujo de transacciones (acreditación y cancelación) y roles | Usuarios con roles `Administrador`, `Cajero`, `Analista Cambiario`, `Cliente` vía OIDC/Keycloak | Acreditación, cancelación y vistas restringidas según rol sin fugas de privilegios | APROBADO | Verificados flujos de historial, cancelación y sesiones de roles en logs. |
| QA-S6-08 | Reportes, tablero de ganancias, evolución de tasas y despliegue | Servicios `web` y base de datos operativos | Vistas de reportes, tablero y evolución de tasas responden `200` y `manage.py check` sin fallos | APROBADO | `System check identified no issues (0 silenced)` y `No migrations to apply`. |

## 3. Defectos y Hallazgos Pendientes
1. **DEF-S6-01 (Severidad Media)**: `NumericValueOutOfRange` (`HTTP 500`) en `POST /transacciones/crear/` cuando un monto supera el límite de `DecimalField(max_digits=14, decimal_places=2)` (`>= 10^12`). Se recomienda validación de rango en el formulario con mensaje amigable al usuario.
2. **EXT-S6-02 (Bloqueo Externo / Configuración)**: Error `-80001` de Factura Segura por falta de permiso del operador ESI sobre el RUC `2595733`.
3. **MEJ-S6-03 (Alcance / Continuidad)**: Evaluar extender el acceso a comprobante no legal también al historial de transacciones (`_tabla.html` / `historial.html`) para operaciones sin factura legal aprobada.

## 4. Revisión de JIRA y Asignación de Tareas (Sprint 6)
- Verificar en el tablero de Sprint 6 en JIRA que todas las historias de usuario del Hito 8 tengan criterios de aceptación completos, estado actualizado y responsable asignado.
- Confirmar que las tareas de comprobante no legal en caja, ajustes de secuencia/rangos, pruebas unitarias (`ejecutor_pruebas_sprint6.py`), documentación (`CHIA`, `QA`, informe final) y despliegue estén vinculadas al Sprint 6.

## 5. Dictamen de QA
**APROBADO CON OBSERVACIONES** para el cierre del Sprint 6: las funcionalidades del sprint y el respaldo de comprobante no legal en caja operan correctamente, quedando documentados el defecto de desbordamiento numérico ante montos `>= 10^12` y el permiso externo del operador ESI en Factura Segura.