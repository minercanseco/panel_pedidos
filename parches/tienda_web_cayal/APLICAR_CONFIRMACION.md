# Parche completo: catálogo V2, lote y estado de confirmación

Incluye y sustituye el parche anterior catalogo_interno_v2_cotizacion_lote.patch.
No aplicar ambos. El repositorio tienda_web_cayal no fue modificado: la sesión no
permite escribir allí. Se probó una copia con 74 pruebas correctas.

Desde tienda_web_cayal, ejecutar:

```sh
git apply --check /Users/minercansecomanuel/PycharmProjects/panel_pedidos/parches/tienda_web_cayal/catalogo_v2_confirmacion_con_estado.patch
git apply /Users/minercansecomanuel/PycharmProjects/panel_pedidos/parches/tienda_web_cayal/catalogo_v2_confirmacion_con_estado.patch
python -m unittest tests.test_checkout_submit_js tests.test_session_sync_js tests.test_checkout_steps tests.test_checkout_validation_js tests.test_internal_catalog_v2_batch tests.test_catalog_projection tests.test_private_projection_reader tests.test_phase3_integration_contract tests.test_product_taxes
```

La cotización usa V2 según cobertura; la confirmación de API interna usa un lector
ERP separado y una lectura en lote. El checkout web mantiene CartService(force_erp=True).

El estado visible comienza en la comprobación de sesión y continúa durante el POST.
Se bloquean doble clic y nuevos intentos de envío durante la espera. No hay reintentos
automáticos ni desbloqueo por timeout con resultado desconocido. Las validaciones
previas al envío permiten corregir y reintentar. Sigue vigente la idempotencia existente
para reintentos de red o solicitudes ajenas al botón.
