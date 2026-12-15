import tkinter as tk

from cayal.ventanas import Ventanas
from tkinter import messagebox
import pyodbc

from herramientas.herramientas_panel.asociacion_web import AsociacionWeb, GRUPOS_DISCRECIONALES


class AsociarPedidoWeb:
    def __init__(self, master, base_de_datos, utilerias, parametros, info_pedido):
        self._master = master
        self._base_de_datos = base_de_datos
        self._utilerias = utilerias
        self._parametros = parametros
        self._ventanas = Ventanas(self._master)

        self._info_pedido = info_pedido
        self._user_id = self._parametros.id_usuario
        self._grupo_usuario = self._base_de_datos.fetchone(
            'SELECT UserGroupID FROM dbo.engUser WHERE UserID=? AND DeletedOn IS NULL',
            (self._user_id,))

        self._crear_frames()
        self._crear_componentes()
        self._rellenar_cbx_acciones()
        self._rellenar_tabla()
        self._cargar_eventos()

        self._ventanas.configurar_ventana_ttkbootstrap()
        self._ventanas.situar_ventana_arriba('frame_principal')

    def _crear_frames(self):
        frames = {

            'frame_principal': ('master', None,
                                {'row': 0, 'column': 0, 'sticky': tk.NSEW}),

            'frame_cliente': ('frame_principal', 'Prospecto cliente:',
                              {'row': 0, 'column': 0, 'pady': 2, 'padx': 2,
                               'sticky': tk.NSEW}),

            'frame_direccion': ('frame_principal', 'Dirección prospecto:',
                                {'row': 0, 'column': 1, 'pady': 2, 'padx': 2,
                                 'sticky': tk.NSEW}),

            'frame_acciones': ('frame_principal', None,
                               {'row': 2, 'column': 0, 'padx': 0, 'pady': 5, 'sticky': tk.W}),

            'frame_cbx': ('frame_acciones', None,
                          {'row': 0, 'column': 0, 'padx': 0, 'pady': 5, 'sticky': tk.W}),

            'frame_botones': ('frame_acciones', None,
                              {'row': 0, 'column': 1, 'padx': 0, 'pady': 5, 'sticky': tk.W}),

            'frame_tabla': ('frame_principal', 'Posibles coincidencias',
                            {'row': 3, 'columnspan': 2, 'column': 0, 'pady': 2, 'padx': 2,
                             'sticky': tk.NSEW}),

        }
        self._ventanas.crear_frames(frames)

    def _crear_componentes(self):

        componentes = {
            'tbv_clientes': ('frame_tabla', self._crear_columnas_tabla(), None, None),
            'tbx_nombre': ('frame_cliente', None, 'Nombre:', None),
            'tbx_telefono': ('frame_cliente', None, 'Teléfono:', None),
            'tbx_correo': ('frame_cliente', None, 'Correo:', None),
            'tbx_direccion': ('frame_direccion', None, 'Dirección:', None),
            'tbx_calle': ('frame_direccion', None, 'Calle:', None),
            'tbx_numero': ('frame_direccion', None, 'Número:', None),
            'txt_comentarios': ('frame_direccion', None, 'Coms:', None),

            'cbx_accion': ('frame_cbx', None, 'Acción:', None),
            'tbx_cliente_discrecional': ('frame_cbx', None, 'ID cliente (discrecional):', None),
            'btn_guardar': ('frame_botones', None, 'Guardar', None),
            'btn_cancelar': ('frame_botones', 'danger', 'Cancelar', None),

        }
        self._ventanas.crear_componentes(componentes)

        self._ventanas.ajustar_ancho_componente('tbx_nombre', 45)
        self._ventanas.ajustar_ancho_componente('tbx_correo', 45)
        if self._grupo_usuario not in GRUPOS_DISCRECIONALES:
            self._ventanas.bloquear_componente('tbx_cliente_discrecional')

    def _cargar_eventos(self):
        eventos = {
            'btn_guardar': self._guardar_afectacion,
            'btn_cancelar': self._master.destroy
        }
        self._ventanas.cargar_eventos(eventos)

    def _crear_columnas_tabla(self):
        return [
            {"text": "BusinessEntityID", "stretch": False, "width": 0},
            {"text": "Cliente", "stretch": False, "width": 350},
            {"text": "NComercial", "stretch": False, "width": 350},
            {"text": "Teléfono", "stretch": False, "width": 120},
            {"text": 'Correo', "stretch": False, "width": 170}
        ]

    def _rellenar_cbx_acciones(self):
        acciones = ['Asociar', 'Crear cliente']
        if self._grupo_usuario in GRUPOS_DISCRECIONALES:
            acciones.append('Asociar discrecional')
        self._ventanas.rellenar_cbx('cbx_accion', acciones)

    def _rellenar_tabla(self):
        info = self._obtener_info_usuario()
        if not info:
            raise ValueError('No se encontraron datos del invitado o cuenta web del pedido.')

        nombre = info.get('FullName')
        correo = info.get('Email')
        uuid = info.get('UUID')
        info_direccion = self._obtener_info_direccion(info)
        if not info_direccion:
            return

        telefono = info_direccion.get('Celular') or info_direccion.get('Telefono')

        self._es_invitado_web = bool(info.get('EsInvitado'))
        self._info_pedido['UUID'] = uuid
        self._info_pedido['UserClientID'] = info.get('UserClientID')
        self._info_pedido['AddressDetailID'] = info.get('AddressDetailID')

        componentes = {
            'tbx_nombre': nombre,
            'tbx_telefono': telefono,
            'tbx_correo': correo,
            'tbx_direccion': info_direccion.get('AddressName', ''),
            'tbx_calle': info_direccion.get('Street', ''),
            'tbx_numero': info_direccion.get('ExtNumber', ''),
            'txt_comentarios': info_direccion.get('Comments', ''),
        }
        for componente, valor in componentes.items():
            self._ventanas.insertar_input_componente(componente, valor or '')
            self._ventanas.bloquear_componente(componente)

        consulta = self._buscar_clientes_probables(nombre, telefono, correo, info.get('RFC'))
        if consulta:
            self._ventanas.rellenar_table_view('tbv_clientes', self._crear_columnas_tabla(), consulta)

    def _obtener_info_usuario(self):
        invitados = self._base_de_datos.fetchall("""
            SELECT G.*, D.UUID, D.UserClientID, D.AddressDetailID,
                   G.ContactName AS FullName, G.ContactEmail AS Email,
                   G.FiscalRFC AS RFC, G.FiscalRegime AS CompanyTypeName,
                   G.FiscalUsoCFDI AS ReceptorUsoCFDI,
                   G.FiscalPostalCode AS FiscalZipCode,
                   G.FiscalMetodoPago AS MetodoPago, G.FiscalFormaPago AS FormaPago
            FROM dbo.docDocumentOrderCayal D
            INNER JOIN dbo.engWebGuestOrderData G
                ON G.OrderDocumentID = D.OrderDocumentID AND G.WebOrderUUID = D.UUID
            WHERE D.OrderDocumentID = ?
        """, (self._info_pedido['OrderDocumentID'],))
        if invitados:
            return dict(invitados[0], EsInvitado=True)

        info = self._base_de_datos.fetchall("""
            SELECT TOP (1)
                U.UserClientID,
                U.FullName,
                U.Email,
                U.FirstOrderUUID,
                U.ReceptorUsoCFDI,
                U.RFC,
                U.MetodoPago,
                U.FormaPago,
                U.CompanyTypeName,
                U.FiscalZipCode,
                D.UUID,
                D.AddressDetailID
            FROM docDocumentOrderCayal D
            CROSS APPLY (
                SELECT TOP (1) C.*
                FROM engUserClient C
                WHERE
                    (D.UserClientID > 0 AND C.UserClientID = D.UserClientID)
                    OR (ISNULL(D.UserClientID, 0) = 0 AND C.FirstOrderUUID = D.UUID)
                ORDER BY
                    CASE WHEN C.UserClientID = D.UserClientID THEN 0 ELSE 1 END,
                    C.UserClientID
            ) U
            WHERE D.OrderDocumentID = ?

        """, (self._info_pedido['OrderDocumentID'],))
        if not info:
            return {}

        return info[0]

    def _obtener_info_direccion(self, info_usuario):
        if info_usuario.get('EsInvitado'):
            manual = info_usuario.get('CaptureMode') == 'address'
            return {
                'AddressDetailID': info_usuario.get('AddressDetailID') if manual else 0,
                'AddressName': {'pickup': 'Recoger en tienda', 'location': 'Ubicación provisional',
                                'address': 'Domicilio del invitado'}.get(info_usuario.get('CaptureMode'), ''),
                'Street': info_usuario.get('Street') or info_usuario.get('AddressText') or '',
                'ExtNumber': info_usuario.get('ExtNumber') or '',
                'City': info_usuario.get('Colony') or '',
                'ZipCode': info_usuario.get('PostalCode') or '',
                'StateProvince': info_usuario.get('StateProvince') or '',
                'Municipality': info_usuario.get('Municipality') or '',
                'Celular': info_usuario.get('ContactPhone') or '',
                'Comments': info_usuario.get('DeliveryComments') or '',
            }
        address_detail_id = info_usuario.get('AddressDetailID') or 0
        uuid = info_usuario.get('UUID')
        direcciones = self._base_de_datos.buscar_detalle_de_direccion(
            address_detail_id=address_detail_id,
            uuid=None if address_detail_id else uuid,
        )
        return direcciones[0] if direcciones else {}

    def _buscar_clientes_probables(self, nombre, telefono, correo, rfc=None):
        return self._base_de_datos.fetchall("""
            DECLARE @NombreBuscado   NVARCHAR(200) = ?;
            DECLARE @TelefonoBuscado NVARCHAR(50)  = ?;
            DECLARE @CorreoBuscado   NVARCHAR(200) = ?;
            DECLARE @RFCBuscado NVARCHAR(13) = ?;

            SELECT 
                E.BusinessEntityID,
                E.OfficialName,
                E.CommercialName,
                Telefono.ChannelValue AS Telefono,
                Correo.ChannelValue   AS Correo

            FROM orgBusinessEntity E

            LEFT JOIN (
                SELECT 
                    CH.BusinessEntityID,
                    CH.ChannelValue
                FROM orgCommunicationChannel CH
                WHERE 
                    CH.DeletedOn IS NULL
                    AND CH.ChannelTypeID = 1
            ) Correo 
                ON E.BusinessEntityID = Correo.BusinessEntityID

            LEFT JOIN (
                SELECT 
                    CH.BusinessEntityID,
                    CH.ChannelValue
                FROM orgCommunicationChannel CH
                WHERE 
                    CH.DeletedOn IS NULL
                    AND CH.ChannelTypeID IN (2, 3)
            ) Telefono 
                ON E.BusinessEntityID = Telefono.BusinessEntityID

            WHERE 
                E.DeletedOn IS NULL
                AND E.BusinessEntityID <> 10276
                AND EXISTS (SELECT 1 FROM orgCustomer C WHERE C.BusinessEntityID = E.BusinessEntityID)

                AND
                (
                    (
                        @NombreBuscado IS NOT NULL
                        AND @NombreBuscado <> ''
                        AND
                        (
                            E.OfficialName LIKE '%' + REPLACE(@NombreBuscado, ' ', '%') + '%'
                            OR E.CommercialName LIKE '%' + REPLACE(@NombreBuscado, ' ', '%') + '%'
                        )
                    )

                    OR

                    (
                        @TelefonoBuscado IS NOT NULL
                        AND @TelefonoBuscado <> ''
                        AND
                        REPLACE(
                            REPLACE(
                                REPLACE(
                                    REPLACE(ISNULL(Telefono.ChannelValue, ''), ' ', ''),
                                '-', ''),
                            '(', ''),
                        ')', '')
                        LIKE '%' + @TelefonoBuscado + '%'
                    )

                    OR

                    (
                        @CorreoBuscado IS NOT NULL
                        AND @CorreoBuscado <> ''
                        AND
                        ISNULL(Correo.ChannelValue, '') LIKE '%' + @CorreoBuscado + '%'
                    )
                    OR (
                        @RFCBuscado IS NOT NULL AND @RFCBuscado <> ''
                        AND @RFCBuscado NOT IN ('XAXX010101000', 'XEXX010101000')
                        AND EXISTS (SELECT 1 FROM dbo.orgBusinessEntityMainInfo M
                                    WHERE M.BusinessEntityID=E.BusinessEntityID AND M.OfficialNumber=@RFCBuscado)
                    )
                )

            ORDER BY 
                E.OfficialName;
        """, (nombre, telefono, correo, rfc))

    def _obtener_valores_fila_pedido_seleccionado(self, valor=None):
        if not self._ventanas.validar_seleccion_una_fila_table_view('tbv_clientes'):
            return
        valores_fila = self._ventanas.procesar_filas_table_view('tbv_clientes', seleccionadas=True)[0]
        if not valor:
            return valores_fila
        return valores_fila[valor]

    def _guardar_afectacion(self):
        seleccion = self._ventanas.obtener_input_componente('cbx_accion')
        if seleccion not in ('Asociar', 'Crear cliente', 'Asociar discrecional'):
            self._ventanas.mostrar_mensaje('Debe seleccionar una opción válida.')
            return
        discrecional = seleccion == 'Asociar discrecional'
        nuevo = seleccion == 'Crear cliente'
        cliente_id = None
        try:
            if discrecional:
                if self._grupo_usuario not in GRUPOS_DISCRECIONALES:
                    raise ValueError('No tiene permiso para una asociación discrecional.')
                cliente_id = int(self._ventanas.obtener_input_componente('tbx_cliente_discrecional'))
            elif not nuevo:
                cliente_id = self._obtener_valores_fila_pedido_seleccionado('BusinessEntityID')
                if not cliente_id:
                    raise ValueError('Debe seleccionar un cliente para asociar.')
            if nuevo or discrecional:
                nombre = None
                if discrecional:
                    nombre = self._base_de_datos.fetchone(
                        'SELECT OfficialName FROM dbo.orgBusinessEntity '
                        'WHERE BusinessEntityID=? AND DeletedOn IS NULL', (cliente_id,))
                    if not nombre:
                        raise ValueError('No se encontró un cliente activo con ese ID.')
                texto = ('Se creará un cliente con los datos originales del pedido web.' if nuevo else
                         f'Se asociará discrecionalmente el pedido al cliente {nombre} (ID {cliente_id}). '
                         'La excepción quedará registrada con su usuario. '
                         'Los pedidos de invitado conservarán lista 2.')
                if not messagebox.askyesno('Asociar pedido', texto + '\n¿Desea continuar?', parent=self._master):
                    return
            resultado = AsociacionWeb(self._base_de_datos, self._user_id).ejecutar(
                self._info_pedido['OrderDocumentID'], cliente_id, nuevo=nuevo, discrecional=discrecional)
        except (ValueError, TypeError) as error:
            self._ventanas.mostrar_mensaje(str(error))
            return
        except pyodbc.Error:
            self._ventanas.mostrar_mensaje(
                'No se completó la asociación. Se revirtieron los cambios de cliente, '
                'direcciones, cuenta y bitácoras. Revise la conexión y la configuración de auditoría.')
            return
        mensaje = 'Cliente asociado satisfactoriamente.'
        if resultado['invitado']:
            mensaje += ('\n\nEste pedido fue capturado desde la web como invitado. '
                        'Se conservarán los precios públicos de lista 2, aunque el cliente '
                        'asociado tenga otra lista o precios especiales. '
                        'La asociación sólo aplica a este pedido; no vincula una cuenta web.')
        self._ventanas.mostrar_mensaje(mensaje=mensaje, tipo='info')
        self._master.destroy()
