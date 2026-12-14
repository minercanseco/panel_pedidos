import unittest
from unittest.mock import MagicMock
from cayal.cliente import Cliente

from herramientas.herramientas_panel.asociar_pedido_web import AsociarPedidoWeb


class AsociarPedidoWebTests(unittest.TestCase):
    def setUp(self):
        self.ventana = AsociarPedidoWeb.__new__(AsociarPedidoWeb)
        self.ventana._base_de_datos = MagicMock()
        self.ventana._info_pedido = {'OrderDocumentID': 77}

    def test_obtiene_usuario_por_relacion_del_pedido(self):
        esperado = {
            'UserClientID': 12,
            'UUID': 'pedido-uuid',
            'AddressDetailID': 1,
            'FiscalZipCode': '24020',
        }
        self.ventana._base_de_datos.fetchall.side_effect = [[], [esperado]]

        resultado = self.ventana._obtener_info_usuario()

        self.assertEqual(resultado, esperado)
        sql, parametros = self.ventana._base_de_datos.fetchall.call_args.args
        self.assertIn('C.UserClientID = D.UserClientID', sql)
        self.assertIn('C.FirstOrderUUID = D.UUID', sql)
        self.assertIn('CROSS APPLY', sql)
        self.assertIn('U.FiscalZipCode', sql)
        self.assertEqual(parametros, (77,))

    def test_invitado_no_requiere_cuenta(self):
        self.ventana._base_de_datos.fetchall.return_value = [{
            'ContactName': 'Invitado', 'FullName': 'Invitado', 'CaptureMode': 'location',
            'AddressDetailID': 1, 'ContactPhone': '9811234567',
        }]
        info = self.ventana._obtener_info_usuario()
        self.assertTrue(info['EsInvitado'])
        direccion = self.ventana._obtener_info_direccion(info)
        self.assertEqual(direccion['AddressDetailID'], 0)
        self.assertEqual(direccion['Celular'], '9811234567')
        self.ventana._base_de_datos.buscar_detalle_de_direccion.assert_not_called()

    def test_crear_cliente_pickup_sin_copiar_domicilio_cedis(self):
        self.ventana._obtener_info_usuario = MagicMock(return_value={
            'EsInvitado': True, 'FullName': 'Miner canseco',
            'ContactPhone': '9811167943', 'ContactEmail': None,
            'CaptureMode': 'pickup', 'DeliveryMethod': 'pickup',
            'AddressDetailID': 1, 'ZoneID': 1048, 'UUID': 'pedido-uuid',
            'InvoiceRequested': 0,
        })
        self.ventana._base_de_datos.fetchone.side_effect = ['RECOLECCION', 0]
        cliente = Cliente()
        self.ventana._settear_valores_formulario_a_cliente(cliente)
        self.assertEqual(cliente.official_name, 'Miner canseco')
        self.assertEqual(cliente.phone, '9811167943')
        self.assertEqual(cliente.address_fiscal_detail_id, 0)
        self.assertEqual(cliente.address_fiscal_street, '')
        self.assertEqual(cliente.zone_id, 1048)
        self.assertEqual(cliente.official_number, 'XAXX010101000')
        self.assertEqual(cliente.receptor_uso_cfdi, 'S01')
        self.ventana._base_de_datos.buscar_detalle_de_direccion.assert_not_called()

    def test_asociar_invitado_conserva_cuenta_cero_y_direccion_compartida(self):
        self.ventana._info_pedido = {
            'OrderDocumentID': 208764, 'UUID': 'pedido-uuid', 'UserClientID': 0,
        }
        self.ventana._base_de_datos.fetchall.return_value = []
        self.ventana._asociar_informacion_y_pedido_cliente_existente(900)
        sql, parametros = self.ventana._base_de_datos.command.call_args.args
        self.assertEqual(parametros[:4], (900, 208764, 0, 'pedido-uuid'))
        self.assertIn('G.OperationalAddressDetailID = D.AddressDetailID', sql)
        self.assertIn("G.CaptureMode IN ('pickup', 'location')", sql)
        self.assertIn('IF ISNULL(@UserClientID, 0) > 0', sql)
        self.assertNotIn('SET BusinessEntityID = @BusinessEntityID,', sql)

    def test_direccion_cedis_se_busca_por_address_detail_id(self):
        self.ventana._base_de_datos.buscar_detalle_de_direccion.return_value = [
            {'AddressDetailID': 1, 'Street': 'AV. GUSTAVO DIAZ ORDAZ'}
        ]

        resultado = self.ventana._obtener_info_direccion({
            'AddressDetailID': 1,
            'UUID': 'pedido-uuid',
        })

        self.assertEqual(resultado['AddressDetailID'], 1)
        self.ventana._base_de_datos.buscar_detalle_de_direccion.assert_called_once_with(
            address_detail_id=1,
            uuid=None,
        )

    def test_asociacion_se_limita_a_pedido_y_usuario(self):
        self.ventana._info_pedido = {
            'OrderDocumentID': 77,
            'UserClientID': 12,
            'UUID': 'pedido-uuid',
        }
        self.ventana._base_de_datos.fetchall.return_value = [{
            'CustomerTypeID': 2,
            'CayalCustomerTypeID': 1,
        }]

        self.ventana._asociar_informacion_y_pedido_cliente_existente(900)

        sql, parametros = self.ventana._base_de_datos.command.call_args.args
        self.assertIn('OrderDocumentID = @OrderDocumentID', sql)
        self.assertIn('UserClientID = @UserClientID', sql)
        self.assertIn('UserClientID IS NULL OR UserClientID = 0', sql)
        self.assertIn('LinkStatus = 1', sql)
        self.assertIn('LinkedOn = COALESCE(LinkedOn, SYSDATETIME())', sql)
        self.assertEqual(parametros, (900, 77, 12, 'pedido-uuid', 0, 2))


if __name__ == '__main__':
    unittest.main()
