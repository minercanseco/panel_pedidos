"""Geocodificación inversa bajo demanda; caché y límite compartidos por proceso."""
import json
import math
import os
from pathlib import Path
from queue import Empty, Queue
import tempfile
from threading import Event, Lock, Thread
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

_BLOQUEO = Lock()
_ULTIMA_CONSULTA = 0.0


def formatear_direccion(datos):
    """Usar campos estructurados; municipio, estado y país no forman parte del texto."""
    direccion = datos.get('address') or {}
    valor = lambda *claves: next((str(direccion[c]).strip() for c in claves if direccion.get(c)), '')
    calle = valor('road', 'pedestrian', 'residential', 'footway', 'path')
    numero = valor('house_number')
    colonia = valor('neighbourhood', 'quarter', 'suburb')
    ciudad = valor('city', 'town', 'village', 'hamlet')
    postal = valor('postcode')
    partes = [f'{calle} #{numero}' if calle and numero else calle or (f'#{numero}' if numero else ''),
              f'Col. {colonia}' if colonia else '', ciudad, f'C.P. {postal}' if postal else '']
    return ', '.join(p for p in partes if p) or 'Sin dirección identificada.'


def misma_consulta(datos, lat, lon):
    try:
        origen = tuple(float(v) for v in datos['coordenadas_consulta'])
        destino = (float(lat), float(lon))
        return len(origen) == 2 and all(math.isfinite(v) for v in origen + destino) and all(
            abs(a-b) < 0.0000001 for a, b in zip(origen, destino))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def recuperar_direccion(lat, lon, cancelar, estructurada=False):
    global _ULTIMA_CONSULTA
    clave = f'{lat:.6f}_{lon:.6f}'
    ruta = Path(tempfile.gettempdir()) / 'cayal_direcciones_osm_v3'
    ruta.mkdir(exist_ok=True)
    archivo = ruta / f'{clave}.json'
    with _BLOQUEO:
        if cancelar.is_set():
            return None
        if archivo.exists():
            try:
                dato = json.loads(archivo.read_text(encoding='utf-8'))
                if misma_consulta(dato, lat, lon) and 'address' in dato:
                    return dato if estructurada else dato['direccion']
            except (ValueError, KeyError, OSError):
                pass
        espera = max(0, 1.1 - (time.monotonic() - _ULTIMA_CONSULTA))
        if cancelar.wait(espera):
            return None
        proveedor = os.environ.get('CAYAL_GEOCODING_URL', 'https://nominatim.openstreetmap.org/reverse')
        parametros = urlencode(dict(format='jsonv2', lat=lat, lon=lon, zoom=18, addressdetails=1, **{'accept-language': 'es'}))
        solicitud = Request(f'{proveedor}?{parametros}', headers={'User-Agent': 'CayalPanelLogistica/1.0 (delivery-location-monitor)'})
        _ULTIMA_CONSULTA = time.monotonic()
        with urlopen(solicitud, timeout=7) as respuesta:
            datos = json.load(respuesta)
        direccion = formatear_direccion(datos)
        dato = dict(direccion=direccion, address=datos.get('address') or {},
                    coordenadas_consulta=[float(lat), float(lon)])
        archivo.write_text(json.dumps(dato, ensure_ascii=False), encoding='utf-8')
        return dato if estructurada else direccion


def direccion_cacheada(lat, lon):
    try:
        ruta = Path(tempfile.gettempdir()) / 'cayal_direcciones_osm_v3' / f'{float(lat):.6f}_{float(lon):.6f}.json'
        dato = json.loads(ruta.read_text(encoding='utf-8'))
        return (dato.get('address') or None) if misma_consulta(dato, lat, lon) else None
    except (OSError, ValueError, TypeError):
        return None


class DireccionEntrega:
    def __init__(self, master, callback, estructurada=False):
        self.estructurada = estructurada
        self.master, self.callback = master, callback
        self.cola, self.cancelar, self.version = Queue(), Event(), 0
        self.cerrado = False
        self.pendiente = master.after(100, self._recibir)
        master.bind('<Destroy>', self._cerrar, add='+')

    def limpiar(self):
        self.cancelar.set()
        self.cancelar = Event()
        self.version += 1

    def buscar(self, lat, lon, contexto=None):
        self.limpiar()
        version, cancelar = self.version, self.cancelar
        def consultar():
            try:
                texto = recuperar_direccion(lat, lon, cancelar, estructurada=True) if self.estructurada else recuperar_direccion(lat, lon, cancelar)
            except Exception:
                texto = 'No se pudo recuperar la dirección del mapa. Verifique la conexión.'
            if self.estructurada and texto:
                if not isinstance(texto, dict):
                    texto = dict(direccion=texto, address={})
                texto = dict(texto, coordenadas_consulta=[float(lat), float(lon)], contexto=contexto)
            if texto and not cancelar.is_set():
                self.cola.put((version, texto))
        Thread(target=consultar, daemon=True).start()

    def _recibir(self):
        if self.cerrado:
            return
        try:
            while True:
                version, texto = self.cola.get_nowait()
                if version == self.version:
                    self.callback(texto)
        except Empty:
            pass
        self.pendiente = self.master.after(100, self._recibir)

    def _cerrar(self, event):
        if event.widget is self.master:
            self.cerrado = True
            self.cancelar.set()
            self.master.after_cancel(self.pendiente)
