from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import MagicMock, patch
import unittest

from herramientas.herramientas_panel.asociacion_web import (
    AsociacionWeb, DatosTransaccion, coincide_identidad, transaccion, resumir_comentario_web,
)


class BaseSimulada:
    def __init__(self, invitado=True, modo='pickup'):
        self.pedido = dict(OrderDocumentID=77, UUID='uuid', BusinessEntityID=10276,
                           UserClientID=0 if invitado else 12, StatusID=2, AddressDetailID=1,
                           ZoneID=1048, UserID=0, OrderDeliveryTypeID=2)
        self.guest = dict(OrderDocumentID=77, WebOrderUUID='UUID', SchemaVersion=2,
                          ContactName='Miner Canseco', ContactPhone='9811167943',
                          DeliveryMethod='pickup', CaptureMode=modo, InvoiceRequested=0,
                          ZoneID=1048, OperationalAddressDetailID=1) if invitado else None
        self.cuenta = dict(UserClientID=12, FullName='Miner Canseco', BusinessEntityID=0,
                           LinkStatus=0, WebContactPhone='9811167943')
        self.cliente = dict(BusinessEntityID=900, OfficialName='Miner Canseco',
                            CustomerTypeID=7, CayalCustomerTypeID=1)
        self.grupo = 7
        self.canales = []
        self.commands = []
        self.direcciones = []
        self.creados = []
        self.fiscal = None
        self.fallo_bitacora = False

    def fetchall(self, sql, params=()):
        if 'FROM dbo.engUser ' in sql:
            return [dict(UserGroupID=self.grupo, UserName='operador')]
        if 'FROM dbo.docDocumentOrderCayal WITH' in sql:
            return [deepcopy(self.pedido)]
        if 'FROM dbo.engWebGuestOrderData' in sql:
            return [deepcopy(self.guest)] if self.guest else []
        if 'FROM dbo.engUserClient WITH' in sql:
            return [deepcopy(self.cuenta)]
        if 'FROM dbo.engWebOrderFiscalData' in sql:
            return [deepcopy(self.fiscal)] if self.fiscal else []
        if 'FROM dbo.orgBusinessEntity E' in sql:
            return [deepcopy(self.cliente)] if self.cliente else []
        if 'FROM dbo.orgCommunicationChannel' in sql:
            return self.canales
        if 'FROM dbo.orgAddressDetail' in sql:
            return [dict(Street='Calle anterior', ExtNumber='18', City='Centro', ZipCode='24000')]
        raise AssertionError(sql)

    def fetchone(self, sql, params=()):
        if 'vwcboAnexo20v40_RegimenFiscal' in sql:
            return '601 - General de Ley Personas Morales'
        if 'OBJECT_ID' in sql:
            return 1 if self.fiscal else None
        raise AssertionError(sql)

    def command(self, sql, params=()):
        self.commands.append((sql, params))
        if 'UPDATE dbo.docDocumentOrderCayal SET BusinessEntityID' in sql:
            self.pedido['BusinessEntityID'] = params[0]
            if 'AddressDetailID=?' in sql:
                self.pedido['AddressDetailID'] = params[1]
        if 'SET CommentsOrder=?' in sql:
            self.pedido['CommentsOrder'] = params[0]
        if 'UPDATE dbo.engUserClient' in sql:
            self.cuenta['BusinessEntityID'] = params[0]
            self.cuenta['LinkStatus'] = 1
        if 'InsertarBitacoraCambiosClientes' in sql and self.fallo_bitacora:
            raise RuntimeError('Bitácora no disponible')

    def actualizar_direccion_cliente(self, parametros, cliente_id, user_id):
        self.direcciones.append(deepcopy(parametros))
        return 200 + len(self.direcciones)

    def crear_cliente(self, cliente, user_id, crear_direccion):
        self.creados.append(cliente)
        cliente.addresses_details[0]['AddressDetailID'] = 200
        self.cliente = dict(BusinessEntityID=900, OfficialName=cliente.official_name,
                            CustomerTypeID=2, CayalCustomerTypeID=1)
        return 900

    @contextmanager
    def transaccion(self, base):
        previo = deepcopy(self.__dict__)
        try:
            yield self
        except Exception:
            self.__dict__.clear()
            self.__dict__.update(previo)
            raise


