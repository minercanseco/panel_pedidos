import ast
from pathlib import Path
import unittest
from unittest.mock import MagicMock

from herramientas.base_datos_precios_web import ComandosBaseDatos


class PreciosInvitadosWebTests(unittest.TestCase):
    def test_actualizacion_protege_las_tres_tablas_sin_depender_del_cliente_actual(self):
        bd = ComandosBaseDatos.__new__(ComandosBaseDatos)
        bd.command = MagicMock()
        bd.actualizar_precios_pedido(208764)
        sql, params = bd.command.call_args.args
        self.assertEqual(params, (208764,))
        guardia = sql.index('IF @StatusID < 4 AND NOT EXISTS')
        for tabla in ('docDocumentItemOrderCayal DT',
                      'docDocumentItemOrderCayalFinalProduction DT',
                      'docDocumentItemOrderCayalExtra DT'):
            self.assertGreater(sql.index(tabla), guardia)
        condicion = sql[guardia:sql.index('BEGIN', guardia)]
        self.assertIn('G.OrderDocumentID = @OrderDocumentID', condicion)
        self.assertNotIn('UserClientID', condicion)
        self.assertNotIn('BusinessEntityID', condicion)

    def test_timbrado_filtra_invitados_en_la_misma_escritura(self):
        source = Path('panel/herramientas_timbrado.py').read_text()
        tree = ast.parse(source)
        funcion = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == 'actualizar_precios_documento')
        fragmento = ast.get_source_segment(source, funcion)
        self.assertIn('WHERE G.OrderDocumentID = D.OrderDocumentID', fragmento)
        self.assertIn('AND NOT EXISTS', fragmento)

    def test_facturar_invitado_notifica_y_conserva_precios_aun_sin_relacion_en_cabecera(self):
        tree = ast.parse(Path('panel/herramientas_timbrado.py').read_text())
        funcion = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == 'actualizar_precios_documento')
        contexto = MagicMock()
        contexto._base_de_datos.fetchall.return_value = [{'OrderDocumentID': 208764}]
        namespace = {'self': contexto}
        exec(compile(ast.Module(body=[funcion], type_ignores=[]), '<facturar>', 'exec'), namespace)
        namespace['actualizar_precios_documento'](123, [208764])
        contexto._interfaz.ventanas.mostrar_mensaje.assert_called_once()
        aviso = contexto._interfaz.ventanas.mostrar_mensaje.call_args.kwargs
        self.assertIn('lista 2', aviso['mensaje'])
        self.assertIn('invitado', aviso['mensaje'])
        self.assertEqual(aviso['tipo'], 'info')
        contexto._base_de_datos.command.assert_not_called()
        contexto._base_de_datos.fetchone.assert_not_called()

    def test_modelo_utiliza_implementacion_protegida(self):
        self.assertIn('from herramientas.base_datos_precios_web import ComandosBaseDatos',
                      Path('panel/panel_pedidos_modelo.py').read_text())


if __name__ == '__main__':
    unittest.main()
