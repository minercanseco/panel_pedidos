import sqlite3
import unittest
from unittest.mock import MagicMock

from herramientas.herramientas_compartidas.cancelar_pedido import CancelarPedido


class CancelarPedidoTests(unittest.TestCase):
    def test_carga_cabecera_sin_direccion_ni_cliente_y_motivo_inactivo(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute("ATTACH DATABASE ':memory:' AS dbo")
        db.create_function('CONCAT', 2, lambda a, b: str(a or '') + str(b or ''))
        db.executescript('''
            CREATE TABLE dbo.docDocumentOrderCayal (
                OrderDocumentID INT, CreatedOn TEXT, UserID INT, CancelledOn TEXT,
                CancelledComment TEXT, CancelledReasonID INT,
                FolioPrefix TEXT, Folio INT, BusinessEntityID INT);
            CREATE TABLE dbo.orgBusinessEntity (BusinessEntityID INT, OfficialName TEXT);
            CREATE TABLE dbo.OrderCancelReasons (ID INT, Value TEXT, Status INT);
            INSERT INTO dbo.docDocumentOrderCayal VALUES
                (209020, '2026-12-14', 0, '2026-12-14', 'Cancelación previa', 3, 'PD', 187186, 99);
            INSERT INTO dbo.OrderCancelReasons VALUES (3, 'Solicitud cliente', 1);
        ''')
        db.row_factory = sqlite3.Row
        ventana = CancelarPedido.__new__(CancelarPedido)
        ventana._order_document_id = 209020
        ventana._base_de_datos = MagicMock()
        ventana._base_de_datos.fetchall.side_effect = lambda sql, params: [dict(r) for r in db.execute(sql, params)]
        ventana._buscar_info_pedido()
        self.assertEqual(ventana._info_pedido['DocFolio'], 'PD187186')
        self.assertEqual(ventana._info_pedido['OfficialName'], 'Cliente no definido')
        self.assertEqual(ventana._info_pedido['CancelledReason'], 'Solicitud cliente')
        self.assertTrue(ventana._pedido_esta_cancelado())
        ventana._base_de_datos.buscar_info_documento_pedido_cayal.assert_not_called()


if __name__ == '__main__':
    unittest.main()
