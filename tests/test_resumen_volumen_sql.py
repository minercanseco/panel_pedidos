"""Ejecuta las reglas del CTE con datos locales; SQL Server requiere validación aparte."""
import re
import sqlite3
import unittest
from pathlib import Path


class VolumenResumenSQLTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('''
            CREATE TABLE Base(OrderDocumentID, OrderTypeID, DeliveryPromise,
                              RelatedOrderID, Cancelado);
            CREATE TABLE docDocumentOrderCayal(OrderDocumentID, CancelledOn, StatusID, DeliveryPromise);
            CREATE TABLE docDocument(DocumentID, OrderDocumentID, CancelledOn);
            CREATE TABLE OrderInvoiceDocumentCayal(OrderDocumentID, DocumentID);
            CREATE TABLE docDocumentItem(DocumentID, DocumentItemID, DeletedOn);
            CREATE TABLE Captura(DocumentID, DocumentItemID, ProductID, ClaveUnidad,
                                 Quantity, CayalPiece, ItemProductionStatusModified, DeletedOn);
            CREATE TABLE Final(DocumentID, DocumentItemID, ProductID, ClaveUnidad,
                               Quantity, CayalPiece, ItemProductionStatusModified, DeletedOn);
            CREATE TABLE Venta(DocumentID, DocumentItemID, ProductID, ClaveUnidad,
                               Quantity, CayalPiece);
        ''')
        source = (Path(__file__).resolve().parents[1] / 'sql/sp_ResumenPanelPedidos.sql').read_text()
        ctes = source[source.index('    OrdenesVolumen AS'):source.index('    Resumen AS')].rstrip()
        ctes = ctes[:-1]  # quita la coma previa a Resumen
        ctes = ctes.replace('dbo.', '').replace('ISNULL(', 'IFNULL(')
        ctes = ctes.replace('kilos_producidos =', '').replace('piezas_producidas =', '')
        for function, table in (
            ('zvwBuscarPartidasPedidoCayal-DocumentID', 'Captura'),
            ('zvwBuscarPartidasFinalizadasPedidoCayal-DocumentID', 'Final'),
            ('zvwBuscarPartidasDocumentoCayal-DocumentID', 'Venta'),
        ):
            ctes = re.sub(r'CROSS APPLY \[' + re.escape(function) + r'\]\(([^)]+)\) I',
                          rf'JOIN {table} I ON I.DocumentID = \1', ctes)
        ctes = re.sub(r'CONVERT\(decimal\(18,6\), ([^\n]+?)\)(?= ELSE| END|\n|\),)',
                      r'CAST(\1 AS NUMERIC)', ctes)
        ctes = ctes.replace('CONVERT(decimal(18,6),0)', 'CAST(0 AS NUMERIC)')
        self.sql = 'WITH ' + ctes + ' SELECT * FROM Produccion'

    def order(self, oid=1, parent=0, cancelled=0, date='2026-12-12'):
        self.db.execute('INSERT INTO Base VALUES(?,?,?,?,?)',
                        (oid, 2 if parent else 1, date, parent, cancelled))
        self.db.execute('INSERT INTO docDocumentOrderCayal VALUES(?,?,?,?)',
                        (oid, 'cancelled' if cancelled else None, 10 if cancelled else 2, date))

    def item(self, table, oid=1, iid=1, qty=10, state=0, unit='KGM', pieces=0,
             deleted=None, product=1):
        self.db.execute(f'INSERT INTO {table} VALUES(?,?,?,?,?,?,?,?)',
                        (oid, iid, product, unit, qty, pieces, state, deleted))

    def document(self, did=100, oid=1, qty=7, cancelled=None):
        self.db.execute('INSERT INTO docDocument VALUES(?,?,?)', (did, oid, cancelled))
        self.db.execute('INSERT INTO OrderInvoiceDocumentCayal VALUES(?,?)', (oid, did))
        self.db.execute('INSERT INTO docDocumentItem VALUES(?,?,NULL)', (did, did))
        self.db.execute('INSERT INTO Venta VALUES(?,?,1,\'KGM\',?,0)', (did, did, qty))

    def total(self):
        return self.db.execute(self.sql, {'Fecha': '2026-12-12', 'FechaFin': '2026-12-13'}).fetchone()

    def test_partial_production_uses_current_and_finished_quantities(self):
        self.order()
        self.item('Captura', qty=10, state=4)
        self.item('Final', qty=8)
        self.item('Captura', iid=2, qty=3, state=2)
        self.item('Captura', iid=3, qty=99, state=3)
        self.item('Captura', iid=4, qty=99, deleted='deleted')
        self.item('Final', iid=0, qty=2)
        self.assertEqual((13, 0), self.total())

    def test_documents_replace_all_order_and_annex_quantities_without_duplicates(self):
        self.order()
        self.order(2, parent=1)
        self.item('Captura', qty=100)
        self.item('Captura', oid=2, qty=100)
        self.document(qty=7)
        self.document(did=101, qty=3)
        self.assertEqual((10, 0), self.total())

    def test_cancelled_documents_do_not_replace_current_order(self):
        self.order()
        self.item('Captura', qty=5)
        self.document(qty=99, cancelled='cancelled')
        self.assertEqual((5, 0), self.total())

    def test_cancelled_order_and_different_delivery_date_do_not_count(self):
        self.order(cancelled=1)
        self.document(qty=99)
        self.order(2, date='2026-12-13')
        self.item('Captura', oid=2, qty=99)
        self.assertEqual((0, 0), self.total())

    def test_units_and_shipping(self):
        self.order()
        self.item('Captura', qty=1.25, pieces=2)
        self.item('Captura', iid=2, unit='H87', qty=3)
        self.item('Captura', iid=3, product=5606, qty=99)
        self.assertEqual((1.25, 5), self.total())

    def test_deleted_document_items_do_not_count(self):
        self.order()
        self.document(qty=99)
        self.db.execute("UPDATE docDocumentItem SET DeletedOn = 'deleted'")
        self.assertEqual((0, 0), self.total())


if __name__ == '__main__':
    unittest.main()
