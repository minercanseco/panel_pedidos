"""Reglas y escritura atómica de asociaciones de pedidos web."""
from contextlib import contextmanager
import json
import re
import unicodedata

import pyodbc
from cayal.cliente import Cliente
from cayal.comandos_base_datos import ComandosBaseDatos

GRUPOS_DISCRECIONALES = frozenset({1, 5, 6, 15})


def normalizar(valor):
    texto = unicodedata.normalize('NFKD', str(valor or '').strip().casefold())
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).split())


def resumir_comentario_web(comentario):
    """Retira la cabecera técnica generada por la tienda y conserva las notas."""
    if not isinstance(comentario, str):
        return comentario
    marca = '[PEDIDO TIENDA WEB]'
    texto = comentario.strip()
    if not re.match(r'^\[PEDIDO TIENDA WEB\]\s*\|\s*Cliente web:', texto):
        return comentario
    notas = re.search(r'\|\s*Notas:\s*', texto)
    contenido = texto[notas.end():] if notas else ''
    # El writer de la tienda agrega el bloque fiscal después de las notas.
    contenido = re.split(r'\s+\|\s+\[FACTURACION WEB\]\s+RFC:', contenido, maxsplit=1)[0].strip()
    return marca + (' ' + contenido if contenido else '')


def coincide_identidad(origen, cliente, canales):
    nombres = {normalizar(origen.get(k)) for k in ('FullName', 'FiscalName')}
    nombres.discard('')
    if nombres.intersection({normalizar(cliente.get('OfficialName')), normalizar(cliente.get('CommercialName'))}):
        return True
    correos = {normalizar(origen.get(k)) for k in ('Email', 'ContactEmail', 'FiscalEmail')}
    correos.discard('')
    telefonos = {re.sub(r'\D', '', str(origen.get(k) or ''))[-10:]
                 for k in ('ContactPhone', 'WebContactPhone', 'Telefono', 'Celular')}
    telefonos = {t for t in telefonos if len(t) == 10}
    for canal in canales:
        if canal['ChannelTypeID'] == 1 and normalizar(canal.get('ChannelValue')) in correos:
            return True
        if canal['ChannelTypeID'] in (2, 3):
            telefono = re.sub(r'\D', '', str(canal.get('ChannelValue') or ''))[-10:]
            if telefono in telefonos:
                return True
    rfc = normalizar(origen.get('RFC') or origen.get('FiscalRFC'))
    return bool(rfc and rfc not in ('xaxx010101000', 'xexx010101000')
                and rfc == normalizar(cliente.get('OfficialNumber')))


class DatosTransaccion(ComandosBaseDatos):
    """Reutiliza las altas ERP de cayal sobre una única conexión sin autocommit."""
    def __init__(self, conexion):
        self.conexion = conexion

    def fetchall(self, sql, params=()):
        cursor = self.conexion.cursor()
        try:
            cursor.execute(sql, params)
            while cursor.description is None:
                if not cursor.nextset():
                    return []
            columnas = [c[0] for c in cursor.description]
            filas = [dict(zip(columnas, row)) for row in cursor.fetchall()]
            # Consumir también errores diferidos de SQL Server.
            while cursor.nextset():
                pass
            return filas
        finally:
            cursor.close()

    def fetchone(self, sql, params=()):
        filas = self.fetchall(sql, params)
        return next(iter(filas[0].values())) if filas else None

    def command(self, sql, params=()):
        cursor = self.conexion.cursor()
        try:
            cursor.execute(sql + '\n;SELECT SCOPE_IDENTITY() AS __identity;', params)
            identidad = None
            while True:
                if cursor.description and cursor.description[0][0] == '__identity':
                    fila = cursor.fetchone()
                    identidad = int(fila[0]) if fila and fila[0] is not None else None
                if not cursor.nextset():
                    break
            return identidad
        finally:
            cursor.close()


