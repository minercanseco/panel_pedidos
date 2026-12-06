"""Comparación conservadora de nombres de calles; no inventa coordenadas."""
from difflib import SequenceMatcher
import re
import unicodedata

def normalizar(valor):
    valor = unicodedata.normalize('NFKD', str(valor or '').lower())
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in valor if not unicodedata.combining(c))).split())


def nombre_calle(valor):
    texto = normalizar(re.sub(r'#\s*(?=\d)', ' numero ', str(valor or '')))
    # Número exterior y entrecalles no son parte del nombre de la vía.
    texto = re.split(r'\bentre\b|\besquina(?:\s+con)?\b|\b(?:n|no|num|numero)\s*\d+[a-z]?\b', texto)[0].strip()
    abreviaturas = {'c': 'calle', 'av': 'avenida', 'avda': 'avenida', 'priv': 'privada',
                    'and': 'andador', 'blvd': 'boulevard', 'calz': 'calzada'}
    palabras = [abreviaturas.get(p, p) for p in texto.split()]
    if palabras and palabras[0] in ('calle', 'avenida', 'privada', 'andador', 'boulevard', 'calzada'):
        palabras = palabras[1:]
    # Lote/manzana son referencias del domicilio, no parte del nombre de la calle.
    nombre = ' '.join(palabras)
    nombre = re.split(r'\b(?:mza|manzana|lote|mz)\b', nombre)[0].strip()
    return nombre


def comparar_calles(fila):
    direccion = fila.get('ReverseAddress') or {}
    cp, cp_gps = str(fila.get('ZipCode') or '').strip(), str(direccion.get('postcode') or '').strip()
    cp_distinto = bool(re.fullmatch(r'\d{5}', cp) and re.fullmatch(r'\d{5}', cp_gps) and cp != cp_gps)
    esperada = nombre_calle(fila.get('Street'))
    recibida = nombre_calle(next((direccion[k] for k in ('road', 'pedestrian', 'residential', 'footway', 'path') if direccion.get(k)), ''))
    if not esperada or not recibida:
        if cp_distinto:
            return dict(estado='Distinta', motivo=f'Código postal diferente: pedido {cp}; entrega {cp_gps}; sin calle coincidente que lo aclare.')
        return dict(estado='Sin comparar', motivo='Falta nombre de calle en el pedido o en el resultado GPS.')
    numeros_a, numeros_b = re.findall(r'\d+', esperada), re.findall(r'\d+', recibida)
    if numeros_a and numeros_b and numeros_a != numeros_b:
        estado = 'Distinta'
    elif bool(numeros_a) != bool(numeros_b):
        estado = 'Sin comparar'
    else:
        similitud = SequenceMatcher(None, esperada, recibida).ratio()
        comunes = set(esperada.split()) & set(recibida.split())
        if esperada == recibida or (similitud >= 0.90 and comunes):
            estado = 'Coincide calle'
        elif similitud <= 0.50 and not comunes:
            estado = 'Distinta'
        else:
            estado = 'Sin comparar'
    if estado != 'Coincide calle' and cp_distinto:
        estado = 'Distinta'
    nota_cp = ''
    if cp_distinto:
        nota_cp = f' CP diferente ({cp} / {cp_gps}).'
        if estado == 'Coincide calle':
            nota_cp += ' prevalece la coincidencia de calle.'
    return dict(estado=estado, motivo=f'Calle del pedido: {fila.get("Street")}; calle GPS: '
                f'{next((direccion[k] for k in ("road", "pedestrian", "residential", "footway", "path") if direccion.get(k)), "")}. '
                + ('Coincide el nombre de calle; no confirma el número exterior.' if estado == 'Coincide calle'
                   else 'Nombres de calles diferentes.' if estado == 'Distinta' else 'Similitud ambigua; se conserva la evaluación por horario.') + nota_cp)
