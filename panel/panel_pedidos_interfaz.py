import tkinter as tk
from tkinter import font as tkfont
from cayal.ventanas import Ventanas


class InterfazPanelPedidos:
    def __init__(self, master):
        self.master = master
        self.ventanas = Ventanas(self.master)
        self._ajustar_tamano_panel()
        self._cargar_frames()
        self._cargar_componentes_forma()
        self._configurar_expansion_frames()
        self.master.after_idle(self._hacer_panel_no_modal)
        self.ventanas.situar_ventana_arriba('frame_principal')

    def _ajustar_tamano_panel(self):
        """Aprovecha la resolución sin exceder el área visible."""
        ancho_pantalla = self.master.winfo_screenwidth()
        alto_pantalla = self.master.winfo_screenheight()

        ancho = min(
            max(1, ancho_pantalla - 40),
            max(1000, int(ancho_pantalla * 0.94)),
        )
        alto = min(
            max(1, alto_pantalla - 80),
            max(650, int(alto_pantalla * 0.90)),
        )
        posicion_x = max(0, (ancho_pantalla - ancho) // 2)
        posicion_y = max(0, (alto_pantalla - alto) // 2)

        self.master.geometry(
            f'{ancho}x{alto}+{posicion_x}+{posicion_y}'
        )
        self.master.update_idletasks()

    def _hacer_panel_no_modal(self):
        """Libera únicamente el grab heredado que pertenezca al panel."""
        self.master.resizable(True, True)
        try:
            if self.master.grab_current() == self.master:
                self.master.grab_release()
        except tk.TclError:
            pass

    def _configurar_expansion_frames(self):
        """Reserva espacio visible para la tabla principal y su detalle."""
        componentes = self.ventanas.componentes_forma
        frame_principal = componentes['frame_principal']
        frame_captura = componentes['frame_captura']
        frame_detalle = componentes['frame_detalle']

        self.master.grid_rowconfigure(0, weight=1)
        self.master.grid_columnconfigure(0, weight=1)

        frame_principal.grid_columnconfigure(0, weight=1)
        frame_principal.grid_columnconfigure(1, weight=0)
        frame_principal.grid_rowconfigure(3, weight=3)
        frame_principal.grid_rowconfigure(5, weight=2)

        frame_captura.grid_rowconfigure(0, weight=1)
        frame_captura.grid_columnconfigure(0, weight=1)
        frame_detalle.grid_rowconfigure(0, weight=1)
        frame_detalle.grid_columnconfigure(0, weight=1)

        self.ventanas.ajustar_componente_en_frame(
            'tvw_detalle',
            'frame_detalle',
            expandir=True,
        )

    def calcular_filas_tabla_pedidos(self):
        """Calcula sólo las filas variables de la tabla principal."""
        self.master.update_idletasks()
        alto_pantalla = self.master.winfo_screenheight()
        alto_ventana = self.master.winfo_height()

        # La resolución no equivale al espacio disponible: el panel puede no
        # estar maximizado, como ocurre al ejecutarlo dentro de una sesión
        # remota. Usa la altura real cuando la ventana ya está dibujada.
        if alto_ventana > 100:
            alto_disponible = min(alto_ventana, alto_pantalla)
        else:
            alto_disponible = alto_pantalla

        try:
            escala = float(self.master.tk.call('tk', 'scaling'))
        except (tk.TclError, TypeError, ValueError):
            escala = 96 / 72

        factor_dpi = max(1.0, escala / (96 / 72))

        alto_fila = max(22, int(16 * escala))
        tabla_detalle = self.ventanas.componentes_forma.get('tvw_detalle')
        try:
            filas_detalle = int(tabla_detalle.cget('height'))
        except (AttributeError, tk.TclError, TypeError, ValueError):
            filas_detalle = 5

        # La tabla inferior es fija: sus filas y encabezado se reservan antes
        # de calcular el espacio disponible para el Tableview principal.
        alto_tabla_detalle = (filas_detalle + 1) * alto_fila
        alto_controles = int(300 * factor_dpi)
        alto_reservado = alto_controles + alto_tabla_detalle
        filas = int((alto_disponible - alto_reservado) / alto_fila)

        return max(10, min(32, filas))

    def _cargar_frames(self):

        frames = {

            'frame_principal': ('master', None,
                                {'row': 0, 'column': 0, 'sticky': tk.NSEW}),

            'frame_herramientas': ('frame_principal', None,
                                   {'row': 0, 'column': 0, 'pady': 0, 'padx': 0,
                                    'sticky': tk.W}),

            'frame_totales': ('frame_principal', None,
                              {'row': 0, 'column': 1, 'pady': (5, 0), 'padx': (5, 5),
                               'sticky': tk.NE}),

            'frame_resumen': ('frame_totales', 'Resumen del día',
                             {'row': 0, 'column': 0, 'pady': 0, 'padx': 0,
                              'sticky': tk.EW}),

            'frame_filtros': ('frame_principal', None,
                              {'row': 2, 'column': 0, 'columnspan': 2, 'pady': 0, 'padx': 0,
                               'sticky': tk.NSEW}),

            'frame_horarios': ('frame_filtros', None,
                               {'row': 0, 'column': 0, 'pady': 0, 'padx': 0,
                                'sticky': tk.NSEW}),

            'frame_fecha': ('frame_filtros', None,
                            {'row': 0, 'column': 1, 'pady': 0, 'padx': 0,
                             'sticky': tk.NSEW}),

            'frame_den_fecha': ('frame_fecha', None,
                            {'row': 0, 'column': 0, 'pady': 0, 'padx': 0,
                             'sticky': tk.NSEW}),

            'frame_chks': ('frame_fecha', None,
                            {'row': 0, 'column': 1, 'pady': 0, 'padx': 0,
                             'sticky': tk.NSEW}),

            'frame_capturista': ('frame_filtros', None,
                            {'row': 0, 'column': 3, 'pady': 0, 'padx': 0,
                             'sticky': tk.NSEW}),

            'frame_status': ('frame_filtros', None,
                                {'row': 0, 'column': 5, 'pady': 0, 'padx': 0,
                                 'sticky': tk.NSEW}),

            'frame_captura': ('frame_principal', None,
                              {'row': 3, 'columnspan': 2, 'column': 0, 'pady': 0, 'padx':0,
                               'sticky': tk.NSEW}),

            'frame_comentarios': ('frame_principal', None,
            {'row': 4, 'columnspan': 2, 'column': 0, 'pady': 0, 'padx': 0,
             'sticky': tk.NSEW}),

        'frame_detalle': ('frame_principal', None,
                              {'row': 5, 'columnspan': 2, 'column': 0, 'pady': 0, 'padx': 0,
                               'sticky': tk.NSEW}),

        }

        self.ventanas.crear_frames(frames)

    def _cargar_componentes_forma(self):
        ancho, alto = self.ventanas.obtener_resolucion_pantalla()
        componentes = {
            'cbx_horarios': ('frame_horarios', None, 'Horas:', None),

            'cbx_capturista': ('frame_capturista', None, 'Captura:', None),

            'cbx_status': ('frame_status', None, 'Status:', None),

            'den_fecha': ('frame_den_fecha',
                          'normal',   None
                          , None),

            'chk_sin_anexos_y_cambios': ('frame_chks',
                              {'row': 5, 'column': 1, 'pady': 0, 'padx': 0, 'sticky': tk.W},
                              'sin anexo-cambios', None),

            'chk_sin_fecha': ('frame_chks',
                                 {'row': 5, 'column': 3, 'pady': 0, 'padx': 0, 'sticky': tk.W},
                                 'Sin fecha', None),

            'chk_transferencias': ('frame_chks',
                              {'row': 5, 'column': 5, 'pady': 0, 'padx': 0, 'sticky': tk.W},
                              'Transferencias', None),
            'tbx_comentarios': ('frame_comentarios', {'row': 0, 'column': 1, 'pady': 0, 'padx': 0, 'sticky': tk.NSEW},
                                ' ', None),
            'tvw_detalle':('frame_detalle', self.crear_columnas_tabla_detalle(), 5, None)
        }

        self.ventanas.crear_componentes(componentes)
        self._crear_resumen()
        frame_comentario = self.ventanas.componentes_forma['frame_comentarios']
        frame_comentario.columnconfigure(1, weight=1)  # Asegurar que la columna 1 se extienda
        frame_comentario.rowconfigure(0, weight=1)

    def _crear_resumen(self):
        """Etiquetas contiguas en el espacio antes ocupado por los medidores."""
        etiquetas = (
            ('total', 'Registros: 0', 0, 0, 3, 'primary'),
            ('pedidos', 'Pedidos netos: 0', 0, 3, 3, 'primary'),
            ('anexos', 'Anexos: 0', 1, 0, 2, 'default'),
            ('cambios', 'Cambios: 0', 1, 2, 2, 'default'),
            ('cancelados', 'Cancelados: 0', 1, 4, 2, 'secondary'),
            ('en_tiempo', 'En tiempo: 0', 2, 0, 2, 'success'),
            ('proximos', 'Próximos: 0', 2, 2, 2, 'warning'),
            ('retrasados', 'Retrasos: 0', 2, 4, 2, 'danger'),
            ('kilos_producidos', 'Kilos del día: —', 3, 0, 3, 'default'),
            ('piezas_producidas', 'Piezas del día: —', 3, 3, 3, 'default'),
        )
        colores = {
            'primary': ('#e6eefb', '#174783'),
            'default': ('#eef2f7', '#283747'),
            'secondary': ('#e8ebef', '#475569'),
            'success': ('#e4f2e8', '#216239'),
            'warning': ('#fff0d4', '#805000'),
            'danger': ('#fbe5e5', '#9c2929'),
        }
        fuente = tkfont.nametofont('TkDefaultFont', root=self.master)
        fuente_negrita = (fuente.actual('family'), fuente.actual('size'), 'bold')
        self.ventanas.crear_componentes({
            f'lbl_resumen_{clave}': (
                'frame_resumen',
                {'text': texto, 'anchor': 'center', 'padding': (6, 4), 'font': fuente_negrita,
                 'background': colores[estilo][0], 'foreground': colores[estilo][1]},
                {'row': fila, 'column': columna, 'columnspan': ancho,
                 'sticky': tk.NSEW, 'padx': 1, 'pady': 1},
                None,
            )
            for clave, texto, fila, columna, ancho, estilo in etiquetas
        })
        frame = self.ventanas.componentes_forma['frame_resumen']
        frame.configure(bootstyle='primary')
        for columna in range(6):
            frame.grid_columnconfigure(columna, weight=1, uniform='resumen')

    def crear_columnas_tabla_detalle(self):
        columnas = [
            {"text": "Pedido", "stretch": False, 'width': 68, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Producido", "stretch": False, 'width': 68, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Tipo", "stretch": False, 'width': 50, 'column_anchor': tk.E,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Clave", "stretch": False, 'width': 100, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Producto", "stretch": False, 'width': 445, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},

            {"text": "Precio", "stretch": False, 'width': 80, 'column_anchor': tk.E,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Total", "stretch": False, 'width': 100, 'column_anchor': tk.E,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Esp.", "stretch": False, 'width': 35, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "ProductID", "stretch": False, 'width': 80, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "DocumentItemID", "stretch": False, 'width': 80, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "ItemProductionStatusModified", "stretch": False, 'width': 0, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "ClaveUnidad", "stretch": False, 'width': 100, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "StatusSurtido", "stretch": False, 'width': 100, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "UnitPrice", "stretch": False, 'width': 100, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "Piezas", "stretch": False, 'width': 60, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Monto", "stretch": False, 'width': 60, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Especificaciones", "stretch": False, 'width': 390, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "ProductTypeIDCayal", "stretch": False, 'width': 100, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
        ]

        return self.ventanas.ajustar_columnas_a_resolucion(columnas)

    def crear_columnas_tabla(self):
        columnas = [
            {"text": "Pedido", "stretch": True, "width": 80},
            {"text": "Relacion", "stretch": True, "width": 80},
            {"text": "Factura", "stretch": True, "width": 80},
            {"text": "Cliente", "stretch": False, "width": 130},
            {"text": "F.Captura", "stretch": True, "width": 70},
            {"text": "H.Captura", "stretch": True, "width": 45},
            {"text": "Captura", "stretch": True, "width": 65},
            {"text": "F.Entrega", "stretch": False, "width": 70},
            {"text": "H.Entrega", "stretch": True, "width": 45},
            {"text": "Direccion", "stretch": True, "width": 80},
            {"text": "HoraID", "stretch": False, "width": 0},
            {"text": "WayToPayID", "stretch": False, "width": 0},
            {"text": "F.Pago", "stretch": True, "width": 70},
            {"text": "Status", "stretch": True, "width": 70},
            {"text": "Ruta", "stretch": True, "width": 40},
            {"text": "OrderTypeID", "stretch": False, "width": 0},
            {"text": "Tipo", "stretch": True, "width": 50},
            {"text": "OrderDeliveryTypeID", "stretch": False, "width": 0},
            {"text": "T.Entrega", "stretch": True, "width": 70},
            {"text": "OrderTypeOriginID", "stretch": False, "width": 0},
            {"text": "Origen", "stretch": True, "width": 70},
            {"text": "ProductionTypeID", "stretch": False, "width": 0},
            {"text": "Áreas", "stretch": True, "width": 50},
            {"text": "PriorityID", "stretch": False, "width": 0},
            {"text": "Impreso", "stretch": True, "width": 50},
            {"text": "Prioridad", "stretch": True, "width": 70},
            {"text": "DocumentTypeID", "stretch": False, "width": 0},
            {"text": "T.Docto", "stretch": True, "width": 65},
            {"text": "Adicionales", "stretch": False, "width": 0},
            {"text": "PaymentConfirmedID", "stretch": False, "width": 0},
            {"text": "Pago", "stretch": False, "width": 0},
            {"text": "SubTotal", "stretch": False, "width": 0},
            {"text": "Impuestos", "stretch": False, "width": 0},
            {"text": "Cancelado", "stretch": False, "width": 0},
            {"text": "Total", "stretch": True, "width": 85},
            {"text": "T.Factura", "stretch": True, "width": 85},
            {"text": "Mensajes", "stretch": False, "width": 0},
            {"text": "TypeStatusID", "stretch": False, "width": 0},
            {"text": "StatusScheduleID", "stretch": False, "width": 0},
            {"text": "Comentarios", "stretch": False, "width": 0},
            {"text": "OrderDocumentID", "stretch": False, "width": 0},
            {"text": "BusinessEntityID", "stretch": False, "width": 0},
            {"text": "DepotID", "stretch": False, "width": 0},
            {"text": "AddressDetailID", "stretch": False, "width": 0},
            {"text": "CaptureBy", "stretch": False, "width": 0}
        ]
        return self.ventanas.ajustar_columnas_a_resolucion(columnas)
