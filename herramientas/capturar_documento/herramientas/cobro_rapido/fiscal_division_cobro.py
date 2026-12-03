"""Reglas fiscales PPD ejecutadas dentro de la transacción del editor."""

SQL_IMPUESTOS = """
            SET NOCOUNT ON;
            SET XACT_ABORT ON;
            SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;

            DECLARE @DocumentID INT = ?;
            DECLARE @FinancialOperationID BIGINT = ?;
            DECLARE @DocumentPaymentID BIGINT;
            DECLARE @DocumentTotal DECIMAL(28, 8);
            DECLARE @PaymentAmountDR DECIMAL(28, 8);
            DECLARE @PaymentRate DECIMAL(28, 8);
            DECLARE @DocumentRate DECIMAL(28, 8);
            DECLARE @Proporcion DECIMAL(28, 12);
            DECLARE @EquivalenciaDR DECIMAL(28, 12);

            BEGIN TRANSACTION;

            -- Una factura PPD puede cobrarse antes de ser timbrada. El
            -- complemento queda preparado y se timbra después de la factura.
            IF NOT EXISTS (
                SELECT 1
                FROM dbo.docDocumentCFD CFD WITH (HOLDLOCK)
                WHERE CFD.DocumentID = @DocumentID
                  AND UPPER(LTRIM(RTRIM(ISNULL(CFD.MetodoPago, '')))) = 'PPD'
                  AND RIGHT(
                        '00' + LTRIM(RTRIM(ISNULL(CFD.FormaPago, ''))), 2
                      ) = '99'
            )
            BEGIN
                COMMIT TRANSACTION;
                RETURN;
            END;

            SELECT TOP (1)
                @DocumentPaymentID = DP.DocumentPaymentID,
                @PaymentAmountDR = CAST(ISNULL(DP.Amount, 0) AS DECIMAL(28, 8)),
                @PaymentRate = CAST(ISNULL(NULLIF(FO.Rate, 0), 1) AS DECIMAL(28, 8)),
                @DocumentRate = CAST(ISNULL(NULLIF(D.Rate, 0), 1) AS DECIMAL(28, 8)),
                @DocumentTotal = CAST(ISNULL(D.Total, 0) AS DECIMAL(28, 8))
            FROM dbo.docDocumentPayment DP WITH (UPDLOCK, HOLDLOCK)
            INNER JOIN dbo.docFinancialOperation FO WITH (HOLDLOCK)
                ON FO.FinancialOperationID = DP.FinancialOperationID
            INNER JOIN dbo.docDocument D WITH (HOLDLOCK)
                ON D.DocumentID = DP.DocumentID
            WHERE DP.DocumentID = @DocumentID
              AND DP.FinancialOperationID = @FinancialOperationID
              AND DP.DeletedOn IS NULL
              AND FO.DeletedOn IS NULL
              AND D.CancelledOn IS NULL
            ORDER BY DP.DocumentPaymentID DESC;

            IF @DocumentPaymentID IS NULL
                THROW 50011, 'No se encontro el pago para afectar impuestos.', 1;

            IF @DocumentTotal <= 0 OR @PaymentAmountDR <= 0
                THROW 50012, 'El total del documento o el importe pagado no es valido.', 1;

            SET @Proporcion = @PaymentAmountDR / @DocumentTotal;

            IF @Proporcion <= 0 OR @Proporcion > 1
                THROW 50013, 'La proporcion fiscal del pago esta fuera de rango.', 1;

            -- Unidades de MonedaDR equivalentes a una unidad de MonedaP.
            SET @EquivalenciaDR = @PaymentRate / @DocumentRate;

            IF @EquivalenciaDR <= 0
                THROW 50014, 'La equivalencia de monedas del pago no es valida.', 1;

            INSERT INTO dbo.docFinancialOperationTaxDetail (
                DocumentTaxDetailID,
                FinancialOperationID,
                DocumentID,
                DocumentItemID,
                Proporcion,
                Amount,
                AmountMXN,
                AmountP,
                PaymentRate,
                DocumentRate,
                AmountRate,
                TaxTypeID,
                TaxItemID,
                Retention,
                IVASobreIEPS,
                RegionalTaxID,
                TaxName,
                TaxTypeName,
                TaxBase,
                TaxBaseMXN,
                TaxBaseRate,
                TaxPerc,
                TipoFactor,
                EquivalenciaDR,
                TotalAmountMXN,
                PaymentWithDocumentID
            )
            SELECT
                DTD.DocumentTaxDetailID,
                @FinancialOperationID,
                DTD.DocumentID,
                DTD.DocumentItemID,
                @Proporcion,

                V.AmountDR,
                V.AmountMXN,
                V.AmountP,

                @PaymentRate,
                @DocumentRate,
                V.AmountP,

                DTD.TaxTypeID,
                DTD.TaxItemID,
                DTD.Retention,
                DTD.IVASobreIEPS,
                DTD.RegionalTaxID,
                DTD.TaxName,
                DTD.TaxTypeName,

                V.TaxBaseDR,
                V.TaxBaseMXN,
                V.TaxBaseP,

                DTD.TaxPerc,
                DTD.TipoFactor,
                @EquivalenciaDR,
                V.TaxBaseMXN,
                0
            FROM dbo.docDocumentTaxDetail DTD WITH (HOLDLOCK)
            INNER JOIN dbo.docDocumentItem DI
                ON DI.DocumentID = DTD.DocumentID
               AND DI.DocumentItemID = DTD.DocumentItemID
               AND DI.DeletedOn IS NULL
            CROSS APPLY (
                SELECT
                    CAST(ROUND(
                        CAST(ISNULL(DTD.Amount, 0) AS DECIMAL(28, 8))
                        * @Proporcion, 6
                    ) AS DECIMAL(28, 6)) AS AmountDR,
                    CAST(ROUND(
                        CAST(ISNULL(DTD.Amount, 0) AS DECIMAL(28, 8))
                        * @Proporcion * @DocumentRate, 6
                    ) AS DECIMAL(28, 6)) AS AmountMXN,
                    CAST(ROUND(
                        CAST(ISNULL(DTD.Amount, 0) AS DECIMAL(28, 8))
                        * @Proporcion / @EquivalenciaDR, 6
                    ) AS DECIMAL(28, 6)) AS AmountP,
                    CAST(ROUND(
                        CAST(ISNULL(DTD.TaxBase, 0) AS DECIMAL(28, 8))
                        * @Proporcion, 6
                    ) AS DECIMAL(28, 6)) AS TaxBaseDR,
                    CAST(ROUND(
                        CAST(ISNULL(DTD.TaxBase, 0) AS DECIMAL(28, 8))
                        * @Proporcion * @DocumentRate, 6
                    ) AS DECIMAL(28, 6)) AS TaxBaseMXN,
                    CAST(ROUND(
                        CAST(ISNULL(DTD.TaxBase, 0) AS DECIMAL(28, 8))
                        * @Proporcion / @EquivalenciaDR, 6
                    ) AS DECIMAL(28, 6)) AS TaxBaseP
            ) V
            WHERE DTD.DocumentID = @DocumentID
              AND NOT EXISTS (
                  SELECT 1
                  FROM dbo.docFinancialOperationTaxDetail FOTD WITH (UPDLOCK, HOLDLOCK)
                  WHERE FOTD.FinancialOperationID = @FinancialOperationID
                    AND FOTD.DocumentTaxDetailID = DTD.DocumentTaxDetailID
              );

            IF NOT EXISTS (
                SELECT 1
                FROM dbo.docFinancialOperationTaxDetail
                WHERE FinancialOperationID = @FinancialOperationID
                  AND DocumentID = @DocumentID
            )
                THROW 50015, 'El documento PPD no genero detalle fiscal para el pago.', 1;

            COMMIT TRANSACTION;
            """

