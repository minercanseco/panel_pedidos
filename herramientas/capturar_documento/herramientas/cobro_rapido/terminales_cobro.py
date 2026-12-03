"""Catálogo de terminales con la referencia visible y sus datos de cobro."""


def buscar_terminales(base_de_datos):
    return base_de_datos.fetchall('''
        SELECT M.ID, M.Banco, M.Afiliacion, M.Barcode, M.FinancialEntityID,
               LTRIM(RTRIM(T.Referencia)) Referencia
        FROM dbo.zvwTerminalesBancariasCayalMenu M
        INNER JOIN dbo.zvwTerminalesBancariasCayal T ON T.ID = M.ID
        WHERE M.Status = 0
        ORDER BY T.Referencia, M.ID
    ''', ())


def referencia_terminal(terminal):
    return str(terminal.get('Referencia') or '').strip()


def terminal_por_referencia(terminales, referencia):
    coincidencias = [t for t in terminales
                     if referencia_terminal(t) == str(referencia).strip() and referencia_terminal(t)]
    # No elegir silenciosamente otra terminal si el catálogo tiene referencias repetidas.
    return coincidencias[0] if len(coincidencias) == 1 else None


def habilitar_seleccion_terminal(ventanas):
    """Readonly permite abrir la lista sin escribir valores fuera del catálogo.

    Ventanas restaura el estado previo al rellenar o insertar: si estaba
    disabled seguirá bloqueado hasta establecer explícitamente readonly.
    """
    ventanas.componentes_forma['cbx_terminal'].configure(state='readonly')
