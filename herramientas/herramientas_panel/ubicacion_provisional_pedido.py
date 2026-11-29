"""Ubicación del pedido compatible con la captura web; nunca modifica la dirección."""
from datetime import datetime, timezone
from herramientas.capturar_documento.herramientas.capturar_cliente.ubicacion import (
    extraer_ubicacion, enlace_mapa,
)

CAMPOS = ('ProvisionalLatitude', 'ProvisionalLongitude', 'ProvisionalReferences',
          'ProvisionalMapsUrl', 'ProvisionalLocationSource',
          'ProvisionalAccuracyMeters', 'ProvisionalLocationCapturedOn')


def cargar(db, pedido_id):
    rows = db.fetchall('SELECT AddressDetailID, OrderDeliveryTypeID, ' + ', '.join(CAMPOS)
                       + ' FROM dbo.docDocumentOrderCayal WHERE OrderDocumentID = ?', (pedido_id,))
    if not rows:
        raise ValueError('No se encontró el pedido.')
    return rows[0]


def desde_enlace(texto):
    if not texto.strip():
        return dict.fromkeys(CAMPOS)
    punto = extraer_ubicacion(texto)
    return dict(ProvisionalLatitude=punto['Latitude'], ProvisionalLongitude=punto['Longitude'],
                ProvisionalReferences='', ProvisionalMapsUrl=enlace_mapa(punto),
                ProvisionalLocationSource='manual', ProvisionalAccuracyMeters=None,
                ProvisionalLocationCapturedOn=datetime.now(timezone.utc).replace(tzinfo=None))


def para_guardar(original, pendiente, direccion, entrega):
    # Una ubicación pertenece a la dirección seleccionada cuando se capturó.
    if pendiente is not None:
        if pendiente['address_id'] != direccion or entrega != 1:
            raise ValueError('La ubicación provisional corresponde a otra dirección. Vuelva a capturarla o cancele el cambio.')
        return pendiente['values']
    if original.get('AddressDetailID') != direccion or entrega != 1:
        if any(original.get(campo) is not None for campo in CAMPOS):
            return dict.fromkeys(CAMPOS)
    return {}