SQL_COMPLEMENTO = """
            DECLARE @FinancialOperationID INT = ?;
            DECLARE @DocumentID INT = ?;

            -- Se prepara el complemento para una factura PPD aun cuando la
            -- factura siga pendiente de timbrado, y solo una vez por operación.
            IF NOT EXISTS (
                SELECT 1
                FROM dbo.docDocumentCFD CFD
                WHERE CFD.DocumentID = @DocumentID
                  AND UPPER(LTRIM(RTRIM(ISNULL(CFD.MetodoPago, '')))) = 'PPD'
                  AND RIGHT(
                        '00' + LTRIM(RTRIM(ISNULL(CFD.FormaPago, ''))), 2
                      ) = '99'
            )
                RETURN;

            IF EXISTS (
                SELECT 1
                FROM dbo.docDocumentCFD CFD
                WHERE CFD.FinancialOperationID = @FinancialOperationID
            )
                RETURN;

            INSERT INTO docdocumentcfd (
                CFDStatusID,
                DocumentID,
                FinancialOperationID,
                CFDFileXML,
                CFDFilePDF,
                CFDSello,
                CFDCadenaOriginal,
                CFDCertificado,
                CFDAprobacion,
                CFDIFolioFiscal,
                CFDIFechaCertificacion,
                CFDINumSerieCertificadoSAT,
                CFDINumSerieCertificadoEmisor,
                CFDISelloDigitalSAT,
                CFDISelloDigitalEmisor,
                CFDICadenaOriginalCFDI,
                CFDITimbreImage,
                CFDIFechaExpedicion,
                CFDFormOfPaymentIDs,
                CFDFormOfPayment,
                CFDMetodoDePago,
                CFDBankAccounts,
                PAC,
                CFDStatusError,
                CFDCancelledStatusID,
                CFDCancelStatusError,
                CFDDocumentID,
                TipoComprobanteID,
                RFC,
                Folio,
                Serie,
                Anexo20Ver,
                ReceptorUsoCFDI,
                MetodoPago,
                FormaPago,
                XMLCEPSello,
                XMLCEPNoCertificado,
                XMLCEPCadenaCDA,
                TipoCadenaPago,
                CFDResponseValue,
                CFDClaveConfirmacion,
                CFDTipoRelacion,
                LugarExpedicion,
                CFDUUIDRelacionados,
                CFDCancelApprovalStatusID,
                CFDCancelRequestedOn,
                UserID,
                CFDiCancellationReasonID,
                CFDiCancellationReplacementFolio,
                ExportID,
                CCPQRImage,
                CCPFolioFiscal,
                ErrorXMLCayal,
                PDFGenerado
            )
            VALUES (
                0,
                0,
                @FinancialOperationID,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                0,
                NULL,
                0,
                NULL,
                0,
                0,
                NULL,
                NULL,
                NULL,
                4.0,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                '00',
                NULL,
                NULL,
                NULL,
                24020,
                NULL,
                0,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                NULL,
                0,
                0
            );
            """
