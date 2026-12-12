from herramientas.credito_documento import evaluar_credito_documento, componer_comentarios

import logging
import math
import os
import platform
import tempfile
from datetime import datetime
from decimal import Decimal

from cayal.comandos_base_datos import ComandosBaseDatos
from cayal.util import Utilerias


class ModeloPanelPedidos:
    TIPOS_CAMBIO_MODIFICACION = (
        15, 16, 17,  # partidas agregadas, editadas o eliminadas
        21, 22, 23, 24, 25, 26, 27, 28, 29, 30,  # características
        44, 45, 46, 47, 59,  # características adicionales
    )

    def __init__(self, interfaz, parametros):
        self.parametros = parametros
        self.interfaz = interfaz
        self.base_de_datos = ComandosBaseDatos()
        self.utilerias = Utilerias()
        self.consulta_pedidos = []

        self.consulta_productos = []
        self.consulta_productos_ofertados = []
        self.consulta_productos_ofertados_btn = []
        self.products_ids_ofertados = []

        self.user_id = self.parametros.id_usuario
        self.user_name = self.buscar_nombre_de_usuario(self.user_id)
        self.user_group_id = self.buscar_grupo_de_usuario(self.user_id)

        valores_puntualidad = self.obtener_valores_de_puntualidad() or {}
        self.valor_a_tiempo = valores_puntualidad.get('ATiempo')
        self.valor_en_tiempo = valores_puntualidad.get('EnTiempo')
        self.valor_a_tiempo, self.valor_en_tiempo = self._limites_puntualidad()

        self.hoy = datetime.now().date()
        self.hora_actual = self.utilerias.hora_actual()
        self.usuario_operador_panel = ''


    def buscar_pedidos(self, fecha_entrega):
        return self.base_de_datos.buscar_pedidos_panel_captura_cayal(fecha_entrega)

    def obtener_resumen_pedidos(self, fecha):
        """Consulta únicamente los contadores globales de la fecha indicada."""
        resultado = self.base_de_datos.fetchall(
            'EXEC dbo.sp_ResumenPanelPedidos @Fecha = ?', (fecha,)
        ) or []
        fila = resultado[0] if resultado else {}
        resumen = {
            clave: int(fila.get(clave) or 0)
            for clave in (
                'total', 'pedidos', 'anexos', 'cambios', 'cancelados',
                'pendientes', 'en_tiempo', 'proximos', 'retrasados', 'sin_horario',
            )
        }

        for clave in ('kilos_producidos', 'piezas_producidas'):
            valor = fila.get(clave)
            resumen[clave] = Decimal(str(valor)) if valor is not None else None
        return resumen

    def _limites_puntualidad(self):
        """La configuración vacía o inválida usa los límites habituales: 15/30 min."""
        limites = []
        for valor, respaldo in ((self.valor_a_tiempo, 15), (self.valor_en_tiempo, 30)):
            try:
                valor = float(valor)
                if not math.isfinite(valor) or valor <= 0:
                    valor = respaldo
            except (TypeError, ValueError):
                valor = respaldo
            limites.append(valor)
        if limites[1] <= limites[0]:
            return 15, 30
        return tuple(limites)

    def resumir_pedidos(self, filas, ahora=None):
        """Cuenta categorías excluyentes y puntualidad real de pendientes activos."""
        ahora = ahora or datetime.now()
        min_proximos, min_en_tiempo = self._limites_puntualidad()
        resumen = dict.fromkeys((
            'total', 'pedidos', 'anexos', 'cambios', 'cancelados', 'pendientes',
            'en_tiempo', 'proximos', 'retrasados', 'sin_horario',
        ), 0)
        for fila in filas or []:
            resumen['total'] += 1
            status = int(fila.get('TypeStatusID') or 0)
            if str(fila.get('Cancelado', 0)).lower() in ('1', 'true') or status == 10:
                resumen['cancelados'] += 1
                continue
            tipo = int(fila.get('OrderTypeID') or 1)
            resumen[{2: 'anexos', 3: 'cambios'}.get(tipo, 'pedidos')] += 1
            # En ruta, entregado, cobrado y cartera ya no son pendientes.
            if status in (9, 13, 14, 15):
                continue
            resumen['pendientes'] += 1
            try:
                fecha = self.utilerias.convertir_fecha_str_a_datetime(fila.get('FechaEntrega'))
                hora = datetime.strptime(fila.get('HoraEntrega'), '%H:%M').time()
                minutos = (datetime.combine(fecha, hora) - ahora).total_seconds() / 60
            except (ValueError, TypeError):
                resumen['sin_horario'] += 1
                continue
            if minutos >= min_en_tiempo:
                clave = 'en_tiempo'
            elif minutos >= min_proximos:
                clave = 'proximos'
            else:
                clave = 'retrasados'
            resumen[clave] += 1
        return resumen

    def preparar_copia_pedido(self, order_document_id):
        """Lee sólo lo solicitado; nunca reutiliza resultados de producción."""
        resultados = self.base_de_datos.fetchall(
            'SELECT StatusID, OrderTypeID, BusinessEntityID, AddressDetailID, DocumentTypeID, '
            'CommentsOrder FROM docDocumentOrderCayal WHERE OrderDocumentID = ?',
            (order_document_id,),
        ) or []
        if not resultados:
            raise ValueError('No se encontró el pedido seleccionado.')
        origen = resultados[0]
        if int(origen.get('StatusID', 0) or 0) == 1:
            raise ValueError('Seleccione un pedido que no esté abierto.')
        if int(origen.get('OrderTypeID', 0) or 0) != 1:
            raise ValueError('Sólo se pueden copiar pedidos, no anexos ni cambios.')
        if not int(origen.get('AddressDetailID', 0) or 0):
            raise ValueError('El pedido no tiene una dirección válida.')

        direccion = self.base_de_datos.fetchone(
            'SELECT AddressDetailID FROM orgAddress WHERE AddressDetailID = ? '
            'AND BusinessEntityID = ? AND DeletedOn IS NULL',
            (origen['AddressDetailID'], origen['BusinessEntityID']),
        )
        if not direccion:
            raise ValueError('La dirección original ya no está activa.')

        partidas = self.base_de_datos.fetchall(
            'SELECT * FROM [dbo].[zvwBuscarPartidasPedidoCayal-DocumentID](?)',
            (order_document_id,),
        ) or []
        partidas = [
            partida for partida in partidas
            if int(partida.get('ProductID', 0) or 0) != 5606
            and int(partida.get('ItemProductionStatusModified', 0) or 0) != 3
            and not partida.get('DeletedOn')
        ]
        if not partidas:
            raise ValueError('El pedido no contiene partidas solicitadas para copiar.')
        return origen, partidas

    def buscar_nombre_de_usuario(self, user_id):
        return self.base_de_datos.buscar_nombre_de_usuario(user_id)

    def buscar_grupo_de_usuario(self, user_id):
        return self.base_de_datos.fetchone(
            'SELECT UserGroupID FROM engUser WHERE UserID = ?', (user_id,))

    def validar_edicion_pedido(self, order_document_id):
        """Valida estado, bloqueo y surtido antes de permitir una edición."""
        resultado = self.base_de_datos.fetchall(
            """
            SELECT P.StatusID,
                   ISNULL(P.UserID, 0) AS UserID,
                   ISNULL(U.UserName, '') AS UsuarioEnUso,
                   P.FinishedPreparingProduction,
                   P.FinishedPreparingWarehouse,
                   P.FinishedPreparingStore,
                   ISNULL(S.TypeStatusName, '') AS StatusName
            FROM docDocumentOrderCayal P
            LEFT JOIN engUser U
              ON P.UserID = U.UserID
            LEFT JOIN OrderStatusTypesCayal S
              ON P.StatusID = S.TypeStatusID
            WHERE P.OrderDocumentID = ?
            """,
            (order_document_id,),
        ) or []

        if not resultado:
            return False, 'No fue posible encontrar el pedido seleccionado.'

        pedido = resultado[0]
        status_id = int(pedido.get('StatusID', 0) or 0)
        if status_id in (16, 17, 18, 10):
            status_name = str(pedido.get('StatusName', '') or '').strip()
            detalle = f' ({status_name})' if status_name else ''
            return (
                False,
                f'No es posible editar el pedido porque su estado actual{detalle} '
                'ya no permite modificaciones.',
            )

        # Desde estatus 3 la edición se realiza con EditarPedido sobre el
        # resultado producido. Las marcas FinishedPreparing indican que las
        # áreas ya participaron, pero no deben bloquear esta herramienta.
        if status_id >= 3:
            return True, ''

        locked_user_id = int(pedido.get('UserID', 0) or 0)
        if locked_user_id not in (0, int(self.user_id or 0)):
            usuario = str(pedido.get('UsuarioEnUso', '') or '').strip()
            usuario = usuario or 'otro usuario'
            return (
                False,
                f'No es posible editar el pedido porque está en uso por {usuario}.',
            )

        areas_surtidas = []
        if pedido.get('FinishedPreparingProduction') is not None:
            areas_surtidas.append('Producción')
        if pedido.get('FinishedPreparingWarehouse') is not None:
            areas_surtidas.append('Almacén')
        if pedido.get('FinishedPreparingStore') is not None:
            areas_surtidas.append('Minisúper')

        if areas_surtidas:
            areas = ', '.join(areas_surtidas)
            return (
                False,
                'No es posible editar el pedido porque ya comenzó su '
                f'preparación en el área de: {areas}.',
            )

        return True, ''

    def buscar_pedidos_sin_procesar(self):
        return self.base_de_datos.pedidos_sin_procesar('pedidos')

    def buscar_pedidos_cliente_sin_fecha(self, criteria):
        return self.base_de_datos.buscar_pedidos_cliente_sin_fecha_panel_pedidos(criteria)

    def obtener_valores_de_puntualidad(self):
        consulta = self.base_de_datos.obtener_valores_de_puntualidad_pedidos_cayal('timbrado')
        if not consulta:
            return

        return consulta[0]

    def buscar_partidas_pedido_producidas(self, order_document_id):
        # El detalle del panel debe incluir el resultado final de producción.
        # Sin partidas_producidas=True, la consulta descarta las filas cuyo
        # ItemProductionStatusModified es 4; eso ocultaba los productos
        # agregados desde EditarPedido después de haber producido el pedido.
        return self.base_de_datos.buscar_partidas_pedidos_produccion_cayal(
            order_document_id,
            partidas_eliminadas=True,
            partidas_producidas=True,
        ) or []

    def buscar_componentes_paquete_pedido(self, order_document_id):
        """Devuelve los ingredientes transaccionales sólo para el detalle visual."""
        return self.base_de_datos.fetchall(
            """
            SELECT T.TransactionComponentID AS DetailItemID,
                   T.DocumentItemID AS ParentDocumentItemID,
                   T.ComponentProductID AS ProductID,
                   COALESCE(T.SuppliedQuantity, T.RequiredQuantity) AS Quantity,
                   T.RequiredQuantity AS RequestedQuantity,
                   COALESCE(T.SuppliedQuantity, 0) AS ProducedQuantity,
                   T.UnitPrice,
                   COALESCE(T.SuppliedQuantity, T.RequiredQuantity) * T.UnitPrice AS Subtotal,
                   T.Description AS ProductName,
                   T.ProductKey,
                   T.Unit,
                   P.ClaveUnidad,
                   P.ClaveProdServ,
                   P.TaxTypeID,
                   CAST(0 AS DECIMAL(18,4)) AS DiscountPerc,
                   CAST(0 AS DECIMAL(18,4)) AS RetentionPerc,
                   CAST(1 AS INT) AS TipoCaptura,
                   CASE WHEN T.SuppliedQuantity IS NULL
                        THEN 'COMPONENTE DE PAQUETE - PENDIENTE'
                        ELSE 'COMPONENTE DE PAQUETE - SURTIDO' END AS Comments,
                   T.ProductTypeIDCayal,
                   CASE WHEN T.SuppliedQuantity IS NULL THEN 0 ELSE 4 END
                       AS ItemProductionStatusModified
            FROM dbo.docDocumentItemOrderComponentCayal T
            INNER JOIN dbo.orgProduct P ON P.ProductID = T.ComponentProductID
            WHERE T.OrderDocumentID = ?
              AND T.DeletedOn IS NULL
            ORDER BY T.DocumentItemID, T.TransactionComponentID
            """,
            (order_document_id,),
        ) or []

    def buscar_partidas_pedido_finalizadas(self, order_document_id):
        """Obtiene el resultado persistido por producción, incluso tras facturar."""
        return self.base_de_datos.fetchall(
            """
            DECLARE @OrderDocumentID INT = ?
            SELECT *
            FROM [dbo].[zvwBuscarPartidasFinalizadasPedidoCayal-DocumentID](
                @OrderDocumentID
            )
            """,
            (order_document_id,),
        ) or []

    def buscar_partidas_pedido_capturadas(self, order_document_id):
        consulta =self.base_de_datos.fetchall("SELECT * FROM [dbo].[zvwBuscarPartidasPedidoCayal-DocumentID](?)",
                                              (order_document_id,))
        if not consulta:
            return
        return consulta

    def buscar_productos_ofertados_cliente(self):

        consulta_productos_ofertados = self.base_de_datos.buscar_productos_en_oferta()
        productos_ids = [reg['ProductID'] for reg in consulta_productos_ofertados]

        productos_ids = list(set(productos_ids))

        consulta_productos = self.buscar_info_productos_por_ids(productos_ids)
        consulta_procesada = self.agregar_impuestos_productos(consulta_productos)
        self.consulta_productos_ofertados = consulta_productos_ofertados
        self.consulta_productos = consulta_procesada
        self.consulta_productos_ofertados_btn = consulta_procesada
        self.products_ids_ofertados = productos_ids

        return consulta_procesada

    def buscar_productos(self, termino_buscado, tipo_busqueda):

        if termino_buscado != '' and termino_buscado:

            if tipo_busqueda == 'Término':
                return self.base_de_datos.buscar_product_id_termino(termino_buscado)

            if tipo_busqueda == 'Línea':
                return self.base_de_datos.buscar_product_id_linea(termino_buscado)

            return False

    def obtener_product_ids_consulta(self, consulta_productos):
        product_ids = [producto['ProductID'] for producto in consulta_productos]

        if len(product_ids) == 1:
            return product_ids[0]

        return product_ids

    def buscar_info_productos_por_ids(self, productos_ids, no_en_venta=None):

        if no_en_venta:
            return self.base_de_datos.buscar_info_productos(productos_ids,
                                                            no_en_venta=True)
        return self.base_de_datos.buscar_info_productos(productos_ids)

    def agregar_impuestos_productos(self, consulta_productos):
        consulta_procesada = []
        for producto in consulta_productos:
            producto_procesado = self.utilerias.calcular_precio_con_impuesto_producto(producto)
            consulta_procesada.append(producto_procesado)
        return consulta_procesada

    def buscar_informacion_producto(self, product_id):
        info_producto = [producto for producto in self.consulta_productos
                         if product_id == producto['ProductID']]

        return info_producto[0] if info_producto else {}

    def confirmar_transferencia(self, user_id, order_document_id):
        self.base_de_datos.command(
            """
            UPDATE docDocumentOrderCayal 
            SET 
                PaymentConfirmedID = 3,
                PaymentConfirmedAt = GETDATE(),
                PaymentConfirmedBy = ?
            WHERE OrderDocumentID = ?
            """,
            (user_id, order_document_id)
        )

    def afectar_bitacora(self, order_document_id, user_id, comentario, change_type_id):

        self.base_de_datos.insertar_registro_bitacora_pedidos(order_document_id=order_document_id,
                                                               change_type_id=change_type_id,
                                                               user_id=user_id,
                                                               comments=comentario)

    def obtener_comentario_pedido(self, order_document_id):
        return self.base_de_datos.fetchone(
            'SELECT CommentsOrder FROM docDocumentOrderCayal WHERE OrderDocumentID = ?',
            (order_document_id,))

    def actualizar_comentario_document_id(self, comentario_a_insertar, document_id):
        self.base_de_datos.command(
            'UPDATE docDocument SET Comments = ?, UserID = NULL WHERE DocumentID =?',
            (comentario_a_insertar, document_id)
        )

    def obtener_info_taras_pedido(self, order_document_id):
        return self.base_de_datos.fetchall("""
                        SELECT ISNULL(P.FolioPrefix,'') + ISNULL(P.Folio,'') AS PedFolio, 
                               TP.Prefix AS TaraPrefix, 
                               T.NumberTara
                        FROM docDocumentOrderCayal P
                        INNER JOIN docDocumentTarasOrdersCayal T ON P.OrderDocumentID = T.OrderDocumentID
                        INNER JOIN OrderTarasCayal TP ON T.TaraTypeID = TP.TaraTypeID
                        WHERE P.OrderDocumentID = ?
                    """, (order_document_id,))

    def obtener_status_entrega_pedido(self, order_document_id):
        consulta = self.base_de_datos.fetchall("""
                        SELECT
                            CASE
                            WHEN DeliveryPromise IS NULL THEN 0 ELSE 1 END StatusEntrega,
                            DeliveryPromise FechaEntrega,
                            ISNULL(FolioPrefix,'')+ISNULL(Folio,'') DocFolio,
                            StatusID
                        FROM docDocumentOrderCayal 
                        WHERE OrderDocumentID = ?
                        """, (order_document_id,))
        if not consulta:
            return {}

        return {
            'status_entrega': consulta[0]['StatusEntrega'],
            'fecha_entrega': consulta[0]['FechaEntrega'],
            'doc_folio': consulta[0]['DocFolio'],
            'status_id': consulta[0]['StatusID'],
        }

    def obtener_areas_imprimibles(self, order_document_id):
        return set(self.base_de_datos.fetchone("""
                                    SELECT PT.Value
                                    FROM docDocumentOrderCayal P INNER JOIN
                                        OrdersProductionTypesCayal PT ON P.ProductionTypeID = PT.ProductionTypesID
                                    WHERE P.OrderDocumentID = ?
                                """, (order_document_id,)))

    def obtener_directorio_reportes(self):

        sistema = platform.system()

        if sistema == "Windows":
            directorio = os.path.join(os.getenv("USERPROFILE"), "Documents")

        elif sistema in ["Darwin", "Linux"]:  # macOS y Linux
            directorio = os.path.join(os.getenv("HOME"), "Documents")

        else:
            directorio = tempfile.gettempdir()  # como último recurso

        if not os.path.exists(directorio):
            os.makedirs(directorio)

        return directorio

    def obtener_partidas_pedido(self, order_document_id):
        return self.base_de_datos.buscar_partidas_pedidos_produccion_cayal(
            order_document_id, partidas_eliminadas=False, partidas_producidas=True)

    def desglosar_paquetes_para_ticket(self, order_document_id, partidas):
        """Sustituye padres promocionales por ingredientes sólo para impresión."""
        componentes = self.base_de_datos.fetchall(
            """
            WITH PackageItems AS (
                SELECT I.DocumentItemID, I.ProductID, I.Quantity
                FROM dbo.docDocumentItemOrderCayal I
                INNER JOIN dbo.orgProduct P ON P.ProductID = I.ProductID
                WHERE I.DocumentID = ? AND I.DeletedOn IS NULL
                  AND P.ProductTypeID = 3
            )
            SELECT PI.DocumentItemID AS ParentDocumentItemID,
                   T.ComponentProductID AS ProductID,
                   T.ProductKey, T.Description AS ProductName,
                   T.RequiredQuantity AS Quantity,
                   T.Unit, T.ProductTypeIDCayal,
                   CAST(0 AS DECIMAL(18,4)) AS CayalPiece,
                   CONCAT('INGREDIENTE DE PAQUETE ', T.ParentProductID) AS Comments,
                   CAST(0 AS INT) AS ItemProductionStatusModified
            FROM PackageItems PI
            INNER JOIN dbo.docDocumentItemOrderComponentCayal T
                ON T.DocumentItemID = PI.DocumentItemID
            WHERE T.DeletedOn IS NULL

            UNION ALL

            SELECT PI.DocumentItemID,
                   PC.ComponentProductID,
                   CP.ProductKey, PC.Description,
                   PC.Quantity * PI.Quantity,
                   PC.Unit, CP.ProductTypeIDCayal,
                   CAST(0 AS DECIMAL(18,4)),
                   CONCAT('INGREDIENTE DE PAQUETE ', PI.ProductID),
                   CAST(0 AS INT)
            FROM PackageItems PI
            INNER JOIN dbo.orgProductComponent PC ON PC.ProductID = PI.ProductID
            INNER JOIN dbo.orgProduct CP ON CP.ProductID = PC.ComponentProductID
            WHERE NOT EXISTS (
                SELECT 1 FROM dbo.docDocumentItemOrderComponentCayal T
                WHERE T.DocumentItemID = PI.DocumentItemID
            )
            ORDER BY ParentDocumentItemID, ProductName
            """,
            (order_document_id,),
        ) or []
        if not componentes:
            return partidas

        ids_padre = {
            int(componente['ParentDocumentItemID']) for componente in componentes
        }
        normales = [
            partida for partida in partidas
            if int(partida.get('DocumentItemID', 0) or 0) not in ids_padre
        ]
        return normales + componentes

    def buscar_productos_no_surtidos(self, fecha_inicial, fecha_final=None):
        fecha_final = fecha_final or fecha_inicial
        return self.base_de_datos.fetchall(
            """
            EXEC dbo.sp_ProductosNoSurtidosPorPeriodo
                @FechaInicio = ?,
                @FechaFin = ?;
            """,
            (fecha_inicial, fecha_final),
        ) or []

    def buscar_clientes_sin_compra(self, dias_sin_compra=90):
        return self.base_de_datos.fetchall(
            """
            SELECT
                E.BusinessEntityID,
                UltimoDoc.UltimaFecha,
                DATEDIFF(DAY, UltimoDoc.UltimaFecha, GETDATE()) AS DiasSinCompra,
                E.OfficialName AS Cliente,
                Z.TipoRuta,
                UltimoDoc.DocFolio,
                UltimoDoc.Total,
                DatosContacto.Correo,
                DatosContacto.TelCasa,
                DatosContacto.TelCel,
                Seguimiento.CreatedOn AS UltimoSeguimiento,
                Seguimiento.UsuarioSeguimiento,
                Motivo.ItemValue AS MotivoSeguimiento,
                CASE
                    WHEN Seguimiento.CustomerFollowUpID IS NULL THEN 'Pendiente'
                    WHEN Seguimiento.Recovered = 1 THEN 'Sí'
                    ELSE 'No'
                END AS Recuperado,
                Seguimiento.Comments AS ComentarioSeguimiento
            FROM orgBusinessEntity E
            OUTER APPLY (
                SELECT TOP 1
                    D.DocumentID AS MaxDocumentID,
                    D.CreatedOn AS UltimaFecha,
                    D.Custom3 AS ZoneID,
                    D.Total,
                    ISNULL(D.FolioPrefix, '') + ISNULL(D.Folio, '') AS DocFolio
                FROM docDocument D
                WHERE D.BusinessEntityID = E.BusinessEntityID
                  AND D.ModuleID IN (21, 1400, 1316, 1319)
                  AND D.CancelledOn IS NULL
                ORDER BY D.CreatedOn DESC, D.DocumentID DESC
            ) UltimoDoc
            LEFT JOIN orgZone Z ON UltimoDoc.ZoneID = Z.ZoneID
            OUTER APPLY dbo.fn_ObtenerDatosContacto(E.BusinessEntityID) DatosContacto
            OUTER APPLY (
                SELECT TOP 1
                    S.CustomerFollowUpID,
                    S.CreatedOn,
                    S.Recovered,
                    S.Comments,
                    S.FollowUpReasonID,
                    U.UserName AS UsuarioSeguimiento
                FROM dbo.CustomerFollowUpCayal S
                LEFT JOIN engUser U ON U.UserID = S.UserID
                WHERE S.BusinessEntityID = E.BusinessEntityID
                ORDER BY S.CreatedOn DESC, S.CustomerFollowUpID DESC
            ) Seguimiento
            LEFT JOIN engrefcombo Motivo
                ON Motivo.CboGroupName = 'Seguimiento'
               AND Motivo.ItemData = Seguimiento.FollowUpReasonID
            WHERE E.BusinessEntityID NOT IN (9270, 8179, 6211)
              AND UltimoDoc.UltimaFecha < DATEADD(DAY, -?, GETDATE())
            ORDER BY E.BusinessEntityID
            """,
            (dias_sin_compra,),
        ) or []

    def obtener_motivos_seguimiento(self):
        return self.base_de_datos.fetchall(
            """
            SELECT ItemData, ItemValue
            FROM engrefcombo
            WHERE CboGroupName LIKE '%Seguimiento clientes%'
            ORDER BY ItemValue
            """
        ) or []

    def guardar_seguimiento_cliente(
            self, business_entity_id, motivo_seguimiento_id, comentario,
            recuperado,
    ):
        return self.base_de_datos.command(
            """
            INSERT INTO dbo.CustomerFollowUpCayal
                (BusinessEntityID, UserID, FollowUpReasonID, Comments, Recovered)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                business_entity_id,
                self.user_id,
                motivo_seguimiento_id,
                comentario,
                bool(recuperado),
            ),
        )

    def obtener_ultimo_usuario_modificacion(self, order_document_id):
        """Devuelve el autor del cambio más reciente que alteró el pedido."""
        marcadores = ', '.join('?' for _ in self.TIPOS_CAMBIO_MODIFICACION)
        parametros = (
            order_document_id,
            *self.TIPOS_CAMBIO_MODIFICACION,
        )
        return self.base_de_datos.fetchone(
            f"""
            SELECT TOP 1 U.UserName
            FROM CayalOrdersChangeLog LO
            INNER JOIN engUser U ON U.UserID = LO.CreatedBy
            WHERE LO.OrderDocumentID = ?
              AND LO.ChangeTypeID IN ({marcadores})
            ORDER BY LO.CreatedOn DESC
            """,
            parametros,
        )

    @staticmethod
    def obtener_capturista_ticket(pedido):
        """Devuelve siempre al usuario que capturó originalmente el pedido."""
        return pedido.get('Captura', '')

    def obtener_ruta_y_colonia_pedido(self, order_document_id):
        consulta = self.base_de_datos.fetchall(
            """
            SELECT Z.ZoneName, DT.City
            FROM docDocumentOrderCayal D INNER JOIN
                orgZone Z ON D.ZoneID = D.ZoneID INNER JOIN
                orgAddressDetail DT ON D.AddressDetailID = DT.AddressDetailID
            WHERE OrderDocumentID = ? AND D.ZoneID = Z.ZoneID
            """,
            (order_document_id,)
        )
        if consulta:
            valores = consulta[0]
            ruta = valores.get('ZoneName', '')
            ruta = self.utilerias.limitar_caracteres(ruta, 22)

            colonia = valores.get('City', '')

            return ruta, colonia

        return '', ''

    def afectar_bitacora_impresion(self, ticket, order_document_id):

        change_type_id = 12
        user_name = self.base_de_datos.buscar_nombre_de_usuario(self.user_id)
        comentario = f"{user_name}-{ticket.pedido}-{ticket.areas}"

        self.base_de_datos.insertar_registro_bitacora_pedidos(order_document_id,
                                                              change_type_id=change_type_id,
                                                              comments=comentario,
                                                              user_id=self.user_id)

    def actualizar_tablas_impresion(self, ticket, order_document_id):

        areas = ticket.areas

        if 'Minisuper' in areas:
            self.base_de_datos.command(
                'UPDATE docDocumentOrderCayal SET StorePrintedOn=GETDATE(), StorePrintedBy=? WHERE OrderDocumentID = ?',
                (self.user_id, order_document_id)
            )

        if 'Almacen' in areas:
            self.base_de_datos.command(
                'UPDATE docDocumentOrderCayal SET WarehousePrintedOn=GETDATE(), WarehousePrintedBy=? WHERE OrderDocumentID = ?',
                (self.user_id, order_document_id)
            )

        if 'Produccion' in areas:
            self.base_de_datos.command(
                'UPDATE docDocumentOrderCayal SET ProductionPrintedOn=GETDATE(), ProductionPrintedBy=? WHERE OrderDocumentID = ?',
                (self.user_id, order_document_id)
            )

    def mandar_pedido_a_producir(self, order_document_id):
        self.base_de_datos.command("""
                            -- Las eliminaciones permanecen visibles en rojo
                            -- mientras el pedido esta abierto. Se consolidan
                            -- justo antes de iniciar produccion.
                            UPDATE docDocumentItemOrderCayal
                               SET DeletedOn = GETDATE()
                             WHERE DocumentID = ?
                               AND ItemProductionStatusModified = 3
                               AND DeletedOn IS NULL

                            -- Altas y ediciones abiertas pasan a ser la linea
                            -- base contra la que se medira la produccion.
                            UPDATE docDocumentItemOrderCayal
                               SET ItemProductionStatusModified = 0
                             WHERE DocumentID = ?

                             UPDATE docDocumentOrderCayal SET SentToPrepare = GETDATE(),
                                                            SentToPrepareBy = ?,
                                                            StatusID = 2,
                                                            WithFrozenProducts = CASE
                                                                WHEN EXISTS (
                                                                    SELECT 1
                                                                      FROM docDocumentItemOrderCayal I
                                                                      INNER JOIN orgProduct P
                                                                              ON P.ProductID = I.ProductID
                                                                     WHERE I.DocumentID = ?
                                                                       AND I.DeletedOn IS NULL
                                                                       AND ISNULL(P.FrozenProduct, 0) = 1
                                                                ) THEN 1
                                                                ELSE ISNULL(WithFrozenProducts, 0)
                                                            END,
                                                            UserID = NULL,
                                                            PriorityID = (Case WHEN OrderTypeID = 1 THEN 1 ELSE 2 END)
                            WHERE OrderDocumentID = ?
                        """, (
                            order_document_id,
                            order_document_id,
                            self.user_id,
                            order_document_id,
                            order_document_id,
                        ))

        comentario = f'Enviado a producir por {self.user_name}.'
        self.base_de_datos.insertar_registro_bitacora_pedidos(order_document_id=order_document_id,
                                                              change_type_id=2,
                                                              user_id=self.user_id,
                                                              comments=comentario)

    def afectar_bitacora_de_cambios_en_pedidos(self, document_id, order_document_ids):

        folio = self.base_de_datos.fetchone(
            "SELECT ISNULL(FolioPrefix,'')+ISNULL(Folio,'') DocFolio FROM docDocument WHERE DocumentID = ?",
            (document_id,))
        comentario = f"Documento creado por {self.user_name} - {folio}"

        for order_document_id in order_document_ids:
            self.base_de_datos.insertar_registro_bitacora_pedidos(order_document_id,
                                                                  change_type_id=4,
                                                                  comments=comentario,
                                                                  user_id=self.user_id)

            self.base_de_datos.command(
                """
                UPDATE docDocumentOrderCayal 
                SET 
                    SentToInvoice = CASE 
                        WHEN SentToInvoice IS NULL THEN GETDATE() 
                        ELSE SentToInvoice 
                    END,
                    SentToInvoiceBy = CASE 
                        WHEN SentToInvoiceBy > 0 THEN SentToInvoiceBy 
                        ELSE ? 
                    END
                WHERE OrderDocumentID = ?;
                """,
                (self.user_id, order_document_id)
            )

    def crear_cabecera_factura_mayoreo(
            self, document_type_id, way_to_pay_id, fila, relacionar_pedido=True):
        document_id = self.base_de_datos.crear_documento(
            document_type_id,
            'FM',  # prefijo mayoreo
            fila['BusinessEntityID'],
            21,  # modulo facturas mayoreo
            fila['CaptureBy'],  # valor de quien captura el pedido
            fila['DepotID'],
            fila['AddressDetailID'],
            self.user_id,  # valor de quien crea el documento (envía a timbrar)
            way_to_pay_id
        )

        # Otros aplicativos del ERP esperan un entero en este campo. Las
        # refacturaciones históricas se identifican como desligadas con 0.
        order_document_id = fila['OrderDocumentID'] if relacionar_pedido else 0

        # El documento queda disponible para el flujo normal del ERP; ya no
        # necesita la bandera temporal que lo reservaba para el script externo.
        self.base_de_datos.command(
            'UPDATE docDocument SET ExportID = 1, OrderDocumentID = ? WHERE DocumentID = ?',
            (order_document_id, document_id)
        )

        return document_id

    def insertar_partidas_documento(self, order_document_id, document_id, partidas, total_documento, address_detail_id):
        if any(int(p.get('ProductTypeID', 0) or 0) == 3 for p in partidas):
            disponible = self.base_de_datos.fetchone(
                "SELECT CASE WHEN OBJECT_ID("
                "'dbo.sp_SincronizarKardexPaqueteCayal', 'P') IS NULL "
                "OR COL_LENGTH('dbo.docDocumentItem', "
                "'OrderPackageDocumentItemID') IS NULL "
                "OR OBJECT_ID('dbo.docDocumentItemOrderComponentCayal', 'U') IS NULL "
                "THEN 0 ELSE 1 END"
            )
            if not disponible:
                raise ValueError(
                    'Falta instalar el control de kardex para paquetes. '
                    'Ejecute el script 02 antes de facturar.'
                )
        if total_documento < 200:
            order_delivery_type_id = self.base_de_datos.fetchone(
                'SELECT OrderDeliveryTypeID FROM docDocumentOrderCayal WHERE OrderDocumentID = ?',
                                         (order_document_id,))

            # La entrega a domicilio agrega el servicio; si el cliente viene
            # (OrderDeliveryTypeID = 2), se omite.
            if order_delivery_type_id == 1:
                self.insertar_servicio_a_docimicilio(document_id, address_detail_id)

        for partida in partidas:
            if int(partida.get('ProductTypeID', 0) or 0) == 3:
                self._insertar_paquete_facturado(document_id, partida)
            else:
                self._insertar_partida_normal(document_id, partida)

    def _parametros_partida_fiscal(self, document_id, partida):
        """Parámetros básicos, sin depender de opcionales posicionales."""
        return (
            document_id,
            partida['ProductID'],
            2,  # depot_id
            partida['Quantity'],
            partida['UnitPrice'],
            0,  # costo
            partida['Subtotal'],
            partida['TipoCaptura'],
            21,  # módulo de facturación
            partida.get('Comments', ''),
        )

    def _insertar_partida_normal(self, document_id, partida):
        parametros = self._parametros_partida_fiscal(document_id, partida)
        parametros += (
            int(partida.get('IsComponent', 0) or 0),
            partida.get('OrderComponentTransactionID'),
        )
        return self.base_de_datos.insertar_partida_documento_cayal(parametros)

    def _insertar_paquete_facturado(self, document_id, partida):
        """Inserta el padre fiscal y confirma su kardex desde el pedido."""
        order_document_item_id = int(partida.get('DocumentItemID', 0) or 0)
        if order_document_item_id <= 0:
            raise ValueError('No se encontró la partida origen del paquete.')

        fiscal_document_item_id = None
        try:
            fiscal_document_item_id = (
                self.base_de_datos.insertar_partida_documento_cayal(
                    self._parametros_partida_fiscal(document_id, partida)
                )
            )
            if not fiscal_document_item_id:
                raise RuntimeError(
                    'La inserción no devolvió el identificador de la partida '
                    'fiscal del paquete.'
                )

            self.base_de_datos.exec_stored_procedure(
                'sp_SincronizarKardexPaqueteCayal',
                (
                    int(document_id),
                    int(fiscal_document_item_id),
                    order_document_item_id,
                    0,
                    self.user_id,
                ),
                sin_resultados=True,
            )
            return int(fiscal_document_item_id)
        except Exception:
            if fiscal_document_item_id:
                self._revertir_paquete_facturado(
                    document_id, fiscal_document_item_id
                )
            raise

    def _revertir_paquete_facturado(
            self, document_id, fiscal_document_item_id):
        """Compensa el alta si no fue posible crear el kardex del paquete."""
        try:
            self.base_de_datos.exec_stored_procedure(
                'zvwBorrarPartidasDocumentoCayal',
                (
                    int(document_id),
                    21,
                    int(fiscal_document_item_id),
                    self.user_id,
                ),
                sin_resultados=True,
            )
        except Exception:
            logging.exception(
                'No fue posible revertir la partida fiscal del paquete %s.',
                fiscal_document_item_id,
            )

    def validar_paquetes_surtidos(self, order_document_id, partidas):
        """Valida el surtido sin sustituir la partida fiscal del paquete."""
        padres = self.base_de_datos.fetchall(
            """
            SELECT I.DocumentItemID
            FROM dbo.docDocumentItemOrderCayal I
            INNER JOIN dbo.orgProduct P ON P.ProductID = I.ProductID
            WHERE I.DocumentID = ? AND P.ProductTypeID = 3
              AND I.DeletedOn IS NULL
            """,
            (order_document_id,),
        ) or []
        ids_padre = {int(p['DocumentItemID']) for p in padres}
        if not ids_padre:
            return partidas

        disponible = self.base_de_datos.fetchone(
            "SELECT CASE WHEN OBJECT_ID("
            "'dbo.sp_SincronizarKardexPaqueteCayal', 'P') IS NULL "
            "OR COL_LENGTH('dbo.docDocumentItem', "
            "'OrderPackageDocumentItemID') IS NULL "
            "OR OBJECT_ID('dbo.docDocumentItemOrderComponentCayal', 'U') IS NULL "
            "THEN 0 ELSE 1 END"
        )
        if not disponible:
            raise ValueError(
                'Falta instalar el control de kardex para paquetes. '
                'Ejecute el script 02 antes de facturar.'
            )

        pendientes = self.base_de_datos.fetchall(
            """
            SELECT DISTINCT DocumentItemID
            FROM dbo.docDocumentItemOrderComponentCayal
            WHERE OrderDocumentID = ? AND DeletedOn IS NULL
              AND (SuppliedQuantity IS NULL OR FulfillmentRecordedOn IS NULL)
            """,
            (order_document_id,),
        ) or []
        ids_pendientes = {int(p['DocumentItemID']) for p in pendientes}
        if ids_pendientes:
            raise ValueError(
                'No se puede generar el documento porque existen paquetes '
                f'pendientes de surtir: {sorted(ids_pendientes)}'
            )

        componentes = self.base_de_datos.fetchall(
            """
            SELECT DISTINCT T.DocumentItemID
            FROM dbo.docDocumentItemOrderComponentCayal T
            WHERE T.OrderDocumentID = ? AND T.DeletedOn IS NULL
              AND T.SuppliedQuantity > 0
              AND T.FulfillmentRecordedOn IS NOT NULL
            """,
            (order_document_id,),
        ) or []
        padres_completos = {int(c['DocumentItemID']) for c in componentes}
        if not ids_padre.issubset(padres_completos):
            faltantes = sorted(ids_padre - padres_completos)
            raise ValueError(
                'No se puede generar el documento porque existen paquetes sin '
                f'componentes surtidos: {faltantes}'
            )
        # La consulta operativa puede devolver los ingredientes usando el
        # DocumentItemID del paquete. Para totalizar y facturar se reemplaza
        # exclusivamente ese desglose por la partida padre capturada.
        partidas_capturadas = self.base_de_datos.fetchall(
            "SELECT * FROM [dbo].[zvwBuscarPartidasPedidoCayal-DocumentID](?)",
            (order_document_id,),
        ) or []
        padres_fiscales = [
            dict(partida) for partida in partidas_capturadas
            if int(partida.get('DocumentItemID', 0) or 0) in ids_padre
               and int(partida.get('ProductTypeID', 0) or 0) == 3
        ]
        ids_padres_fiscales = {
            int(partida.get('DocumentItemID', 0) or 0)
            for partida in padres_fiscales
        }
        if ids_padres_fiscales != ids_padre:
            faltantes = sorted(ids_padre - ids_padres_fiscales)
            raise ValueError(
                'No se encontró la partida fiscal de los siguientes paquetes: '
                f'{faltantes}'
            )

        partidas_normales = [
            dict(partida) for partida in partidas
            if int(partida.get('DocumentItemID', 0) or 0) not in ids_padre
        ]
        return partidas_normales + padres_fiscales

    def insertar_servicio_a_docimicilio(self, document_id, address_detail_id):
        precio_servicio = self.base_de_datos.fetchone(
            'SELECT * FROM [dbo].[zvwBuscarCargoEnvio-AddressDetailID](?)',
            (address_detail_id,))

        precio_servicio_sin_impuesto = self.utilerias.calcular_monto_sin_iva(precio_servicio)
        parametros = (
            document_id,
            5606,  # product_id
            2,  # depot_id
            1,
            precio_servicio_sin_impuesto,
            0,  # costo,
            precio_servicio_sin_impuesto,
            0,  # tipo captura
            21  # modulo
        )
        self.base_de_datos.insertar_partida_documento_cayal(parametros)
        self.base_de_datos.command(
            'UPDATE docDocument SET WithDelivery = 1 WHERE DocumentID = ?',
            (document_id,),
        )

    def crear_comentario_taras(self, order_document_ids):
        comentario = ''

        for order in order_document_ids:
            consulta = self.obtener_info_taras_pedido(order)

            if not consulta:
                continue

            # Obtener el folio del pedido
            folio = consulta[0]['PedFolio']
            taras = []

            # Generar la lista de taras
            for tara in consulta:
                tara_type = tara['TaraPrefix']
                number_tara = tara['NumberTara']
                taras.append(f"{tara_type}{number_tara}")

            # Crear la cadena para este pedido
            taras_str = ",".join(taras)  # Concatenar las taras separadas por comas
            comentario += f"{folio}->{taras_str}; "

        # Eliminar el último espacio y punto y coma si existe
        comentario = comentario.strip("; ")
        return comentario

    def crear_comentario_entrega(self, order_document_ids):
        comentario = ''  # Inicia el comentario vacío
        delivery_forms = []
        info_delivery = {}
        for pedido in order_document_ids:
            consulta = self.base_de_datos.buscar_info_documento_pedido_cayal(pedido)
            if consulta:
                info_pedido = consulta[0]
                # Extraer la información necesaria
                order_delivery_type_id = info_pedido['OrderDeliveryTypeID']
                if order_delivery_type_id == 1:
                    continue

                doc_folio = info_pedido['DocFolio']
                delivery_form = 'VIENE' if order_delivery_type_id == 2 else ''

                delivery_forms.append(delivery_form)
                info_delivery[doc_folio] = delivery_form

        if len(delivery_forms) == 1:
            return list(delivery_forms)[0]

        else:
            comentarios = []
            for folio, delivery_form in info_delivery.items():
                comentarios.append(f"{folio} {delivery_form}")

            comentario = ", ".join(comentarios)
            return comentario

    def crear_comentario_horarios(self, order_document_ids):
        comentario = ''  # Inicia el comentario vacío

        for pedido in order_document_ids:
            consulta = self.base_de_datos.buscar_info_documento_pedido_cayal(pedido)
            if consulta:
                info_pedido = consulta[0]

                # Extraer la información necesaria
                folio = info_pedido['DocFolio']
                he = info_pedido['DeliveryTime']
                hv = info_pedido['CreatedOnTime']

                # Agregar al comentario en el formato deseado
                comentario += f"HE:{he}\n"

        # Opcionalmente, eliminar el salto de línea final
        return comentario.strip()

    def crear_comentario_forma_pago(self, order_document_ids):
        comentario = ''  # Inicia el comentario vacío

        payment_forms = []
        info_payment = {}
        for pedido in order_document_ids:
            consulta = self.base_de_datos.buscar_info_documento_pedido_cayal(pedido)
            if consulta:
                info_pedido = consulta[0]
                # Extraer la información necesaria
                doc_folio = info_pedido['DocFolio']
                payment_form = info_pedido['WayToPayID']
                total = info_pedido['Total']

                payment_forms.append(payment_form)
                info_payment[doc_folio] = (payment_form, total)

        payment_forms = set(payment_forms)

        if len(payment_forms) == 1:

            way_to_pay_id = list(payment_forms)[0]
            if way_to_pay_id == 5:
                return ''

            return self.base_de_datos.fetchone(
                'SELECT Comments FROM OrdersPaymentTermCayal WHERE PaymentTermID = ?',
                (list(payment_forms)[0])
            )
        else:
            comentarios = []
            for folio, (payment_form, total) in info_payment.items():
                if payment_form == 5:
                    continue

                comentario_pago = self.base_de_datos.fetchone(
                    'SELECT Comments FROM OrdersPaymentTermCayal WHERE PaymentTermID = ?',
                    (payment_form,)
                )
                if comentario_pago:
                    comentarios.append(f"{folio} {comentario_pago}")

            comentario = ", ".join(comentarios)
            return comentario

    def validar_credito_documento_cliente(self, business_entity_id, comentarios_documento,
                                         total_documento, document_id, order_document_ids=None):
        # Los totales ya están persistidos: nunca volver a descontar el total
        # recibido desde los pedidos; puede diferir tras impuestos y ajustes.
        resultado = evaluar_credito_documento(
            self.base_de_datos, document_id, order_document_ids,
        )
        return componer_comentarios(resultado, comentarios_documento)

    def relacionar_pedidos_con_facturas(self, document_id, order_document_id):
        self.base_de_datos.command(
            """
            DECLARE @DocumentID INT = ?
            DECLARE @OrderDocumentIDEntrada INT = ?
            DECLARE @OrderDocumentIDReal INT
            DECLARE @OrderTypeID INT
            DECLARE @RelatedOrderID INT
            DECLARE @OrderTypeIDRelacionado INT

            DECLARE @ClienteDocumento INT
            DECLARE @ClientePedido INT
            DECLARE @FechaDocumento DATE
            DECLARE @FechaPedido DATE

            SELECT
                @OrderTypeID = O.OrderTypeID,
                @RelatedOrderID = O.RelatedOrderID
            FROM dbo.docDocumentOrderCayal O
            WHERE O.OrderDocumentID = @OrderDocumentIDEntrada;

            IF @OrderTypeID IS NULL
            BEGIN
                THROW 50001, 'El OrderDocumentID recibido no existe en docDocumentOrderCayal.', 1;
            END;

            IF @OrderTypeID = 1
            BEGIN
                SET @OrderDocumentIDReal = @OrderDocumentIDEntrada;
            END
            ELSE IF @OrderTypeID IN (2, 3)
            BEGIN
                IF ISNULL(@RelatedOrderID, 0) <= 0
                BEGIN
                    THROW 50002, 'El anexo/cambio no tiene RelatedOrderID válido.', 1;
                END;

                SELECT
                    @OrderTypeIDRelacionado = O.OrderTypeID
                FROM dbo.docDocumentOrderCayal O
                WHERE O.OrderDocumentID = @RelatedOrderID;

                IF @OrderTypeIDRelacionado IS NULL
                BEGIN
                    THROW 50003, 'El pedido base relacionado no existe.', 1;
                END;

                IF @OrderTypeIDRelacionado <> 1
                BEGIN
                    THROW 50004, 'El RelatedOrderID no apunta a un pedido base válido.', 1;
                END;

                SET @OrderDocumentIDReal = @RelatedOrderID;
            END
            ELSE
            BEGIN
                THROW 50005, 'El tipo de orden recibido no puede relacionarse con factura.', 1;
            END;

            /* Validar documento usando la vista/función correcta para BusinessEntityID */
            SELECT
                @ClienteDocumento = X.BusinessEntityID
            FROM dbo.[zvwBuscarBusinessEntityID-DocumentID](@DocumentID) X;

            SELECT
                @FechaDocumento = CAST(D.CreatedOn AS DATE)
            FROM dbo.docDocument D
            WHERE D.DocumentID = @DocumentID;

            IF @ClienteDocumento IS NULL
            BEGIN
                THROW 50006, 'No fue posible resolver el BusinessEntityID correcto del documento.', 1;
            END;

            /* Validar pedido base */
            SELECT
                @ClientePedido = O.BusinessEntityID,
                @FechaPedido = CAST(O.CreatedOn AS DATE)
            FROM dbo.docDocumentOrderCayal O
            WHERE O.OrderDocumentID = @OrderDocumentIDReal;

            IF @ClientePedido IS NULL
            BEGIN
                THROW 50007, 'El pedido base no existe.', 1;
            END;

            /* Candado 1: mismo cliente */
            IF @ClienteDocumento <> @ClientePedido
            BEGIN
                THROW 50008, 'El documento y el pedido base pertenecen a clientes distintos.', 1;
            END;

            /* Candado 2: diferencia absurda de fechas */
            IF ABS(DATEDIFF(DAY, @FechaPedido, @FechaDocumento)) > 15
            BEGIN
                THROW 50009, 'El pedido base y el documento tienen una diferencia de fechas no válida para relacionarse.', 1;
            END;

            /* 1) Corregir SIEMPRE el origen del documento al pedido base */
            UPDATE dbo.docDocument
            SET OrderDocumentID = @OrderDocumentIDReal
            WHERE DocumentID = @DocumentID
              AND ISNULL(OrderDocumentID, 0) <> @OrderDocumentIDReal;

            /* 2) Relacionar SOLO el pedido base
                  Regla:
                  - si StatusID = 3 -> cambiar a 4
                  - si StatusID > 4 -> conservar
            */
            UPDATE dbo.docDocumentOrderCayal
            SET
                StatusID = CASE
                               WHEN StatusID = 3 THEN 4
                               ELSE StatusID
                           END,
                DocumentID = @DocumentID
            WHERE OrderDocumentID = @OrderDocumentIDReal;

            /* 3) Limpiar cualquier relación incorrecta previa en anexos/cambios */
            UPDATE dbo.docDocumentOrderCayal
            SET DocumentID = 0
            WHERE RelatedOrderID = @OrderDocumentIDReal
              AND OrderTypeID IN (2, 3)
              AND ISNULL(DocumentID, 0) <> 0;

            /* 4) Registrar relación si no existe */
            IF NOT EXISTS (
                SELECT 1
                FROM dbo.OrderInvoiceDocumentCayal
                WHERE OrderDocumentID = @OrderDocumentIDReal
                  AND DocumentID = @DocumentID
            )
            BEGIN
                INSERT INTO dbo.OrderInvoiceDocumentCayal (OrderDocumentID, DocumentID)
                VALUES (@OrderDocumentIDReal, @DocumentID);
            END
            """,
            (document_id, order_document_id)
        )

    def corregir_origen_documento_a_pedido_base(self, document_id, order_document_id):
        self.base_de_datos.command(
            """
            UPDATE dbo.docDocument
            SET OrderDocumentID = ?
            WHERE DocumentID = ?;
            """,
            (order_document_id, document_id)
        )

    def relacionar_pedido_con_pedidos(self, order_document_id, order):
        raise RuntimeError(
            'La función relacionar_pedido_con_pedidos está bloqueada porque '
            'no debe usarse en facturación. Relacionar pedidos entre sí mediante '
            'RelatedOrderID provoca inconsistencias en logística y panel.'
        )

    def convertir_anexo_a_pedido(self, order_document_id):
        """Desvincula únicamente órdenes elegibles al momento de actualizar."""
        return self.base_de_datos.command(
            """
            UPDATE docDocumentOrderCayal
            SET RelatedOrderID = 0, OrderTypeID = 1
            WHERE OrderDocumentID = ?
              AND OrderTypeID = 2
              AND StatusID = 3
              AND DeliveryPromise >= CONVERT(date, GETDATE())
              AND DeliveryPromise < DATEADD(day, 1, CONVERT(date, GETDATE()));
            SELECT @@ROWCOUNT AS Afectados;
            """,
            (order_document_id,),
        )

    def buscar_pedido_por_id(self, order_document_id):
        resultado = self.base_de_datos.fetchall(
            """
            SELECT 
                OrderDocumentID,
                RelatedOrderID,
                BusinessEntityID,
                OrderTypeID,
                StatusID AS TypeStatusID,
                DeliveryPromise,
                AddressDetailID
            FROM docDocumentOrderCayal
            WHERE OrderDocumentID = ?
            """,
            (order_document_id,)
        )

        if not resultado:
            return None

        return resultado[0]

    def actualizar_totales_pedido(self, order_document_id, sin_servicio_domicilio=True):
        consulta_partidas = self.base_de_datos.buscar_partidas_pedidos_produccion_cayal(
            order_document_id, partidas_producidas=True)

        # agregar_impuestos_productos delega en Utilerias.crear_partida, que
        # aplica las reglas fiscales de CAYAL a la cantidad completa: IVA,
        # IEPS, retenciones y redondeos.
        consulta_partidas_con_impuestos = self.utilerias.agregar_impuestos_productos(consulta_partidas)
        subtotal = self.utilerias.redondear_valor_cantidad_a_decimal(0)
        total_tax = self.utilerias.redondear_valor_cantidad_a_decimal(0)
        total = self.utilerias.redondear_valor_cantidad_a_decimal(0)

        for producto in consulta_partidas_con_impuestos:
            if int(producto['ProductID']) == 5606 and sin_servicio_domicilio:
                continue

            subtotal += self.utilerias.redondear_valor_cantidad_a_decimal(
                producto['subtotal']
            )
            total_tax += self.utilerias.redondear_valor_cantidad_a_decimal(
                producto['impuestos']
            )
            total += self.utilerias.redondear_valor_cantidad_a_decimal(
                producto['total']
            )

        self.base_de_datos.command(
            'UPDATE docDocumentOrderCayal SET SubTotal = ?, Total = ?, TotalTax = ? WHERE OrderDocumentID = ?',
            (subtotal, total, total_tax, order_document_id)
        )

    def obtener_numero_pedidos_fecha(self, fecha):
        return int(self.base_de_datos.fetchone(
            """
            SELECT COUNT(1)
            FROM docDocumentOrderCayal P
            INNER JOIN docDocument D ON P.OrderDocumentID = D.DocumentID
            WHERE P.StatusID IN (1,2,3)
              AND D.PrintedOn IS NOT NULL
              AND CAST(P.DeliveryPromise AS date) = CAST(? AS date)
            """,
            (fecha,)))

    def obtener_numero_pedidos_transferencia_fecha(self, fecha):
        return int(self.base_de_datos.fetchone(
            """
            SELECT COUNT(1)
            FROM docDocumentOrderCayal
            WHERE PaymentConfirmedID = 2
              AND CAST(DeliveryPromise AS date) = CAST(? AS date)
            """,
            (fecha,)))

    def obtener_pedidos_por_puntualidad_fecha(self, fecha):
        # 3) Buckets de puntualidad (<=15, 16-30, >30)
        return  self.base_de_datos.fetchall(
            """
              ;WITH Base AS (
                SELECT
                    P.OrderDocumentID,
                    ScheduledDT =
                        CAST(CAST(P.DeliveryPromise AS date) AS datetime)
                        + CAST(TRY_CONVERT(time(0), H.Value) AS datetime)
                FROM dbo.docDocumentOrderCayal AS P
                INNER JOIN dbo.OrderSchedulesCayal AS H
                    ON P.ScheduleID = H.ScheduleID
                WHERE CAST(P.DeliveryPromise AS date) = CAST(? AS date)
                  AND P.StatusID IN (2, 16, 17, 18)  -- panel logística; ajusta si aplica
                  AND TRY_CONVERT(time(0), H.Value) IS NOT NULL
            )
            SELECT
                SUM(CASE WHEN DATEDIFF(MINUTE, GETDATE(), ScheduledDT) <= 15 THEN 1 ELSE 0 END) AS RestLeq15,
                SUM(CASE WHEN DATEDIFF(MINUTE, GETDATE(), ScheduledDT) BETWEEN 16 AND 30 THEN 1 ELSE 0 END) AS Rest16to30,
                SUM(CASE WHEN DATEDIFF(MINUTE, GETDATE(), ScheduledDT) < -30 THEN 1 ELSE 0 END) AS LateGt30
            FROM Base;
            """,
            (fecha,)
        )

    def buscar_info_cliente_seleccionado(self, business_entity_id):
        return self.base_de_datos.fetchall("""
              SELECT *
              FROM [dbo].[zvwBuscarInfoCliente-BusinessEntityID](?)
            """, (business_entity_id,))
