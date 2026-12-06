import unittest
from unittest.mock import Mock, patch
from herramientas.herramientas_panel.asociar_ubicacion_direccion import (
    asociar_ubicacion_direccion, eliminar_ubicacion_direccion, validar_asociacion)
from herramientas.herramientas_panel.evaluacion_entregas_gps import etiquetas_entrega
from herramientas.herramientas_panel.historial_entregas_gps import HistorialEntregasGPS


def fila(**cambios):
    f = dict(OrderDocumentID=123, AddressDetailID=45, DeliveredToClientDate='2026-12-06 10:00:00',
             DeliveryPromise='2026-12-06', HoraProgramada='11:00:00', DeliveryLatitude=19.84,
             DeliveryLongitude=-90.53, DeliveryAccuracyMeters=10,
             AddressLatitude=19.80, AddressLongitude=-90.53, AddressAccuracyMeters=15)
    f.update(cambios)
    return f


class UbicacionHistorialTests(unittest.TestCase):
    def test_colores_priorizan_cedis_distinta_y_horario(self):
        self.assertEqual(etiquetas_entrega(fila()), ('distinta',))
        self.assertEqual(etiquetas_entrega(fila(CedisLatitude=19.84, CedisLongitude=-90.53,
                                              CedisRadiusMeters=100)), ('cedis',))
        self.assertEqual(etiquetas_entrega(fila(AddressLatitude=19.84)), ('puntual',))
        self.assertEqual(etiquetas_entrega(fila(AddressLatitude=19.84, HoraProgramada='09:00:00')), ('tarde',))
        self.assertEqual(etiquetas_entrega(fila(AddressLatitude=None, HoraProgramada=None)), ('sin_verificar',))

    def test_bloquea_cedis_coincidente_precision_y_direccion_invalida(self):
        for cambios in [dict(CedisLatitude=19.84, CedisLongitude=-90.53, CedisRadiusMeters=100),
                        dict(AddressLatitude=19.84), dict(DeliveryAccuracyMeters=201),
                        dict(AddressDetailID=0), dict(DeliveredToClientDate=None)]:
            with self.subTest(cambios=cambios), self.assertRaises(ValueError):
                validar_asociacion(fila(**cambios))

    def test_asociar_y_eliminar_confirman_direccion_y_bitacora_atomica(self):
        for funcion in (asociar_ubicacion_direccion, eliminar_ubicacion_direccion):
            db = Mock(); db.fetchall.return_value = [dict(AddressDetailID=45, AsociacionConfirmada=1)]
            funcion(db, fila(), 71)
            sql, params = db.fetchall.call_args.args
            self.assertEqual(sql.count('?'), len(params))
            self.assertIn('UPDLOCK, HOLDLOCK', sql)
            self.assertIn('A.BusinessEntityID = @CustomerID', sql)
            self.assertIn('ROLLBACK TRANSACTION', sql)
            self.assertLess(sql.index('EXEC dbo.InsertarBitacoraCambiosClientes'), sql.index('COMMIT TRANSACTION'))
            if funcion == eliminar_ubicacion_direccion:
                self.assertIn('@incidencia_id = 46', sql)
                self.assertIn('D.AccuracyMeters = @Precision', sql)
                self.assertIn('Latitude = NULL, Longitude = NULL, AccuracyMeters = NULL', sql)
                self.assertNotIn('UPDATE dbo.docDocumentOrderCayal', sql)

    def test_no_confirma_actualizacion_si_falla_confirmacion(self):
        db = Mock(); db.fetchall.return_value = []
        for funcion in (asociar_ubicacion_direccion, eliminar_ubicacion_direccion):
            with self.assertRaises(ValueError):
                funcion(db, fila(), 71)

    def test_cancelacion_no_escribe_ni_recarga(self):
        ui = object.__new__(HistorialEntregasGPS)
        ui.master, ui.db, ui.v, ui.usuario_id = Mock(), Mock(), Mock(), 71
        ui._seleccionada = Mock(return_value=fila()); ui.actualizar = Mock()
        for respuesta in (False, None):
            with patch('herramientas.herramientas_panel.historial_entregas_gps.messagebox.askyesno', return_value=respuesta):
                ui.asociar_ubicacion(); ui.eliminar_ubicacion()
        ui.db.fetchall.assert_not_called(); ui.actualizar.assert_not_called()

    def test_recarga_solo_tras_escritura_exitosa(self):
        ui = object.__new__(HistorialEntregasGPS)
        ui.master, ui.db, ui.v, ui.usuario_id = Mock(), Mock(), Mock(), 71
        ui._seleccionada = Mock(return_value=fila()); ui.actualizar = Mock()
        with patch('herramientas.herramientas_panel.historial_entregas_gps.messagebox.askyesno', return_value=True), patch(
                'herramientas.herramientas_panel.historial_entregas_gps.eliminar_ubicacion_direccion', side_effect=ValueError('Cambió')):
            ui.eliminar_ubicacion()
        ui.actualizar.assert_not_called()
        with patch('herramientas.herramientas_panel.historial_entregas_gps.messagebox.askyesno', return_value=True), patch(
                'herramientas.herramientas_panel.historial_entregas_gps.eliminar_ubicacion_direccion') as guardar:
            ui.eliminar_ubicacion()
        guardar.assert_called_once_with(ui.db, ui._seleccionada.return_value, 71)
        ui.actualizar.assert_called_once()
