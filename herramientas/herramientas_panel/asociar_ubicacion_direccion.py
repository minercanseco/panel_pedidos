"""Asociar la captura de una entrega a su dirección y registrar la bitácora del cliente."""
import math
from herramientas.herramientas_panel.minimapa_entregas import coordenadas_validas


def validar_asociacion(fila):
    coords = coordenadas_validas(fila.get('DeliveryLatitude'), fila.get('DeliveryLongitude'))
    if not fila.get('DeliveredToClientDate') or coords is None:
        raise ValueError('Seleccione una entrega realizada con coordenadas GPS válidas.')
    if int(fila.get('AddressDetailID') or 0) <= 0 or int(fila.get('OrderDocumentID') or 0) <= 0:
        raise ValueError('El pedido no tiene una dirección de cliente válida para asociar.')
    valor = fila.get('DeliveryAccuracyMeters')
    try:
        precision = None if valor is None else float(valor)
        if precision is not None and (not math.isfinite(precision) or not 0 <= precision <= 200):
            raise ValueError
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('La captura requiere una precisión GPS de hasta 200 metros.') from exc
    # Importación local para compartir exactamente los criterios del seguimiento.
    from herramientas.herramientas_panel.evaluacion_entregas_gps import entrega_en_cedis, ubicacion_coincidente
    if entrega_en_cedis(fila):
        raise ValueError('No se puede asociar una entrega realizada en CEDIS al domicilio del cliente.')
    if ubicacion_coincidente(fila):
        raise ValueError('La entrega ya coincide con la ubicación de la dirección. No requiere asociación.')
    return coords[0], coords[1], precision


def _ejecutar_confirmacion(db, sql, parametros):
    """Cayal.fetchall solo lee el primer SELECT; consumir todos los resultados de la bitácora."""
    cadena = vars(db).get('_BaseDatos__conexion_base_de_datos')
    if not cadena:
        # Adaptadores alternativos pueden implementar fetchall con soporte para lotes.
        return db.fetchall(sql, parametros)
    import pyodbc
    conexion = pyodbc.connect(cadena)
    try:
        cursor = conexion.cursor()
        cursor.execute(sql, parametros)
        confirmacion = []
        while True:
            if cursor.description is not None:
                columnas = [columna[0] for columna in cursor.description]
                filas = cursor.fetchall()
                if 'AsociacionConfirmada' in columnas and 'AddressDetailID' in columnas:
                    confirmacion = [dict(zip(columnas, fila)) for fila in filas]
            if not cursor.nextset():
                break
        if not confirmacion:
            raise ValueError('SQL no devolvió la confirmación final de la asociación.')
        # Terminar todos los resultados antes de confirmar la conexión evita ignorar errores tardíos.
        conexion.commit()
        return confirmacion
    except Exception:
        conexion.rollback()
        raise
    finally:
        conexion.close()


