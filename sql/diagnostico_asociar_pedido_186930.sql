-- Solo lectura. Ejecutar en la misma base de datos que utiliza Panel Pedidos.
SET NOCOUNT ON;
DECLARE @Folio INT = 186930;

SELECT D.OrderDocumentID, D.FolioPrefix, D.Folio, D.UUID,
       D.StatusID, D.CreatedOn, D.DeliveryPromise,
       D.BusinessEntityID, E.OfficialName, D.UserClientID,
       D.AddressDetailID, D.ZoneID, D.Total, D.FinalTotal,
       D.ProvisionalLatitude, D.ProvisionalLongitude,
       D.ProvisionalReferences, D.ProvisionalMapsUrl,
       CASE WHEN D.BusinessEntityID <> 10276 THEN 'Cliente ya asignado / revisar'
            WHEN G.OrderDocumentID IS NOT NULL AND ISNULL(D.UserClientID,0)=0 THEN 'Invitado con datos propios'
            WHEN U.UserClientID IS NOT NULL THEN 'Cuenta web'
            ELSE 'Sin datos para asociar / revisar' END AS Diagnostico
FROM dbo.docDocumentOrderCayal D
LEFT JOIN dbo.orgBusinessEntity E ON E.BusinessEntityID=D.BusinessEntityID
LEFT JOIN dbo.engWebGuestOrderData G
  ON G.OrderDocumentID=D.OrderDocumentID AND G.WebOrderUUID=D.UUID
OUTER APPLY (
 SELECT TOP (1) C.UserClientID FROM dbo.engUserClient C
 WHERE (D.UserClientID>0 AND C.UserClientID=D.UserClientID) OR C.FirstOrderUUID=D.UUID
 ORDER BY CASE WHEN C.UserClientID=D.UserClientID THEN 0 ELSE 1 END, C.UserClientID
) U
WHERE D.Folio=@Folio AND D.FolioPrefix='PD';

-- Datos originales e inmutables del invitado, incluidos entrega y facturación.
SELECT G.*, CASE WHEN G.WebOrderUUID=D.UUID THEN 1 ELSE 0 END AS UUIDCoincide,
       CASE WHEN G.OperationalAddressDetailID=D.AddressDetailID THEN 1 ELSE 0 END AS DireccionCoincide
FROM dbo.docDocumentOrderCayal D
JOIN dbo.engWebGuestOrderData G ON G.OrderDocumentID=D.OrderDocumentID
WHERE D.Folio=@Folio AND D.FolioPrefix='PD';

-- Cuenta relacionada por ID o primer pedido; no buscar por correo del cliente genérico.
SELECT D.OrderDocumentID, D.UUID AS PedidoUUID, C.UserClientID, C.FullName, C.Email,
       C.BusinessEntityID, C.LinkStatus, C.LinkedOn, C.FirstOrderUUID,
       C.AddressDetailID, C.RFC, C.CompanyTypeName, C.FiscalZipCode,
       C.ReceptorUsoCFDI, C.FormaPago, C.MetodoPago
FROM dbo.docDocumentOrderCayal D
JOIN dbo.engUserClient C
  ON (D.UserClientID>0 AND C.UserClientID=D.UserClientID) OR C.FirstOrderUUID=D.UUID
WHERE D.Folio=@Folio AND D.FolioPrefix='PD';

-- Propiedad de dirección: una dirección compartida de CEDIS debe conservar su dueño.
SELECT D.OrderDocumentID, A.*, AD.*
FROM dbo.docDocumentOrderCayal D
LEFT JOIN dbo.orgAddress A ON A.AddressDetailID=D.AddressDetailID
LEFT JOIN dbo.orgAddressDetail AD ON AD.AddressDetailID=D.AddressDetailID
WHERE D.Folio=@Folio AND D.FolioPrefix='PD';