@contextmanager
def transaccion(base):
    # BaseDatos no expone una conexión pública. Mantener este acceso encapsulado
    # hasta que cayal ofrezca un contexto transaccional compartido.
    cadena = getattr(base, '_BaseDatos__conexion_base_de_datos', None)
    if not isinstance(cadena, str) or not cadena:
        raise ValueError('No se pudo abrir la transacción de asociación.')
    conexion = pyodbc.connect(cadena, autocommit=False)
    try:
        datos = DatosTransaccion(conexion)
        datos.command('SET XACT_ABORT ON;')
        yield datos
        conexion.commit()
    except Exception:
        conexion.rollback()
        raise
    finally:
        conexion.close()


class AsociacionWeb:
    def __init__(self, base, user_id, transaccion_factory=transaccion):
        self.base = base
        self.user_id = int(user_id)
        self.transaccion_factory = transaccion_factory

    def ejecutar(self, order_id, cliente_id=None, nuevo=False, discrecional=False):
        with self.transaccion_factory(self.base) as db:
            usuarios = db.fetchall('SELECT UserGroupID, UserName FROM dbo.engUser '
                                   'WHERE UserID=? AND DeletedOn IS NULL', (self.user_id,))
            if not usuarios:
                raise ValueError('El usuario operador no está activo.')
            usuario = usuarios[0]
            if discrecional and usuario['UserGroupID'] not in GRUPOS_DISCRECIONALES:
                raise ValueError('No tiene permiso para una asociación discrecional.')
            filas = db.fetchall('SELECT * FROM dbo.docDocumentOrderCayal WITH (UPDLOCK, HOLDLOCK) '
                                'WHERE OrderDocumentID=?', (order_id,))
            if not filas:
                raise ValueError('No se encontró el pedido.')
            pedido = filas[0]
            if (pedido.get('CancelledOn') or int(pedido.get('StatusID') or 0) not in (1, 2, 3)
                    or pedido.get('DestinationDocumentID')):
                raise ValueError('Sólo puede asociar pedidos vigentes que aún no tienen documento.')
            if pedido.get('UserID') not in (None, 0, self.user_id):
                raise ValueError('El pedido está en uso por otro usuario.')
            if pedido['BusinessEntityID'] != 10276 and not discrecional:
                raise ValueError('El pedido ya fue asociado. Actualice el panel.')

            origen, invitado = self._origen(db, pedido)
            if not origen:
                raise ValueError('No se encontraron datos originales de invitado o cuenta web.')
            direccion = self._direccion(db, pedido, origen, invitado)
            origen = dict(origen, Telefono=direccion.get('Telefono'), Celular=direccion.get('Celular'))
            cliente_anterior = pedido['BusinessEntityID']
            cuenta_anterior = None
            if not invitado:
                cuenta_anterior = dict(origen)
                if (origen.get('LinkStatus') == 1 and origen.get('BusinessEntityID') != cliente_id
                        and not discrecional):
                    raise ValueError('La cuenta web ya está vinculada a otro cliente.')

            if nuevo:
                cliente_id, entrega_id = self._crear_cliente(db, origen, direccion, invitado, usuario)
            else:
                if not cliente_id or int(cliente_id) == 10276:
                    raise ValueError('Seleccione un cliente válido.')
                entrega_id = None
            clientes = db.fetchall('''
                SELECT E.BusinessEntityID, E.OfficialName, E.CommercialName,
                       M.OfficialNumber, C.CustomerTypeID, I.CayalCustomerTypeID
                FROM dbo.orgBusinessEntity E WITH (UPDLOCK, HOLDLOCK)
                INNER JOIN dbo.orgCustomer C ON C.BusinessEntityID=E.BusinessEntityID
                LEFT JOIN dbo.orgBusinessEntityMainInfo M ON M.BusinessEntityID=E.BusinessEntityID
                OUTER APPLY dbo.[zvwBuscarInfoCliente-BusinessEntityID](E.BusinessEntityID) I
                WHERE E.BusinessEntityID=? AND E.DeletedOn IS NULL
            ''', (cliente_id,))
            if not clientes:
                raise ValueError('El cliente no existe, está eliminado o no tiene registro de cliente ERP.')
            cliente = clientes[0]
            if (not nuevo and origen.get('InvoiceRequested')
                    and normalizar(origen.get('RFC')) != normalizar(cliente.get('OfficialNumber'))):
                raise ValueError('El RFC del cliente ERP no coincide con el receptor fiscal del pedido. '
                                 'Seleccione el receptor correcto o cree el cliente con sus datos fiscales.')
            if not nuevo and not discrecional:
                canales = db.fetchall('SELECT ChannelTypeID, ChannelValue FROM dbo.orgCommunicationChannel '
                                      'WHERE BusinessEntityID=? AND DeletedOn IS NULL', (cliente_id,))
                if not coincide_identidad(origen, cliente, canales):
                    raise ValueError('No coincide nombre, teléfono, correo ni RFC con el cliente seleccionado. '
                                     'Se requiere una asociación discrecional autorizada.')

            # Para un cliente existente se conserva la dirección propia del pedido;
            # nunca se cambia el dueño de CEDIS ni una dirección maestra ajena.
            if not nuevo and invitado and origen.get('CaptureMode') == 'address':
                entrega_id = self._crear_entrega(db, cliente_id, direccion, origen, usuario)
            if not nuevo and invitado and origen.get('CaptureMode') == 'location':
                entrega_id = self._crear_entrega(db, cliente_id, direccion, origen, usuario)
            if entrega_id:
                db.command('UPDATE dbo.docDocumentOrderCayal SET BusinessEntityID=?, AddressDetailID=? '
                           'WHERE OrderDocumentID=?', (cliente_id, entrega_id, order_id))
            else:
                db.command('UPDATE dbo.docDocumentOrderCayal SET BusinessEntityID=? WHERE OrderDocumentID=?',
                           (cliente_id, order_id))
            # El registro inmutable de invitado tiene prioridad incluso si se alteró UserClientID.
            if not invitado:
                db.command('''
                    UPDATE dbo.engUserClient SET BusinessEntityID=?, LinkStatus=1,
                        LinkedOn=COALESCE(LinkedOn, SYSDATETIME()), CustomerTypeID=?, Invoice=?
                    WHERE UserClientID=?;
                    IF @@ROWCOUNT <> 1 THROW 51001, 'No se pudo vincular la cuenta web.', 1;
                    UPDATE dbo.docDocumentOrderCayal SET UserClientID=? WHERE OrderDocumentID=?;
                ''', (cliente_id, cliente['CustomerTypeID'],
                      0 if cliente['CayalCustomerTypeID'] == 1 else 1,
                      origen['UserClientID'], origen['UserClientID'], order_id))
            tipo = ('discrecional' if discrecional else 'nuevo' if nuevo else
                    'temporal invitado' if invitado else 'definitiva')
            detalle = json.dumps({
                'tipo': tipo, 'origen': 'invitado' if invitado else 'cuenta web',
                'pedido': order_id, 'cliente_anterior': cliente_anterior,
                'cliente': cliente_id, 'nombre': cliente['OfficialName'], 'usuario': self.user_id,
                'direccion_anterior': pedido.get('AddressDetailID'),
                'direccion': entrega_id or pedido.get('AddressDetailID'),
                'lista': 2 if invitado else cliente['CustomerTypeID'],
                'cuenta': None if invitado else origen['UserClientID'],
                'cuenta_cliente_anterior': cuenta_anterior.get('BusinessEntityID') if cuenta_anterior else None,
            }, ensure_ascii=False)
            self._auditar(db, usuario, cliente_id, entrega_id or pedido.get('AddressDetailID'),
                          'ASOCIACIÓN DE PEDIDO WEB', detalle, 47)
            db.command('''
                INSERT INTO dbo.CayalOrdersChangeLog
                    (OrderDocumentID, ChangeTypeID, ChangeType, ChangeDetails, CreatedBy, CreatedOn)
                VALUES (?, 54, 'ASOCIACIÓN DE PEDIDO WEB', ?, ?, GETDATE());
            ''', (order_id, detalle, self.user_id))
            self._actualizar_comentario(db, pedido, usuario)
            return {'cliente_id': cliente_id, 'tipo': tipo, 'invitado': invitado}

    def _actualizar_comentario(self, db, pedido, usuario):
        anterior = pedido.get('CommentsOrder')
        nuevo = resumir_comentario_web(anterior)
        if nuevo == anterior:
            return
        detalle = json.dumps({
            'accion': 'Limpieza de comentario al asociar pedido web',
            'comentario_anterior': anterior, 'comentario_nuevo': nuevo,
            'usuario': self.user_id, 'nombre_usuario': usuario['UserName'],
        }, ensure_ascii=False)
        db.command("""
            UPDATE dbo.docDocumentOrderCayal SET CommentsOrder=? WHERE OrderDocumentID=?;
            IF @@ROWCOUNT <> 1 THROW 51002, 'No se pudo actualizar el comentario del pedido.', 1;
            INSERT INTO dbo.CayalOrdersChangeLog
                (OrderDocumentID, ChangeTypeID, ChangeType, ChangeDetails, CreatedBy, CreatedOn)
            VALUES (?, 30, 'Comentario modificado al asociar pedido web', ?, ?, GETDATE());
        """, (nuevo, pedido['OrderDocumentID'], pedido['OrderDocumentID'], detalle, self.user_id))

    @staticmethod
    def _origen(db, pedido):
        invitados = db.fetchall('SELECT * FROM dbo.engWebGuestOrderData WITH (HOLDLOCK) '
                                'WHERE OrderDocumentID=?', (pedido['OrderDocumentID'],))
        if invitados:
            info = invitados[0]
            if str(info['WebOrderUUID']).lower() != str(pedido['UUID']).lower():
                raise ValueError('El UUID del invitado no coincide con el pedido.')
            return dict(info, FullName=info.get('ContactName'), Email=info.get('ContactEmail'),
                        RFC=info.get('FiscalRFC'), CompanyTypeName=info.get('FiscalRegime'),
                        ReceptorUsoCFDI=info.get('FiscalUsoCFDI'), FiscalZipCode=info.get('FiscalPostalCode'),
                        FormaPago=info.get('FiscalFormaPago'), MetodoPago=info.get('FiscalMetodoPago')), True
        cuentas = db.fetchall('''
            SELECT TOP (1) * FROM dbo.engUserClient WITH (UPDLOCK, HOLDLOCK)
            WHERE (?>0 AND UserClientID=?) OR (?=0 AND FirstOrderUUID=?)
            ORDER BY UserClientID
        ''', (pedido.get('UserClientID') or 0, pedido.get('UserClientID') or 0,
              pedido.get('UserClientID') or 0, pedido.get('UUID')))
        if not cuentas:
            return {}, False
        cuenta = dict(cuentas[0])
        if db.fetchone("SELECT OBJECT_ID('dbo.engWebOrderFiscalData', 'U')"):
            fiscales = db.fetchall('SELECT * FROM dbo.engWebOrderFiscalData WHERE OrderDocumentID=?',
                                   (pedido['OrderDocumentID'],))
            if fiscales:
                fiscal = fiscales[0]
                if str(fiscal['WebOrderUUID']).lower() != str(pedido['UUID']).lower():
                    raise ValueError('Los datos fiscales no corresponden al pedido.')
                cuenta.update({k: v for k, v in fiscal.items() if k.startswith('Fiscal')
                               or k in ('InvoiceRequested', 'SchemaVersion')})
                cuenta.update(RFC=fiscal['FiscalRFC'], CompanyTypeName=fiscal['FiscalRegime'],
                              ReceptorUsoCFDI=fiscal['FiscalUsoCFDI'], FormaPago=fiscal['FiscalFormaPago'],
                              MetodoPago=fiscal['FiscalMetodoPago'], FiscalZipCode=fiscal['FiscalPostalCode'])
        cuenta['CaptureMode'] = 'pickup' if pedido.get('OrderDeliveryTypeID') == 2 else 'address'
        return cuenta, False

    @staticmethod
    def _direccion(db, pedido, origen, invitado):
        if invitado:
            antigua = {}
            if (origen.get('CaptureMode') == 'address' and not origen.get('Street')
                    and (origen.get('OperationalAddressDetailID') or 0) != 1):
                filas = db.fetchall('''
                    SELECT AD.* FROM dbo.orgAddressDetail AD
                    INNER JOIN dbo.orgAddress A ON A.AddressDetailID=AD.AddressDetailID
                    WHERE AD.AddressDetailID=? AND A.UUID=?
                ''', (origen.get('OperationalAddressDetailID'), pedido.get('UUID')))
                antigua = filas[0] if filas else {}
            return {
                'Street': origen.get('Street') or antigua.get('Street') or origen.get('AddressText') or '',
                'ExtNumber': origen.get('ExtNumber') or antigua.get('ExtNumber') or '',
                'IntNumber': origen.get('IntNumber') or antigua.get('IntNumber') or '',
                'City': origen.get('Colony') or '', 'ZipCode': origen.get('PostalCode') or '',
                'StateProvince': origen.get('StateProvince') or '',
                'Municipality': origen.get('Municipality') or '',
                'Comments': origen.get('DeliveryComments') or '',
                'Telefono': origen.get('ContactPhone') or '', 'Celular': origen.get('ContactPhone') or '',
                'Correo': origen.get('ContactEmail') or '',
                'Latitude': origen.get('Latitude'), 'Longitude': origen.get('Longitude'),
                'AccuracyMeters': origen.get('AccuracyMeters'),
            }
        if pedido.get('AddressDetailID') == 1:
            return {}
        filas = db.fetchall('SELECT * FROM dbo.orgAddressDetail WHERE AddressDetailID=?',
                            (pedido.get('AddressDetailID'),))
        return filas[0] if filas else {}

    def _crear_cliente(self, db, origen, direccion, invitado, usuario):
        cliente = Cliente()
        cliente.official_name = origen.get('FiscalName') or origen.get('FullName') or ''
        if not cliente.official_name.strip():
            raise ValueError('Debe indicar nombre o razón social para crear el cliente.')
        cliente.customer_type_id = 2
        cliente.company_type_name = origen.get('CompanyTypeName') or '616 - Sin obligaciones fiscales'
        if re.fullmatch(r'\d{3}', cliente.company_type_name):
            etiqueta = db.fetchone('SELECT Value FROM dbo.vwcboAnexo20v40_RegimenFiscal WHERE Clave=?',
                                   (cliente.company_type_name,))
            if not etiqueta:
                raise ValueError('El régimen fiscal no existe en el catálogo del ERP.')
            cliente.company_type_name = etiqueta
        cliente.official_number = origen.get('RFC') or 'XAXX010101000'
        cliente.receptor_uso_cfdi = origen.get('ReceptorUsoCFDI') or 'S01'
        cliente.metodo_pago = origen.get('MetodoPago') or 'PUE'
        cliente.forma_pago = origen.get('FormaPago') or '01'
        cliente.cif = origen.get('FiscalCIF') or ''
        cliente.phone = origen.get('ContactPhone') or origen.get('WebContactPhone') or direccion.get('Telefono') or ''
        cliente.cellphone = direccion.get('Celular') or cliente.phone
        cliente.email = origen.get('FiscalEmail') or origen.get('Email') or ''
        cliente.zone_id = origen.get('ZoneID') or 0
        factura = bool(origen.get('InvoiceRequested') or (
            not invitado and normalizar(origen.get('RFC')) not in ('', 'xaxx010101000', 'xexx010101000')))
        entrega = origen.get('CaptureMode') != 'pickup'
        if factura:
            if not all(origen.get(k) for k in ('FiscalStreet', 'FiscalExtNumber', 'FiscalColony')):
                raise ValueError('El pedido no contiene calle, número y colonia fiscales independientes. '
                                 'Complete el domicilio fiscal antes de dar de alta al cliente.')
            if origen.get('FiscalAddressResolutionStatus') != 'resolved':
                raise ValueError('El domicilio fiscal está pendiente de validación postal en la web.')
            fiscal = {
                'Street': origen['FiscalStreet'], 'ExtNumber': origen['FiscalExtNumber'],
                'IntNumber': origen.get('FiscalIntNumber') or '',
                'City': origen['FiscalColony'], 'ZipCode': origen.get('FiscalPostalCode') or origen.get('FiscalZipCode'),
                'StateProvince': origen.get('FiscalStateProvince') or '',
                'Municipality': origen.get('FiscalMunicipality') or '',
                'StateProvinceCode': origen.get('FiscalStateCode') or '',
                'MunicipalityCode': origen.get('FiscalMunicipalityCode') or '',
                'CityCode': origen.get('FiscalCityCode') or '',
                'Telefono': cliente.phone, 'Celular': cliente.cellphone, 'Correo': cliente.email,
            }
        else:
            fiscal = dict(direccion) if entrega else {}
        fiscal.update(AddressDetailID=0, AddressName='Dirección fiscal', IsMainAddress=1, AddressTypeID=1)
        cliente.addresses_details = [fiscal]
        cliente_id = db.crear_cliente(cliente, self.user_id, crear_direccion=True)
        if not cliente_id:
            raise ValueError('No se confirmó el alta del cliente ERP.')
        fiscal_id = cliente.addresses_details[0]['AddressDetailID']
        db.command('UPDATE dbo.orgAddressDetail SET IntNumber=?, CountryCode=?, IsFiscalAddress=1 '
                   'WHERE AddressDetailID=?',
                   (fiscal.get('IntNumber') or '', origen.get('FiscalCountryCode') or 'MEX', fiscal_id))
        self._auditar(db, usuario, cliente_id, fiscal_id, 'ALTA DE CLIENTE DESDE PEDIDO WEB',
                      cliente.official_name, 1)
        # Datos fiscales y entrega se mantienen separados, incluso con el mismo CP.
        entrega_id = self._crear_entrega(db, cliente_id, direccion, origen, usuario) if entrega else None
        return cliente_id, entrega_id

    def _crear_entrega(self, db, cliente_id, direccion, origen, usuario):
        modo = origen.get('CaptureMode')
        if modo == 'location':
            lat, lon = origen.get('Latitude'), origen.get('Longitude')
            if lat is None or lon is None or not (-90 <= float(lat) <= 90 and -180 <= float(lon) <= 180):
                raise ValueError('La ubicación de entrega no contiene coordenadas válidas.')
        parametros = {
            'state_province': direccion.get('StateProvince') or '',
            'city': direccion.get('City') or '', 'zip_code': direccion.get('ZipCode') or '',
            'municipality': direccion.get('Municipality') or '',
            'street': direccion.get('Street') or '', 'ext_number': direccion.get('ExtNumber') or '',
            'comments': direccion.get('Comments') or '',
            'state_code': direccion.get('StateProvinceCode') or '',
            'city_code': direccion.get('CityCode') or '',
            'municipality_code': direccion.get('MunicipalityCode') or '',
            'telefono': direccion.get('Telefono') or '', 'celular': direccion.get('Celular') or '',
            'correo': direccion.get('Correo') or '', 'address_detail_id': 0,
            'address_name': 'Dirección Entrega', 'address_type_id': 2, 'is_main_address': 0,
        }
        address_id = db.actualizar_direccion_cliente(parametros, cliente_id, self.user_id)
        if not address_id:
            raise ValueError('No se confirmó la dirección de entrega.')
        db.command("UPDATE dbo.orgAddressDetail SET IntNumber=?, CountryCode='MEX', IsFiscalAddress=0 "
                   'WHERE AddressDetailID=?', (direccion.get('IntNumber') or '', address_id))
        if modo == 'location':
            db.command('UPDATE dbo.orgAddressDetail SET Latitude=?, Longitude=?, AccuracyMeters=? '
                       'WHERE AddressDetailID=?', (origen['Latitude'], origen['Longitude'],
                                                 origen.get('AccuracyMeters'), address_id))
        self._auditar(db, usuario, cliente_id, address_id, 'ALTA DE DIRECCIÓN ADICIONAL',
                      'Dirección Entrega desde pedido web', 28)
        return address_id

    @staticmethod
    def _auditar(db, usuario, cliente_id, address_id, evento, detalle, incidencia_id):
        db.command('''
            EXEC dbo.InsertarBitacoraCambiosClientes
                @incidencia=?, @valor_anterior=?, @valor_nuevo=?, @nombre_usuario=?,
                @business_entity_id=?, @incidencia_id=?, @address_detail_id=?;
        ''', (evento, '', detalle, usuario['UserName'], cliente_id, incidencia_id, address_id or 0))
