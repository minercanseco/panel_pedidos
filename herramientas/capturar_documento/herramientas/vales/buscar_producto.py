"""Buscador manual de Vales con los componentes compartidos de Cayal."""
from tkinter import messagebox

from cayal.ventanas import Ventanas


class BuscarProducto:
    def __init__(self, captura):
        self.captura = captura
        self.productos = {}
        self.master = Ventanas(captura.master).crear_popup_ttkbootstrap(
            master=captura.master, titulo='Agregar producto al vale')
        self.master.transient(captura.master)
        self.ventanas = v = Ventanas(self.master)
        v.crear_frames({
            'frame_busqueda': ('master', 'Buscar producto', {'row': 0, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
            'frame_buscar': ('master', None, {'row': 1, 'column': 0, 'sticky': 'ew', 'padx': 8}),
            'frame_resultados': ('master', None, {'row': 2, 'column': 0, 'sticky': 'nsew', 'padx': 8}),
            'frame_cantidad': ('master', 'Producto seleccionado', {'row': 3, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
            'frame_botones': ('master', None, {'row': 4, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
        })
        self.columnas = v.crear_columnas_tabla([
            {'nombre': nombre, 'ancho': ancho, 'orientacion': 'izquierda', 'oculta': oculta}
            for nombre, ancho, oculta in (
                ('ProductID', 0, True), ('Clave', 110, False),
                ('Producto', 440, False), ('Unidad', 90, False))
        ])
        # Cada grupo se crea por separado para conservar el layout automático.
        v.crear_componentes({
            'cbx_tipo': ('frame_busqueda', None, 'Buscar por:', None),
            'tbx_termino': ('frame_busqueda', 55, 'Nombre o clave:', None),
        })
        v.crear_componentes({'btn_buscar': ('frame_buscar', 'primary', 'Buscar', None)})
        v.crear_componentes({'tvw_productos': ('frame_resultados', self.columnas, 10, 'primary')})
        v.crear_componentes({
            'tbx_producto': ('frame_cantidad', 65, 'Producto:', None),
            'tbx_cantidad': ('frame_cantidad', 15, 'Cantidad:', None),
        })
        v.crear_componentes({
            'btn_agregar': ('frame_botones', 'success', 'Agregar al vale', None),
            'btn_cancelar': ('frame_botones', 'secondary', 'Cancelar', None),
        })
        v.rellenar_cbx('cbx_tipo', ['Nombre', 'Clave'], sin_seleccione=True)
        v.insertar_input_componente('cbx_tipo', 'Nombre')
        v.insertar_input_componente('tbx_cantidad', '1')
        v.bloquear_componente('tbx_producto')
        v.bloquear_componente('btn_agregar')
        tabla = v.componentes_forma['tvw_productos']
        tabla.configure(selectmode='browse')
        tabla.bind('<<TreeviewSelect>>', self.seleccionar)
        tabla.bind('<Double-1>', self.enfocar_cantidad)
        tabla.bind('<Return>', self.enfocar_cantidad)
        v.cargar_eventos({'btn_buscar': self.buscar, 'btn_agregar': self.agregar,
                          'btn_cancelar': self.master.destroy})
        v.componentes_forma['tbx_termino'].bind('<Return>', self.buscar)
        v.componentes_forma['tbx_cantidad'].bind('<Return>', self.agregar)
        v.configurar_ventana_ttkbootstrap(titulo='Agregar producto al vale', bloquear=True)
        v.enfocar_componente('tbx_termino')

    def buscar(self, _evento=None):
        v = self.ventanas
        self.productos.clear()
        v.limpiar_filas_treeview('tvw_productos')
        self.seleccionar()
        try:
            productos = self.captura.modelo.buscar_productos(
                v.obtener_input_componente('tbx_termino'), v.obtener_input_componente('cbx_tipo'))
            self.productos = {int(p['ProductID']): p for p in productos}
            filas = [dict(ProductID=p['ProductID'], Clave=p.get('ProductKey', ''),
                          Producto=p.get('ProductName', ''), Unidad=p.get('Unit', ''))
                     for p in self.productos.values()]
            v.rellenar_treeview('tvw_productos', self.columnas, filas)
            if not filas:
                messagebox.showinfo('Buscar producto', 'No se encontraron productos disponibles.', parent=self.master)
            else:
                tabla = v.componentes_forma['tvw_productos']
                primero = tabla.get_children()[0]
                tabla.selection_set(primero)
                tabla.focus(primero)
                tabla.see(primero)
                self.seleccionar()
        except Exception as error:
            messagebox.showerror('Buscar producto', str(error), parent=self.master)
        return 'break'

    def producto_seleccionado(self):
        v = self.ventanas
        filas = v.obtener_seleccion_filas_treeview('tvw_productos')
        if len(filas) != 1:
            return None
        datos = v.procesar_fila_treeview('tvw_productos', filas[0])
        return self.productos.get(int(datos['ProductID'])) if datos else None

    def seleccionar(self, _evento=None):
        producto = self.producto_seleccionado()
        v = self.ventanas
        v.insertar_input_componente('tbx_producto', producto.get('ProductName', '') if producto else '')
        v.bloquear_componente('tbx_producto')
        if producto:
            v.desbloquear_componente('btn_agregar')
        else:
            v.bloquear_componente('btn_agregar')

    def enfocar_cantidad(self, _evento=None):
        self.seleccionar()
        if self.producto_seleccionado():
            entrada = self.ventanas.componentes_forma['tbx_cantidad']
            entrada.focus_set()
            entrada.selection_range(0, 'end')
        return 'break'

    def agregar(self, _evento=None):
        try:
            producto = self.producto_seleccionado()
            if not producto:
                raise ValueError('Seleccione un producto de los resultados.')
            partida = self.captura.modelo.capturar_manual(
                producto['ProductID'], self.ventanas.obtener_input_componente('tbx_cantidad').strip(),
                self.captura.factura)
            self.captura.partidas.append(partida)
            self.captura.refrescar_partidas()
        except Exception as error:
            messagebox.showerror('Agregar producto', str(error), parent=self.master)
            return 'break'
        self.master.destroy()
        self.captura.codigo.focus_set()
        return 'break'
