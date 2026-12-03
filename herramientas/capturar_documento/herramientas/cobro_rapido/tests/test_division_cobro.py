import ast
from decimal import Decimal
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro import importe, validar_division, guardar_ediciones, _sql_fiscal


class DivisionTests(unittest.TestCase):
    def setUp(self):
        parche = patch('herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro.ejecutar_lote',
                       side_effect=lambda base, sql, params: base.command(sql, params))
        self.addCleanup(parche.stop)
        parche.start()
        self.original = dict(Amount='1000.00', FinancialOperationID=12,
                             PaymentMethodID=1, FinancialEntityID=0, Afiliacion='0', Barcode='0')
        self.fila = dict(Monto='600.00', PaymentMethodID=1, FinancialEntityID=0,
                         Afiliacion='0', Barcode='0')
        self.nueva = dict(Monto='400.00', PaymentMethodID=28, FinancialEntityID=9,
                          Afiliacion='123', Barcode='012345')

    def test_diferencia_exacta(self):
        self.assertEqual(validar_division('1000', '600'), Decimal('400'))
        self.assertEqual(validar_division('0.03', '0.01'), Decimal('0.02'))

    def test_rechaza_importes_invalidos(self):
        for monto in ('', 'abc', 'NaN', 'Infinity', '-1', '0', '1.001'):
            with self.subTest(monto=monto), self.assertRaises(ValueError):
                importe(monto)
        for monto in ('1000', '1001'):
            with self.assertRaises(ValueError):
                validar_division('1000', monto)

    def test_guardado_atomico_con_fiscal_y_parametros(self):
        db = Mock()
        guardar_ediciones(db, 50, 8, [self.original], {12:self.fila, -1:self.nueva}, {12:-1})
        db.command.assert_called_once()
        sql, params = db.command.call_args.args
        self.assertEqual(sql.count('?'), len(params))
        self.assertEqual(len(params), 14)
        self.assertEqual(params[3], Decimal('600'))
        self.assertEqual(params[8], Decimal('400'))
        self.assertIn('ROLLBACK', sql)
        self.assertIn('docFinancialOperationTaxDetail', sql)
        self.assertIn('docDocumentCFD', sql)
        self.assertIn('UPDLOCK', sql)
        self.assertIn('SaldoInsoluto', sql)

    def test_rechaza_total_inconsistente_sin_escribir(self):
        db = Mock()
        self.nueva['Monto'] = '401'
        with self.assertRaises(ValueError):
            guardar_ediciones(db, 50, 8, [self.original], {12:self.fila, -1:self.nueva}, {12:-1})
        db.command.assert_not_called()

    def test_tarjeta_requiere_terminal(self):
        db = Mock()
        self.nueva['Barcode'] = '0'
        with self.assertRaises(ValueError):
            guardar_ediciones(db, 50, 8, [self.original], {12:self.fila, -1:self.nueva}, {12:-1})
        db.command.assert_not_called()

    def test_sin_ediciones_no_escribe(self):
        db = Mock()
        self.fila['Monto'] = '1000'
        guardar_ediciones(db, 50, 8, [self.original], {12:self.fila}, {})
        db.command.assert_not_called()

    def test_edicion_existente_sin_dividir(self):
        db = Mock()
        self.fila.update(Monto='1000', PaymentMethodID=3)
        guardar_ediciones(db, 50, 8, [self.original], {12:self.fila}, {})
        sql, params = db.command.call_args.args
        self.assertEqual(params[8], Decimal('0'))
        self.assertEqual(sql.count('?'), len(params))

    def test_parametros_fiscales_en_ambos_ordenes(self):
        sql = _sql_fiscal(-100, -200)
        self.assertIn('@p0=@Doc, @p1=@Nueva', sql)
        self.assertIn('@p0=@Nueva, @p1=@Doc', sql)
        self.assertNotIn('?', sql)

    def _controlador(self):
        modulo = ast.parse((Path(__file__).resolve().parents[1] / 'controlador_cobro_rapido.py').read_text())
        clase = next(n for n in modulo.body if isinstance(n, ast.ClassDef))
        clase.body = [n for n in clase.body if isinstance(n, ast.FunctionDef)
                      and n.name in ('_eliminar_cobro_tabla', '_cobrar_documento')]
        import datetime
        entorno = {'datetime': datetime}
        exec(compile(ast.Module(body=[clase], type_ignores=[]), '<controller>', 'exec'), entorno)
        return entorno['ControladorCobroRapido']()

    def test_eliminar_parcial_conserva_conteo_restante(self):
        c = self._controlador()
        c._interfaz = Mock()
        v = c._interfaz.ventanas
        v.obtener_seleccion_filas_treeview.return_value = ['fila1']
        v.procesar_fila_treeview.return_value = {'Monto': '100'}
        v.obtener_filas_treeview.return_value = ['fila2', 'fila3']
        c._utilerias = Mock()
        c._utilerias.redondear_valor_cantidad_a_decimal.return_value = Decimal('100')
        c._saldo = Decimal('20')
        c._actualizar_etiqueta_saldo = Mock()
        c._eliminar_cobro_tabla()
        self.assertEqual(c._numero_cobros_aplicados, 2)
        self.assertEqual(c._saldo, Decimal('120'))

    def test_error_no_marca_documento_cobrado_y_libera_intento(self):
        c = self._controlador()
        c._cobrando = False
        c.documento_cobrado = False
        c._numero_cobros_aplicados = 0
        c._crear_valores_cobro = Mock(side_effect=RuntimeError('fallo'))
        with self.assertRaises(RuntimeError):
            c._cobrar_documento()
        self.assertFalse(c.documento_cobrado)
        self.assertFalse(c._cobrando)

    def test_diagnosticos_separados_y_validaciones_solo_division(self):
        from herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro import SQL_EDITAR
        self.assertNotIn('otra moneda o importe no conciliado', SQL_EDITAR)
        self.assertLess(SQL_EDITAR.index('IF @NuevoMonto>0'),
                        SQL_EDITAR.index('IF @ImporteOperacion<>@Original'))
        self.assertIn('ROUND(CAST(Amount AS DECIMAL(28,8)),2)', SQL_EDITAR)
        self.assertNotIn('THROW 50104', SQL_EDITAR)
        self.assertIn('THEN ISNULL(Registrado,0)', SQL_EDITAR)
        self.assertIn('@NuevoBarcode,VendorUserID,0', SQL_EDITAR)
        self.assertIn('ISNULL(NULLIF(@TipoCambio,0),1)', SQL_EDITAR)
        self.assertIn('IF ISNULL(@Moneda,0)<>3', SQL_EDITAR)

    def test_division_tarjeta_admite_cualquier_forma_soportada(self):
        self.original.update(PaymentMethodID=4, FinancialEntityID=9,
                             Afiliacion='123', Barcode='012345', Registrado=1)
        self.fila.update(PaymentMethodID=4, FinancialEntityID=9,
                         Afiliacion='123', Barcode='012345')
        for metodo in (1, 2, 3, 4, 28):
            with self.subTest(metodo=metodo):
                db = Mock()
                nueva = dict(self.nueva, PaymentMethodID=metodo)
                guardar_ediciones(db, 50, 8, [self.original],
                                  {12: self.fila, -1: nueva}, {12: -1})
                sql, params = db.command.call_args.args
                self.assertEqual(params[4], 4)
                self.assertEqual(params[9], metodo)
                self.assertEqual(params[12], '012345' if metodo in (4, 28) else '0')
                self.assertNotIn('THROW 50104', sql)

    def test_nuevo_cobro_con_usuario_y_aplicacion_verificados(self):
        from herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro import SQL_EDITAR
        self.assertIn('OUTPUT INSERTED.FinancialOperationID INTO @OperacionesNuevas', SQL_EDITAR)
        self.assertIn('THEN @Usuario ELSE CreatedBy END', SQL_EDITAR)
        self.assertIn('THROW 50111', SQL_EDITAR)
        self.assertIn('THROW 50112', SQL_EDITAR)
        consulta = (Path(__file__).resolve().parents[1] / 'editar_cobro.py').read_text()
        self.assertIn('LEFT OUTER JOIN\n                engUser', consulta)

    def test_captura_solicita_nuevo_importe_y_descuenta_del_original(self):
        modulo = ast.parse((Path(__file__).resolve().parents[1] / 'editar_cobro.py').read_text())
        clase = next(n for n in modulo.body if isinstance(n, ast.ClassDef))
        clase.body = [n for n in clase.body if isinstance(n, ast.FunctionDef)
                      and n.name == '_dividir_cobro']
        dialogo = Mock()
        dialogo.askstring.return_value = '250'
        popup = Mock()
        popup.actualizar_fila = True
        popup.valores_fila = {'Monto': '250', 'FinancialOperationID': -1}
        constructor = Mock(return_value=popup)
        entorno = dict(simpledialog=dialogo, importe=importe,
                       validar_division=validar_division, ActualizarCobro=constructor)
        exec(compile(ast.Module(body=[clase], type_ignores=[]), '<editor>', 'exec'), entorno)
        editor = entorno['EditarCobros']()
        editor._ventanas = Mock()
        editor._ventanas.procesar_fila_treeview.return_value = {
            'Monto': '1000', 'FinancialOperationID': 12}
        editor._divisiones = {}
        editor._siguiente_id = -1
        editor._master = Mock()
        editor._parametros = Mock()
        editor._base_de_datos = Mock()
        editor._crear_columnas = lambda: [{'text': 'Monto'}, {'text': 'FinancialOperationID'}]
        editor._dividir_cobro()
        self.assertIn('Importe del nuevo cobro:', dialogo.askstring.call_args.args[1])
        self.assertEqual(constructor.call_args.args[3]['Monto'], '250')
        actualizada = editor._ventanas.actualizar_fila_treeview_diccionario.call_args.args[2]
        self.assertEqual(actualizada['Monto'], '750')
        self.assertEqual(editor._divisiones, {12: -1})

    def test_importaciones_resuelven_desde_raiz_del_panel(self):
        import importlib.util
        carpeta = Path(__file__).resolve().parents[1]
        prefijo = 'herramientas.capturar_documento.herramientas.cobro_rapido.'
        for archivo in carpeta.glob('*.py'):
            for nodo in ast.walk(ast.parse(archivo.read_text())):
                if not isinstance(nodo, ast.ImportFrom) or not nodo.module:
                    continue
                with self.subTest(archivo=archivo.name, modulo=nodo.module):
                    self.assertFalse(nodo.module.startswith('capturar_documento.'))
                    if nodo.module.startswith(prefijo):
                        self.assertIsNotNone(importlib.util.find_spec(nodo.module))

    def test_sintaxis(self):
        for p in Path(__file__).resolve().parents[1].glob('*.py'):
            ast.parse(p.read_text(), filename=str(p))


class EjecucionLoteTests(unittest.TestCase):
    def test_confirma_solo_despues_de_consumir_todos_los_resultados(self):
        from herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro import ejecutar_lote
        conexion = Mock()
        cursor = conexion.cursor.return_value
        cursor.nextset.side_effect = [True, True, False]
        def confirmar():
            self.assertEqual(cursor.nextset.call_count, 3)
        conexion.commit.side_effect = confirmar
        ejecutar_lote(Mock(), 'SQL', (), conectar=Mock(return_value=conexion))
        conexion.commit.assert_called_once()
        conexion.rollback.assert_not_called()
        cursor.close.assert_called_once()
        conexion.close.assert_called_once()

    def test_error_tardio_revierte_y_no_confirma(self):
        from herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro import ejecutar_lote
        conexion = Mock()
        cursor = conexion.cursor.return_value
        cursor.nextset.side_effect = [True, RuntimeError('falló el cobro adicional')]
        with self.assertRaisesRegex(RuntimeError, 'cobro adicional'):
            ejecutar_lote(Mock(), 'SQL', (), conectar=Mock(return_value=conexion))
        conexion.commit.assert_not_called()
        conexion.rollback.assert_called_once()
        cursor.close.assert_called_once()
        conexion.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
