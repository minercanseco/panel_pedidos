"""Recalcular al terminar el montaje y permitir que las tablas cedan espacio al mapa."""


def ajustar_diseno_gps(master, ventanas, fila_contenido):
    componentes = ventanas.componentes_forma
    principal = componentes['frame_principal']
    master.grid_rowconfigure(0, weight=1)
    master.grid_columnconfigure(0, weight=1)
    principal.grid(row=0, column=0, sticky='nsew')
    principal.grid_columnconfigure(0, weight=1)
    principal.grid_columnconfigure(1, weight=0)
    principal.grid_rowconfigure(fila_contenido, weight=1)
    if 'frame_izquierda' in componentes:
        izquierda = componentes['frame_izquierda']
        izquierda.grid_configure(sticky='nsew')
        izquierda.grid_columnconfigure(0, weight=1)
        for fila in (0, 1):
            izquierda.grid_rowconfigure(fila, weight=1)
        for nombre in ('frame_vendedores', 'frame_detalle'):
            componentes[nombre].grid_configure(sticky='nsew')
    if 'frame_pedidos' in componentes:
        componentes['frame_pedidos'].grid_configure(sticky='nsew')
    # La barra de Ventanas calcula tamaño mientras faltan componentes; repetir al terminar.
    ventanas.refrescar_tamano_forma()
    master.update_idletasks()
    limite_ancho = max(1, master.winfo_screenwidth() - 32)
    limite_alto = max(1, master.winfo_screenheight() - 80)
    ancho = min(master.winfo_reqwidth(), limite_ancho)
    alto = min(master.winfo_reqheight(), limite_alto)
    master.resizable(True, True)
    master.minsize(min(960, limite_ancho), min(540, limite_alto))
    x = max(0, (master.winfo_screenwidth() - ancho) // 2)
    y = max(0, (master.winfo_screenheight() - alto) // 2)
    master.geometry(f'{ancho}x{alto}+{x}+{y}')
