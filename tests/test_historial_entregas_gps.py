import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from herramientas.herramientas_panel.historial_entregas_gps import (
    consultar_historial_entregas, filtrar_historial, direccion_historial, HistorialEntregasGPS)


class HistorialEntregasTests(unittest.TestCase):
    def filas(self):
        return [dict(OrderDocumentID=1, AddressDetailID=10, Folio='PD001', Street='Calle 10',
                     ExtNumber='25', Region='Centro', ZipCode='24000', Total=100,
                     FechaEntrega=datetime(2026, 12, 5, 10), DeliveryLatitude=19.84,
                     DeliveryLongitude=-90.53, ComentariosPedido='Entregar en la puerta.'),
                dict(OrderDocumentID=2, AddressDetailID=20, Folio='PD002', Street='Calle 12',
                     Total=200, FechaEntrega=datetime(2026, 12, 6, 11), DeliveryLatitude=19.85,
                     DeliveryLongitude=-90.54, ComentariosPedido='Llamar al llegar.')]

    def test_consulta_cliente_del_pedido_sin_restringir_al_dia_ni_duplicar_por_salidas(self):
        db = Mock()
        db.fetchall.return_value = self.filas()
        self.assertEqual(len(consultar_historial_entregas(db, 123)), 2)
        sql, parametros = db.fetchall.call_args.args
        self.assertEqual(parametros, (123,))
        for texto in ('WHERE O.BusinessEntityID = (', 'OrderDocumentID = ?',
                      'O.DeliveredToClientDate IS NOT NULL', 'O.DeliveryLatitude BETWEEN',
                      'O.DeliveryLongitude BETWEEN', 'O.CommentsOrder ComentariosPedido', 'O.AddressDetailID'):
            self.assertIn(texto, sql)
        self.assertNotIn('DetailLiquitationOrdersCayal', sql)
        self.assertNotIn('GETDATE()', sql)

    def test_filtro_distingue_domicilios_y_busca_folio_y_direccion(self):
        filas = self.filas()
        self.assertEqual(filtrar_historial(filas, 10), [filas[0]])
        self.assertEqual(filtrar_historial(filas, 20), [filas[1]])
        self.assertEqual(filtrar_historial(filas), filas)
        self.assertEqual(filtrar_historial(filas, None, 'pd002'), [filas[1]])
        self.assertEqual(filtrar_historial(filas, None, 'Calle 10'), [filas[0]])
        self.assertEqual(filtrar_historial(filas, 10, 'PD002'), [])
        self.assertIn('Calle 10 #25, Centro, C.P. 24000', direccion_historial(filas[0]))

    def test_pedido_invalido_no_consulta(self):
        db = Mock()
        with self.assertRaises(ValueError):
            consultar_historial_entregas(db, 0)
        db.fetchall.assert_not_called()

    def ui(self):
        ui = object.__new__(HistorialEntregasGPS)
        ui.master, ui.db, ui.v = Mock(), Mock(), Mock()
        ui.usuario_id = 71
        ui.visibles = self.filas()
        ui.direccion, ui.mapa = Mock(), Mock()
        ui._escribir = Mock()
        tabla = Mock()
        tabla.selection.return_value = ('1',)
        ui.v.componentes_forma = {'tvw_pedidos': tabla}
        return ui

    def test_seleccion_muestra_comentarios_domicilio_y_mapa_del_pedido_correcto(self):
        ui = self.ui()
        ui.seleccionar()
        ui._escribir.assert_any_call('txt_comentarios', 'Llamar al llegar.')
        ui._escribir.assert_any_call('txt_direccion', 'Calle 12')
        ui.mapa.mostrar.assert_called_once_with(19.85, -90.54)
        ui.direccion.buscar.assert_called_once_with(19.85, -90.54, contexto=2)

    def test_respuesta_de_otro_pedido_o_coordenadas_no_sobrescribe_direccion(self):
        ui = self.ui()
        for dato in (dict(contexto=1, coordenadas_consulta=[19.84, -90.53]),
                     dict(contexto=2, coordenadas_consulta=[19.84, -90.53])):
            ui._mostrar_direccion(dato)
        ui._escribir.assert_not_called()
        ui._mostrar_direccion(dict(contexto=2, coordenadas_consulta=[19.85, -90.54], direccion='Calle 12'))
        self.assertTrue(ui._escribir.call_args.args[1].startswith('Calle 12'))

    def test_no_hay_seleccion_no_consulta_gps(self):
        ui = self.ui()
        ui.v.componentes_forma['tvw_pedidos'].selection.return_value = ()
        ui.seleccionar()
        ui.direccion.buscar.assert_not_called()



class CamposHistorialTests(unittest.TestCase):
    def test_columnas_usan_nombre_del_domicilio_fecha_captura_y_promesa(self):
        from herramientas.herramientas_panel.historial_entregas_gps import valores_pedido
        fila = dict(FechaPedido=datetime(2026, 12, 1, 17, 10), Folio='PD183345',
                    AddressName='DOMICILIO LERMA', Street='Calle 21',
                    Entrega=datetime(2026, 12, 2), HoraPromesa='09:30',
                    FechaEntrega=datetime(2026, 12, 2, 9, 45), EntregadoPor='REPARTIDOR',
                    CapturadoPor='CAPTURISTA', Total=2215.10)
        self.assertEqual(valores_pedido(fila), ('PD183345', 'DOMICILIO LERMA', '2026-12-01',
                                              '2026-12-02', '09:30', '09:45', 'REPARTIDOR', 'CAPTURISTA'))

    def test_consulta_repartidor_real_y_nombre_sin_duplicar_pedidos(self):
        from herramientas.herramientas_panel.historial_entregas_gps import SQL_HISTORIAL_ENTREGAS
        for texto in ('UD.UserID = O.DeliveredToClientBy', 'UC.UserID = O.CreatedBy',
                      'H.ScheduleID = O.ScheduleID', 'O.DeliveryPromise Entrega', 'NA.AddressName',
                      "COALESCE(UD.UserName, 'Sin registro') EntregadoPor",
                      'SELECT TOP (1) A.AddressName', 'A.AddressDetailID = O.AddressDetailID',
                      'A.BusinessEntityID = O.BusinessEntityID'):
            self.assertIn(texto, SQL_HISTORIAL_ENTREGAS)

    def test_busqueda_por_addressname_incluye_diferentes_domicilios(self):
        filas = [dict(AddressDetailID=1, AddressName='CASA'), dict(AddressDetailID=2, AddressName='NEGOCIO')]
        self.assertEqual(filtrar_historial(filas), filas)
        self.assertEqual(filtrar_historial(filas, busqueda='negocio'), [filas[1]])
