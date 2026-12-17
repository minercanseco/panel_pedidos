# Catálogo interno V2 y cotización en lote

El parche está preparado contra la copia actual de tienda_web_cayal y probado en una copia temporal.
Todavía no está aplicado al repositorio de la tienda.

Desde la raíz de tienda_web_cayal:

```sh
git apply --check /Users/minercansecomanuel/PycharmProjects/panel_pedidos/parches/tienda_web_cayal/catalogo_interno_v2_cotizacion_lote.patch
git apply /Users/minercansecomanuel/PycharmProjects/panel_pedidos/parches/tienda_web_cayal/catalogo_interno_v2_cotizacion_lote.patch
python -m unittest tests.test_internal_catalog_v2_batch tests.test_catalog_projection tests.test_private_projection_reader tests.test_phase3_integration_contract tests.test_product_taxes
```

Resultado previo: 61 pruebas correctas. Sin cambios SQL, de banderas ni de contratos HTTP.
V2 se utiliza según las banderas y cobertura ya implementadas. El fallback para clientes sin cobertura sigue siendo ERP.
La confirmación de pedidos por API interna fuerza ERP mediante un lector separado y una sola lectura por lote.
La confirmación del checkout web mantiene su validación ERP existente.
