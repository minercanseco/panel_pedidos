"""Protege el precio público capturado por invitados, incluso después de asociarlos."""
from cayal.comandos_base_datos import ComandosBaseDatos as ComandosBaseDatosCayal


class ComandosBaseDatos(ComandosBaseDatosCayal):
    def actualizar_precios_pedido(self, order_document_id):
        sql = """
                DECLARE @OrderDocumentID INT = ?
                DECLARE @StatusID INT = (SELECT TOP 1 StatusID FROM docDocumentOrderCayal WHERE OrderDocumentID = @OrderDocumentID)
                
                IF @StatusID < 4 AND NOT EXISTS (
                    SELECT 1 FROM dbo.engWebGuestOrderData G
                    WHERE G.OrderDocumentID = @OrderDocumentID
                )
                    BEGIN
                        UPDATE DT SET DT.UnitPrice=P.SalePrice, DT.Total=DT.Quantity*P.SalePrice, DT.TaxPerc=ROUND(PRO.TaxPerc,2,0),DT.ClaveUnidad=PRO.ClaveUnidad
                        FROM docDocumentOrderCayal D INNER JOIN
                            orgCustomer C ON D.BusinessEntityID=C.BusinessEntityID INNER JOIN
                            docDocumentItemOrderCayal DT ON D.OrderDocumentID=DT.DocumentID INNER JOIN
                            orgProductCustomerTypeSalePrice P ON DT.ProductID=P.ProductID INNER JOIN
                            orgProduct PRO on DT.ProductID=PRO.ProductID
                        WHERE P.CustomerTypeID=C.CustomerTypeID 
                            AND D.OrderDocumentID = @OrderDocumentID

                        UPDATE DT SET DT.UnitPrice=P.SalePrice, DT.Total=DT.Quantity*P.SalePrice, DT.TaxPerc=ROUND(PRO.TaxPerc,2,0),DT.ClaveUnidad=PRO.ClaveUnidad
                        FROM docDocumentOrderCayal D INNER JOIN
                            orgCustomer C ON D.BusinessEntityID=C.BusinessEntityID INNER JOIN
                            docDocumentItemOrderCayalFinalProduction DT ON D.OrderDocumentID=DT.DocumentID INNER JOIN
                            orgProductCustomerTypeSalePrice P ON DT.ProductID=P.ProductID INNER JOIN
                            orgProduct PRO on DT.ProductID=PRO.ProductID
                        WHERE P.CustomerTypeID=C.CustomerTypeID 
                            AND D.OrderDocumentID = @OrderDocumentID
                        
                        UPDATE DT SET DT.UnitPrice=P.SalePrice, DT.Total=DT.Quantity*P.SalePrice, DT.TaxPerc=ROUND(PRO.TaxPerc,2,0),DT.ClaveUnidad=PRO.ClaveUnidad
                        FROM docDocumentOrderCayal D INNER JOIN
                            orgCustomer C ON D.BusinessEntityID=C.BusinessEntityID INNER JOIN
                            docDocumentItemOrderCayalExtra DT ON D.OrderDocumentID=DT.DocumentID INNER JOIN
                            orgProductCustomerTypeSalePrice P ON DT.ProductID=P.ProductID INNER JOIN
                            orgProduct PRO on DT.ProductID=PRO.ProductID
                        WHERE P.CustomerTypeID=C.CustomerTypeID 
                            AND D.OrderDocumentID = @OrderDocumentID
                    END
                """
        self.command(sql, (order_document_id,))

