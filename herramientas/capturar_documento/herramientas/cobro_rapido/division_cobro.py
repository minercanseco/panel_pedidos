"""Persistencia atómica de la edición y división de cobros."""
from decimal import Decimal, InvalidOperation


def importe(valor):
    try:
        monto = Decimal(str(valor))
        if not monto.is_finite() or monto <= 0 or monto != monto.quantize(Decimal('0.01')):
            raise ValueError
        return monto
    except (InvalidOperation, ValueError):
        raise ValueError('Capture un importe positivo con máximo dos decimales.') from None


def validar_division(original, nuevo):
    original, nuevo = importe(original), importe(nuevo)
    if nuevo >= original:
        raise ValueError('El nuevo cobro debe ser menor que el cobro aplicado para conservar un importe en el original.')
    return original - nuevo


def _sql_fiscal(document_id, operation_id):
    from herramientas.capturar_documento.herramientas.cobro_rapido.fiscal_division_cobro import SQL_IMPUESTOS, SQL_COMPLEMENTO
    capturas = [(SQL_IMPUESTOS, (document_id, operation_id)),
                (SQL_COMPLEMENTO, (operation_id, document_id))]
    bloques = []
    for sql, params in capturas:
        nombres = []
        for i, valor in enumerate(params):
            nombre = f'@p{i}'
            sql = sql.replace('?', nombre, 1)
            nombres.append((nombre, '@Doc' if valor == document_id else '@Nueva'))
        definiciones = ', '.join(f'{n} BIGINT' for n, _ in nombres)
        asignaciones = ', '.join(f'{n}={v}' for n, v in nombres)
        bloques.append("EXEC sys.sp_executesql N'" + sql.replace("'", "''") +
                       "', N'" + definiciones + "', " + asignaciones + ';')
    return '\n'.join(bloques)


