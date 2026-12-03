import tkinter as tk
from tkinter import simpledialog
from herramientas.capturar_documento.herramientas.cobro_rapido.division_cobro import importe, validar_division, guardar_ediciones
from cayal.ventanas import Ventanas
from herramientas.capturar_documento.herramientas.cobro_rapido.popup_editar_cobro import ActualizarCobro

class EditarCobros:

    def __init__(self, master, base_de_datos, utilerias, parametros):
        self._master = master
        self._parametros = parametros
        self._base_de_datos = base_de_datos
        self._utilerias = utilerias

        self._user_id = self._parametros.id_usuario
        self._document_id = self._parametros.id_principal
        self._consulta_cobros = self._buscar_cobros_relacionados() or []
        self._divisiones = {}
        self._siguiente_id = -1

        self._ventanas = Ventanas(self._master)
        self._crear_componentes()
        self._cargar_eventos()
        self._rellenar_tabla_cobros()
        self._ventanas.configurar_ventana_ttkbootstrap(titulo='Editar cobros')

        self._master.lift()
        self._master.focus_force()

    def _buscar_cobros_relacionados(self):
        sql = """
                SELECT DP.Amount, FP.[Value], DF.Afiliacion,  DF.Barcode, ISNULL(TM.Banco, 'NO APLICA' ) Banco,
                    ISNULL(U.UserName, 'SIN USUARIO') UserName,
                    DF.FinancialOperationID, ISNULL(TM.FinancialEntityID,0)  FinancialEntityID, DF.PaymentMethodID

                FROM docDocumentPayment DP INNER JOIN
                     docFinancialOperation DF ON DP.FinancialOperationID = DF.FinancialOperationID INNER JOIN
                     vwcboAnexo20v33_FormaPago FP ON DF.PaymentMethodID = FP.ID LEFT OUTER JOIN
                zvwTerminalesBancariasCayalMenu TM ON DF.Barcode = TM.Barcode LEFT OUTER JOIN
                engUser U ON DF.CreatedBy = U.UserID
                WHERE DP.DeletedOn IS NULL AND DF.DeletedOn IS NULL AND DP.DocumentID = ? AND CAST(DF.CreatedOn as date) = CAST(GETDATE() as date)
            """

        info_documento = self._base_de_datos.buscar_info_documento(self._document_id)
        if not info_documento:
            return

        if info_documento[0]['CancelledBy'] != 0:
            print('rechazado por cancelado')
            return
        if info_documento[0]['Globalized'] != 0:
            print('rechazado por globalizado')
            return

        return self._base_de_datos.fetchall(sql, (self._document_id,))

    def _crear_componentes(self):
        componentes = [
            ('tvw_cobros', self._crear_columnas()),
            ('btn_dividir', 'Dividir cobro'),
            ('btn_guardar', 'Guardar')
        ]
        self._ventanas.crear_formulario_simple(componentes)
        self._ventanas.componentes_forma['btn_dividir'].configure(bootstyle='warning')

    def _crear_columnas(self):
        return  [
            {'text': 'Monto', "stretch": False, 'width': 60, 'column_anchor': tk.E, 'heading_anchor': tk.E,
             'hide': 0},
            {'text': 'Forma de Pago', "stretch": False, 'width': 160, 'column_anchor': tk.W, 'heading_anchor': tk.W,
             'hide': 0},
            {'text': 'Afiliacion', "stretch": False, 'width': 80, 'column_anchor': tk.E, 'heading_anchor': tk.E,
             'hide': 0},
            {'text': 'Barcode', "stretch": False, 'width': 80, 'column_anchor': tk.E,
             'heading_anchor': tk.E,
             'hide': 0},
            {'text': 'Banco', "stretch": False, 'width': 80, 'column_anchor': tk.E, 'heading_anchor': tk.E,
             'hide': 0},
            {'text': 'Usuario', "stretch": False, 'width': 90, 'column_anchor': tk.E, 'heading_anchor': tk.E,
             'hide': 0},
            {'text': 'FinancialOperationID', "stretch": False, 'width': 60, 'column_anchor': tk.E,
             'heading_anchor': tk.E,
             'hide': 1},
            {'text': 'FinancialEntityID', "stretch": False, 'width': 60, 'column_anchor': tk.E,
             'heading_anchor': tk.E,
             'hide': 1},
            {'text': 'PaymentMethodID', "stretch": False, 'width': 60, 'column_anchor': tk.E,
             'heading_anchor': tk.E,
             'hide': 1}

        ]

    def _rellenar_tabla_cobros(self):
        self._ventanas.rellenar_treeview('tvw_cobros',
                                         self._crear_columnas(),
                                         self._consulta_cobros,
                                         valor_barra_desplazamiento=5,
                                         variar_color_filas=True)

    def _cargar_eventos(self):
        eventos = {
            'btn_cancelar':self._master.destroy,
            'btn_guardar':self._guardar_cambios,
            'btn_dividir':self._dividir_cobro,
            'tvw_cobros': (lambda event:self._llamar_poppup(), 'doble_click')
        }
        self._ventanas.cargar_eventos(eventos)

    def _llamar_poppup(self):

        if not self._ventanas.validar_seleccion_una_fila_treeview('tvw_cobros'):
            return

        fila = self._ventanas.obtener_seleccion_filas_treeview('tvw_cobros')

        if not fila:
            return

        valores_fila = self._ventanas.procesar_fila_treeview('tvw_cobros', fila)
        ventana = self._ventanas.crear_popup_ttkbootstrap(titulo='Editar')
        instancia = ActualizarCobro(ventana, self._parametros, self._base_de_datos, dict(valores_fila))
        ventana.wait_window()

        if instancia.actualizar_fila:
            self._ventanas.actualizar_fila_treeview_diccionario('tvw_cobros', fila, instancia.valores_fila)

    def _dividir_cobro(self):
        if not self._ventanas.validar_seleccion_una_fila_treeview('tvw_cobros'):
            return
        fila = self._ventanas.obtener_seleccion_filas_treeview('tvw_cobros')
        valores = self._ventanas.procesar_fila_treeview('tvw_cobros', fila)
        oid = int(valores['FinancialOperationID'])
        if oid < 0 or oid in self._divisiones:
            self._ventanas.mostrar_mensaje(
                mensaje='Guarde los cambios antes de volver a dividir este cobro.', master=self._master)
            return
        nuevo_monto = simpledialog.askstring(
            'Dividir cobro',
            f"Cobro aplicado: {valores['Monto']}\nImporte del nuevo cobro:",
            parent=self._master)
        if nuevo_monto is None:
            return
        try:
            conservado = validar_division(valores['Monto'], nuevo_monto)
            nuevo_monto = importe(nuevo_monto)
        except ValueError as error:
            self._ventanas.mostrar_mensaje(mensaje=str(error), master=self._master)
            return
        nueva = dict(valores)
        nueva['Monto'] = str(nuevo_monto)
        nueva['FinancialOperationID'] = self._siguiente_id
        ventana = self._ventanas.crear_popup_ttkbootstrap(titulo='Forma de pago del nuevo cobro')
        instancia = ActualizarCobro(ventana, self._parametros, self._base_de_datos, nueva)
        ventana.wait_window()
        if not instancia.actualizar_fila:
            return
        valores['Monto'] = str(conservado)
        self._ventanas.actualizar_fila_treeview_diccionario('tvw_cobros', fila, valores)
        self._ventanas.insertar_fila_treeview(
            'tvw_cobros', tuple(instancia.valores_fila[col['text']] for col in self._crear_columnas()))
        self._divisiones[oid] = self._siguiente_id
        self._siguiente_id -= 1

    def _guardar_cambios(self):
        filas = self._ventanas.obtener_filas_treeview('tvw_cobros')
        if not filas:
            self._master.destroy()
            return
        valores = [self._ventanas.procesar_fila_treeview('tvw_cobros', fila) for fila in filas]
        try:
            guardar_ediciones(
                self._base_de_datos, self._document_id, self._user_id,
                self._consulta_cobros,
                {int(f['FinancialOperationID']): f for f in valores}, self._divisiones)
        except Exception as error:
            self._ventanas.mostrar_mensaje(
                mensaje=f'No se guardaron los cambios.\n{error}', master=self._master)
            return
        self._master.destroy()
