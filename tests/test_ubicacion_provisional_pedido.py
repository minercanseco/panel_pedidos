from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock, patch
import unittest

from herramientas.herramientas_panel import ubicacion_provisional_pedido as location
from herramientas.herramientas_panel.editar_caracteristicas_pedido import EditarCaracteristicasPedido


class ProvisionalOrderLocationTests(unittest.TestCase):
    def test_link_uses_marker_not_camera_and_web_compatible_columns(self):
        result = location.desde_enlace('https://www.google.com/maps/place/Test/@20,-89,12z/data=!3d19.85!4d-90.52')
        self.assertEqual(Decimal('19.85'), result['ProvisionalLatitude'])
        self.assertEqual(Decimal('-90.52'), result['ProvisionalLongitude'])
        self.assertIn('19.8500000', result['ProvisionalMapsUrl'])
        self.assertIsNone(result['ProvisionalAccuracyMeters'])
        self.assertEqual('manual', result['ProvisionalLocationSource'])
        self.assertIsInstance(result['ProvisionalLocationCapturedOn'], datetime)
        self.assertEqual(set(location.CAMPOS), set(result))

    def test_short_link_uses_existing_safe_resolver(self):
        with patch.object(location, 'extraer_ubicacion', return_value={'Latitude': Decimal('19.85'), 'Longitude': Decimal('-90.52')} ) as read:
            result = location.desde_enlace('https://maps.app.goo.gl/Test?g_st=ic')
        read.assert_called_once_with('https://maps.app.goo.gl/Test?g_st=ic')
        self.assertIn('-90.52', result['ProvisionalMapsUrl'])

    def test_invalid_link_or_viewport_never_produces_a_location(self):
        for value in ['https://evil.example/maps', 'https://www.google.com/maps/@20,-89,12z']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                location.desde_enlace(value)

    def test_empty_link_removes_all_provisional_fields(self):
        self.assertTrue(all(value is None for value in location.desde_enlace(' ').values()))

    def test_unchanged_location_is_not_rewritten_or_recaptured(self):
        self.assertEqual({}, location.para_guardar({'AddressDetailID':9}, None, 9, 1))

    def test_address_or_pickup_change_clears_old_point(self):
        original = {'AddressDetailID':9,'ProvisionalLatitude':19,'ProvisionalMapsUrl':'https://maps.app.goo.gl/Test'}
        for address, delivery in [(10,1),(9,2)]:
            values = location.para_guardar(original,None,address,delivery)
            self.assertEqual(dict.fromkeys(location.CAMPOS),values)

    def test_new_location_bound_to_address_and_home_delivery(self):
        pending = {'address_id':9,'values':location.desde_enlace('19.85,-90.52')}
        self.assertEqual(pending['values'],location.para_guardar({},pending,9,1))
        for address,delivery in [(10,1),(9,2)]:
            with self.assertRaises(ValueError): location.para_guardar({},pending,address,delivery)

    def test_combined_update_changes_order_only_with_parameters(self):
        form=object.__new__(EditarCaracteristicasPedido)
        form._base_de_datos=Mock()
        values={'AddressDetailID':9, **location.desde_enlace('19.85,-90.52')}
        form._actualizar_docdocument_order_cayal(123,values)
        sql,params=form._base_de_datos.command.call_args.args
        self.assertIn('UPDATE docDocumentOrderCayal',sql)
        self.assertIn('ProvisionalMapsUrl = ?',sql)
        self.assertNotIn('orgAddress',sql)
        self.assertEqual(123,params[-1])

    def test_related_order_changes_only_its_address_without_restarting_production(self):
        for tipo in (2, 3):
            with self.subTest(tipo=tipo):
                form = object.__new__(EditarCaracteristicasPedido)
                form.info_pedido = {'RelatedOrderID': 50, 'OrderTypeID': tipo,
                                    'OrderDeliveryTypeID': 1, 'AddressDetailID': 9}
                form._order_document_id = 123
                form._business_entity_id = 7
                form._consulta_direcciones = [{'AddressName': 'Nueva', 'AddressDetailID': 10}]
                form._ventanas = Mock()
                form._ventanas.obtener_input_componente.return_value = 'Nueva'
                form._base_de_datos = Mock()
                form._base_de_datos.fetchone.return_value = {'AddressDetailID': 10}
                form._ubicacion_original = {'AddressDetailID': 9, 'ProvisionalLatitude': 19}
                form._master = Mock()
                form._actualizar_bitacora = Mock()
                form._guardar_parametros_pedido()
                sql, args = form._base_de_datos.command.call_args.args
                self.assertEqual(1, form._base_de_datos.command.call_count)
                self.assertIn('AddressDetailID = ?', sql)
                self.assertNotIn('StatusID', sql)
                self.assertNotIn('ScheduleID', sql)
                self.assertNotIn('RelatedOrderID =', sql)
                self.assertEqual(10, args[0])
                self.assertEqual(123, args[-1])
                self.assertTrue(all(v is None for v in args[1:-1]))
                self.assertEqual(10, form._actualizar_bitacora.call_args.args[0]['AddressDetailID'])
                form._master.destroy.assert_called_once()

    def test_reader_loads_only_selected_order(self):
        db=Mock();db.fetchall.return_value=[{'AddressDetailID':9}]
        self.assertEqual({'AddressDetailID':9},location.cargar(db,123))
        self.assertEqual((123,),db.fetchall.call_args.args[1])

    def test_failed_accept_preserves_pending_point_and_keeps_window_open(self):
        form=object.__new__(EditarCaracteristicasPedido)
        form._order_document_id=123
        form._ventanas=Mock()
        form._ventanas.obtener_input_componente.return_value='Pedido'
        form._master=Mock()
        form._base_de_datos=Mock()
        form._base_de_datos.command.side_effect=RuntimeError('database unavailable')
        form._validar_inputs_formulario=Mock(return_value=True)
        form._procesar_seleccion_usuario=Mock()
        form.parametros_pedido={'AddressDetailID':9,'OrderDeliveryTypeID':1}
        form._ubicacion_original={'AddressDetailID':9}
        form._ubicacion_pendiente={'address_id':9,'values':location.desde_enlace('19.85,-90.52')}
        form._guardar_parametros_pedido()
        sql,args=form._base_de_datos.command.call_args.args
        self.assertIn('ProvisionalMapsUrl = ?',sql)
        self.assertIn(form._ubicacion_pendiente['values']['ProvisionalMapsUrl'],args)
        form._master.destroy.assert_not_called()
        self.assertIsNotNone(form._ubicacion_pendiente)

    def test_cancel_location_dialog_never_writes_or_changes_pending_value(self):
        from herramientas.herramientas_panel import editar_caracteristicas_pedido as module
        form=object.__new__(EditarCaracteristicasPedido)
        form._error_ubicacion=None
        form._ubicacion_original={'AddressDetailID':9}
        form._ubicacion_pendiente=None
        form._direccion_y_entrega_seleccionadas=Mock(return_value=(9,1))
        form._base_de_datos=Mock()
        form._ventanas=Mock()
        popup=form._ventanas.crear_popup_ttkbootstrap.return_value
        created=[]
        def button(*args,**kwargs):
            widget=Mock()
            created.append(kwargs)
            return widget
        form._master=Mock()
        form._master.wait_window.side_effect=lambda _: next(b['command'] for b in created if b.get('text')=='Cancelar')()
        with patch.object(module.ttk,'Frame'),patch.object(module.ttk,'Label'),patch.object(module.ttk,'Entry'),patch.object(module.ttk,'Button',side_effect=button):
            form._editar_ubicacion_provisional()
        popup.destroy.assert_called_once()
        self.assertIsNone(form._ubicacion_pendiente)
        form._base_de_datos.command.assert_not_called()
