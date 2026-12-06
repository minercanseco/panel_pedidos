"""Historial de pedidos geolocalizados de un cliente, discriminado por domicilio."""
from datetime import datetime
from urllib.parse import urlencode
import webbrowser

from cayal.ventanas import Ventanas
from herramientas.herramientas_panel.diseno_gps import ajustar_diseno_gps
from herramientas.herramientas_panel.direccion_entrega import DireccionEntrega, misma_consulta
from herramientas.herramientas_panel.minimapa_entregas import MinimapaEntregas, coordenadas_validas


SQL_HISTORIAL_ENTREGAS = '''
SELECT O.OrderDocumentID, O.BusinessEntityID, O.AddressDetailID,
       E.OfficialName Cliente, CONCAT(O.FolioPrefix, O.Folio) Folio,
       O.CreatedOn FechaPedido, O.DeliveredToClientDate FechaEntrega,
       O.DeliveryPromise Entrega, H.Value HoraPromesa,
       NA.AddressName, COALESCE(UD.UserName, 'Sin registro') EntregadoPor,
       COALESCE(UC.UserName, 'Sin registro') CapturadoPor,
       O.CommentsOrder ComentariosPedido,
       O.DeliveryLatitude, O.DeliveryLongitude, O.DeliveryAccuracyMeters,
       AD.Street, AD.ExtNumber, AD.IntNumber, AD.Region, AD.City, AD.ZipCode,
       AD.Latitude AddressLatitude, AD.Longitude AddressLongitude
FROM dbo.docDocumentOrderCayal O
JOIN dbo.orgBusinessEntity E ON E.BusinessEntityID = O.BusinessEntityID
LEFT JOIN dbo.orgAddressDetail AD ON AD.AddressDetailID = O.AddressDetailID
LEFT JOIN dbo.OrderSchedulesCayal H ON H.ScheduleID = O.ScheduleID
LEFT JOIN dbo.engUser UD ON UD.UserID = O.DeliveredToClientBy
LEFT JOIN dbo.engUser UC ON UC.UserID = O.CreatedBy
OUTER APPLY (SELECT TOP (1) A.AddressName FROM dbo.orgAddress A
             WHERE A.AddressDetailID = O.AddressDetailID AND A.BusinessEntityID = O.BusinessEntityID
             ORDER BY CASE WHEN A.DeletedOn IS NULL THEN 0 ELSE 1 END, A.AddressName) NA
WHERE O.BusinessEntityID = (
    SELECT BusinessEntityID FROM dbo.docDocumentOrderCayal WHERE OrderDocumentID = ?)
  AND O.DeliveredToClientDate IS NOT NULL
  AND O.DeliveryLatitude BETWEEN -85.0511 AND 85.0511
  AND O.DeliveryLongitude BETWEEN -180 AND 180
ORDER BY O.DeliveredToClientDate DESC, O.OrderDocumentID DESC;
'''


def consultar_historial_entregas(db, pedido_id):
    if int(pedido_id or 0) <= 0:
        raise ValueError('Seleccione un pedido válido para consultar el historial del cliente.')
    return db.fetchall(SQL_HISTORIAL_ENTREGAS, (int(pedido_id),)) or []


def direccion_historial(fila):
    texto = lambda k: str(fila.get(k) or '').strip()
    return ', '.join(filter(None, [
        ' '.join(filter(None, [texto('Street'), '#' + texto('ExtNumber') if texto('ExtNumber') else '',
                               'Int. ' + texto('IntNumber') if texto('IntNumber') else ''])),
        texto('Region'), 'C.P. ' + texto('ZipCode') if texto('ZipCode') else ''
    ])) or 'Dirección sin descripción'


def filtrar_historial(filas, direccion_id=None, busqueda=''):
    texto = str(busqueda or '').strip().casefold()
    return [f for f in filas if (direccion_id is None or (direccion_id == -1 and f.get('AddressDetailID') is None)
                                              or f.get('AddressDetailID') == direccion_id)
            and (not texto or texto in str(f.get('Folio') or '').casefold()
                 or texto in str(f.get('AddressName') or '').casefold()
                 or texto in direccion_historial(f).casefold())]


def fecha_texto(valor):
    if isinstance(valor, datetime):
        return valor.strftime('%Y-%m-%d')
    try:
        return datetime.fromisoformat(str(valor)).strftime('%Y-%m-%d')
    except (TypeError, ValueError):
        return str(valor or '')


def hora_promesa(valor):
    if valor is None:
        return ''
    if hasattr(valor, 'strftime'):
        return valor.strftime('%H:%M')
    texto = str(valor).strip()
    try:
        return datetime.strptime(texto[:5], '%H:%M').strftime('%H:%M')
    except ValueError:
        return texto


