"""Interfaz de aplicación de vales con componentes compartidos Cayal."""
import tkinter as tk
from tkinter import ttk

from cayal.ventanas import Ventanas


class InterfazVales:
    def __init__(self, captura):
        master = captura.master
        v = self.ventanas = Ventanas(master)
        v.crear_frames({
            'frame_factura': ('master', 'Factura anticipada', {'row': 0, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
            'frame_actualizar': ('frame_factura', None, {'row': 0, 'column': 2, 'padx': 5}),
            'frame_datos': ('master', 'Información de la factura', {'row': 1, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
            'frame_aviso': ('master', None, {'row': 2, 'column': 0, 'sticky': 'ew', 'padx': 8}),
            'frame_captura': ('master', 'Captura de productos', {'row': 3, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
            'frame_acciones': ('frame_captura', None, {'row': 0, 'column': 4, 'padx': 5}),
            'frame_detalle': ('master', 'Productos del vale', {'row': 4, 'column': 0, 'sticky': 'nsew', 'padx': 8, 'pady': 5}),
            'frame_total': ('master', None, {'row': 5, 'column': 0, 'sticky': 'ew', 'padx': 8}),
            'frame_botones': ('master', None, {'row': 6, 'column': 0, 'sticky': 'ew', 'padx': 8, 'pady': 5}),
        })
        v.crear_componentes({'cbx_factura': ('frame_factura', {'row': 0, 'column': 1, 'sticky': 'ew', 'padx': 5}, 'Factura:', None)})
        v.crear_componentes({'btn_actualizar': ('frame_actualizar', 'primary', 'Actualizar', None)})
        captura.campos_factura = {}
        componentes = {}
        nombres = ('Factura', 'Cliente', 'Pedido', 'Lista de precios', 'Total factura',
                   'Importe surtido', 'Vales autorizados', 'Vales aplicados',
                   'Vales pendientes', 'Saldo disponible')
        for indice, nombre in enumerate(nombres):
            fila, columna = divmod(indice, 2)
            clave = f'tbx_dato_{indice}'
            componentes[clave] = ('frame_datos', {'row': fila, 'column': columna * 2 + 1,
                                                'sticky': 'ew', 'padx': 8, 'pady': 4}, nombre + ':', None)
        v.crear_componentes(componentes)
        for indice, nombre in enumerate(nombres):
            clave = f'tbx_dato_{indice}'
            variable = tk.StringVar(master=master, value='')
            v.componentes_forma[clave].configure(textvariable=variable, state='readonly')
            v.componentes_forma[f'var_dato_{indice}'] = variable
            captura.campos_factura[nombre] = variable
        v.crear_componentes({'lbl_aviso': ('frame_aviso', {'text': '', 'wraplength': 980}, None, None)})
        v.crear_componentes({
            'tbx_vale': ('frame_captura', {'row': 0, 'column': 1, 'padx': 5, 'pady': 5}, 'Número de vale:', None),
            'tbx_codigo': ('frame_captura', {'row': 0, 'column': 3, 'padx': 5, 'pady': 5, 'sticky': 'ew'}, 'Código de barras:', None),
        })
        v.ajustar_ancho_componente('tbx_vale', 15)
        v.ajustar_ancho_componente('tbx_codigo', 28)
        v.crear_componentes({
            'btn_agregar': ('frame_acciones', 'primary', 'Agregar', None),
            'btn_buscar': ('frame_acciones', 'primary', 'Buscar producto', None),
        })
        columnas = v.crear_columnas_tabla([
            {'nombre': nombre, 'ancho': ancho, 'orientacion': orientacion, 'oculta': False}
            for nombre, ancho, orientacion in (
                ('Clave', 110, 'izquierda'), ('Producto', 340, 'izquierda'),
                ('Cantidad', 100, 'derecha'), ('Precio sin impuestos', 170, 'derecha'),
                ('Importe con impuestos', 185, 'derecha'))
        ])
        v.crear_componentes({'tvw_detalle': ('frame_detalle', columnas, 10, 'primary')})
        tabla = v.componentes_forma['tvw_detalle']
        tabla.configure(selectmode='browse')
        # Ventanas no proporciona scroll vertical para Treeview.
        barra = ttk.Scrollbar(v.componentes_forma['frame_detalle'], command=tabla.yview)
        barra.grid(row=0, column=1, sticky='ns')
        tabla.configure(yscrollcommand=barra.set)
        v.componentes_forma['scr_detalle'] = barra
        v.crear_componentes({'lbl_total': ('frame_total', {'text': 'Total: $0.00', 'font': ('Arial', 11, 'bold')}, None, None)})
        v.crear_componentes({
            'btn_quitar': ('frame_botones', 'warning', 'Quitar seleccionado', None),
            'btn_guardar': ('frame_botones', 'success', 'Generar salida y aplicar vale', None),
            'btn_cerrar': ('frame_botones', 'secondary', 'Cerrar', None),
        })
        v.cargar_eventos({
            'cbx_factura': captura.seleccionar, 'btn_actualizar': captura.actualizar,
            'tbx_vale': captura.confirmar_numero_vale, 'tbx_codigo': captura.capturar,
            'btn_agregar': captura.capturar, 'btn_buscar': captura.buscar_producto,
            'btn_quitar': captura.quitar, 'btn_guardar': captura.guardar, 'btn_cerrar': captura.cerrar,
        })
        v.componentes_forma['tbx_vale'].bind('<FocusOut>', captura.validar_numero_vale)
        for atributo, nombre in (
                ('facturas', 'cbx_factura'), ('info', 'lbl_aviso'), ('clave', 'tbx_vale'),
                ('codigo', 'tbx_codigo'), ('agregar', 'btn_agregar'), ('buscar_btn', 'btn_buscar'),
                ('detalle', 'tvw_detalle'), ('total', 'lbl_total'), ('guardar_btn', 'btn_guardar')):
            setattr(captura, atributo, v.componentes_forma[nombre])
        master.grid_columnconfigure(0, weight=1)
        master.grid_rowconfigure(4, weight=1)
        for nombre, columnas_expansibles in (('frame_factura', (1,)), ('frame_datos', (1, 3)),
                                             ('frame_captura', (3,)), ('frame_detalle', (0,))):
            frame = v.componentes_forma[nombre]
            for columna in columnas_expansibles:
                frame.grid_columnconfigure(columna, weight=1)
        v.componentes_forma['frame_detalle'].grid_rowconfigure(0, weight=1)
        v.configurar_ventana_ttkbootstrap(titulo='Vales de facturas anticipadas', dimensiones='1080x720')
        master.protocol('WM_DELETE_WINDOW', captura.cerrar)
        # Conservar la confirmación de descarte también al cerrar con Escape.
        master.bind('<Escape>', lambda _evento: captura.cerrar())
