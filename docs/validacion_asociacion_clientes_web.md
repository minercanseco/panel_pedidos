# Asociación de clientes web

Revisión del Panel de Pedidos y del código local de Tienda Web Cayal.

| Regla | Situación anterior | Implementación |
|---|---|---|
| Invitado temporal | No actualizaba cuenta si UserClientID=0 | El snapshot de invitado manda incluso si después cambia UserClientID; la cuenta no se modifica. |
| Lista 2 | Protección de precios en ticket/timbrado y Cayal | Se conserva; la asociación no recalcula precios ni aplica la lista del cliente. La bitácora indica lista 2. |
| Alta de cliente | No separaba fiscal y entrega; varias conexiones | Alta con las funciones ERP de Cayal y una conexión transaccional. |
| Fiscal y entrega | Calle/número de envío mezclados en AddressText; sin fiscal independiente | Consume Street/ExtNumber/IntNumber y FiscalStreet/FiscalExtNumber/FiscalIntNumber de versión 2. Crea fiscal principal y Dirección Entrega; vincula el pedido a esta última. |
| Ubicación | Protegía CEDIS pero no creaba domicilio con coordenadas | Crea Dirección Entrega propia con coordenadas; mantiene datos provisionales originales. |
| Recolección | Debía evitar apropiarse de CEDIS | Conserva dirección operativa 1 y no copia domicilio/teléfonos de CEDIS al cliente nuevo. |
| Cuenta definitiva | Sin comprobación de identidad | Exige coincidencia de nombre normalizado, teléfono de 10 dígitos, correo o RFC no genérico. Persiste la cuenta correcta. |
| Excepción | Sin acción explícita | Acción Asociar discrecional, con ID y confirmación; grupos 1,5,6,15. Permiso se consulta otra vez en la transacción. |
| Clientes borrados | Filtro existente | Se mantiene búsqueda con DeletedOn IS NULL y se valida de nuevo al guardar. |
| Auditoría | No registraba la asociación | Historial de pedido y bitácora de cliente, más alta de cliente/dirección. Guarda tipo, operador, cliente anterior/nuevo, pedido, dirección y cuenta. |
| Atomicidad | Cliente, pedido y cuenta podían quedar parcialmente guardados | Misma conexión para alta ERP, direcciones, cuenta, pedido y bitácoras; rollback completo ante error. |

## Cambios de la tienda revisados

`GuestOrderRepository.data_v2()` agrega campos de entrega separados y SchemaVersion=2.
La migración `029_domicilio_fiscal_esquema_v2.sql` agrega los campos fiscales y la tabla
`engWebOrderFiscalData`. El writer v2 depende de `fiscal_address_capture_enabled`.
Leer el código no verifica que esa bandera esté activa ni que la migración ya se ejecutó en producción.

El panel admite invitados v1 y v2. Para entrega manual v1 intenta recuperar calle/número de la
dirección original cuya UUID corresponde al pedido; nunca separa números mediante heurísticas.
No completa retrospectivamente snapshots ni les cambia UUID, domicilio, hash o datos fiscales.

## Límites y verificaciones de despliegue

- Si un pedido antiguo pide factura pero no incluye domicilio fiscal independiente, el alta se detiene con un mensaje; no se inventa calle/número ni se copia la entrega como fiscal.
- Un domicilio fiscal v2 `needs_review` requiere validación postal antes del alta.
- Si hay factura solicitada, el RFC del cliente ERP existente debe coincidir con el receptor. No se cambian los datos fiscales de un cliente existente para que coincidan con una identidad declarada distinta.
- La excepción discrecional omite correlación de identidad y permite corregir una asociación previa. Conserva lista 2 de invitado, auditoría, cliente activo y los bloqueos de pedido cancelado, documentado o en uso.
- Para documentos combinados con invitados continúa la regla existente de conservar los precios de los pedidos de origen.
- Se reutiliza ChangeTypeID=54 del historial (cambio de cliente), con texto explícito ASOCIACIÓN DE PEDIDO WEB. La bitácora de clientes recibe incidencia 47 para asociación, 28 para dirección y 1 para alta. Se sigue el contrato existente de InsertarBitacoraCambiosClientes; la disponibilidad del procedimiento y sus restricciones debe comprobarse en la base de producción.
- No se modificaron ni se publicaron el paquete externo Cayal ni la tienda web en esta revisión.
- Pruebas automatizadas con base simulada y comprobación de compilación. Pendiente prueba funcional con SQL Server/ERP real; no se ejecutaron asociaciones ni altas sobre datos productivos.