def hora_real_entrega(valor):
    if valor is None:
        return ''
    try:
        fecha = valor if isinstance(valor, datetime) else datetime.fromisoformat(str(valor))
        return fecha.strftime('%H:%M')
    except (TypeError, ValueError):
        return ''


def valores_pedido(f):
    return (f.get('Folio') or '', str(f.get('AddressName') or 'Sin nombre de dirección').strip(),
            fecha_texto(f.get('FechaPedido')),
            fecha_texto(f.get('Entrega')), hora_promesa(f.get('HoraPromesa')),
            hora_real_entrega(f.get('FechaEntrega')),
            f.get('EntregadoPor') or 'Sin registro', f.get('CapturadoPor') or 'Sin registro')


class HistorialEntregasGPS:
    def __init__(self, master, db, pedido):
        self.master, self.db, self.pedido = master, db, dict(pedido)
        self.v = Ventanas(master)
        self.filas, self.visibles = [], []
        self.v.crear_frames({
            'frame_principal': ('master', None, dict(row=0, column=0, sticky='nsew')),
            'frame_barra': ('frame_principal', None, dict(row=0, column=0, columnspan=2, sticky='w', padx=5)),
            'frame_filtros': ('frame_principal', 'Cliente y búsqueda', dict(row=1, column=0, columnspan=2, sticky='ew', padx=5)),
            'frame_pedidos': ('frame_principal', 'Pedidos con entrega GPS', dict(row=2, column=0, sticky='nsew', padx=5, pady=5)),
            'frame_derecha': ('frame_principal', None, dict(row=2, column=1, sticky='nsew', padx=5, pady=5)),
            'frame_datos': ('frame_derecha', 'Detalle del pedido', dict(row=0, column=0, sticky='ew')),
            'frame_comentarios': ('frame_datos', None, dict(row=1, column=0, sticky='ew')),
            'frame_direccion': ('frame_datos', None, dict(row=2, column=0, sticky='ew')),
            'frame_entrega': ('frame_datos', None, dict(row=3, column=0, sticky='ew')),
            'frame_mapa': ('frame_derecha', 'Lugar registrado de entrega', dict(row=1, column=0, sticky='nw', pady=5)),
            'frame_estado': ('frame_principal', None, dict(row=3, column=0, columnspan=2, sticky='ew', padx=5)),
        })
        columna = lambda c, w: dict(text=c, width=w, stretch=c == 'Dirección', column_anchor='w', heading_anchor='w', hide=0)
        self.columnas = [columna(c, w) for c, w in [('Folio', 90), ('Dirección', 140), ('Captura', 90), ('Entrega', 90), ('H.Entrega', 75),
                       ('H.RealEntrega', 95), ('EntregadoPor', 110), ('CapturadoPor', 120)]]
        self.v.crear_componentes({
            'lbl_cliente': ('frame_filtros', {'text': 'Cliente: ' + str(pedido.get('Cliente') or ''), 'wraplength': 950},
                            {'row': 0, 'column': 0, 'columnspan': 4, 'sticky': 'w'}, None),
            'tbx_busqueda': ('frame_filtros', 35, 'Buscar folio o dirección:', None),
            'tvw_pedidos': ('frame_pedidos', self.columnas, 19, 'primary'),
            'lbl_pedido': ('frame_datos', {'text': 'Seleccione un pedido.', 'wraplength': 460},
                           {'row': 0, 'column': 0, 'columnspan': 2, 'sticky': 'w'}, None),
            'cvs_mapa': ('frame_mapa', None, None, None),
            'lbl_estado': ('frame_estado', {'text': ''}, None, None),
        })
        # Posicionar explícitamente: el constructor común enumera componentes de distintos frames.
        self.v.componentes_forma['tbx_busqueda'].grid(row=1, column=1, padx=5, pady=5, sticky='w')
        tabla = self.v.componentes_forma['tvw_pedidos']
        tabla.configure(selectmode='browse')
        self.v.ajustar_componente_en_frame('tvw_pedidos', 'frame_pedidos', expandir=True)
        self.v.agregar_barra_desplazamiento_horizontal_treeview(tabla)
        for nombre, frame, etiqueta in (('txt_comentarios', 'frame_comentarios', 'Comentarios:'),
                                        ('txt_direccion', 'frame_direccion', 'Dirección:'),
                                        ('txt_entrega', 'frame_entrega', 'Entrega:')):
            self.v.crear_componentes({nombre: (frame, None, etiqueta, None)})
            self.v.ajustar_ancho_componente(nombre, 48)
            self.v.ajustar_alto_componente(nombre, 3 if nombre == 'txt_comentarios' else 2)
            self.v.componentes_forma[nombre].configure(wrap='word')
            self.v.componentes_forma[nombre].grid(row=0, column=1, padx=5, pady=3, sticky='ew')
            self.v.bloquear_componente(nombre)
        self.mapa = MinimapaEntregas(master, self.v.componentes_forma['cvs_mapa'])
        self.direccion = DireccionEntrega(master, self._mostrar_direccion, estructurada=True)
        acciones = [('Refresh32.ico', 'Actualizar', 'actualizar', self.actualizar),
                    ('Address32.ico', 'Abrir mapa', 'abrir_mapa', self.abrir_mapa)]
        self._barra = self.v.crear_barra_herramientas([
            dict(nombre_icono=icono, etiqueta=texto, nombre=nombre, comando=comando, hotkey='')
            for icono, texto, nombre, comando in acciones], 'frame_barra')
        self.v.cargar_eventos({'tvw_pedidos': (self.seleccionar, 'seleccion')})
        self.v.componentes_forma['tbx_busqueda'].bind('<KeyRelease>', self.filtrar, add='+')
        tabla.bind('<Double-1>', self.abrir_mapa, add='+')
        self.v.configurar_ventana_ttkbootstrap(titulo='Historial de entregas GPS', nombre_icono='History32.ico')
        self.actualizar()
        ajustar_diseno_gps(master, self.v, fila_contenido=2)

    def _escribir(self, nombre, texto):
        self.v.insertar_input_componente(nombre, texto, con_saltos_de_linea=True)
        self.v.bloquear_componente(nombre)

    def actualizar(self):
        self._limpiar()
        self.filas, self.visibles = [], []
        self.v.rellenar_treeview('tvw_pedidos', self.columnas, [])
        try:
            self.filas = consultar_historial_entregas(self.db, self.pedido['OrderDocumentID'])
        except Exception as exc:
            self.v.mostrar_mensaje(f'No se pudo consultar el historial de entregas.\n{exc}')
        if self.filas:
            self.v.insertar_input_componente('lbl_cliente', 'Cliente: ' + str(self.filas[0].get('Cliente') or ''))
        self.filtrar()

    def _limpiar(self):
        self.direccion.limpiar()
        self.mapa.limpiar()
        for nombre in ('txt_comentarios', 'txt_direccion', 'txt_entrega'):
            self._escribir(nombre, '')
        self.v.insertar_input_componente('lbl_pedido', 'Seleccione un pedido.')

    def _seleccionada(self):
        seleccion = self.v.componentes_forma['tvw_pedidos'].selection()
        if not seleccion:
            return None
        indice = int(seleccion[0])
        return self.visibles[indice] if indice < len(self.visibles) else None

    def filtrar(self, event=None):
        self._limpiar()
        self.visibles = filtrar_historial(self.filas, busqueda=self.v.obtener_input_componente('tbx_busqueda'))
        tabla = self.v.componentes_forma['tvw_pedidos']
        tabla.delete(*tabla.get_children())
        for i, f in enumerate(self.visibles):
            tabla.insert('', 'end', iid=str(i), values=valores_pedido(f))
        self.v.insertar_input_componente('lbl_estado', f'{len(self.visibles)} de {len(self.filas)} entregas geolocalizadas del cliente.')

    def seleccionar(self, event=None):
        self._limpiar()
        f = self._seleccionada()
        if f is None:
            return
        self.v.insertar_input_componente('lbl_pedido', f"{f.get('Folio')} · {fecha_texto(f.get('FechaEntrega'))} · Precisión: {f.get('DeliveryAccuracyMeters') if f.get('DeliveryAccuracyMeters') is not None else 'sin dato'} m")
        self._escribir('txt_comentarios', str(f.get('ComentariosPedido') or 'Sin comentarios.'))
        self._escribir('txt_direccion', direccion_historial(f))
        self._escribir('txt_entrega', 'Recuperando dirección GPS…')
        coords = coordenadas_validas(f.get('DeliveryLatitude'), f.get('DeliveryLongitude'))
        self.mapa.mostrar(*coords)
        self.direccion.buscar(*coords, contexto=f['OrderDocumentID'])

    def _mostrar_direccion(self, dato):
        f = self._seleccionada()
        if not isinstance(dato, dict) or f is None:
            return
        if dato.get('contexto') != f['OrderDocumentID'] or not misma_consulta(dato, f.get('DeliveryLatitude'), f.get('DeliveryLongitude')):
            return
        self._escribir('txt_entrega', dato.get('direccion') or 'Sin dirección identificada.')

    def abrir_mapa(self, event=None):
        f = self._seleccionada()
        if f:
            webbrowser.open('https://www.google.com/maps?' + urlencode(dict(q=f"{f['DeliveryLatitude']},{f['DeliveryLongitude']}")))