SQL_EDITAR = """
DECLARE @Doc INT=?, @Operacion BIGINT=?, @Original DECIMAL(18,2)=?,
        @Monto DECIMAL(18,2)=?, @Metodo INT=?, @Banco INT=?,
        @Afiliacion NVARCHAR(125)=?, @Barcode NVARCHAR(13)=?,
        @NuevoMonto DECIMAL(18,2)=?, @NuevoMetodo INT=?, @NuevoBanco INT=?,
        @NuevaAfiliacion NVARCHAR(125)=?, @NuevoBarcode NVARCHAR(13)=?, @Usuario INT=?;
DECLARE @Pago BIGINT, @Nueva BIGINT;
DECLARE @OperacionesNuevas TABLE (FinancialOperationID BIGINT);
IF NOT EXISTS (SELECT 1 FROM dbo.docDocument WITH (UPDLOCK,HOLDLOCK)
 WHERE DocumentID=@Doc AND ISNULL(CancelledBy,0)=0 AND ISNULL(Globalized,0)=0)
 THROW 50101, 'El documento fue cancelado o globalizado.', 1;
SELECT @Pago=DP.DocumentPaymentID
FROM dbo.docDocumentPayment DP WITH (UPDLOCK,HOLDLOCK)
JOIN dbo.docFinancialOperation FO WITH (UPDLOCK,HOLDLOCK)
 ON FO.FinancialOperationID=DP.FinancialOperationID
WHERE DP.DocumentID=@Doc AND FO.FinancialOperationID=@Operacion
 AND DP.DeletedOn IS NULL AND FO.DeletedOn IS NULL
 AND CAST(FO.CreatedOn AS DATE)=CAST(GETDATE() AS DATE)
 AND DP.Amount=@Original;
IF @Pago IS NULL THROW 50102, 'El cobro cambió. Cierre y vuelva a abrir Editar cobros.', 1;
IF (SELECT COUNT(*) FROM dbo.docDocumentPayment WITH (UPDLOCK,HOLDLOCK)
 WHERE FinancialOperationID=@Operacion AND DeletedOn IS NULL)<>1
 THROW 50103, 'La operación está aplicada a varios documentos; requiere revisión de Sistemas.', 1;
IF EXISTS (SELECT 1 FROM dbo.docDocumentCFD WITH (UPDLOCK,HOLDLOCK)
 WHERE FinancialOperationID=@Operacion AND
 (NULLIF(LTRIM(RTRIM(CFDIFolioFiscal)),'') IS NOT NULL OR ISNULL(CFDStatusID,0)<>0))
 THROW 50105, 'El complemento del cobro ya fue procesado; requiere revisión de Sistemas.', 1;
IF @Monto<=0 OR @NuevoMonto<0 OR @Monto+@NuevoMonto<>@Original
 THROW 50106, 'Los importes no conservan el total del cobro.', 1;
-- Conserva el registro del voucher original si sigue siendo la misma tarjeta/terminal.
-- Una forma de pago o terminal distinta requiere registrar de nuevo su voucher.
UPDATE dbo.docFinancialOperation SET Registrado=CASE
 WHEN @Metodo IN (4,28) AND PaymentMethodID=@Metodo
  AND ISNULL(BancoID,0)=@Banco AND ISNULL(Barcode,'0')=@Barcode
  AND ISNULL(Afiliacion,'0')=@Afiliacion THEN ISNULL(Registrado,0)
 ELSE 0 END,
 PaymentMethodID=@Metodo, BancoID=@Banco,
 Afiliacion=@Afiliacion, Barcode=@Barcode
WHERE FinancialOperationID=@Operacion;
IF @NuevoMonto>0
BEGIN
 DECLARE @ImporteOperacion DECIMAL(18,2), @Moneda INT, @TipoCambio DECIMAL(28,8), @Diagnostico NVARCHAR(2048);
 SELECT @ImporteOperacion=ROUND(CAST(Amount AS DECIMAL(28,8)),2),
        @Moneda=CurrencyID, @TipoCambio=Rate
 FROM dbo.docFinancialOperation WHERE FinancialOperationID=@Operacion;
 IF @ImporteOperacion<>@Original
 BEGIN
  SET @Diagnostico=CONCAT(N'No se puede dividir: el importe de la operación es ',
    @ImporteOperacion,N' y el aplicado al documento es ',@Original,N'. Requiere conciliación.');
  THROW 50109, @Diagnostico, 1;
 END;
 IF ISNULL(@Moneda,0)<>3 OR ISNULL(NULLIF(@TipoCambio,0),1)<>1
 BEGIN
  SET @Diagnostico=CONCAT(N'No se puede dividir: moneda ',ISNULL(@Moneda,0),
    N', tipo de cambio ',ISNULL(@TipoCambio,0),N'. Solo se admite MXN (3) con tipo de cambio uno.');
  THROW 50110, @Diagnostico, 1;
 END;
 IF EXISTS (SELECT 1 FROM dbo.docDocumentPayment WHERE DocumentID=@Doc
 AND DeletedOn IS NULL AND ISNULL(NULLIF(Rate,0),1)<>1)
 THROW 50107, 'La división solo admite aplicaciones en moneda nacional con tipo de cambio uno.', 1;
 -- Ninguna parcialidad timbrada puede ser renumerada al dividir el pago.
 IF EXISTS (SELECT 1 FROM dbo.docDocumentPayment DP
 JOIN dbo.docDocumentCFD CFD WITH (UPDLOCK,HOLDLOCK) ON CFD.FinancialOperationID=DP.FinancialOperationID
 WHERE DP.DocumentID=@Doc AND DP.DeletedOn IS NULL AND
 (NULLIF(LTRIM(RTRIM(CFD.CFDIFolioFiscal)),'') IS NOT NULL OR ISNULL(CFD.CFDStatusID,0)<>0))
 THROW 50108, 'El documento tiene complementos procesados; requiere revisión de Sistemas.', 1;
 UPDATE dbo.docFinancialOperation SET Amount=@Monto, AmountRate=@Monto,
 FinancialEntityAmount=@Monto, Rate=1, TotalLetter=dbo.FNCANTIDADCONLETRA(@Monto)
 WHERE FinancialOperationID=@Operacion;
 UPDATE dbo.docDocumentPayment SET Amount=@Monto, AmountPaidCurrency=@Monto, Rate=1
 WHERE DocumentPaymentID=@Pago;
 INSERT INTO dbo.docFinancialOperation
 (ModuleID,DocumentTypeID,DocRecipientID,OwnedBusinessEntityID,BusinessEntityID,CurrencyID,
 Rate,FinancialEntityID,PaymentMethodID,AmountRate,Amount,FinancialEntityAmount,Description,
 CreatedOn,CreatedBy,DateOperation,DateAffectation,DebitCreditCoef,TotalLetter,RFC,RecipientName,
 BancoID,Afiliacion,Barcode,VendorUserID,Registrado)
 OUTPUT INSERTED.FinancialOperationID INTO @OperacionesNuevas
 SELECT ModuleID,DocumentTypeID,DocRecipientID,OwnedBusinessEntityID,BusinessEntityID,CurrencyID,
 Rate,FinancialEntityID,@NuevoMetodo,@NuevoMonto,@NuevoMonto,@NuevoMonto,
 CONCAT(N'División del cobro ',@Operacion),GETDATE(),
 CASE WHEN EXISTS (SELECT 1 FROM dbo.engUser WHERE UserID=@Usuario)
      THEN @Usuario ELSE CreatedBy END,DateOperation,DateAffectation,
 DebitCreditCoef,dbo.FNCANTIDADCONLETRA(@NuevoMonto),RFC,RecipientName,
 @NuevoBanco,@NuevaAfiliacion,@NuevoBarcode,VendorUserID,0
 FROM dbo.docFinancialOperation WHERE FinancialOperationID=@Operacion;
 SELECT @Nueva=FinancialOperationID FROM @OperacionesNuevas;
 IF @Nueva IS NULL OR NOT EXISTS (
  SELECT 1 FROM dbo.docFinancialOperation WHERE FinancialOperationID=@Nueva
   AND DeletedOn IS NULL AND ROUND(CAST(Amount AS DECIMAL(28,8)),2)=@NuevoMonto
   AND PaymentMethodID=@NuevoMetodo)
 THROW 50111, 'No se creó el cobro adicional. Se revierte la división completa.', 1;
 INSERT INTO dbo.docDocumentPayment
 (DocumentID,FinancialOperationID,DateOperation,Amount,Rate,AmountPaidCurrency,PartialityNumber,SaldoAnterior,SaldoInsoluto)
 SELECT DocumentID,@Nueva,DateOperation,@NuevoMonto,Rate,@NuevoMonto,0,0,0
 FROM dbo.docDocumentPayment WHERE DocumentPaymentID=@Pago;
 -- Recalcula consecutivos y saldos en el orden persistente de aplicaciones.
 ;WITH P AS (
 SELECT DP.DocumentPaymentID,
 ROW_NUMBER() OVER (ORDER BY DP.DocumentPaymentID) AS Numero,
 SUM(DP.Amount) OVER (ORDER BY DP.DocumentPaymentID ROWS UNBOUNDED PRECEDING) AS Acumulado
 FROM dbo.docDocumentPayment DP JOIN dbo.docFinancialOperation FO
 ON FO.FinancialOperationID=DP.FinancialOperationID
 WHERE DP.DocumentID=@Doc AND DP.DeletedOn IS NULL AND FO.DeletedOn IS NULL)
 UPDATE DP SET PartialityNumber=P.Numero,
 SaldoAnterior=CASE WHEN EXISTS (SELECT 1 FROM dbo.docDocumentCFD
 WHERE DocumentID=@Doc AND MetodoPago='PPD') THEN D.Total-P.Acumulado+DP.Amount ELSE 0 END,
 SaldoInsoluto=CASE WHEN EXISTS (SELECT 1 FROM dbo.docDocumentCFD
 WHERE DocumentID=@Doc AND MetodoPago='PPD') THEN D.Total-P.Acumulado ELSE 0 END
 FROM dbo.docDocumentPayment DP JOIN P ON P.DocumentPaymentID=DP.DocumentPaymentID
 JOIN dbo.docDocument D ON D.DocumentID=DP.DocumentID;
 DELETE FROM dbo.docFinancialOperationTaxDetail WHERE FinancialOperationID=@Operacion AND DocumentID=@Doc;
 {fiscal_original}
 {fiscal_nuevo}
 -- Verifica lo que quedó persistido, incluidos cambios realizados por triggers.
 IF NOT EXISTS (SELECT 1 FROM dbo.docDocumentPayment
  WHERE DocumentPaymentID=@Pago AND DocumentID=@Doc AND FinancialOperationID=@Operacion
   AND DeletedOn IS NULL AND ROUND(CAST(Amount AS DECIMAL(28,8)),2)=@Monto)
 OR NOT EXISTS (SELECT 1 FROM dbo.docDocumentPayment
  WHERE DocumentID=@Doc AND FinancialOperationID=@Nueva AND DeletedOn IS NULL
   AND ROUND(CAST(Amount AS DECIMAL(28,8)),2)=@NuevoMonto)
 OR (SELECT COUNT(*) FROM dbo.docDocumentPayment
  WHERE DocumentID=@Doc AND FinancialOperationID=@Nueva AND DeletedOn IS NULL)<>1
 OR NOT EXISTS (SELECT 1 FROM dbo.docFinancialOperation
  WHERE FinancialOperationID=@Nueva AND DeletedOn IS NULL AND PaymentMethodID=@NuevoMetodo
   AND ROUND(CAST(Amount AS DECIMAL(28,8)),2)=@NuevoMonto)
 THROW 50112, 'El cobro adicional no quedó aplicado correctamente. Se revierte la división completa.', 1;
END;
-- Incluye todos los cobros activos, aunque no aparezcan en el editor del día.
DECLARE @TotalDocumento DECIMAL(18,2), @TotalCobros DECIMAL(18,2);
SELECT @TotalDocumento=ROUND(CAST(Total AS DECIMAL(28,8)),2)
FROM dbo.docDocument WITH (UPDLOCK,HOLDLOCK) WHERE DocumentID=@Doc;
SELECT @TotalCobros=ROUND(COALESCE(SUM(CAST(DP.Amount AS DECIMAL(28,8))),0),2)
FROM dbo.docDocumentPayment DP WITH (UPDLOCK,HOLDLOCK)
JOIN dbo.docFinancialOperation FO WITH (UPDLOCK,HOLDLOCK)
 ON FO.FinancialOperationID=DP.FinancialOperationID
WHERE DP.DocumentID=@Doc AND DP.DeletedOn IS NULL AND FO.DeletedOn IS NULL;
IF @TotalDocumento IS NULL OR @TotalCobros>@TotalDocumento
 THROW 50113, 'La suma de los cobros supera el total del documento. No se guardaron los cambios.', 1;
-- Deriva la marca de tarjeta del conjunto de pagos vigentes.
UPDATE dbo.docDocument SET CobroTarjeta=ISNULL((
 SELECT TOP(1) FO.PaymentMethodID FROM dbo.docDocumentPayment DP
 JOIN dbo.docFinancialOperation FO ON FO.FinancialOperationID=DP.FinancialOperationID
 WHERE DP.DocumentID=@Doc AND DP.DeletedOn IS NULL AND FO.DeletedOn IS NULL
 AND FO.PaymentMethodID IN (4,28) ORDER BY DP.DocumentPaymentID DESC),0)
WHERE DocumentID=@Doc;
"""


