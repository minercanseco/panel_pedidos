"""Consultas informativas del panel de pedidos."""
import tkinter as tk
from cayal.ventanas import Ventanas
from herramientas.herramientas_compartidas.historial_pedido import HistorialPedido
from herramientas.herramientas_panel.no_surtidos import NoSurtidos


class HerramientasInformacion:
    def __init__(self, master, modelo, interfaz, callbacks_autorefresco):
        self._master = master
        self._ventanas = Ventanas(master)
        self._modelo, self._interfaz = modelo, interfaz
        self._base_de_datos, self._parametros = modelo.base_de_datos, modelo.parametros
        self._callbacks_autorefresco = callbacks_autorefresco or {}
        self._crear_frames()
        acciones = [
            ('History21.ico', 'Historial', 'historial_pedido', self._historial_pedido),
            ('History32.ico', 'Historial TPV', 'historial_tpv', self._historial_tpv),
            ('Address32.ico', 'Historial entregas GPS', 'historial_entregas_gps', self._historial_entregas_gps),
            ('StockOut32.ico', 'No Surtidos', 'no_surtidos', self._consultar_no_surtidos),
        ]
        self.barra_herramientas_pedido = [
            dict(nombre_icono=icono, etiqueta=etiqueta, nombre=nombre, hotkey='', comando=comando)
            for icono, etiqueta, nombre, comando in acciones]
        self.elementos_barra_herramientas = self._ventanas.crear_barra_herramientas(
            self.barra_herramientas_pedido, 'frame_componentes')

    def _historial_entregas_gps(self):
        if getattr(self, '_historial_gps_abierto', False):
            return
        pedido = self._obtener_valores_fila_pedido_seleccionado()
        if not pedido:
            return
        from herramientas.herramientas_panel.historial_entregas_gps import HistorialEntregasGPS
        self._historial_gps_abierto = True
        self._pausar_autorefresco()
        ventana = None
        try:
            ventana = self._ventanas.crear_popup_ttkbootstrap(titulo='Historial de entregas GPS')
            HistorialEntregasGPS(ventana, self._base_de_datos, pedido,
                                usuario_id=getattr(self._parametros, 'id_usuario', None))
            ventana.wait_window()
        except Exception as error:
            if ventana is not None and ventana.winfo_exists():
                ventana.destroy()
            self._ventanas.mostrar_mensaje(f'No fue posible abrir el historial de entregas GPS:\n{error}', self._master)
        finally:
            self._historial_gps_abierto = False
            self._reanudar_autorefresco()

    def _crear_frames(self):
        frames = {
            'frame_principal': ('master', None,
                                {'row': 0, 'column': 0, 'pady': 5, 'padx': 5, 'sticky': tk.NSEW}),

            'frame_componentes': ('frame_principal', None,
                                  {'row': 0, 'column': 0, 'columnspan': 2, 'pady': 2, 'padx': 2,
                                   'sticky': tk.NSEW})
        }
        self._ventanas.crear_frames(frames)


    def _pausar_autorefresco(self):
        fn = self._callbacks_autorefresco.get("pausar")
        if fn:
            fn()


    def _reanudar_autorefresco(self):
        fn = self._callbacks_autorefresco.get("reanudar")
        if fn:
            fn()


    def _obtener_valores_fila_pedido_seleccionado(self, valor = None):
        if not self._interfaz.ventanas.validar_seleccion_una_fila_table_view('tbv_pedidos'):
            return

        valores_fila = self._interfaz.ventanas.procesar_filas_table_view('tbv_pedidos', seleccionadas=True)[0]
        if not valor:
            return valores_fila

        return valores_fila[valor]


    def _historial_pedido(self):
        order_document_id = self._obtener_valores_fila_pedido_seleccionado(valor='OrderDocumentID')
        if not order_document_id:
            return
        try:
            ventana = self._interfaz.ventanas.crear_popup_ttkbootstrap(titulo='Historial pedido')
            self._parametros.id_principal = order_document_id
            instancia = HistorialPedido(ventana, self._parametros, self._base_de_datos)
            ventana.wait_window()
        finally:
            self._parametros.id_principal = 0


    def _historial_tpv(self):
        if getattr(self, '_historial_tpv_abierto', False):
            return
        from herramientas.herramientas_panel.historial_terminales import HistorialTerminales

        self._historial_tpv_abierto = True
        self._pausar_autorefresco()
        ventana = None
        try:
            ventana = self._ventanas.crear_popup_ttkbootstrap(titulo='Historial de terminales')
            HistorialTerminales(ventana, self._base_de_datos)
            ventana.wait_window()
        except Exception as error:
            if ventana is not None and ventana.winfo_exists():
                ventana.destroy()
            self._ventanas.mostrar_mensaje(f'No fue posible abrir el historial de terminales:\n{error}', self._master)
        finally:
            self._historial_tpv_abierto = False
            self._reanudar_autorefresco()


    def _consultar_no_surtidos(self):
        self._pausar_autorefresco()
        try:
            ventana = self._ventanas.crear_popup_ttkbootstrap(
                titulo='Productos no surtidos'
            )
            NoSurtidos(ventana, self._modelo)
            ventana.wait_window()
        finally:
            self._reanudar_autorefresco()