class ReglasAsociacionTests(unittest.TestCase):
    def ejecutar(self, db, **kwargs):
        return AsociacionWeb(db, 5, db.transaccion).ejecutar(77, **kwargs)

    def test_invitado_temporal_no_cuenta_no_precios_no_cedis(self):
        db = BaseSimulada()
        resultado = self.ejecutar(db, cliente_id=900)
        self.assertEqual(resultado['tipo'], 'temporal invitado')
        self.assertEqual(db.pedido['BusinessEntityID'], 900)
        self.assertEqual(db.pedido['UserClientID'], 0)
        self.assertEqual(db.pedido['AddressDetailID'], 1)
        self.assertEqual(db.direcciones, [])
        sql = '\n'.join(c[0] for c in db.commands)
        self.assertNotIn('UPDATE dbo.engUserClient', sql)
        self.assertNotIn('UnitPrice', sql)
        self.assertNotIn('UPDATE orgAddress', sql)
        self.assertIn('CayalOrdersChangeLog', sql)
        self.assertIn('InsertarBitacoraCambiosClientes', sql)
        self.assertTrue(any('"lista": 2' in str(params) for _, params in db.commands))

    def test_snapshot_invitado_prevalece_sobre_cuenta_agregada_despues(self):
        db = BaseSimulada()
        db.pedido['UserClientID'] = 12
        self.ejecutar(db, cliente_id=900)
        self.assertEqual(db.cuenta['BusinessEntityID'], 0)

    def test_cuenta_sin_identidad_no_asocia(self):
        db = BaseSimulada(False)
        db.cliente['OfficialName'] = 'Otro cliente'
        with self.assertRaisesRegex(ValueError, 'No coincide'):
            self.ejecutar(db, cliente_id=900)
        self.assertEqual(db.pedido['BusinessEntityID'], 10276)

    def test_cuenta_vincula_por_correo_y_persiste(self):
        db = BaseSimulada(False)
        db.cliente['OfficialName'] = 'Otro nombre'
        db.cuenta['Email'] = 'MINER@example.com'
        db.canales = [dict(ChannelTypeID=1, ChannelValue='miner@example.com')]
        self.assertEqual(self.ejecutar(db, cliente_id=900)['tipo'], 'definitiva')
        self.assertEqual(db.cuenta['BusinessEntityID'], 900)
        self.assertEqual(db.cuenta['LinkStatus'], 1)

    def test_discrecional_solo_grupos_autorizados_y_audita(self):
        for grupo in (1, 5, 6, 15):
            db = BaseSimulada(False)
            db.grupo = grupo
            db.cliente['OfficialName'] = 'Sin coincidencia'
            self.assertEqual(self.ejecutar(db, cliente_id=900, discrecional=True)['tipo'], 'discrecional')
        for grupo in (0, 7, 20):
            db = BaseSimulada()
            db.grupo = grupo
            with self.assertRaisesRegex(ValueError, 'permiso'):
                self.ejecutar(db, cliente_id=900, discrecional=True)

    def test_no_asocia_cliente_eliminado(self):
        db = BaseSimulada()
        db.cliente = None
        with self.assertRaisesRegex(ValueError, 'eliminado'):
            self.ejecutar(db, cliente_id=900)

    def test_rollback_si_falla_bitacora_despues_del_alta(self):
        db = BaseSimulada()
        db.fallo_bitacora = True
        with self.assertRaisesRegex(RuntimeError, 'Bitácora'):
            self.ejecutar(db, nuevo=True)
        self.assertEqual(db.pedido['BusinessEntityID'], 10276)
        self.assertEqual(db.creados, [])
        self.assertEqual(db.commands, [])

    def test_v2_separa_calle_numero_fiscal_entrega_y_razon_social(self):
        db = BaseSimulada(modo='address')
        db.guest.update(Street='Avenida envío', ExtNumber='207', IntNumber='B',
                        Colony='La Ermita', PostalCode='24020', InvoiceRequested=1,
                        FiscalRFC='AAA010101AAA', FiscalName='EMPRESA SA', FiscalStreet='Calle fiscal',
                        FiscalExtNumber='18', FiscalIntNumber='2', FiscalColony='Centro',
                        FiscalPostalCode='24000', FiscalAddressResolutionStatus='resolved')
        self.ejecutar(db, nuevo=True)
        cliente = db.creados[0]
        fiscal = cliente.addresses_details[0]
        self.assertEqual(cliente.official_name, 'EMPRESA SA')
        self.assertEqual((fiscal['Street'], fiscal['ExtNumber']), ('Calle fiscal', '18'))
        self.assertEqual(fiscal['IntNumber'], '2')
        self.assertEqual(db.direcciones[0]['street'], 'Avenida envío')
        self.assertEqual(db.direcciones[0]['ext_number'], '207')
        self.assertEqual(db.direcciones[0]['address_name'], 'Dirección Entrega')
        self.assertEqual(db.pedido['AddressDetailID'], 201)
        self.assertEqual(db.guest['OperationalAddressDetailID'], 1)
        self.assertTrue(any(params == ('B', 201) for _, params in db.commands))

    def test_ubicacion_crea_direccion_con_coordenadas_sin_adoptar_cedis(self):
        db = BaseSimulada(modo='location')
        db.guest.update(Latitude=19.85, Longitude=-90.51, AccuracyMeters=8)
        self.ejecutar(db, nuevo=True)
        self.assertEqual(db.pedido['AddressDetailID'], 201)
        self.assertTrue(any('SET Latitude=?' in sql for sql, _ in db.commands))

    def test_fiscal_v1_no_inventa_domicilio_de_envio(self):
        db = BaseSimulada(modo='address')
        db.guest.update(SchemaVersion=1, InvoiceRequested=1)
        with self.assertRaisesRegex(ValueError, 'calle, número'):
            self.ejecutar(db, nuevo=True)
        self.assertEqual(db.creados, [])

    def test_cliente_nuevo_pickup_no_copia_direccion_cedis(self):
        db = BaseSimulada()
        self.ejecutar(db, nuevo=True)
        self.assertEqual(db.pedido['AddressDetailID'], 1)
        self.assertNotIn('Street', db.creados[0].addresses_details[0])

    def test_documentado_o_en_uso_no_se_modifica(self):
        for campo, valor in (('DestinationDocumentID', 55), ('StatusID', 10), ('UserID', 99)):
            db = BaseSimulada()
            db.grupo = 1
            db.pedido[campo] = valor
            with self.assertRaises(ValueError):
                self.ejecutar(db, cliente_id=900, discrecional=True)
            self.assertEqual(db.commands, [])

    def test_no_se_adivina_numero_de_address_text_y_v1_lee_datos_originales(self):
        db = BaseSimulada(modo='address')
        db.guest.update(SchemaVersion=1, OperationalAddressDetailID=18, AddressText='Calle anterior 18')
        direccion = AsociacionWeb._direccion(db, db.pedido, db.guest, True)
        self.assertEqual(direccion['Street'], 'Calle anterior')
        self.assertEqual(direccion['ExtNumber'], '18')

    def test_cuenta_nueva_toma_domicilio_fiscal_del_pedido_v2(self):
        db = BaseSimulada(False)
        db.fiscal = dict(WebOrderUUID='uuid', SchemaVersion=2, InvoiceRequested=1,
                          FiscalRFC='AAA010101AAA', FiscalName='RAZON SOCIAL SA',
                          FiscalRegime='601', FiscalUsoCFDI='G03', FiscalPostalCode='24000',
                          FiscalFormaPago='03', FiscalMetodoPago='PUE', FiscalStreet='Calle SAT',
                          FiscalExtNumber='20', FiscalColony='Centro', FiscalAddressResolutionStatus='resolved')
        self.ejecutar(db, nuevo=True)
        self.assertEqual(db.creados[0].official_name, 'RAZON SOCIAL SA')
        self.assertEqual(db.creados[0].addresses_details[0]['ExtNumber'], '20')
        self.assertEqual(db.cuenta['LinkStatus'], 1)

    def test_direccion_fiscal_pendiente_no_se_presenta_como_validada(self):
        db = BaseSimulada()
        db.guest.update(InvoiceRequested=1, FiscalStreet='Calle SAT', FiscalExtNumber='20',
                        FiscalColony='Centro', FiscalAddressResolutionStatus='needs_review')
        with self.assertRaisesRegex(ValueError, 'validación postal'):
            self.ejecutar(db, nuevo=True)
        self.assertEqual(db.creados, [])

    def test_no_factura_al_rfc_de_otro_cliente_aunque_coincida_nombre(self):
        db = BaseSimulada()
        db.guest.update(InvoiceRequested=1, FiscalRFC='AAA010101AAA')
        db.cliente['OfficialNumber'] = 'BBB010101BBB'
        with self.assertRaisesRegex(ValueError, 'RFC'):
            self.ejecutar(db, cliente_id=900)

    def test_discrecional_corrige_asociacion_sin_reasignar_cuenta_invitado(self):
        db = BaseSimulada()
        db.pedido['BusinessEntityID'] = 88
        db.grupo = 15
        self.ejecutar(db, cliente_id=900, discrecional=True)
        self.assertEqual(db.pedido['BusinessEntityID'], 900)
        self.assertEqual(db.cuenta['LinkStatus'], 0)
        self.assertTrue(any('"cliente_anterior": 88' in str(params) for _, params in db.commands))

    def test_asociacion_resume_notas_y_registra_ambos_comentarios(self):
        db = BaseSimulada()
        original = ('[PEDIDO TIENDA WEB] | Cliente web: MARISA ALEMÁN MACIAS | Teléfono: 9811570269 '
                    '| Entrega: delivery | Programado: 2026-12-17T11:00 | Pago: Tarjeta de crédito '
                    '| Dirección indicada: Calle Circuito Metropolitano, La Ermita, 24020 '
                    '| Ubicación provisional (gps): 19.858907, -90.518567 '
                    '| https://maps.google.com/?q=19.858907,-90.518567 '
                    '| Notas: Lo voy a firmar, porfavor traerlo como a la 1 pm .')
        db.pedido['CommentsOrder'] = original
        self.ejecutar(db, cliente_id=900)
        nuevo = '[PEDIDO TIENDA WEB] Lo voy a firmar, porfavor traerlo como a la 1 pm .'
        self.assertEqual(db.pedido['CommentsOrder'], nuevo)
        actualizaciones = [(sql, params) for sql, params in db.commands if 'SET CommentsOrder=?' in sql]
        self.assertEqual(len(actualizaciones), 1)
        sql, params = actualizaciones[0]
        import json
        detalle = json.loads(params[3])
        self.assertEqual(detalle['comentario_anterior'], original)
        self.assertEqual(detalle['comentario_nuevo'], nuevo)
        self.assertEqual(detalle['usuario'], 5)
        self.assertIn('VALUES (?, 30,', sql)

    def test_resumen_conserva_notas_con_separadores_y_sin_bloque_fiscal(self):
        original = ('[PEDIDO TIENDA WEB] | Cliente web: Miner | Notas: A | B\nOtra nota '
                    '| [FACTURACION WEB] RFC: AAA010101AAA; Correo fiscal: ejemplo@example.com')
        self.assertEqual(resumir_comentario_web(original), '[PEDIDO TIENDA WEB] A | B\nOtra nota')
        self.assertEqual(resumir_comentario_web('[PEDIDO TIENDA WEB] | Cliente web: Miner | Pago: Efectivo'),
                         '[PEDIDO TIENDA WEB]')

    def test_comentario_manual_o_ya_limpio_no_se_modifica(self):
        for comentario in (None, '', 'Entregar a las 13:00', '[PEDIDO TIENDA WEB] Ya asociado'):
            self.assertEqual(resumir_comentario_web(comentario), comentario)
        db = BaseSimulada()
        db.pedido['CommentsOrder'] = '[PEDIDO TIENDA WEB] Ya asociado'
        self.ejecutar(db, cliente_id=900)
        self.assertFalse(any('SET CommentsOrder=?' in sql for sql, _ in db.commands))

    def test_fallo_bitacora_comentario_revierte_asociacion_y_comentario(self):
        db = BaseSimulada()
        original = '[PEDIDO TIENDA WEB] | Cliente web: Miner | Notas: Entregar a las 13:00'
        db.pedido['CommentsOrder'] = original
        command = db.command
        def fallar(sql, params=()):
            command(sql, params)
            if 'SET CommentsOrder=?' in sql:
                raise RuntimeError('Error al registrar comentario')
        db.command = fallar
        with self.assertRaisesRegex(RuntimeError, 'registrar comentario'):
            self.ejecutar(db, cliente_id=900)
        self.assertEqual(db.pedido['CommentsOrder'], original)
        self.assertEqual(db.pedido['BusinessEntityID'], 10276)

    def test_rfc_generico_no_es_correlacion_y_telefono_internacional_si(self):
        self.assertFalse(coincide_identidad({'RFC': 'XAXX010101000'}, {'OfficialNumber': 'XAXX010101000'}, []))
        self.assertTrue(coincide_identidad({'WebContactPhone': '+52 981 116 7943'}, {},
                        [{'ChannelTypeID': 3, 'ChannelValue': '9811167943'}]))

    def test_conexion_real_hace_rollback_y_cierra_si_falla(self):
        base = MagicMock()
        base._BaseDatos__conexion_base_de_datos = 'conexion-para-prueba'
        conexion = MagicMock()
        conexion.cursor.return_value.description = None
        conexion.cursor.return_value.nextset.return_value = False
        with patch('herramientas.herramientas_panel.asociacion_web.pyodbc.connect', return_value=conexion):
            with self.assertRaisesRegex(ValueError, 'fallo'):
                with transaccion(base):
                    raise ValueError('fallo')
        conexion.rollback.assert_called_once()
        conexion.close.assert_called_once()
        conexion.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
