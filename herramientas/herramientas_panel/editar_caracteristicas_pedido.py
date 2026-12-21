import tkinter as tk
import ttkbootstrap as ttk
from herramientas.capturar_documento.herramientas.capturar_cliente.mapa_direccion import MapaDireccion
from queue import Queue, Empty
from threading import Thread
from herramientas.herramientas_panel import ubicacion_provisional_pedido as ubicacion_pedido
from datetime import datetime, timedelta, date, time

from cayal.ventanas import Ventanas


class EditarCaracteristicasPedido:
    def __init__(self, master, parametros, base_de_datos, utilerias):
        self._master = master
        self._parametros = parametros
        self._base_de_datos = base_de_datos
        self._utilerias = utilerias
        self._ventanas = Ventanas(self._master)

        self._hoy = datetime.now().date()
        self._order_document_id = self._parametros.id_principal
        self._user_id = self._parametros.id_usuario
        self._business_entity_id = self._base_de_datos.fetchone(
            'SELECT BusinessEntityID FROM docDocumentOrderCayal WHERE OrderDocumentID = ?',
            (self._order_document_id,))

        self.info_pedido = self._base_de_datos.buscar_info_documento_pedido_cayal(self._order_document_id)[0]
        comments = self.info_pedido['CommentsOrder']
        comments = comments.upper().strip() if comments else comments

        self.info_pedido['CommentsOrder'] = comments

        self._ubicacion_pendiente = None
        self._error_ubicacion = None
        try:
            self._ubicacion_original = ubicacion_pedido.cargar(self._base_de_datos, self._order_document_id)
            self.info_pedido.update(self._ubicacion_original)
        except Exception:
            self._ubicacion_original = {}
            self._error_ubicacion = 'No se pudo cargar la ubicación provisional. Verifique las migraciones de ubicación y la conexión.'
        self.parametros_pedido = {}

        self._cargar_componentes_forma()
        self._inicializar_variables_de_instancia()

        fecha_entrega = self.info_pedido['DeliveryPromise']
        self._filtrar_horario_disponibles(fecha_entrega)


        self._rellenar_componentes()
        self._cargar_eventos()

        self._settear_valores_pedido_desde_base_de_datos()
        self._actualizar_mapa_direccion()

        if self.info_pedido['RelatedOrderID'] != 0:
            self._bloquear_componentes_segun_tipo_pedido(self._ventanas.obtener_input_componente('cbx_tipo'))
            # Una orden relacionada permite corregir únicamente su dirección.
            for nombre in self._ventanas.componentes_forma:
                if nombre.startswith(('cbx_', 'den_', 'txt_')) and nombre != 'cbx_direccion':
                    self._ventanas.bloquear_componente(nombre)
            self._ventanas.bloquear_componente('btn_mapa')


        self._ventanas.configurar_ventana_ttkbootstrap(titulo='Editar características', master=self._master, bloquear=False)
        self._ajustar_editor_a_pantalla()

    def _actualizar_mapa_direccion(self, event=None):
        self._mapa_direccion.actualizar({})
        self._boton_ver_mapa.configure(state='disabled')
        address_id, _ = self._direccion_y_entrega_seleccionadas()
        if not address_id or not self._business_entity_id:
            return
        filas = self._base_de_datos.fetchall("""
            SELECT D.Latitude, D.Longitude
            FROM dbo.orgAddressDetail D
            WHERE D.AddressDetailID = ? AND EXISTS (
                SELECT 1 FROM dbo.orgAddress A
                WHERE A.AddressDetailID = D.AddressDetailID
                  AND A.BusinessEntityID = ? AND A.DeletedOn IS NULL
            )
        """, (address_id, self._business_entity_id))
        self._mapa_direccion.actualizar(filas[0] if filas else {})
        disponible = self._mapa_direccion.coordenadas is not None
        self._boton_ver_mapa.configure(state='normal' if disponible else 'disabled')
        if not self._mostrar_mapa.get():
            self._mapa_direccion.frame.grid_remove()

    def _direccion_y_entrega_seleccionadas(self):
        direccion = self._ventanas.obtener_input_componente('cbx_direccion')
        entrega = self._ventanas.obtener_input_componente('cbx_entrega')
        address_id = next((r['AddressDetailID'] for r in self._consulta_direcciones if r['AddressName'] == direccion), None)
        delivery_id = next((r['DeliveryTypesID'] for r in self._consulta_tipos_entrega if r['DeliveryTypesName'] == entrega), None)
        return address_id, delivery_id

    def _editar_ubicacion_provisional(self):
        if self._error_ubicacion:
            self._ventanas.mostrar_mensaje(self._error_ubicacion)
            return
        address_id, delivery_id = self._direccion_y_entrega_seleccionadas()
        if not address_id or delivery_id != 1:
            self._ventanas.mostrar_mensaje('Seleccione una dirección y entrega a domicilio.')
            return
        popup = self._ventanas.crear_popup_ttkbootstrap()
        popup.title('Ubicación provisional del pedido')
        frame = ttk.Frame(popup, padding=12)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Enlace de Google Maps:').pack(anchor='w')
        entry = ttk.Entry(frame, width=65)
        entry.pack(fill='x', pady=8)
        values = self._ubicacion_original if self._ubicacion_original.get('AddressDetailID') == address_id else {}
        if self._ubicacion_pendiente and self._ubicacion_pendiente['address_id'] == address_id:
            values = self._ubicacion_pendiente['values']
        link = values.get('ProvisionalMapsUrl') or ''
        if not link and values.get('ProvisionalLatitude') is not None and values.get('ProvisionalLongitude') is not None:
            link = ubicacion_pedido.enlace_mapa({'Latitude': values['ProvisionalLatitude'], 'Longitude': values['ProvisionalLongitude']})
        entry.insert(0, link)
        buttons = ttk.Frame(frame)
        buttons.pack(anchor='e')
        results = Queue()
        busy = False

        def poll():
            if not popup.winfo_exists():
                return
            try:
                values, error = results.get_nowait()
            except Empty:
                popup.after(100, poll)
                return
            nonlocal busy
            busy = False
            accept.configure(state='normal', text='Aceptar')
            if error:
                self._ventanas.mostrar_mensaje(str(error))
                return
            if self._direccion_y_entrega_seleccionadas() != (address_id, delivery_id):
                self._ventanas.mostrar_mensaje('La dirección cambió. Vuelva a abrir la ubicación provisional.')
                return
            self._ubicacion_pendiente = {'address_id': address_id, 'values': values}
            self._ventanas.componentes_forma['btn_mapa'].configure(bootstyle='primary' if values.get('ProvisionalMapsUrl') else 'light')
            popup.destroy()

        def accept_link():
            nonlocal busy
            if busy:
                return
            text = entry.get()
            busy = True
            accept.configure(state='disabled', text='Consultando…')
            def resolve():
                try:
                    results.put((ubicacion_pedido.desde_enlace(text), None))
                except Exception as error:
                    results.put((None, error))
            Thread(target=resolve, daemon=True).start()
            popup.after(100, poll)

        accept = ttk.Button(buttons, text='Aceptar', command=accept_link)
        accept.pack(side='left', padx=4)
        ttk.Button(buttons, text='Cancelar', command=popup.destroy, bootstyle='danger').pack(side='left')
        popup.bind('<Escape>', lambda event: popup.destroy())
        popup.bind('<Return>', lambda event: accept_link())
        entry.focus_set()
        popup.transient(self._master)
        popup.grab_set()
        self._master.wait_window(popup)

    def _crear_columnas_tabla(self):
        return [
            {"text": "Folio", "stretch": False, 'width': 80, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Tipo", "stretch": False, 'width': 90, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Entrega", "stretch": False, 'width': 100, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Hora", "stretch": False, 'width': 60, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "Status", "stretch": False, 'width': 120, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 0},
            {"text": "OrderDocumentID", "stretch": False, 'width': 0, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
            {"text": "MinutosTranscurridos", "stretch": False, 'width': 0, 'column_anchor': tk.W,
             'heading_anchor': tk.W, 'hide': 1},
        ]

    def _cargar_componentes_forma(self):
        # Sólo el contenido se desplaza; las acciones permanecen en el master.
        self._master.rowconfigure(0, weight=1)
        self._master.columnconfigure(0, weight=1)
        self._visor = tk.Canvas(self._master, highlightthickness=0, width=700, height=580)
        self._visor.grid(row=0, column=0, sticky=tk.NSEW)
        barra = ttk.Scrollbar(self._master, orient='vertical', command=self._visor.yview)
        barra.grid(row=0, column=1, sticky=tk.NS)
        self._visor.configure(yscrollcommand=barra.set)
        contenido = ttk.Frame(self._visor)
        self._contenido_id = self._visor.create_window(0, 0, window=contenido, anchor='nw')
        self._ventanas.componentes_forma['frame_contenido'] = contenido
        contenido.bind('<Configure>', lambda event: self._visor.configure(scrollregion=self._visor.bbox('all')))
        self._visor.bind('<Configure>', lambda event: self._visor.itemconfigure(self._contenido_id, width=event.width))
        self._master.bind('<MouseWheel>', self._desplazar_contenido, add='+')
        self._master.bind('<Button-4>', self._desplazar_contenido, add='+')
        self._master.bind('<Button-5>', self._desplazar_contenido, add='+')
        self._master.bind('<FocusIn>', self._mostrar_control_enfocado, add='+')
        frames = {
            'frame_principal': (
                'frame_contenido',
                None,
                {'row': 0, 'column': 0, 'sticky': tk.NSEW},
            ),
            'frame_componentes': (
                'frame_principal',
                'Detalles Pedido:',
                {
                    'row': 0,
                    'column': 0,
                    'pady': 2,
                    'padx': 2,
                    'sticky': tk.W,
                },
            ),
            'frame_tabla': (
                'frame_principal',
                'Pedidos:',
                {
                    'row': 1,
                    'column': 0,
                    'pady': 2,
                    'padx': 2,
                    'sticky': tk.NSEW,
                },
            ),
            'frame_botones': (
                'master',
                None,
                {
                    'row': 1,
                    'column': 0,
                    'columnspan': 2,
                    'pady': 5,
                    'padx': 0,
                    'sticky': tk.W,
                },
            ),
        }
        self._ventanas.crear_frames(frames)
        self._mapa_direccion = MapaDireccion(
            self._ventanas.componentes_forma['frame_principal'], ajustar_ventana=False
        )
        self._mapa_direccion.frame.grid_configure(
            row=2, column=0, columnspan=1, padx=2, pady=2, sticky=tk.EW,
        )
        self._mapa_direccion.frame.grid_remove()
        principal = self._ventanas.componentes_forma['frame_principal']
        contenido.columnconfigure(0, weight=1)
        principal.columnconfigure(0, weight=1)
        self._mostrar_mapa = tk.BooleanVar(value=False)
        self._boton_ver_mapa = ttk.Checkbutton(
            principal, text='Mostrar ubicación', variable=self._mostrar_mapa,
            command=self._alternar_mapa,
        )
        self._boton_ver_mapa.grid(row=3, column=0, sticky=tk.W, padx=8, pady=4)

        componentes = {
            'cbx_tipo': ('frame_componentes', None, 'Tipo:', None),
            'cbx_documento': ('frame_componentes', None, 'Documento:', None),
            'cbx_direccion': ('frame_componentes', None, 'Dirección:', None),
            'cbx_sucursal': ('frame_componentes', None, 'Sucursal:', None),
            'cbx_prioridad': ('frame_componentes', None, 'Prioridad:', None),
            'den_fecha': ('frame_componentes', None, 'Entrega:', None),
            'cbx_horario': ('frame_componentes', None, 'Horario:', None),
            'cbx_origen': ('frame_componentes', None, 'Origen:', None),
            'cbx_entrega': ('frame_componentes', None, 'Entrega:', None),
            'cbx_forma_pago': ('frame_componentes', None, 'F.Pago:', None),
            'txt_comentario': ('frame_componentes', None, 'Com.:', None),
            'tvw_pedidos': (
                'frame_tabla',
                self._crear_columnas_tabla(),
                5,
                None,
            ),
        }
        self._ventanas.crear_componentes(componentes)
        campos = list(componentes)[:10]
        frame_campos = self._ventanas.componentes_forma['frame_componentes']
        for indice, nombre in enumerate(campos):
            control = self._ventanas.componentes_forma[nombre]
            etiqueta = frame_campos.grid_slaves(row=indice, column=0)[0]
            fila, columna = divmod(indice, 2)
            etiqueta.grid_configure(row=fila, column=columna * 2)
            control.grid_configure(row=fila, column=columna * 2 + 1, sticky=tk.EW)
        etiqueta_comentario = frame_campos.grid_slaves(row=10, column=0)[0]
        etiqueta_comentario.grid_configure(row=5, column=0)
        self._ventanas.componentes_forma['txt_comentario'].grid_configure(
            row=5, column=1, columnspan=3, sticky=tk.EW,
        )
        frame_campos.grid_configure(sticky=tk.EW)
        frame_campos.columnconfigure(1, weight=1)
        frame_campos.columnconfigure(3, weight=1)
        self._ventanas.ajustar_ancho_componente('txt_comentario', 40)
        herramientas = [
            {'nombre_icono': 'Save32.ico', 'etiqueta': 'Guardar', 'nombre': 'btn_guardar', 'comando': self._guardar_parametros_pedido},
            {'nombre_icono': 'Cancel32.ico', 'etiqueta': 'Cerrar', 'nombre': 'btn_cancelar', 'comando': self._master.destroy},
            {'nombre_icono': 'map.ico', 'etiqueta': 'Ubicación provisional', 'nombre': 'btn_mapa', 'comando': self._editar_ubicacion_provisional},
        ]
        self._barra_ubicacion = self._ventanas.crear_barra_herramientas(herramientas, 'frame_botones')
        frame = self._ventanas.componentes_forma['frame_botones']
        for herramienta in herramientas:
            nombre = herramienta['nombre']
            self._ventanas.componentes_forma[nombre] = frame.nametowidget(nombre)
        if self._ubicacion_original.get('ProvisionalMapsUrl') or self._ubicacion_original.get('ProvisionalLatitude') is not None:
            self._ventanas.componentes_forma['btn_mapa'].configure(bootstyle='primary')


    def _alternar_mapa(self):
        if self._mostrar_mapa.get() and self._mapa_direccion.coordenadas:
            self._mapa_direccion.frame.grid()
        else:
            self._mapa_direccion.frame.grid_remove()

    def _desplazar_contenido(self, event):
        # No interceptar la rueda de combos, comentarios o tabla.
        if event.widget not in (self._visor, self._master) and event.widget.winfo_class() in (
                'TCombobox', 'Text', 'Treeview'):
            return
        limites = self._visor.bbox('all')
        if not limites or limites[3] <= self._visor.winfo_height():
            return
        delta = -1 if getattr(event, 'num', None) == 4 else 1
        if getattr(event, 'delta', 0):
            delta = -1 if event.delta > 0 else 1
        self._visor.yview_scroll(delta * 3, 'units')

    def _mostrar_control_enfocado(self, event):
        control = event.widget
        contenido = self._ventanas.componentes_forma['frame_contenido']
        if not str(control).startswith(str(contenido) + '.'):
            return
        self._master.update_idletasks()
        alto = max(1, contenido.winfo_height())
        y = control.winfo_rooty() - contenido.winfo_rooty()
        arriba = self._visor.canvasy(0)
        abajo = arriba + self._visor.winfo_height()
        if y < arriba:
            self._visor.yview_moveto(max(0, y - 8) / alto)
        elif y + control.winfo_height() > abajo:
            self._visor.yview_moveto((y + control.winfo_height() + 8 - self._visor.winfo_height()) / alto)

    def _ajustar_editor_a_pantalla(self):
        self._master.update_idletasks()
        contenido = self._ventanas.componentes_forma['frame_contenido']
        self._visor.configure(width=max(700, contenido.winfo_reqwidth()))
        self._master.update_idletasks()
        izquierda, arriba = 0, 0
        ancho = self._master.winfo_screenwidth()
        alto = self._master.winfo_screenheight()
        # Área útil del monitor del editor, incluida la barra de tareas de Windows.
        import sys
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            class MonitorInfo(ctypes.Structure):
                _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                            ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]
            user32 = ctypes.windll.user32
            user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
            user32.MonitorFromWindow.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            monitor = user32.MonitorFromWindow(self._master.winfo_id(), 2)
            if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                izquierda, arriba = info.rcWork.left, info.rcWork.top
                ancho = info.rcWork.right - izquierda
                alto = info.rcWork.bottom - arriba
        ancho_ventana = min(self._master.winfo_reqwidth(), ancho - 32)
        alto_ventana = min(self._master.winfo_reqheight(), alto - 80)
        x = izquierda + (ancho - ancho_ventana) // 2
        y = arriba + max(0, (alto - alto_ventana - 40) // 2)
        self._master.geometry(f'{ancho_ventana}x{alto_ventana}{x:+d}{y:+d}')
        self._master.resizable(True, True)
        acciones = self._ventanas.componentes_forma['frame_botones']
        self._master.minsize(min(ancho_ventana, acciones.winfo_reqwidth() + 24),
                             min(alto_ventana, acciones.winfo_reqheight() + 120))

    def _cargar_eventos(self):
        eventos = {
            'btn_guardar': self._guardar_parametros_pedido,
            'btn_cancelar': self._master.destroy,
            'tvw_pedidos': (lambda event: self._relacionar_a_pedido(), 'doble_click'),
            'den_fecha': lambda event: self._filtrar_horario_disponibles(
                self._ventanas.obtener_input_componente('den_fecha')),
            'cbx_tipo': lambda event: self._filtrar_horario_disponibles(
                self._ventanas.obtener_input_componente('den_fecha')),

        }
        self._ventanas.cargar_eventos(eventos)
        self._ventanas.componentes_forma['cbx_direccion'].bind(
            '<<ComboboxSelected>>', self._actualizar_mapa_direccion, add='+',
        )


    def _actualizar_horario_de_viene(self):
        fecha_entrega = self.info_pedido['DeliveryPromise']
        if fecha_entrega != self._hoy:
            return

        hora_actual_mas_hora = self._hora_actual_mas_hora()
        consulta = self._base_de_datos.buscar_numero_pedidos_por_horario(fecha_entrega)

        horas = []
        for hora in consulta:
            hora_registro = self._parsear_hora_valor(hora.get('Value'))
            if hora_registro and hora_registro > hora_actual_mas_hora:
                horas.append(hora)

        horas = self._ordenar_horarios(horas)

        if not horas:
            return

        hora_mas_cercana = horas[0]
        self.info_pedido['ScheduleID'] = hora_mas_cercana['ScheduleID']

    def _rellenar_componentes(self):
        componentes = {
            'cbx_tipo': (self._consulta_tipos_pedidos, 'Value'),
            'cbx_direccion': (self._consulta_direcciones, 'AddressName'),
            'cbx_documento': (self._consulta_tipo_documentos, 'Value'),

            'cbx_origen': (self._consulta_origen_pedidos, 'Value'),
            'cbx_horario': (self._consulta_horarios, 'Value'),
            'cbx_entrega': (self._consulta_tipos_entrega, 'DeliveryTypesName'),
            'cbx_forma_pago': (self._consulta_formas_pago, 'PaymentTermName'),
            'cbx_prioridad': (self._consulta_prioridad_pedidos, 'Value'),
            'cbx_sucursal': (self._consulta_sucursales, 'DepotName'),


        }
        try:
            for nombre, (consulta, campo_consulta) in componentes.items():
                valores = [reg[campo_consulta] for reg in consulta]
                if nombre == 'cbx_prioridad':
                    self._ventanas.rellenar_cbx(nombre, valores, 'sin_seleccione')
                    continue

                self._ventanas.rellenar_cbx(nombre, valores)

            self._ventanas.rellenar_treeview('tvw_pedidos',
                                             self._crear_columnas_tabla(),
                                             self._consulta_pedidos_relacionables)
            if not self._consulta_sucursales:
                self._ventanas.rellenar_cbx('cbx_sucursal', ['No aplica'], sin_seleccione=True)
                self._ventanas.bloquear_componente('cbx_sucursal')

            self._ventanas.insertar_input_componente('txt_comentario', self.info_pedido['CommentsOrder'])

        except:
            print(nombre)

    def _hora_actual_mas_hora(self):
        ahora = datetime.now()
        nueva_hora = ahora + timedelta(hours=1, minutes=00)

        return nueva_hora.time()

    def _hora_actual_mas_hora_y_media(self):
        ahora = datetime.now()
        nueva_hora = ahora + timedelta(hours=1, minutes=30)

        return nueva_hora.time()

    def _hora_actual(self):
        ahora = datetime.now()
        hora_actual_str = f'{ahora.hour:02}:{ahora.minute:02}'
        return datetime.strptime(hora_actual_str, "%H:%M").time()

    def _filtrar_hora_actual(self, consulta):
        tipo_pedido = self._ventanas.obtener_input_componente('cbx_tipo')
        hora_actual = self._hora_actual_mas_hora_y_media() if tipo_pedido != 'Cambio' else self._hora_actual()

        horarios_filtrados = []
        for hora in consulta:
            hora_registro = self._parsear_hora_valor(hora.get('Value'))
            if hora_registro and hora_registro > hora_actual:
                horarios_filtrados.append(hora)

        return self._ordenar_horarios(horarios_filtrados)



    def _inicializar_variables_de_instancia(self):
        self._consulta_tipos_pedidos = self._base_de_datos.buscar_tipos_pedidos_cayal()
        self._consulta_formas_pago = self._base_de_datos.buscar_formas_pago_pedido_cayal()
        self._consulta_tipos_entrega = self._base_de_datos.buscar_tipos_entrega_pedido_cayal()
        self._consulta_prioridad_pedidos = self._base_de_datos.buscar_tipos_prioridad_pedidos_cayal()
        self._consulta_origen_pedidos = self._base_de_datos.buscar_tipo_origen_pedidos_cayal()

        consulta_pedidos_relacionables = self._base_de_datos.buscar_pedidos_relacionables(self._business_entity_id)
        self._consulta_pedidos_relacionables = [ reg for reg in consulta_pedidos_relacionables
                                                 if reg['OrderDocumentID'] != self._order_document_id]

        self._consulta_horarios = None
        self._consulta_direcciones = self._base_de_datos.buscar_direcciones(self._business_entity_id)
        self._consulta_sucursales = self._base_de_datos.buscar_sucursales(self._business_entity_id)
        self._consulta_tipo_documentos = [{'ID':0, 'Value':'FACTURA'},{'ID':1, 'Value':'REMISIÓN'}]

    def _validar_fecha_pedido(self):

        fecha_pedido = self._ventanas.obtener_input_componente('den_fecha')
        if fecha_pedido < self._hoy:
            return False

        return fecha_pedido

    def _normalizar_a_date(self, f):
        if f is None:
            return None
        if isinstance(f, date) and not isinstance(f, datetime):
            return f
        if isinstance(f, datetime):
            return f.date()
        if isinstance(f, str):
            # Ajusta a tu utilería si ya tienes una
            try:
                # intenta formatos comunes
                try:
                    return datetime.strptime(f, "%Y-%m-%d").date()
                except ValueError:
                    return datetime.strptime(f, "%Y-%m-%d %H:%M:%S").date()
            except ValueError:
                # como último recurso
                return self._utilerias.convertir_fecha_str_a_datetime(f)
        return None

    def _filtrar_horario_disponibles(self, fecha):
        # 1) Trae SIEMPRE la lista completa
        consulta_completa = self._base_de_datos.buscar_horarios_pedido_cayal()

        # 2) Normaliza la fecha recibida o usa la del control si no viene
        fecha_entrega = self._normalizar_a_date(fecha) or self._validar_fecha_pedido() or self._hoy

        # 3) Si NO es hoy -> todos los horarios (sin filtrar por disponibilidad del día ni hora actual)
        if fecha_entrega != self._hoy:
            self._consulta_horarios = list(consulta_completa)  # copia nueva
        else:
            # 4) Si ES hoy -> aplica disponibilidad y quita horas pasadas (según tu lógica)
            consulta = self._base_de_datos.buscar_numero_pedidos_por_horario(fecha_entrega)
            disponibles = [h for h in consulta if int(h['OrdersNumber']) < int(h['Quantity'])]
            self._consulta_horarios = self._filtrar_hora_actual(disponibles)

        # 5) Arma los valores a mostrar
        valores = [reg['Value'] for reg in self._consulta_horarios]

        # 6) Regla: permitir "conservar horario original" SOLO si aplica.
        #    Para CAMBIO entregado HOY, NO se permite reinsertar un horario no válido.
        tipo_pedido = self._ventanas.obtener_input_componente('cbx_tipo')

        permitir_conservar_horario_original = (
                fecha_entrega == self._hoy
                and tipo_pedido not in ('Cambio',)  # <- aquí la corrección clave
        )

        if permitir_conservar_horario_original and self.info_pedido.get('DeliveryPromise'):
            schedule_order_id = self.info_pedido.get('ScheduleID')
            if schedule_order_id:
                try:
                    horario_pedido = next(
                        r for r in consulta_completa
                        if int(r.get('ScheduleID')) == int(schedule_order_id)
                    )

                    ya_existe = any(
                        int(r.get('ScheduleID', 0)) == int(schedule_order_id)
                        for r in self._consulta_horarios
                    )

                    if not ya_existe:
                        self._consulta_horarios.append(horario_pedido)

                except StopIteration:
                    pass
                except Exception:
                    pass

        self._consulta_horarios = self._ordenar_horarios(self._consulta_horarios)
        valores = [reg['Value'] for reg in self._consulta_horarios]

        # 7) Rellenar el combo SIEMPRE desde la lista recién construida
        self._ventanas.rellenar_cbx('cbx_horario', valores)

        # 8) (Opcional pero recomendado) si el valor actualmente seleccionado ya no existe,
        #    seleccionar el primer horario disponible.
        try:
            actual = self._ventanas.obtener_input_componente('cbx_horario')
            if valores and actual not in valores:
                self._ventanas.insertar_input_componente('cbx_horario', valores[0])
        except Exception:
            pass

    def _parsear_hora_valor(self, valor):
        valor = str(valor or '').strip()
        for fmt in ('%H:%M', '%I:%M %p'):
            try:
                return datetime.strptime(valor, fmt).time()
            except ValueError:
                continue
        return None

    def _ordenar_horarios(self, consulta):
        return sorted(
            consulta,
            key=lambda reg: self._parsear_hora_valor(reg.get('Value')) or time.max
        )

    def _settear_valores_pedido_desde_base_de_datos(self):


        if not self.info_pedido['DeliveryPromise']:

            priority_id = self.info_pedido['PriorityID']

            priority = [tipo['Value'] for tipo in self._consulta_prioridad_pedidos
                          if priority_id == tipo['ID']][0]

            address_detail_id = self.info_pedido['AddressDetailID']
            address_name = [tipo['AddressName'] for tipo in self._consulta_direcciones
                          if address_detail_id == tipo['AddressDetailID']][0]

            if self._consulta_sucursales:
                depot_id = self.info_pedido['DepotID']

                if depot_id != 0:
                    depot_name = [tipo['DepotName'] for tipo in self._consulta_sucursales
                              if depot_id == tipo['DepotID']][0]
                    self._ventanas.insertar_input_componente('cbx_sucursal', depot_name)




            self._ventanas.insertar_input_componente('cbx_documento', self.info_pedido['DocumentType'])
            self._ventanas.insertar_input_componente('cbx_direccion', address_name)
            self._ventanas.insertar_input_componente('cbx_prioridad', priority)

            return

        payment_term_name = self.info_pedido['PaymentTermName']
        comments = self.info_pedido['CommentsOrder']
        comments = comments.upper() if comments else ''

        order_type_id = self.info_pedido['OrderTypeID']
        order_type = [tipo['Value'] for tipo in self._consulta_tipos_pedidos
                      if order_type_id == tipo['ID']][0]

        order_type_origin_id = self.info_pedido['OrderTypeOriginID']
        order_type_origin = [tipo['Value'] for tipo in self._consulta_origen_pedidos
                             if order_type_origin_id == tipo['ID']][0]

        order_delivery_type_id = self.info_pedido['OrderDeliveryTypeID']

        order_delivery_type = [tipo['DeliveryTypesName'] for tipo in self._consulta_tipos_entrega
                               if order_delivery_type_id == tipo['DeliveryTypesID']][0]

        priority_id = self.info_pedido['PriorityID']

        priority = [tipo['Value'] for tipo in self._consulta_prioridad_pedidos
                    if priority_id == tipo['ID']][0]

        address_detail_id = self.info_pedido['AddressDetailID']
        address_name = [tipo['AddressName'] for tipo in self._consulta_direcciones
                        if address_detail_id == tipo['AddressDetailID']][0]


        delivery_promise = self._normalizar_a_date(
            self.info_pedido['DeliveryPromise']
        )

        self._ventanas.insertar_input_componente('cbx_documento', self.info_pedido['DocumentType'])
        self._ventanas.insertar_input_componente('cbx_direccion', address_name)
        self._ventanas.insertar_input_componente('cbx_prioridad', priority)
        self._ventanas.componentes_forma['den_fecha'].set_date(
            delivery_promise
        )
        self._ventanas.insertar_input_componente('cbx_entrega', order_delivery_type)
        self._ventanas.insertar_input_componente('cbx_origen', order_type_origin)
        self._ventanas.insertar_input_componente('cbx_tipo', order_type)
        self._ventanas.insertar_input_componente('txt_comentario', comments)
        self._ventanas.insertar_input_componente('cbx_forma_pago', payment_term_name)



        schedule_order_id = self.info_pedido['ScheduleID']
        if self._consulta_horarios:
            schedule_order = [tipo['Value'] for tipo in self._consulta_horarios
                              if int(schedule_order_id) == int(tipo['ScheduleID'])][0]
            if schedule_order:
                self._ventanas.insertar_input_componente('cbx_horario', schedule_order)

        if self._consulta_sucursales:
            depot_id = self.info_pedido['DepotID']

            if depot_id != 0:
                depot_name = [tipo['DepotName'] for tipo in self._consulta_sucursales
                              if depot_id == tipo['DepotID']][0]
                self._ventanas.insertar_input_componente('cbx_sucursal', depot_name)

    def _relacionar_a_pedido(self):

        tipo_pedido = self._ventanas.obtener_input_componente('cbx_tipo')

        if tipo_pedido in ('Seleccione', 'Pedido'):
            self._ventanas.mostrar_mensaje('Esta opción es solo válida para anexos y cambios.')
            return

        fila = self._ventanas.obtener_seleccion_filas_treeview('tvw_pedidos')
        if len(fila) > 1 or len(fila) < 1:
            self._ventanas.mostrar_mensaje('Debe seleccionar solo un registro.')
            return

        valores_fila = self._ventanas.obtener_valores_fila_treeview('tvw_pedidos', fila)

        if tipo_pedido == 'Anexo':
            fecha_entrega_str = valores_fila[2]
            fecha_entrega = self._utilerias.convertir_fecha_str_a_datetime(fecha_entrega_str)
            fecha_pedido = self._ventanas.obtener_input_componente('den_fecha')
            minutos_transcurridos = int(valores_fila[6])

            if not self._validar_fecha_pedido():
                self._ventanas.mostrar_mensaje('La fecha no puede ser menor al día de hoy.')
                return

            if fecha_entrega < self._hoy:
                self._ventanas.mostrar_mensaje('Solo puede relacionar anexos a pedidos del mismo día.')
                return

            if tipo_pedido == 'Anexo' and minutos_transcurridos > 30:
                self._ventanas.mostrar_mensaje('Solo puede capturar anexos dentro de los 30 primeros minutos'
                                               'después de la captura del pedido.')
                return

            if fecha_pedido < self._hoy:
                self._ventanas.mostrar_mensaje('Los anexos solo se pueden asignar a pedidos del día.')
                return

        folio_pedido = valores_fila[0]
        respuesta = self._ventanas.mostrar_mensaje_pregunta(
            f'Desea relacionar el {tipo_pedido} con el pedido {folio_pedido}')

        if not respuesta:
            return

        order_document_id = int(valores_fila[5])

        self._asignar_valores_pedido_a_anexo_o_cambio(order_document_id, tipo_pedido)

    def _buscar_parametros_pedido_asignable(self, order_document_id):
        consulta = self._base_de_datos.buscar_parametros_pedido(order_document_id)

        if not consulta:
            return False

        consulta = consulta[0]
        self.parametros_pedido = consulta

        return consulta

    def _asignar_valores_pedido_a_anexo_o_cambio(self, order_document_id, tipo_pedido):

        consulta_order_document_id = self._buscar_parametros_pedido_asignable(order_document_id)
        if not consulta_order_document_id:
            return

        componentes_actualizables_anexo = [
            'cbx_tipo', 'cbx_origen', 'cbx_horario', 'cbx_entrega',
            'cbx_prioridad', 'cbx_forma_pago'
        ]

        componentes_actualizables_cambio_hoy = [
            'cbx_tipo', 'cbx_origen', 'cbx_horario', 'cbx_entrega',
            'cbx_forma_pago'
        ]

        componentes_actualizables_cambio_otros_dias = [
            'cbx_tipo', 'cbx_prioridad', 'cbx_forma_pago',
            # (opcional) si quieres copiar también el horario del pedido relacionado:
            # 'cbx_horario',
        ]

        componentes = {
            'cbx_tipo': (self._consulta_tipos_pedidos, 'ID', 'Value', 'OrderTypeID'),
            'cbx_origen': (self._consulta_origen_pedidos, 'ID', 'Value', 'OrderTypeOriginID'),
            'cbx_horario': (self._consulta_horarios, 'ScheduleID', 'Value', 'ScheduleID'),
            'cbx_entrega': (
                self._consulta_tipos_entrega,
                'DeliveryTypesID',
                'DeliveryTypesName',
                'OrderDeliveryTypeID'
            ),
            'cbx_prioridad': (self._consulta_prioridad_pedidos, 'ID', 'Value', 'PriorityID'),
            'cbx_forma_pago': (self._consulta_formas_pago, 'PaymentTermID', 'PaymentTermName', 'WayToPayID')
        }

        # FIX: normalizar CreatedOn a date para comparar contra self._hoy (date)
        fecha_pedido_original = self._normalizar_a_date(consulta_order_document_id.get('CreatedOn'))

        for nombre, (consulta, campo_consulta, seleccion_consulta, campo_tabla) in componentes.items():
            valor_bd = self.parametros_pedido[campo_tabla]

            # setear el tipo de pedido segun el caso
            if tipo_pedido == 'Anexo' and nombre == 'cbx_tipo':
                valor_bd = 2
            if tipo_pedido == 'Cambio' and nombre == 'cbx_tipo':
                valor_bd = 3

            valor_componente = [reg[seleccion_consulta] for reg in consulta if reg[campo_consulta] == valor_bd]

            if not valor_componente:
                continue

            if tipo_pedido == 'Anexo':
                if nombre in componentes_actualizables_anexo:
                    self._ventanas.insertar_input_componente(nombre, valor_componente[0])

            elif tipo_pedido == 'Cambio':
                # FIX: fecha_pedido_original ya es date
                if fecha_pedido_original != self._hoy:
                    if nombre in componentes_actualizables_cambio_otros_dias:
                        self._ventanas.insertar_input_componente(nombre, valor_componente[0])

                if fecha_pedido_original == self._hoy:
                    if nombre in componentes_actualizables_cambio_hoy:
                        self._ventanas.insertar_input_componente(nombre, valor_componente[0])

        self._bloquear_componentes_segun_tipo_pedido(tipo_pedido)
        self._actualizar_parametros_nuevos_anexo_o_cambio(order_document_id, tipo_pedido)

    def _actualizar_parametros_nuevos_anexo_o_cambio(self, order_document_id, tipo_pedido):
        self.parametros_pedido['OrderTypeID'] = 2 if tipo_pedido == 'Anexo' else 3
        self.parametros_pedido['RelatedOrderID'] = order_document_id
        self.parametros_pedido['CreatedOn'] = datetime.now()
        self.parametros_pedido['CreatedBy'] = self._parametros.id_usuario
        self.parametros_pedido['HostName'] = self._utilerias.obtener_hostname()

    def _bloquear_componentes_segun_tipo_pedido(self, tipo_pedido):
        # bloquear los componentes
        componentes_a_bloquear_anexo = [
            'den_fecha', 'cbx_tipo', 'cbx_horario', 'cbx_origen', 'cbx_entrega',
            'cbx_forma_pago', 'cbx_prioridad'
        ]

        # CAMBIO: permitir que el "Cambio" pueda ajustar fecha y horario.
        # Por lo tanto: NO bloquear 'den_fecha' ni 'cbx_horario'.
        componentes_a_bloquear_cambio = [
            'cbx_tipo',
            'cbx_prioridad',
            # Si NO quieres que cambie otras cosas en cambios, agrega aquí:
            # 'cbx_origen',
            # 'cbx_entrega',
            # 'cbx_forma_pago',
        ]

        componentes_a_bloquear = (
            componentes_a_bloquear_anexo
            if tipo_pedido == 'Anexo'
            else componentes_a_bloquear_cambio
        )

        for nombre in componentes_a_bloquear:
            self._ventanas.bloquear_componente(nombre)

    def _validar_inputs_formulario(self):
        for nombre, componente in self._ventanas.componentes_forma.items():

            tipo = nombre[:3]  # 'den' o 'cbx'

            if tipo == 'den':
                fecha_entrega = self._ventanas.obtener_input_componente('den_fecha')
                # valida que exista y no sea menor a hoy
                if not fecha_entrega or fecha_entrega < self._hoy:
                    self._ventanas.mostrar_mensaje('La fecha de entrega no puede ser menor a la fecha actual.')
                    return False

            if tipo == 'cbx':
                seleccion = self._ventanas.obtener_input_componente(nombre)

                if nombre == 'cbx_documento' and seleccion == 'Seleccione':
                    self._ventanas.mostrar_mensaje('Debe seleccionar un tipo de documento válido.')
                    return False

                if nombre == 'cbx_sucursal' and seleccion == 'Seleccione':
                    self._ventanas.mostrar_mensaje('Debe seleccionar una sucursal válida.')
                    return False

                if nombre == 'cbx_direccion' and seleccion == 'Seleccione':
                    self._ventanas.mostrar_mensaje('Debe seleccionar una dirección válida.')
                    return False

                if nombre == 'cbx_tipo' and seleccion not in ('Seleccione', 'Pedido'):
                    comentario = (self._ventanas.obtener_input_componente('txt_comentario') or '').strip()
                    if len(comentario) < 5:
                        self._ventanas.mostrar_mensaje(
                            'Para anexos y cambios el comentario es obligatorio (mínimo 5 caracteres).'
                        )
                        return False

                if seleccion == 'Seleccione':
                    etiqueta = nombre[4:].replace('_', ' ').capitalize()
                    self._ventanas.mostrar_mensaje(f'Debe seleccionar una opción válida para {etiqueta}.')
                    return False

        if not self._validar_fecha_pedido():
            return False

        return True

    def _procesar_seleccion_usuario(self):
        # OJO: aquí era tbx_tipo; tu UI usa cbx_tipo
        tipo_pedido = self._ventanas.obtener_input_componente('cbx_tipo')

        # ==========
        # CASO ANEXO / CAMBIO
        # ==========
        if tipo_pedido in ('Anexo', 'Cambio'):

            # Partimos de lo que ya copiamos del pedido relacionado
            valores_pedido = dict(self.parametros_pedido or {})

            # 1) Dirección: permitir cambiarla
            direccion_sel = self._ventanas.obtener_input_componente('cbx_direccion')
            if direccion_sel in ('Seleccione', '', None):
                self._ventanas.mostrar_mensaje('Debe seleccionar una dirección válida.')
                return

            address_detail_id = [
                reg['AddressDetailID']
                for reg in self._consulta_direcciones
                if direccion_sel == reg['AddressName']
            ][0]

            valores_pedido['AddressDetailID'] = address_detail_id

            # 2) Comentario (en anexos/cambios es obligatorio; ya lo validas antes)
            comentario = self._ventanas.obtener_input_componente('txt_comentario')
            valores_pedido['CommentsOrder'] = comentario.upper().strip() if comentario else ''

            # 3) Costo envío depende de la dirección
            valores_pedido['OrderDeliveryCost'] = self._base_de_datos.buscar_costo_servicio_domicilio(address_detail_id)

            # 4) Sucursal (si aplica en ese cliente)
            if not self._consulta_sucursales:
                # mismo comportamiento actual
                valores_pedido['DepotID'] = self.info_pedido['DepotID']
            else:
                depot_name = self._ventanas.obtener_input_componente('cbx_sucursal')
                if depot_name not in ('Seleccione', '', None, 'No aplica'):
                    depot_id = [
                        tipo['DepotID'] for tipo in self._consulta_sucursales
                        if depot_name == tipo['DepotName']
                    ][0]
                    valores_pedido['DepotID'] = depot_id
                # si está en "Seleccione", NO lo toco para no romper lo copiado

            # ==========================
            # FIX: también persistir fecha (y horario si aplica) en ANEXO/CAMBIO
            # ==========================
            fecha_entrega = self._ventanas.obtener_input_componente('den_fecha')
            valores_pedido['DeliveryPromise'] = fecha_entrega

            # Si estás permitiendo cambiar horario en "Cambio" (y/o Anexo), persistir ScheduleID
            horario_sel = self._ventanas.obtener_input_componente('cbx_horario')
            if self._consulta_horarios and horario_sel not in ('Seleccione', '', None):
                try:
                    schedule_id = [
                        h['ScheduleID'] for h in self._consulta_horarios
                        if h['Value'] == horario_sel
                    ][0]
                    valores_pedido['ScheduleID'] = schedule_id
                except Exception:
                    # fallback: mantener el existente si algo falla
                    valores_pedido['ScheduleID'] = valores_pedido.get(
                        'ScheduleID', self.info_pedido.get('ScheduleID')
                    )

            # Guardar en memoria para que _guardar_parametros_pedido haga el update normal
            self.parametros_pedido = valores_pedido
            return

        # ==========
        # CASO PEDIDO NORMAL (tu lógica actual intacta)
        # ==========
        componentes = {
            'cbx_direccion': (self._consulta_direcciones, 'AddressDetailID', 'AddressName', 'AddressDetailID'),
            'cbx_tipo': (self._consulta_tipos_pedidos, 'ID', 'Value', 'OrderTypeID'),
            'cbx_documento': (self._consulta_tipo_documentos, 'ID', 'Value', 'DocumentTypeID'),
            'cbx_origen': (self._consulta_origen_pedidos, 'ID', 'Value', 'OrderTypeOriginID'),
            'cbx_horario': (self._consulta_horarios, 'ScheduleID', 'Value', 'ScheduleID'),
            'cbx_entrega': (
            self._consulta_tipos_entrega, 'DeliveryTypesID', 'DeliveryTypesName', 'OrderDeliveryTypeID'),
            'cbx_prioridad': (self._consulta_prioridad_pedidos, 'ID', 'Value', 'PriorityID'),
            'cbx_forma_pago': (self._consulta_formas_pago, 'PaymentTermID', 'PaymentTermName', 'WayToPayID')
        }

        valores_pedido = {}
        for nombre, (consulta, campo_consulta, seleccion_consulta, campo_tabla) in componentes.items():
            seleccion = self._ventanas.obtener_input_componente(nombre)
            valor = [reg[campo_consulta] for reg in consulta if seleccion == reg[seleccion_consulta]][0]
            valores_pedido[campo_tabla] = valor

        valores_pedido['DeliveryPromise'] = self._ventanas.obtener_input_componente('den_fecha')
        comentario_pedido = self._ventanas.obtener_input_componente('txt_comentario')
        valores_pedido['CommentsOrder'] = comentario_pedido.upper().strip() if comentario_pedido else ''
        valores_pedido['BusinessEntityID'] = self._business_entity_id

        related_order_id = self.parametros_pedido.get('RelatedOrderID', 0)
        valores_pedido['RelatedOrderID'] = related_order_id
        valores_pedido['ZoneID'] = self.info_pedido['ZoneID']
        valores_pedido['OrderDeliveryCost'] = self._base_de_datos.buscar_costo_servicio_domicilio(
            valores_pedido['AddressDetailID'])

        way_to_pay_id = valores_pedido.get('WayToPayID', 1)
        payment_confirmed_id = 1
        delivery_type_id = valores_pedido.get('OrderDeliveryTypeID', 1)

        if way_to_pay_id == 6:
            payment_confirmed_id = 2
        if delivery_type_id == 2 and way_to_pay_id != 6:
            payment_confirmed_id = 4

        valores_pedido['PaymentConfirmedID'] = payment_confirmed_id

        if not self._consulta_sucursales:
            valores_pedido['DepotID'] = self.info_pedido['DepotID']
        else:
            depot_name = self._ventanas.obtener_input_componente('cbx_sucursal')
            depot_id = [tipo['DepotID'] for tipo in self._consulta_sucursales if depot_name == tipo['DepotName']][0]
            valores_pedido['DepotID'] = depot_id

        self.parametros_pedido = valores_pedido

    def _guardar_direccion_orden_relacionada(self):
        seleccion = self._ventanas.obtener_input_componente('cbx_direccion')
        direccion = next((d for d in self._consulta_direcciones
                          if d['AddressName'] == seleccion), None)
        if not direccion:
            self._ventanas.mostrar_mensaje('Debe seleccionar una dirección válida.')
            return
        address_id = direccion['AddressDetailID']
        activa = self._base_de_datos.fetchone(
            'SELECT AddressDetailID FROM orgAddress WHERE AddressDetailID = ? '
            'AND BusinessEntityID = ? AND DeletedOn IS NULL',
            (address_id, self._business_entity_id),
        )
        if not activa:
            self._ventanas.mostrar_mensaje('La dirección seleccionada ya no está disponible.')
            return
        valores = {'AddressDetailID': address_id}
        valores.update(ubicacion_pedido.para_guardar(
            self._ubicacion_original, None, address_id,
            self.info_pedido['OrderDeliveryTypeID'],
        ))
        try:
            self._actualizar_docdocument_order_cayal(self._order_document_id, valores)
        except Exception:
            self._ventanas.mostrar_mensaje('No se pudo guardar la dirección. Intente nuevamente.')
            return
        self._actualizar_bitacora({**self.info_pedido, **valores})
        self._master.destroy()

    def _guardar_parametros_pedido(self):
        if getattr(self, 'info_pedido', {}).get('RelatedOrderID', 0):
            self._guardar_direccion_orden_relacionada()
            return
        if self._validar_inputs_formulario():
            self._procesar_seleccion_usuario()

            order_related_id = self.parametros_pedido.get('RelatedOrderID',0)


            tipo_pedido = self._ventanas.obtener_input_componente('cbx_tipo')

            if tipo_pedido in ('Anexo', 'Cambio') and order_related_id == 0:
                self._ventanas.mostrar_mensaje('Debe relacionar el anexo o el cambio con un pedido.')
                self.parametros_pedido = {}
                return

            # aqui actualiza el horario de un pedido de viene a hora de entrega a 1 hora despues de procesado
            order_delivery_type_id = self.parametros_pedido.get('OrderDeliveryTypeID')
            if order_delivery_type_id == 2:
                self._actualizar_horario_de_viene()

            try:
                valores_ubicacion = ubicacion_pedido.para_guardar(
                    self._ubicacion_original, self._ubicacion_pendiente,
                    self.parametros_pedido.get('AddressDetailID'), order_delivery_type_id)
            except ValueError as error:
                self._ventanas.mostrar_mensaje(str(error))
                return
            self.parametros_pedido.update(valores_ubicacion)

            # Actualiza docDocumentOrderCayal con los valores calculados
            try:
                self._actualizar_docdocument_order_cayal(self._order_document_id, self.parametros_pedido)
            except Exception:
                self._ventanas.mostrar_mensaje('No se pudieron guardar las características. Los cambios permanecen en la ventana; intente nuevamente.')
                return

            # para el caso de anexo o cambio hay que marcarlos como urgentes...
            if tipo_pedido in ('Anexo', 'Cambio'):
                consulta_completa = self._base_de_datos.buscar_horarios_pedido_cayal()

                # ========
                # ANEXO: se conserva tu comportamiento original (urgente/horario cercano)
                # ========
                if tipo_pedido == 'Anexo':
                    horario_disponible = []
                    for hora in consulta_completa:
                        hora_registro = self._parsear_hora_valor(hora.get('Value'))
                        if hora_registro and hora_registro > self._hora_actual():
                            horario_disponible.append(hora)

                    horario_disponible = self._ordenar_horarios(horario_disponible)

                    schedule_id = 1
                    order_type_id = 2

                    if horario_disponible:
                        schedule_id = horario_disponible[0]['ScheduleID']
                        schedule_id_order_related = [
                            hora['ScheduleID'] for hora in consulta_completa
                            if self._ventanas.obtener_input_componente('cbx_horario') == hora['Value']
                        ][0]
                        schedule_id = schedule_id_order_related if schedule_id <= schedule_id_order_related else schedule_id

                    self._base_de_datos.command(
                        """
                        DECLARE @OrderID INT = ?
                        UPDATE docDocumentOrderCayal
                        SET NumberAdditionalOrders = (SELECT Count(OrderDocumentID)
                                                     FROM docDocumentOrderCayal
                                                     WHERE RelatedOrderID = @OrderID AND CancelledOn IS NULL),
                            StatusID = 2,
                            ScheduleID = ?, 
                            PriorityID = 2,
                            OrderTypeID = ?,
                            UserID = NULL,
                            SentToPrepare= GETDATE(),
                            SentToPrepareBy=?
                        WHERE OrderDocumentID = @OrderID
                        """,
                        (self._order_document_id, schedule_id, order_type_id, self._user_id)
                    )

                # ========
                # CAMBIO: RESPETAR EL HORARIO QUE EL USUARIO ELIGIÓ
                # ========
                else:  # tipo_pedido == 'Cambio'
                    # schedule_id debe venir del cbx_horario (ya filtrado por tu lógica)
                    horario_sel = self._ventanas.obtener_input_componente('cbx_horario')

                    schedule_id = None
                    try:
                        schedule_id = [
                            h['ScheduleID'] for h in consulta_completa
                            if h['Value'] == horario_sel
                        ][0]
                    except Exception:
                        # fallback: si por algún motivo no está, deja el actual
                        schedule_id = self.parametros_pedido.get('ScheduleID', self.info_pedido.get('ScheduleID'))

                    order_type_id = 3  # Cambio

                    self._base_de_datos.command(
                        """
                        DECLARE @OrderID INT = ?
                        UPDATE docDocumentOrderCayal
                        SET NumberAdditionalOrders = (SELECT Count(OrderDocumentID)
                                                     FROM docDocumentOrderCayal
                                                     WHERE RelatedOrderID = @OrderID AND CancelledOn IS NULL),
                            StatusID = 2,
                            ScheduleID = ?,
                            OrderTypeID = ?,
                            PriorityID = 2,
                            UserID = NULL,
                            SentToPrepare= GETDATE(),
                            SentToPrepareBy=?
                        WHERE OrderDocumentID = @OrderID
                        """,
                        (self._order_document_id, schedule_id, order_type_id, self._user_id)
                    )

                # Anexos y cambios pasan directamente a produccion. Sus
                # partidas actuales son la linea base, por lo que no deben
                # conservar los colores usados durante la captura abierta.
                self._base_de_datos.command(
                    """
                    UPDATE docDocumentItemOrderCayal
                       SET DeletedOn = GETDATE()
                     WHERE DocumentID = ?
                       AND ItemProductionStatusModified = 3
                       AND DeletedOn IS NULL

                    UPDATE docDocumentItemOrderCayal
                       SET ItemProductionStatusModified = 0
                     WHERE DocumentID = ?
                    """,
                    (
                        self._order_document_id,
                        self._order_document_id,
                    ),
                )

            # Leer el estado definitivo después de todas las actualizaciones
            # (incluidas las reglas automáticas de anexo/cambio) y compararlo
            # contra la fotografía original. Así la bitácora refleja lo que
            # realmente quedó persistido.
            consulta_final = self._base_de_datos.buscar_info_documento_pedido_cayal(
                self._order_document_id
            ) or []
            if consulta_final:
                consulta_final[0].update(valores_ubicacion)
                self._actualizar_bitacora(consulta_final[0])

            self._master.destroy()

    def _actualizar_docdocument_order_cayal(self, order_document_id, valores_actualizacion):
        """
        Actualiza la tabla 'docdocumentordercayal' con los valores proporcionados en el diccionario.

        :param order_document_id: ID del documento de pedido a actualizar.
        :param valores_actualizacion: Diccionario con los campos y valores a actualizar.
        """
        # Crear la parte dinámica del SET en el query
        campos_set = ", ".join([f"{campo} = ?" for campo in valores_actualizacion.keys()])

        # Crear el query SQL dinámico
        query = f"""
            UPDATE docDocumentOrderCayal
            SET {campos_set}
            WHERE OrderDocumentID = ?
        """

        # Preparar los valores en el orden correcto
        valores = list(valores_actualizacion.values()) + [order_document_id]

        # Ejecutar el comando
        self._base_de_datos.command(query, tuple(valores))

    def _actualizar_bitacora(self, valores_actualizacion):
        claves_bitacora = self._encontrar_claves_diferentes(self.info_pedido, valores_actualizacion)

        valores_bitacora = {
            'AddressDetailID':  (26, 'Dirección actualizada:', self._consulta_direcciones, 'AddressName', 'AddressDetailID'),
            'OrderTypeID': (44,'Tipo de orden cambiada:', self._consulta_tipos_pedidos, 'Value', 'ID'),
            'OrderTypeOriginID': (28,'Origen de orden actualizada:', self._consulta_origen_pedidos, 'Value', 'ID'),
            'ScheduleID': (21,'Horario actualizado:', self._consulta_horarios, 'Value', 'ScheduleID'),
            'OrderDeliveryTypeID': (25,'Forma de entrega actualizada:', self._consulta_tipos_entrega, 'DeliveryTypesName', 'DeliveryTypesID'),
            'PriorityID': (29,'Prioridad actualizada:', self._consulta_prioridad_pedidos, 'Value','ID'),
            'WayToPayID': (24,'Forma de pago actualizada:', self._consulta_formas_pago, 'PaymentTermName', 'PaymentTermID'),
            'DeliveryPromise': (22,'Promesa de entrega actualizada:', None, None, None),
            'CommentsOrder': (30,'Comentario modificado:', None, None, None),
            'RelatedOrderID': (45,'Relación agregada:', None, None, None),
            'DocumentTypeID': (46,'Tipo documento actualizado:', self._consulta_tipo_documentos, 'Value', 'ID'),
            'OrderDeliveryCost': (47,'Costo de envío actualizado:', None, None, None),
            'DepotID': (27, 'Sucursal actualizada:', self._consulta_sucursales, 'DepotName', 'DepotID'),
            'ProvisionalMapsUrl': (30, 'Ubicación provisional actualizada:', None, None, None),
            'PaymentConfirmedID': (59, 'Confirmación de pago actualizada:', None, None, None),
        }
        user_name = self._base_de_datos.buscar_nombre_de_usuario(self._user_id)

        for clave in claves_bitacora:
            configuracion = valores_bitacora.get(clave)
            # CreatedOn, CreatedBy, HostName y otros campos técnicos no son
            # características editables y se excluyen deliberadamente.
            if not configuracion:
                continue

            try:
                change_type_id, comentario, consulta, campo_texto, campo_id = configuracion
                valor_anterior_crudo = self.info_pedido.get(clave)
                valor_nuevo_crudo = valores_actualizacion.get(clave)

                if (
                        clave == 'CommentsOrder'
                        and not str(valor_anterior_crudo or '').strip()
                        and str(valor_nuevo_crudo or '').strip()
                ):
                    change_type_id = 23
                    comentario = 'Comentario agregado:'

                valor_anterior = self._descripcion_valor_bitacora(
                    clave, valor_anterior_crudo, consulta, campo_texto, campo_id
                )
                valor_nuevo = self._descripcion_valor_bitacora(
                    clave, valor_nuevo_crudo, consulta, campo_texto, campo_id
                )

                comentario = f"{comentario} {user_name} - {valor_anterior} --> {valor_nuevo}"
                self._base_de_datos.insertar_registro_bitacora_pedidos(self._order_document_id,
                                                                       change_type_id=change_type_id,
                                                                       comments=comentario,
                                                                       user_id=self._user_id)
            except Exception as error:
                print(f'[BITÁCORA] No fue posible registrar {clave}: {error}')

    def _descripcion_valor_bitacora(self, clave, valor, consulta, campo_texto, campo_id):
        if clave == 'RelatedOrderID':
            if not valor:
                return 'Sin relación'
            resultado = self._base_de_datos.buscar_info_documento_pedido_cayal(valor) or []
            if resultado:
                return resultado[0].get('DocFolio', valor)
            return valor

        if consulta and campo_texto and campo_id:
            for registro in consulta:
                if self._valores_equivalentes(registro.get(campo_id), valor, clave):
                    return registro.get(campo_texto, valor)

        return valor if valor not in (None, '') else 'Sin valor'

    def _valores_equivalentes(self, valor_anterior, valor_nuevo, clave=None):
        if clave == 'DeliveryPromise':
            return self._normalizar_a_date(valor_anterior) == self._normalizar_a_date(valor_nuevo)

        if valor_anterior == valor_nuevo:
            return True

        if valor_anterior is None or valor_nuevo is None:
            return False

        return str(valor_anterior).strip() == str(valor_nuevo).strip()

    def _encontrar_claves_diferentes(self, dict1, dict2):
        """
        Compara dos diccionarios y devuelve una lista de claves con valores diferentes.
        :param dict1: Primer diccionario.
        :param dict2: Segundo diccionario.
        :return: Lista de claves con valores diferentes.
        """
        # Verificar las claves compartidas entre ambos diccionarios
        claves_comunes = set(dict1.keys()).intersection(set(dict2.keys()))
        # Encontrar las claves con valores diferentes
        claves_diferentes = [
            clave for clave in claves_comunes
            if not self._valores_equivalentes(dict1[clave], dict2[clave], clave)
        ]
        return claves_diferentes
