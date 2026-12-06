"""Minimapa OSM en un Canvas existente, sin dependencias web adicionales."""
from io import BytesIO
import math
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import tempfile
import time
from urllib.request import Request, urlopen
from PIL import Image, ImageTk


def coordenadas_validas(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
        if math.isfinite(lat) and math.isfinite(lon) and -85.0511 <= lat <= 85.0511 and -180 <= lon <= 180:
            return lat, lon
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def cargar_mapa(lat, lon, cancelar, ancho=480, alto=260):
    zoom, n = 16, 2 ** 16
    x = (lon + 180) / 360 * n * 256
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n * 256
    izquierda, arriba = int(x - ancho / 2), int(y - alto / 2)
    imagen = Image.new('RGB', (ancho, alto), '#e6e6e6')
    cache = Path(tempfile.gettempdir()) / 'cayal_mapa_osm'
    cache.mkdir(exist_ok=True)
    for tx in range(izquierda // 256, (izquierda + ancho - 1) // 256 + 1):
        for ty in range(arriba // 256, (arriba + alto - 1) // 256 + 1):
            if cancelar.is_set():
                return None
            if not 0 <= ty < n:
                continue
            archivo = cache / f'{zoom}_{tx % n}_{ty}.png'
            if archivo.exists() and time.time() - archivo.stat().st_mtime < 7 * 86400:
                datos = archivo.read_bytes()
            else:
                solicitud = Request(f'https://tile.openstreetmap.org/{zoom}/{tx % n}/{ty}.png',
                                    headers={'User-Agent': 'CayalPanelLogistica/1.0 (delivery-location-monitor)'})
                with urlopen(solicitud, timeout=5) as respuesta:
                    datos = respuesta.read()
                with Image.open(BytesIO(datos)) as baldosa:
                    baldosa.load()
                archivo.write_bytes(datos)
            with Image.open(BytesIO(datos)) as baldosa:
                imagen.paste(baldosa, (tx * 256 - izquierda, ty * 256 - arriba))
    return imagen


class MinimapaEntregas:
    def __init__(self, master, canvas):
        self.master, self.canvas = master, canvas
        self.cola, self.cancelar, self.version = Queue(), Event(), 0
        self.imagen = None
        self.cerrado = False
        canvas.configure(width=480, height=260, background='#eeeeee', highlightthickness=0)
        self.limpiar()
        self.pendiente = master.after(100, self._recibir)
        master.bind('<Destroy>', self._cerrar, add='+')

    def limpiar(self, texto='Seleccione una entrega para ver su ubicación.'):
        self.cancelar.set()
        self.cancelar = Event()
        self.version += 1
        self.canvas.delete('all')
        self.imagen = None
        self.canvas.create_text(240, 125, text=texto, width=440, justify='center')

    def mostrar(self, lat, lon):
        coords = coordenadas_validas(lat, lon)
        if not coords:
            self.limpiar('Esta entrega no tiene coordenadas disponibles.')
            return
        self.limpiar('Cargando mapa…')
        version, cancelar = self.version, self.cancelar
        def descargar():
            try:
                imagen = cargar_mapa(*coords, cancelar)
                if imagen is not None and not cancelar.is_set():
                    self.cola.put((version, imagen))
            except Exception:
                if not cancelar.is_set():
                    self.cola.put((version, None))
        Thread(target=descargar, daemon=True).start()

    def _recibir(self):
        if self.cerrado:
            return
        try:
            while True:
                version, imagen = self.cola.get_nowait()
                if version != self.version:
                    continue
                if imagen is None:
                    self.limpiar('No se pudo cargar el mapa. Compruebe la conexión.\nDoble clic en la entrega para abrir Google Maps.')
                else:
                    self.canvas.delete('all')
                    self.imagen = ImageTk.PhotoImage(imagen, master=self.canvas)
                    self.canvas.create_image(0, 0, anchor='nw', image=self.imagen)
                    self.canvas.create_oval(233, 123, 247, 137, fill='#d32f2f', outline='white', width=2)
                    self.canvas.create_rectangle(285, 240, 480, 260, fill='white', outline='white')
                    texto = self.canvas.create_text(475, 250, anchor='e', text='© OpenStreetMap contributors', font=('Arial', 9))
                    self.canvas.tag_bind(texto, '<Button-1>', self._atribucion)
        except Empty:
            pass
        self.pendiente = self.master.after(100, self._recibir)

    @staticmethod
    def _atribucion(event=None):
        import webbrowser
        webbrowser.open('https://www.openstreetmap.org/copyright')

    def _cerrar(self, event):
        if event.widget is self.master:
            self.cerrado = True
            self.cancelar.set()
            self.master.after_cancel(self.pendiente)
