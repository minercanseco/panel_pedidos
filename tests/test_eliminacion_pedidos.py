import ast
import copy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1] / 'herramientas' / 'capturar_documento'


def clase_metodos(archivo, nombres, contexto=None):
    arbol = ast.parse((ROOT / archivo).read_text())
    clase = next(n for n in arbol.body if isinstance(n, ast.ClassDef))
    clase.body = [n for n in clase.body if isinstance(n, ast.FunctionDef) and n.name in nombres]
    contexto = dict(contexto or {})
    exec(compile(ast.Module(body=[clase], type_ignores=[]), archivo, 'exec'), contexto)
    return contexto[clase.name]


class EliminacionPedidosTest(unittest.TestCase):
    def captura(self, baja_nueva=True, estado=2):
        cls = clase_metodos('llamar_instancia_captura_pedido.py', {
            '_guardar_partidas', '_guardar_respaldos_partidas',
            '_guardar_bitacora_partidas', '_clave_eliminacion_captura',
            '_registrar_baja_en_etapa', '_baja_pendiente_en_etapa',
        }, {'copy': copy})
        c = cls()
        partida = dict(DocumentItemID=42, ProductID=10, uuid='u1', cantidad=1,
                       ProductName='Producto', ItemProductionStatusModified=3)
        c._documento = SimpleNamespace(items=[partida], items_extra=[dict(partida)])
        c._base_de_datos = Mock()
        c._base_de_datos.fetchall.return_value = [{'DocumentItemID': 42}] if baja_nueva else []
        c._obtener_estado_pedido = lambda _: estado
        c._user_id = 5
        c._utilerias = Mock()
        return c

    def guardar(self, captura):
        captura._guardar_partidas(100)
        captura._guardar_respaldos_partidas(100)
        captura._guardar_bitacora_partidas(100)

    def test_carga_filtra_bajas_en_abiertos_y_produccion(self):
        cls = clase_metodos('modelo_captura.py', {'buscar_partidas_documento'})
        for estado in (1, 2, 3):
            with self.subTest(estado=estado):
                m = cls()
                m.MODULO_PEDIDOS = 1687
                m.documento = SimpleNamespace(status_id=estado)
                m.base_de_datos = Mock()
                filas = [dict(DocumentItemID=1, ItemProductionStatusModified=0),
                         dict(DocumentItemID=2, ItemProductionStatusModified=3),
                         dict(DocumentItemID=3, DeletedOn='2026-12-24')]
                m.base_de_datos.fetchall.return_value = filas
                m.base_de_datos.buscar_partidas_pedidos_produccion_cayal.return_value = filas
                self.assertEqual(m.buscar_partidas_documento(1687, 100), filas[:1])
                if estado != 1:
                    self.assertFalse(m.base_de_datos.buscar_partidas_pedidos_produccion_cayal.call_args.kwargs['partidas_eliminadas'])

    def test_vista_rechaza_baja_sin_insertarla(self):
        cls = clase_metodos('controlador_captura.py', {'_agregar_partida_tabla'})
        c = cls()
        c._module_id = c.MODULO_PEDIDOS = 1687
        for partida in ({'ItemProductionStatusModified': 3}, {'DeletedOn': 'fecha'}):
            # No se necesitan tabla ni documento: retorna antes de usarlos.
            c._agregar_partida_tabla(partida, 42, 0)

    def test_nueva_baja_solo_se_registra_una_vez(self):
        c = self.captura()
        self.guardar(c)
        self.guardar(c)
        c._base_de_datos.fetchall.assert_called_once()
        c._base_de_datos.respaldar_partida_pedido_cayal.assert_called_once()
        c._base_de_datos.insertar_registro_bitacora_pedidos.assert_called_once()
        c._base_de_datos.insertar_partida_pedido_cayal.assert_not_called()
        sql = c._base_de_datos.fetchall.call_args.args[0]
        self.assertIn('AND DeletedOn IS NULL', sql)
        self.assertIn('AND ISNULL(ItemProductionStatusModified, 0) <> 3', sql)

    def test_baja_previa_no_genera_respaldo_ni_bitacora(self):
        c = self.captura(baja_nueva=False)
        self.guardar(c)
        c._base_de_datos.respaldar_partida_pedido_cayal.assert_not_called()
        c._base_de_datos.insertar_registro_bitacora_pedidos.assert_not_called()

    def test_reintento_tras_error_bitacora_no_repite_respaldo(self):
        c = self.captura()
        c._base_de_datos.insertar_registro_bitacora_pedidos.side_effect = [RuntimeError('conexion'), None]
        with self.assertRaises(RuntimeError):
            self.guardar(c)
        self.guardar(c)
        self.guardar(c)
        c._base_de_datos.respaldar_partida_pedido_cayal.assert_called_once()
        self.assertEqual(c._base_de_datos.insertar_registro_bitacora_pedidos.call_count, 2)

    def test_abierto_conserva_bitacora_sin_respaldo(self):
        c = self.captura(estado=1)
        self.guardar(c)
        c._base_de_datos.respaldar_partida_pedido_cayal.assert_not_called()
        c._base_de_datos.insertar_registro_bitacora_pedidos.assert_called_once()

    def test_baja_sin_guardar_no_crea_registros(self):
        c = self.captura()
        c._documento.items[0]['DocumentItemID'] = 0
        c._documento.items_extra[0]['DocumentItemID'] = 0
        self.guardar(c)
        c._base_de_datos.fetchall.assert_not_called()
        c._base_de_datos.respaldar_partida_pedido_cayal.assert_not_called()
        c._base_de_datos.insertar_registro_bitacora_pedidos.assert_not_called()

    def test_altas_y_ediciones_conservan_registros(self):
        for estado in (1, 2):
            with self.subTest(estado=estado):
                c = self.captura()
                c._documento.items[0]['ItemProductionStatusModified'] = estado
                c._documento.items_extra[0]['ItemProductionStatusModified'] = estado
                c._base_de_datos.insertar_partida_pedido_cayal.return_value = 42
                self.guardar(c)
                c._base_de_datos.insertar_partida_pedido_cayal.assert_called_once()
                c._base_de_datos.respaldar_partida_pedido_cayal.assert_called_once()
                c._base_de_datos.insertar_registro_bitacora_pedidos.assert_called_once()


if __name__ == '__main__':
    unittest.main()