def asociar_ubicacion_direccion(db, fila, usuario_id):
    lat, lon, precision = validar_asociacion(fila)
    if not usuario_id or int(usuario_id) <= 0:
        raise ValueError('No se identificó al usuario responsable de la ubicación.')
    resultado = _ejecutar_confirmacion(db, '''
SET NOCOUNT ON;
SET XACT_ABORT ON;
DECLARE @Lat decimal(10,7) = ?, @Lon decimal(10,7) = ?, @Precision decimal(10,2) = ?,
        @AddressID int = ?, @OrderID int = ?, @UserID int = ?,
        @ExpectedLat decimal(10,7) = ?, @ExpectedLon decimal(10,7) = ?;
DECLARE @CustomerID int, @UserName nvarchar(255), @Anterior nvarchar(max),
        @Nuevo nvarchar(max), @Incidencia nvarchar(100), @IncidenciaID int;
DECLARE @Cambios TABLE (Latitude decimal(10,7), Longitude decimal(10,7), AccuracyMeters decimal(10,2));
BEGIN TRY
    BEGIN TRANSACTION;
    SELECT @CustomerID = BusinessEntityID FROM dbo.docDocumentOrderCayal WITH (UPDLOCK, HOLDLOCK)
    WHERE OrderDocumentID = @OrderID AND AddressDetailID = @AddressID;
    SELECT @UserName = UserName FROM dbo.engUser WHERE UserID = @UserID;
    IF @CustomerID IS NULL OR NULLIF(LTRIM(RTRIM(@UserName)), '') IS NULL
        THROW 51006, 'No se pudo validar el cliente, la dirección o el usuario. Actualice el seguimiento.', 1;
    -- Revalidar con los datos actuales antes de permitir que el operador cambie el domicilio.
    IF NOT EXISTS (SELECT 1 FROM dbo.docDocumentOrderCayal
                   WHERE OrderDocumentID = @OrderID AND DeliveredToClientDate IS NOT NULL
                     AND CAST(DeliveryLatitude AS decimal(10,7)) = @Lat
                     AND CAST(DeliveryLongitude AS decimal(10,7)) = @Lon
                     AND (CAST(DeliveryAccuracyMeters AS decimal(10,2)) = @Precision
                          OR (DeliveryAccuracyMeters IS NULL AND @Precision IS NULL)))
        THROW 51008, 'La captura GPS cambió. Actualice antes de asociar.', 1;
    DECLARE @Referencias TABLE (Tipo varchar(10), Latitude float, Longitude float, Radio float);
    INSERT INTO @Referencias
        SELECT 'CEDIS', CedisLatitude, CedisLongitude, CedisRadiusMeters
        FROM dbo.orgBusinessEntityCFD WITH (HOLDLOCK) WHERE BusinessEntityID = 1;
    INSERT INTO @Referencias
        SELECT 'DIRECCION',
               CASE WHEN O.ProvisionalLatitude BETWEEN -85.0511 AND 85.0511
                          AND O.ProvisionalLongitude BETWEEN -180 AND 180 THEN O.ProvisionalLatitude
                    WHEN NULLIF(LTRIM(RTRIM(O.ProvisionalMapsUrl)), '') IS NULL THEN D.Latitude END,
               CASE WHEN O.ProvisionalLatitude BETWEEN -85.0511 AND 85.0511
                          AND O.ProvisionalLongitude BETWEEN -180 AND 180 THEN O.ProvisionalLongitude
                    WHEN NULLIF(LTRIM(RTRIM(O.ProvisionalMapsUrl)), '') IS NULL THEN D.Longitude END,
               100 + @Precision
        FROM dbo.docDocumentOrderCayal O
        JOIN dbo.orgAddressDetail D WITH (UPDLOCK, HOLDLOCK) ON D.AddressDetailID = O.AddressDetailID
        WHERE O.OrderDocumentID = @OrderID;
    DECLARE @Bloqueo varchar(10);
    SELECT TOP (1) @Bloqueo = R.Tipo FROM @Referencias R
    CROSS APPLY (SELECT POWER(SIN(RADIANS(CONVERT(float, @Lat) - R.Latitude) / 2), 2)
                     + COS(RADIANS(R.Latitude)) * COS(RADIANS(CONVERT(float, @Lat)))
                     * POWER(SIN(RADIANS(CONVERT(float, @Lon) - R.Longitude) / 2), 2) AS H) A
    WHERE R.Latitude BETWEEN -85.0511 AND 85.0511 AND R.Longitude BETWEEN -180 AND 180
      AND R.Radio > 0
      AND 6371000 * 2 * ASIN(SQRT(CASE WHEN A.H > 1 THEN 1 WHEN A.H < 0 THEN 0 ELSE A.H END)) <= R.Radio
    ORDER BY CASE WHEN R.Tipo = 'CEDIS' THEN 0 ELSE 1 END;
    IF @Bloqueo = 'CEDIS'
        THROW 51009, 'No se puede asociar una entrega realizada en CEDIS.', 1;
    IF @Bloqueo = 'DIRECCION'
        THROW 51010, 'La entrega ya coincide con la ubicación de la dirección. No requiere asociación.', 1;
    UPDATE D SET Latitude = @Lat, Longitude = @Lon, AccuracyMeters = @Precision
    OUTPUT deleted.Latitude, deleted.Longitude, deleted.AccuracyMeters INTO @Cambios
    FROM dbo.orgAddressDetail D
    WHERE D.AddressDetailID = @AddressID
      AND EXISTS (SELECT 1 FROM dbo.orgAddress A WHERE A.AddressDetailID = D.AddressDetailID
                  AND A.BusinessEntityID = @CustomerID AND A.DeletedOn IS NULL)
      AND (D.Latitude = @ExpectedLat OR (D.Latitude IS NULL AND @ExpectedLat IS NULL))
      AND (D.Longitude = @ExpectedLon OR (D.Longitude IS NULL AND @ExpectedLon IS NULL));
    IF NOT EXISTS (SELECT 1 FROM @Cambios)
        THROW 51007, 'La dirección cambió o ya no pertenece al cliente. Actualice antes de asociar.', 1;
    -- Igual que clientes_cayal: no generar incidencias si los tres valores son idénticos.
    IF EXISTS (
        SELECT 1 FROM @Cambios
        WHERE Latitude <> @Lat OR Latitude IS NULL
           OR Longitude <> @Lon OR Longitude IS NULL
           OR AccuracyMeters <> @Precision
           OR (AccuracyMeters IS NULL AND @Precision IS NOT NULL)
           OR (AccuracyMeters IS NOT NULL AND @Precision IS NULL)
    )
    BEGIN
        SELECT @IncidenciaID = CASE WHEN Latitude IS NULL OR Longitude IS NULL THEN 44 ELSE 45 END,
               @Anterior = CONCAT('Latitude=', COALESCE(CONVERT(nvarchar(50), Latitude), '(vacío)'),
                                  '; Longitude=', COALESCE(CONVERT(nvarchar(50), Longitude), '(vacío)'),
                                  '; AccuracyMeters=', COALESCE(CONVERT(nvarchar(50), AccuracyMeters), '(vacío)'))
        FROM @Cambios;
        SET @Incidencia = CASE WHEN @IncidenciaID = 44 THEN N'ALTA DE UBICACIÓN DE DIRECCIÓN'
                              ELSE N'CAMBIO DE UBICACIÓN DE DIRECCIÓN' END;
        SET @Nuevo = CONCAT('Latitude=', @Lat, '; Longitude=', @Lon, '; AccuracyMeters=', @Precision,
                            '; Pedido=', @OrderID, '; Origen=Historial entregas GPS');
        EXEC dbo.InsertarBitacoraCambiosClientes
            @incidencia = @Incidencia, @valor_anterior = @Anterior, @valor_nuevo = @Nuevo,
            @nombre_usuario = @UserName, @business_entity_id = @CustomerID,
            @incidencia_id = @IncidenciaID, @address_detail_id = @AddressID;
    END;
    COMMIT TRANSACTION;
    SELECT @AddressID AS AddressDetailID, CAST(1 AS int) AS AsociacionConfirmada;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
''', (lat, lon, precision, int(fila['AddressDetailID']), int(fila['OrderDocumentID']),
      int(usuario_id), fila.get('AddressLatitude'), fila.get('AddressLongitude'))) or []
    if (not resultado or resultado[0].get('AsociacionConfirmada') != 1
            or int(resultado[0].get('AddressDetailID') or 0) != int(fila['AddressDetailID'])):
        raise ValueError('No se confirmó la actualización de la dirección. Actualice el seguimiento.')
    return lat, lon, precision


