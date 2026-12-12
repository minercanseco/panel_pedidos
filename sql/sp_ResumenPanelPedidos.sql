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
               P.ScheduleID, P.StatusID, P.OrderTypeID, P.CancelledOn, P.DeliveryPromise
        FROM dbo.docDocumentOrderCayal P
        WHERE P.DeliveryPromise >= @Fecha AND P.DeliveryPromise < @FechaFin
        UNION ALL
        SELECT P.OrderDocumentID, P.BusinessEntityID, P.CreatedBy, P.ZoneID,
               P.ScheduleID, P.StatusID, P.OrderTypeID, P.CancelledOn, P.DeliveryPromise
        FROM dbo.docDocumentOrderCayal P
        WHERE P.DeliveryPromise IS NULL
          AND P.CreatedOn >= @Fecha AND P.CreatedOn < @FechaFin
    ),
    Base AS
    (
        SELECT P.OrderTypeID,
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
    SELECT * FROM Resumen;
END;
GO
