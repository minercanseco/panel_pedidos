"""Criterios de evaluación homologados con Seguimiento de entregas GPS de logística."""
from datetime import datetime
import math
from herramientas.herramientas_panel.minimapa_entregas import coordenadas_validas
from herramientas.herramientas_panel.similitud_direccion import comparar_calles
TOLERANCIA_DIRECCION_METROS = 100

def estado_resultado_gps(fila):
    estado = fila.get('LocationStatus')
    if estado == 'permission-denied':
        return 'Permiso denegado'
    if estado == 'captured':
        return 'Ubicación capturada'
    return {'timeout': 'Tiempo agotado', 'position-unavailable': 'Ubicación no disponible',
            'insecure-context': 'Conexión no segura', 'unsupported': 'GPS no compatible'}.get(
                estado, 'Otro fallo' if estado else 'Sin registro')

def entrega_programada(fila):
    fecha = fecha_entrega(fila.get('DeliveryPromise'))
    hora = fila.get('HoraProgramada')
    if not fecha or hora is None:
        return None
    try:
        from datetime import time
        hora = hora if isinstance(hora, time) else time.fromisoformat(str(hora).strip())
        return datetime.combine(fecha.date(), hora)
    except (TypeError, ValueError):
        return None

def ubicacion_prevista(fila):
    provisional = coordenadas_validas(fila.get('ProvisionalLatitude'), fila.get('ProvisionalLongitude'))
    if provisional is not None or str(fila.get('ProvisionalMapsUrl') or '').strip():
        return provisional
    oficial = coordenadas_validas(fila.get('AddressLatitude'), fila.get('AddressLongitude'))
    return oficial or coordenadas_validas(fila.get('EstimatedLatitude'), fila.get('EstimatedLongitude'))

def distancia_direccion(fila):
    prevista = ubicacion_prevista(fila)
    real = coordenadas_validas(fila.get('DeliveryLatitude'), fila.get('DeliveryLongitude'))
    if prevista is None or real is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*prevista, *real))
    a = math.sin((lat2 - lat1) / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2)**2
    return 6371000 * 2 * math.asin(math.sqrt(max(0, min(1, a))))

def ubicacion_distinta(fila, tolerancia=TOLERANCIA_DIRECCION_METROS):
    if fecha_entrega(fila.get('DeliveredToClientDate')) is None:
        return False
    metros = distancia_direccion(fila)
    try:
        precision = float(fila.get('DeliveryAccuracyMeters'))
        return (metros is not None and math.isfinite(precision) and precision >= 0
                and math.isfinite(tolerancia) and tolerancia > 0
                and metros > tolerancia + precision)
    except (TypeError, ValueError, OverflowError):
        return False

def ubicacion_coincidente(fila):
    metros = distancia_direccion(fila)
    try:
        precision = float(fila.get('DeliveryAccuracyMeters'))
        return (metros is not None and math.isfinite(precision) and precision >= 0
                and metros <= TOLERANCIA_DIRECCION_METROS + precision)
    except (TypeError, ValueError, OverflowError):
        return False

def motivos_sin_verificar(fila):
    """Explicar los datos faltantes que impiden comparar la ubicación."""
    if fecha_entrega(fila.get('DeliveredToClientDate')) is None:
        return []
    motivos = []
    if ubicacion_prevista(fila) is None:
        provisional = (coordenadas_validas(fila.get('ProvisionalLatitude'), fila.get('ProvisionalLongitude'))
                       or str(fila.get('ProvisionalMapsUrl') or '').strip())
        motivos.append('Ubicación provisional sin coordenadas válidas.' if provisional
                       else 'El domicilio no tiene coordenadas válidas registradas.')
    if coordenadas_validas(fila.get('DeliveryLatitude'), fila.get('DeliveryLongitude')) is None:
        motivos.append('La entrega no tiene coordenadas GPS válidas. Resultado: '
                       + estado_resultado_gps(fila) + '.')
    try:
        precision = float(fila.get('DeliveryAccuracyMeters'))
        if not math.isfinite(precision) or precision < 0:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        motivos.append('La precisión GPS no está registrada o no es válida.')
    return motivos

def status_visual_entrega(fila, por_revisar=False):
    if fecha_entrega(fila.get('DeliveredToClientDate')) is None:
        return 'Pendiente'
    if entrega_en_cedis(fila):
        return 'CEDIS'
    if ubicacion_distinta(fila) or (distancia_direccion(fila) is None
                                   and comparar_calles(fila)['estado'] == 'Distinta'):
        return 'Distinta'
    if por_revisar:
        return 'Por revisar'
    # Recupera la evaluación por horario cuando no puede comprobarse una discrepancia.
    # La ausencia de coordenadas de referencia no equivale a una entrega incorrecta.
    return status_entrega(fila)

def distancia_cedis(fila):
    real = coordenadas_validas(fila.get('DeliveryLatitude'), fila.get('DeliveryLongitude'))
    cedis = coordenadas_validas(fila.get('CedisLatitude'), fila.get('CedisLongitude'))
    if real is None or cedis is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*cedis, *real))
    a = math.sin((lat2 - lat1) / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2)**2
    return 6371000 * 2 * math.asin(math.sqrt(max(0, min(1, a))))

def entrega_en_cedis(fila):
    if fecha_entrega(fila.get('DeliveredToClientDate')) is None:
        return False
    distancia = distancia_cedis(fila)
    try:
        radio = float(fila.get('CedisRadiusMeters'))
        return distancia is not None and math.isfinite(radio) and radio > 0 and distancia <= radio
    except (TypeError, ValueError, OverflowError):
        return False

def etiquetas_entrega(fila, por_revisar=False):
    # Prioridad visual: CEDIS, ubicación distinta, puntualidad.
    fondo = {'CEDIS': 'cedis', 'Distinta': 'distinta', 'Puntual': 'puntual',
             'Tarde': 'tarde', 'Sin verificar': 'sin_verificar',
             'Sin horario': 'sin_verificar', 'Por revisar': 'sin_verificar'}.get(status_visual_entrega(fila, por_revisar))
    return tuple(t for t in (fondo, 'denegado' if fila.get('Denegado') else None) if t)

def status_entrega(fila):
    real = fecha_entrega(fila.get('DeliveredToClientDate'))
    prevista = entrega_programada(fila)
    if not real:
        return 'Pendiente'
    if not prevista:
        return 'Sin horario'
    return 'Puntual' if real <= prevista else 'Tarde'

def fecha_entrega(valor):
    if not valor:
        return None
    try:
        return valor if isinstance(valor, datetime) else datetime.fromisoformat(str(valor))
    except (TypeError, ValueError):
        return None
