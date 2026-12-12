SET ANSI_NULLS ON
GO
SET QUOTED_IDENTIFIER ON
GO
ALTER PROCEDURE [dbo].[sp_ResumenPanelPedidos]
    @Fecha date
AS
BEGIN
    SET NOCOUNT ON;
    IF @Fecha IS NULL
        THROW 50001, 'Debe indicar la fecha de consulta.', 1;

    DECLARE @Ahora datetime2 = SYSDATETIME();
    DECLARE @FechaFin date = DATEADD(day, 1, @Fecha);
    DECLARE @MinProximos float, @MinEnTiempo float;
    SELECT
        @MinProximos = SUM(CASE WHEN ID IN (4,5,6,7,8)
            THEN TRY_CONVERT(float, ParameterValue) END),
        @MinEnTiempo = SUM(CASE WHEN ID IN (3,4,5,6,7,8)
            THEN TRY_CONVERT(float, ParameterValue) END)
    FROM dbo.OrdersConfigurationCayal
    WHERE ID IN (3,4,5,6,7,8);
    IF @MinProximos IS NULL OR @MinProximos <= 0 SET @MinProximos = 15;
    IF @MinEnTiempo IS NULL OR @MinEnTiempo <= 0 SET @MinEnTiempo = 30;
    IF @MinEnTiempo <= @MinProximos
    BEGIN
        SET @MinProximos = 15;
        SET @MinEnTiempo = 30;
    END;

    ;WITH OrdenesFecha AS
    (
        SELECT P.OrderDocumentID, P.BusinessEntityID, P.CreatedBy, P.ZoneID,
               P.ScheduleID, P.StatusID, P.OrderTypeID, P.CancelledOn, P.DeliveryPromise, P.RelatedOrderID
        FROM dbo.docDocumentOrderCayal P
        WHERE P.DeliveryPromise >= @Fecha AND P.DeliveryPromise < @FechaFin
        UNION ALL
        SELECT P.OrderDocumentID, P.BusinessEntityID, P.CreatedBy, P.ZoneID,
               P.ScheduleID, P.StatusID, P.OrderTypeID, P.CancelledOn, P.DeliveryPromise, P.RelatedOrderID
        FROM dbo.docDocumentOrderCayal P
        WHERE P.DeliveryPromise IS NULL
          AND P.CreatedOn >= @Fecha AND P.CreatedOn < @FechaFin
    ),
    Base AS
    (
        SELECT P.OrderDocumentID, P.OrderTypeID, P.DeliveryPromise, P.RelatedOrderID,
            Cancelado = CASE WHEN P.CancelledOn IS NOT NULL OR P.StatusID = 10
                THEN 1 ELSE 0 END,
            Pendiente = CASE WHEN P.CancelledOn IS NULL
                AND P.StatusID NOT IN (9,10,13,14,15) THEN 1 ELSE 0 END,
            FechaHoraEntrega = CASE WHEN P.DeliveryPromise IS NOT NULL
                AND Hora.HoraEntrega IS NOT NULL THEN DATEADD(minute,
                    DATEDIFF(minute, CAST('00:00' AS time), Hora.HoraEntrega),
                    CONVERT(datetime2, CONVERT(date, P.DeliveryPromise))) END
        FROM OrdenesFecha P
        LEFT JOIN dbo.OrderSchedulesCayal H ON H.ScheduleID = P.ScheduleID
        CROSS APPLY (SELECT TRY_CONVERT(time(0),
            NULLIF(LTRIM(RTRIM(H.Value)), '')) AS HoraEntrega) Hora
        WHERE EXISTS (SELECT 1 FROM dbo.orgBusinessEntity E WHERE E.BusinessEntityID = P.BusinessEntityID)
          AND EXISTS (SELECT 1 FROM dbo.engUser U WHERE U.UserID = P.CreatedBy)
          AND EXISTS (SELECT 1 FROM dbo.OrderStatusTypesCayal S WHERE S.TypeStatusID = P.StatusID)
          AND EXISTS (SELECT 1 FROM dbo.orgZone Z WHERE Z.ZoneID = P.ZoneID)
    ),
    -- Se usa estrictamente DeliveryPromise para los volúmenes del día.
    OrdenesVolumen AS
    (
        SELECT DISTINCT B.OrderDocumentID,
            CASE WHEN B.OrderTypeID IN (2,3)
                AND ISNULL(B.RelatedOrderID,0) > 0 THEN B.RelatedOrderID
                ELSE B.OrderDocumentID END AS PedidoBaseID
        FROM Base B
        WHERE B.Cancelado = 0
          AND B.DeliveryPromise >= @Fecha AND B.DeliveryPromise < @FechaFin
    ),
    -- Un documento puede estar relacionado por ambas vías: UNION lo deduplica.
    RelacionesDocumentos AS
    (
        SELECT D.OrderDocumentID, D.DocumentID
        FROM dbo.docDocument D
        WHERE D.CancelledOn IS NULL AND ISNULL(D.OrderDocumentID,0) > 0
        UNION
        SELECT R.OrderDocumentID, D.DocumentID
        FROM dbo.OrderInvoiceDocumentCayal R
        INNER JOIN dbo.docDocument D ON D.DocumentID = R.DocumentID
        WHERE D.CancelledOn IS NULL
    ),
    GruposConDocumentos AS
    (
        SELECT DISTINCT O.PedidoBaseID
        FROM OrdenesVolumen O
        INNER JOIN RelacionesDocumentos R ON R.OrderDocumentID = O.PedidoBaseID
        INNER JOIN dbo.docDocumentOrderCayal P ON P.OrderDocumentID = O.PedidoBaseID
        WHERE P.CancelledOn IS NULL AND P.StatusID <> 10
          AND P.DeliveryPromise >= @Fecha AND P.DeliveryPromise < @FechaFin
    ),
    DocumentosVolumen AS
    (
        -- La venta puede incluir pedido, anexos y cambios juntos.
        -- Se cuenta cada documento una vez y se omite el respaldo de ese grupo.
        SELECT DISTINCT R.DocumentID
        FROM RelacionesDocumentos R
        INNER JOIN GruposConDocumentos G ON G.PedidoBaseID = R.OrderDocumentID
    ),
    OrdenesSinDocumento AS
    (
        SELECT O.OrderDocumentID FROM OrdenesVolumen O
        WHERE NOT EXISTS (SELECT 1 FROM GruposConDocumentos G
            WHERE G.PedidoBaseID = O.PedidoBaseID)
    ),
    Capturadas AS
    (
        SELECT O.OrderDocumentID, I.DocumentItemID, I.ProductID, I.ClaveUnidad,
               I.Quantity, I.CayalPiece, I.ItemProductionStatusModified
        FROM OrdenesSinDocumento O
        CROSS APPLY dbo.[zvwBuscarPartidasPedidoCayal-DocumentID](O.OrderDocumentID) I
        WHERE I.DeletedOn IS NULL
    ),
    Finalizadas AS
    (
        SELECT O.OrderDocumentID, I.DocumentItemID, I.ProductID, I.ClaveUnidad,
               I.Quantity, I.CayalPiece, I.ItemProductionStatusModified
        FROM OrdenesSinDocumento O
        CROSS APPLY dbo.[zvwBuscarPartidasFinalizadasPedidoCayal-DocumentID](O.OrderDocumentID) I
        WHERE I.DeletedOn IS NULL
    ),
    PartidasVolumen AS
    (
        SELECT I.ProductID, I.ClaveUnidad, I.Quantity, I.CayalPiece
        FROM DocumentosVolumen V
        CROSS APPLY dbo.[zvwBuscarPartidasDocumentoCayal-DocumentID](V.DocumentID) I
        WHERE EXISTS (SELECT 1 FROM dbo.docDocumentItem DI
            WHERE DI.DocumentID = V.DocumentID AND DI.DocumentItemID = I.DocumentItemID
              AND DI.DeletedOn IS NULL)

        UNION ALL

        -- 0 normal, 1 agregada y 2 editada: cantidad vigente del pedido.
        SELECT I.ProductID, I.ClaveUnidad, I.Quantity, I.CayalPiece
        FROM Capturadas I
        WHERE ISNULL(I.ItemProductionStatusModified,0) IN (0,1,2)

        UNION ALL

        -- 4 finalizada: sustituir por el surtido real, sin sumar la capturada.
        SELECT F.ProductID, F.ClaveUnidad, F.Quantity, F.CayalPiece
        FROM Finalizadas F
        WHERE F.DocumentItemID > 0 AND EXISTS (
            SELECT 1 FROM Capturadas I
            WHERE I.OrderDocumentID = F.OrderDocumentID
              AND I.DocumentItemID = F.DocumentItemID
              AND I.ItemProductionStatusModified = 4)

        UNION ALL

        -- Agregadas directamente al surtir: no tienen partida original.
        SELECT F.ProductID, F.ClaveUnidad, F.Quantity, F.CayalPiece
        FROM Finalizadas F
        WHERE ISNULL(F.DocumentItemID,0) = 0
    ),
    Produccion AS
    (
        -- Conserva los nombres de salida para compatibilidad con el panel.
        -- KGM aporta kilos; H87 aporta piezas. Las piezas registradas en
        -- artículos pesados se conservan mediante CayalPiece.
        SELECT
            kilos_producidos = COALESCE(SUM(CASE WHEN I.ClaveUnidad = 'KGM'
                THEN CONVERT(decimal(18,6), I.Quantity) ELSE CONVERT(decimal(18,6),0) END),0),
            piezas_producidas = COALESCE(SUM(CASE
                WHEN I.ClaveUnidad = 'H87' THEN CONVERT(decimal(18,6), I.Quantity)
                WHEN I.ClaveUnidad = 'KGM' THEN CONVERT(decimal(18,6), ISNULL(I.CayalPiece,0))
                ELSE CONVERT(decimal(18,6),0) END),0)
        FROM PartidasVolumen I
        WHERE I.ProductID <> 5606
    ),
    Resumen AS
    (
        SELECT total = COUNT(*),
            pedidos = COALESCE(SUM(CASE WHEN Cancelado = 0 AND ISNULL(OrderTypeID,1) NOT IN (2,3) THEN 1 ELSE 0 END),0),
            anexos = COALESCE(SUM(CASE WHEN Cancelado = 0 AND OrderTypeID = 2 THEN 1 ELSE 0 END),0),
            cambios = COALESCE(SUM(CASE WHEN Cancelado = 0 AND OrderTypeID = 3 THEN 1 ELSE 0 END),0),
            cancelados = COALESCE(SUM(Cancelado),0),
            pendientes = COALESCE(SUM(Pendiente),0),
            en_tiempo = COALESCE(SUM(CASE WHEN Pendiente = 1
                AND FechaHoraEntrega >= DATEADD(second, @MinEnTiempo * 60, @Ahora) THEN 1 ELSE 0 END),0),
            proximos = COALESCE(SUM(CASE WHEN Pendiente = 1
                AND FechaHoraEntrega >= DATEADD(second, @MinProximos * 60, @Ahora)
                AND FechaHoraEntrega < DATEADD(second, @MinEnTiempo * 60, @Ahora) THEN 1 ELSE 0 END),0),
            retrasados = COALESCE(SUM(CASE WHEN Pendiente = 1
                AND FechaHoraEntrega < DATEADD(second, @MinProximos * 60, @Ahora) THEN 1 ELSE 0 END),0),
            sin_horario = COALESCE(SUM(CASE WHEN Pendiente = 1 AND FechaHoraEntrega IS NULL THEN 1 ELSE 0 END),0)
        FROM Base
    )
    SELECT R.*, P.kilos_producidos, P.piezas_producidas
    FROM Resumen R CROSS JOIN Produccion P;
END;
GO