def eliminar_ubicacion_direccion(db, fila, usuario_id):
    """Eliminar la referencia oficial, con concurrencia y bitácora en la misma transacción."""
    if not usuario_id or int(usuario_id) <= 0:
        raise ValueError('No se identificó al usuario responsable de la ubicación.')
    if int(fila.get('AddressDetailID') or 0) <= 0 or int(fila.get('OrderDocumentID') or 0) <= 0:
        raise ValueError('Seleccione un pedido con dirección válida.')
    if all(fila.get(k) is None for k in ('AddressLatitude', 'AddressLongitude', 'AddressAccuracyMeters')):
        raise ValueError('El domicilio no tiene una ubicación asociada.')
    resultado = _ejecutar_confirmacion(db, '''
SET NOCOUNT ON;
SET XACT_ABORT ON;
DECLARE @AddressID int = ?, @OrderID int = ?, @UserID int = ?,
        @Lat decimal(10,7) = ?, @Lon decimal(10,7) = ?, @Precision decimal(10,2) = ?;
DECLARE @CustomerID int, @UserName nvarchar(255), @Anterior nvarchar(max), @Nuevo nvarchar(max);
DECLARE @Cambios TABLE (Latitude decimal(10,7), Longitude decimal(10,7), AccuracyMeters decimal(10,2));
BEGIN TRY
    BEGIN TRANSACTION;
    SELECT @CustomerID = BusinessEntityID FROM dbo.docDocumentOrderCayal WITH (UPDLOCK, HOLDLOCK)
    WHERE OrderDocumentID = @OrderID AND AddressDetailID = @AddressID;
    SELECT @UserName = UserName FROM dbo.engUser WHERE UserID = @UserID;
    IF @CustomerID IS NULL OR NULLIF(LTRIM(RTRIM(@UserName)), '') IS NULL
        THROW 51006, 'No se pudo validar el cliente, la dirección o el usuario. Actualice el historial.', 1;
    UPDATE D SET Latitude = NULL, Longitude = NULL, AccuracyMeters = NULL
    OUTPUT deleted.Latitude, deleted.Longitude, deleted.AccuracyMeters INTO @Cambios
    FROM dbo.orgAddressDetail D
    WHERE D.AddressDetailID = @AddressID
      AND EXISTS (SELECT 1 FROM dbo.orgAddress A WITH (HOLDLOCK)
                  WHERE A.AddressDetailID = D.AddressDetailID AND A.BusinessEntityID = @CustomerID
                    AND A.DeletedOn IS NULL)
      AND (D.Latitude = @Lat OR (D.Latitude IS NULL AND @Lat IS NULL))
      AND (D.Longitude = @Lon OR (D.Longitude IS NULL AND @Lon IS NULL))
      AND (D.AccuracyMeters = @Precision OR (D.AccuracyMeters IS NULL AND @Precision IS NULL));
    IF NOT EXISTS (SELECT 1 FROM @Cambios)
        THROW 51007, 'La dirección cambió o ya no pertenece al cliente. Actualice antes de eliminar.', 1;
    SELECT @Anterior = CONCAT('Latitude=', COALESCE(CONVERT(nvarchar(50), Latitude), '(vacío)'),
                             '; Longitude=', COALESCE(CONVERT(nvarchar(50), Longitude), '(vacío)'),
                             '; AccuracyMeters=', COALESCE(CONVERT(nvarchar(50), AccuracyMeters), '(vacío)')) FROM @Cambios;
    SET @Nuevo = CONCAT('Latitude=(vacío); Longitude=(vacío); AccuracyMeters=(vacío); Pedido=',
                        @OrderID, '; Origen=Historial entregas GPS');
    EXEC dbo.InsertarBitacoraCambiosClientes
        @incidencia = N'ELIMINACIÓN DE UBICACIÓN DE DIRECCIÓN', @valor_anterior = @Anterior,
        @valor_nuevo = @Nuevo, @nombre_usuario = @UserName, @business_entity_id = @CustomerID,
        @incidencia_id = 46, @address_detail_id = @AddressID;
    COMMIT TRANSACTION;
    SELECT @AddressID AS AddressDetailID, CAST(1 AS int) AS AsociacionConfirmada;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
''', (int(fila['AddressDetailID']), int(fila['OrderDocumentID']), int(usuario_id),
      fila.get('AddressLatitude'), fila.get('AddressLongitude'), fila.get('AddressAccuracyMeters'))) or []
    if (not resultado or resultado[0].get('AsociacionConfirmada') != 1
            or int(resultado[0].get('AddressDetailID') or 0) != int(fila['AddressDetailID'])):
        raise ValueError('No se confirmó la eliminación. Actualice el historial.')