def guardar_ediciones(base, documento, usuario, originales, filas, divisiones):
    bloques, parametros = [], []
    for original in originales:
        oid = int(original['FinancialOperationID'])
        fila = filas[oid]
        nueva = filas.get(divisiones.get(oid))
        monto_original = importe(original['Amount'])
        monto = importe(fila['Monto'])
        restante = importe(nueva['Monto']) if nueva else Decimal('0')
        if monto + restante != monto_original:
            raise ValueError('La división debe conservar el total aplicado.')
        def datos(f):
            metodo = int(f['PaymentMethodID'])
            if metodo in (4, 28):
                if not f['Barcode'] or str(f['Barcode']) in ('0', 'Seleccione'):
                    raise ValueError('Debe seleccionar una terminal bancaria.')
                return metodo, int(f['FinancialEntityID']), str(f['Afiliacion']), str(f['Barcode'])
            return metodo, 0, '0', '0'
        originales_pago = (int(original['PaymentMethodID']), int(original['FinancialEntityID']),
                           str(original['Afiliacion']), str(original['Barcode']))
        if not nueva and datos(fila) == originales_pago:
            continue
        nuevos = datos(nueva) if nueva else (1, 0, '0', '0')
        # Diferentes centinelas evitan confundir los dos parámetros fiscales.
        fiscal = _sql_fiscal(-100, -200) if nueva else ''
        fiscal_original = fiscal.replace('@Nueva', '@Operacion')
        sql = SQL_EDITAR.format(fiscal_original=fiscal_original, fiscal_nuevo=fiscal)
        # Cada bloque tiene su propio ámbito de variables SQL.
        nombres = [f'@v{i}' for i in range(sql.count('?'))]
        tipos = ['INT','BIGINT','DECIMAL(18,2)','DECIMAL(18,2)','INT','INT',
                 'NVARCHAR(125)','NVARCHAR(13)','DECIMAL(18,2)','INT','INT',
                 'NVARCHAR(125)','NVARCHAR(13)','INT']
        for nombre in nombres:
            sql = sql.replace('?', nombre, 1)
        definiciones = ','.join(f'{n} {t}' for n,t in zip(nombres,tipos))
        bloques.append("EXEC sys.sp_executesql N'" + sql.replace("'", "''") +
                       "', N'" + definiciones + "', " + ','.join('?' for _ in nombres) + ';')
        parametros.extend((documento, oid, monto_original, monto, *datos(fila), restante, *nuevos, usuario))
    if bloques:
        ejecutar_lote(base, 'SET NOCOUNT ON; SET XACT_ABORT ON; SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;\n'
                     'BEGIN TRY\nBEGIN TRANSACTION;\n' + '\n'.join(bloques) +
                     '\nCOMMIT;\nEND TRY\nBEGIN CATCH\nIF @@TRANCOUNT>0 ROLLBACK;\nTHROW;\nEND CATCH;', tuple(parametros))


def ejecutar_lote(base, sql, parametros, conectar=None):
    """Espera todos los resultados ODBC antes de confirmar la transacción.

    BaseDatos.command solo avanza una vez con nextset(); los triggers pueden
    producir resultados intermedios y errores posteriores que deben consumirse.
    """
    if conectar is None:
        import pyodbc
        conectar = pyodbc.connect
    conexion = conectar(base._BaseDatos__conexion_base_de_datos, autocommit=False)
    cursor = None
    try:
        cursor = conexion.cursor()
        cursor.execute(sql, parametros)
        while cursor.nextset():
            pass
        conexion.commit()
    except Exception:
        conexion.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conexion.close()
