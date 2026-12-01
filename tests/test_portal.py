"""Pruebas del portal con el banco de pruebas de Streamlit (sin navegador).

Recorren cada página con datos ficticios y verifican que no haya errores y que
las acciones lleguen al motor. Se omiten si Streamlit no está instalado.
"""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from motor import cuentas, movimientos, perfil, respaldos  # noqa: E402
from motor.sesion import Sesion  # noqa: E402
from motor.transferencias import registrar_pago_tarjeta, registrar_transferencia  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "portal" / "app.py")


@pytest.fixture
def raiz(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_RAIZ", str(tmp_path))
    return tmp_path


def sesion_en(raiz) -> Sesion:
    return Sesion(raiz / "Datos" / "tally.db")


@pytest.fixture
def con_datos(raiz):
    """Un libro ficticio con perfil, cuentas y movimientos."""
    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    with s.cambio() as lib:
        perfil.configurar(lib, "Usuario Ficticio")
        debito = cuentas.crear(lib, "Débito Ficticio", "debito", saldo_inicial=5000, fecha_creacion=date(hoy.year, 1, 1)).id
        ahorro = cuentas.crear(lib, "Ahorro Ficticio", "ahorro", fecha_creacion=date(hoy.year, 1, 1)).id
        tdc = cuentas.crear(lib, "TDC Ficticia", "credito", limite_credito=2000, dia_corte=3, dia_pago=23,
                            fecha_creacion=date(hoy.year, 1, 1)).id
        cat = {c.nombre: c.id for c in lib.categorias()}
        movimientos.registrar_ingreso(lib, hoy, debito, cat["NOMINA"], 4000, "Nómina")
        movimientos.registrar_gasto(lib, hoy, tdc, cat["ALIMENTOS"], 300, "Pizza")
        movimientos.registrar_gasto(lib, hoy, debito, cat["TRANSPORTE"], 80, "Taxi")
        registrar_transferencia(lib, hoy, debito, ahorro, 1000, "Al ahorro")
        registrar_pago_tarjeta(lib, hoy, debito, tdc, 300, "Pago TDC")
    return {"debito": debito, "ahorro": ahorro, "tdc": tdc, "cat": cat}


def abrir(pagina: str | None = None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    if pagina:
        at.switch_page(pagina).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def boton(at: AppTest, texto: str):
    return next(b for b in at.button if b.label == texto)


def sin_errores(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def test_bienvenida_crea_cuenta_y_perfil(raiz):
    at = abrir()
    assert at.title[0].value.startswith("¡Hola!")
    at.text_input(key="bienvenida_nombre").input("Usuario Ficticio").run()
    next(t for t in at.text_input if t.label == "Nombre").input("Débito Ficticio")
    next(n for n in at.number_input if n.label.startswith("¿Cuánto tienes")).set_value(1500.0)
    assert not any(s.label == "Moneda de la cuenta" for s in at.selectbox)   # aún no hay «tu moneda»
    boton(at, "Agregar cuenta").click().run()
    sin_errores(at)
    boton(at, "Empezar a usar TALLY").click().run()
    sin_errores(at)
    assert at.title[0].value == "¡Hola, Usuario Ficticio!"

    lib = sesion_en(raiz).libro
    assert lib.perfil.nombre == "Usuario Ficticio"
    (cuenta,) = cuentas.listar(lib)
    assert cuentas.saldo(lib, cuenta.id) == 1500


def test_resumen_muestra_indicadores(con_datos):
    at = abrir()
    sin_errores(at)
    metricas = {m.label: m.value for m in at.metric}
    assert metricas["Gastos"] == "$380.00"  # la compra con TDC y su pago cuentan una sola vez
    assert metricas["Ingresos"] == "$4,000.00"
    assert metricas["Apartado a ahorro"] == "$1,000.00"
    assert metricas["Deuda de tarjetas"] == "$0.00"
    for clave in ("mes_anterior", "quincena", "anio", "12_meses", "personalizado"):
        at.segmented_control(key="_w_inicio_periodo").set_value(clave).run()
        sin_errores(at)


def test_resumen_compara_con_los_mismos_dias_del_mes_pasado(raiz, con_datos):
    from motor import reportes

    at = abrir()
    sin_errores(at)
    hoy = sesion_en(raiz).libro.hoy()
    a_la_mitad = hoy < reportes.rango_mes(hoy.year, hoy.month)[1]       # el último día se compara el mes completo
    assert any("los mismos días del periodo anterior" in c.value for c in at.caption) is a_la_mitad


def test_registrar_gasto_y_pago_de_tarjeta(raiz, con_datos):
    at = abrir()
    at.switch_page(_pagina("registrar")).run()
    sin_errores(at)
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_datos["cat"]["ALIMENTOS"])
    next(s for s in at.selectbox if s.label == "Pagado con").set_value(con_datos["tdc"])
    next(n for n in at.number_input if n.label == "Importe").set_value(125.5)
    next(t for t in at.text_input if t.label == "Descripción").input("Tacos")
    boton(at, "Guardar").click().run()
    sin_errores(at)

    at.segmented_control(key="registrar_tipo").set_value("pago_tarjeta").run()
    next(n for n in at.number_input if n.label == "Importe").set_value(125.5)
    boton(at, "Guardar").click().run()
    sin_errores(at)

    lib = sesion_en(raiz).libro
    assert cuentas.saldo(lib, con_datos["tdc"]) == 0
    from motor import reportes

    assert reportes.resumen(lib, *reportes.rango_periodo(lib, "mes_actual")).gastos == 380 + 125.5


def test_registrar_sin_importe_avisa(con_datos):
    at = abrir()
    at.switch_page(_pagina("registrar")).run()
    boton(at, "Guardar").click().run()
    assert any("importe" in e.value for e in at.error)


def test_historial_filtra_y_conserva_filtros(con_datos):
    at = abrir()
    at.switch_page(_pagina("historial")).run()
    sin_errores(at)
    assert at.dataframe[0].value.shape[0] == 6  # 5 movimientos + saldo inicial
    at.text_input(key="_w_historial_texto").input("pizza").run()
    assert at.dataframe[0].value.shape[0] == 1
    # Ir a otra página y volver: el filtro sigue.
    at.switch_page(_pagina("cuentas")).run()
    at.switch_page(_pagina("historial")).run()
    assert at.text_input(key="_w_historial_texto").value == "pizza"
    assert at.dataframe[0].value.shape[0] == 1
    boton(at, "Quitar todos los filtros (1)").click().run()
    sin_errores(at)
    assert at.dataframe[0].value.shape[0] == 6


def test_lo_calculado_se_olvida_al_cambiar_tus_datos(raiz, con_datos):
    """El Historial (y otras páginas) recuerdan lo calculado mientras tus datos no cambien: al registrar algo, ya
    se ve, sin datos viejos."""
    from portal.componentes import sesion as sesion_portal

    at = abrir(_pagina("historial"))
    assert at.dataframe[0].value.shape[0] == 6
    assert sesion_portal.sesion() in sesion_portal._CALCULOS        # junto a la sesión abierta
    at.switch_page(_pagina("registrar")).run()
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_datos["cat"]["ALIMENTOS"])
    next(n for n in at.number_input if n.label == "Importe").set_value(42)
    next(t for t in at.text_input if t.label == "Descripción").input("Recién registrado")
    boton(at, "Guardar").click().run()
    sin_errores(at)
    at.switch_page(_pagina("historial")).run()
    tabla = at.dataframe[0].value
    assert tabla.shape[0] == 7 and "Recién registrado" in list(tabla["Descripción"])


def test_calculado_recuerda_y_usa_llaves_con_listas(raiz, con_datos, monkeypatch):
    from portal.componentes import sesion as sesion_portal

    llamadas = []

    def contar(lib, cuentas, *, filtros):
        llamadas.append((tuple(cuentas), dict(filtros)))
        return len(llamadas)

    sesion_ = sesion_en(raiz)
    monkeypatch.setattr(sesion_portal, "sesion", lambda: sesion_)
    assert sesion_portal.calculado(contar, ["a", "b"], filtros={"x": [1]}) == 1
    assert sesion_portal.calculado(contar, ["a", "b"], filtros={"x": [1]}) == 1      # recordado
    assert sesion_portal.calculado(contar, ["a"], filtros={"x": [1]}) == 2           # otra llave
    with sesion_.cambio() as lib:                                                    # tus datos cambian
        perfil.ajustar(lib, ingreso_esperado=1)
    assert sesion_portal.calculado(contar, ["a", "b"], filtros={"x": [1]}) == 3
    assert len(llamadas) == 3
    sesion_portal.olvidar_sesion()                                                   # al bloquear TALLY
    assert sesion_ not in sesion_portal._CALCULOS


def test_historial_las_subcategorias_siguen_al_tipo(raiz, con_datos):
    from motor import categorias
    from motor.modelo import ClaseCategoria

    lib = sesion_en(raiz).libro
    clase = {categorias.etiqueta(lib, c.id): c.clase for c in lib.categorias()}       # las opciones, por su etiqueta
    at = abrir(_pagina("historial"))
    subcategorias = at.multiselect(key="_w_historial_categorias")
    assert {clase[o] for o in subcategorias.options} == {ClaseCategoria.GASTO, ClaseCategoria.INGRESO,
                                                              ClaseCategoria.SISTEMA}       # sin tipos: todas
    despensa = categorias.buscar(lib, "DESPENSA").id
    subcategorias.set_value([despensa]).run()
    at.multiselect(key="_w_historial_tipos").set_value(["ingreso"]).run()        # solo ingresos
    sin_errores(at)
    subcategorias = at.multiselect(key="_w_historial_categorias")
    assert {clase[o] for o in subcategorias.options} == {ClaseCategoria.INGRESO}
    assert subcategorias.value == []                                 # DESPENSA (de gasto) ya no aplica
    assert set(at.dataframe[0].value["Tipo"]) == {"Ingreso"}
    at.multiselect(key="_w_historial_tipos").set_value(["transferencia"]).run()
    sin_errores(at)
    assert at.multiselect(key="_w_historial_categorias").disabled   # las transferencias no llevan subcategoría


def test_con_decadas_de_datos_los_filtros_de_fecha_llegan_al_primer_movimiento(raiz, con_datos):
    """El calendario solo deja ir 10 años atrás si no se le dice otra cosa."""
    s = sesion_en(raiz)
    with s.cambio() as lib:
        viejo = movimientos.registrar_gasto(lib, date(2001, 5, 4), cuentas.buscar(lib, "Débito Ficticio").id,
                                            next(c.id for c in lib.categorias() if c.nombre == "ALIMENTOS"), 80,
                                            "Súper de hace años")
    at = abrir(_pagina("historial"))
    desde, hasta = (next(d for d in at.date_input if d.label == nombre) for nombre in ("Desde", "Hasta"))
    assert desde.min <= viejo.fecha and hasta.min <= viejo.fecha
    desde.set_value(date(2001, 1, 1)).run()
    hasta.set_value(date(2001, 12, 31)).run()
    sin_errores(at)
    assert list(at.dataframe[0].value["Descripción"]) == ["Súper de hace años"]
    at.switch_page(_pagina("cuentas")).run()                   # al volver, las fechas elegidas siguen ahí
    at.switch_page(_pagina("historial")).run()
    sin_errores(at)
    hasta = next(d for d in at.date_input if d.label == "Hasta")
    assert hasta.value == date(2001, 12, 31) and hasta.max >= date.today()   # y se puede volver a hoy
    assert list(at.dataframe[0].value["Descripción"]) == ["Súper de hace años"]


def test_cuentas_y_categorias_y_respaldos_cargan(con_datos):
    at = abrir()
    for pagina in ("cuentas", "categorias", "respaldos", "cargar"):
        at.switch_page(_pagina(pagina)).run()
        sin_errores(at)


def test_crear_cuenta_desde_cuentas(raiz, con_datos):
    at = abrir()
    at.switch_page(_pagina("cuentas")).run()
    abrir_desplegable(at, "cuentas_nueva")                      # con cuentas, «➕ Nueva cuenta» empieza cerrado
    at.selectbox(key="cuentas_tipo_nueva").set_value("credito").run()
    next(t for t in at.text_input if t.label == "Nombre" and not t.value).input("TDC Nueva")
    next(n for n in at.number_input if n.label == "¿Cuánto debes hoy?").set_value(450.0)
    boton(at, "Agregar cuenta").click().run()
    sin_errores(at)
    nueva = cuentas.buscar(sesion_en(raiz).libro, "TDC Nueva")
    assert cuentas.saldo(sesion_en(raiz).libro, nueva.id) == -450


def test_crear_respaldo_desde_el_portal(raiz, con_datos):
    at = abrir()
    at.switch_page(_pagina("respaldos")).run()
    boton(at, "Guardar respaldo en la carpeta").click().run()
    sin_errores(at)
    (respaldo,) = (raiz / "Respaldos").glob("TALLY_respaldo_*.zip")
    assert respaldos.inspeccionar(respaldo).movimientos == 6


def test_archivo_danado_ofrece_recuperacion(raiz):
    (raiz / "Datos").mkdir()
    (raiz / "Datos" / "tally.db").write_bytes(b"no es una base de datos" * 50)
    at = abrir()
    assert at.title[0].value == "No se pudieron abrir tus datos"
    at.checkbox[0].check().run()
    boton(at, "Empezar de cero").click().run()
    assert not at.exception
    assert list((raiz / "Datos").glob("tally_danado_*.db"))  # el archivo original se conserva
    assert at.title[0].value.startswith("¡Hola!")


def _pagina(nombre: str) -> str:
    return f"vistas/{nombre}.py"


def abrir_desplegable(at: AppTest, clave: str) -> AppTest:
    """Lo de adentro de algunos desplegables solo se arma al abrirlos, y se recuerda que quedaron abiertos
    (componentes/estado.desplegable): así se abre uno."""
    memoria = dict(at.session_state["_mem_desplegables"]) if "_mem_desplegables" in at.session_state else {}
    memoria[clave] = True
    at.session_state["_mem_desplegables"] = memoria
    return at.run()


def en_pestana(at: AppTest, pestana: str, grupo: str = "categorias") -> AppTest:
    """Las páginas solo arman la pestaña que está a la vista y recuerdan la última (componentes/estado.pestanas):
    así se elige otra. ``grupo`` es el de la página (``categorias``, ``contabilidad``…)."""
    memoria = dict(at.session_state[f"_mem_{grupo}"]) if f"_mem_{grupo}" in at.session_state else {}
    memoria["pestana"] = [t.label for t in at.tabs].index(pestana)
    at.session_state[f"_mem_{grupo}"] = memoria
    return at.run()


def test_tarjeta_con_10_dias_naturales_despues_del_corte(raiz, con_datos):
    at = abrir()
    at.switch_page(_pagina("cuentas")).run()
    abrir_desplegable(at, "cuentas_nueva")                      # con cuentas, «➕ Nueva cuenta» empieza cerrado
    at.selectbox(key="cuentas_tipo_nueva").set_value("credito").run()
    assert at.radio(key="cuentas_modo_pago").value == "dias"
    next(t for t in at.text_input if t.label == "Nombre" and not t.value).input("TDC con plazo")
    next(n for n in at.number_input if n.label == "Día de corte (opcional)").set_value(3)
    assert next(n for n in at.number_input if n.label == "Días para pagar después del corte").value == 10
    boton(at, "Agregar cuenta").click().run()
    sin_errores(at)
    tdc = cuentas.buscar(sesion_en(raiz).libro, "TDC con plazo")
    assert (tdc.dia_corte, tdc.dias_para_pagar, tdc.dias_habiles, tdc.recorrer_inhabil, tdc.dia_pago) == (
        3, 10, False, True, None)


def nueva_subcategoria(at: AppTest, rubro_id: str, nombre: str) -> None:
    """Llena el formulario «Nueva subcategoría» de la pestaña Gastos (la primera)."""
    abrir_desplegable(at, "cat_nueva_sub_gasto")
    next(s for s in at.selectbox if s.label == "Dentro de la categoría").set_value(rubro_id)
    next(t for t in at.text_input if t.label == "Nombre de la subcategoría").input(nombre)
    boton(at, "Agregar subcategoría").click().run()


def test_categorias_y_subcategorias_desde_el_portal(raiz, con_datos):
    from motor import categorias

    at = abrir(_pagina("categorias"))
    sin_errores(at)
    assert any(e.label.startswith("**SALUD**") for e in at.expander)
    at.text_input(key="buscar_gasto").input("dentísta").run()
    dentista = categorias.buscar(sesion_en(raiz).libro, "DENTISTA").id
    assert [b.key for b in at.button if (b.key or "").startswith("administrar_sub_")] == [f"administrar_sub_{dentista}"]
    at.text_input(key="buscar_gasto").input("").run()

    salud = categorias.buscar_rubro(sesion_en(raiz).libro, "Salud").id
    nueva_subcategoria(at, salud, "Ortodóncia")
    sin_errores(at)
    nueva = categorias.buscar(sesion_en(raiz).libro, "ortodoncia")
    assert nueva.nombre == "ORTODONCIA" and nueva.rubro_id == salud

    # La misma, escrita distinto: no se puede agregar dos veces.
    nueva_subcategoria(at, salud, "ORTODONCIA ")
    assert any("dos veces" in e.value for e in at.error)


def test_administrar_subcategorias_y_categorias_desde_su_caja(raiz, con_datos):
    from motor import categorias

    lib = sesion_en(raiz).libro
    salud, cuidado = (categorias.buscar_rubro(lib, n).id for n in ("SALUD", "CUIDADO PERSONAL"))
    dentista = categorias.buscar(lib, "DENTISTA").id
    at = abrir(_pagina("categorias"))
    assert not any(s.value == "Modificar" for s in at.markdown)                 # ya no hay que bajar a elegirla
    assert not any((b.key or "").startswith("administrar_sub_") for b in at.button)   # cerradas: no se arman
    at.session_state["_categorias_caja"] = salud                               # abre la caja de SALUD
    at.run()
    sin_errores(at)
    assert any(b.key == f"administrar_sub_{dentista}" for b in at.button)

    # Mover una subcategoría a otra categoría (con sus movimientos) desde su ⚙️ Administrar.
    next(b for b in at.button if b.key == f"administrar_sub_{dentista}").click().run()
    next(x for x in at.selectbox if x.label.startswith("Categoría")).set_value(cuidado)
    boton(at, "Guardar cambios").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.categoria(dentista).rubro_id == cuidado
    assert not any(b.label == "Guardar cambios" for b in at.button)            # la ventana se cerró
    assert any(b.key == f"administrar_cat_{salud}" for b in at.button)         # SALUD sigue abierta (con 8)
    assert not any(b.key == f"administrar_sub_{dentista}" for b in at.button)  # ya no está en SALUD
    assert next(e for e in at.expander if e.label.startswith("**SALUD**")).label.endswith("· 8")
    assert next(e for e in at.expander if e.label.startswith("**CUIDADO PERSONAL**")).label.endswith("· 4")

    # Renombrar la categoría desde su ⚙️ Administrar categoría.
    next(b for b in at.button if b.key == f"administrar_cat_{salud}").click().run()
    next(t for t in at.text_input if t.label == "Nombre" and t.value == "SALUD").input("Salud y bienestar")
    next(b for b in at.button if b.label == "Renombrar" and salud in str(b.form_id)).click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.rubro(salud).nombre == "SALUD Y BIENESTAR"
    assert any(e.label.startswith("**SALUD Y BIENESTAR**") for e in at.expander)


TEXTO_CON_DESCONOCIDA = (
    "CUENTA: Débito Ficticio\nFECHA\tDESCRIPCION\tSUBCATEGORIA\tCARGO\tABONO\n"
    "01/07/2026\tCafé\tCafecitos\t60\t\n02/07/2026\tSúper\tDespensa\t500\t\n"
)


def test_cargar_datos_con_la_plantilla(raiz, con_datos):
    from motor import categorias, importacion

    at = abrir(_pagina("cargar"))
    sin_errores(at)
    at.text_area(key="cargar_texto_0").input(importacion.plantilla()).run()
    sin_errores(at)
    metricas = {m.label: m.value for m in at.metric}
    assert metricas["Se cargan"] == "22" and metricas["En las dos cuentas"] == "3"
    boton(at, "Cargar 22 movimiento(s)").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert cuentas.buscar(lib, "Mi tarjeta de crédito") is not None
    assert list((raiz / "Respaldos").glob("TALLY_antes_de_cargar_datos_*.zip"))
    assert at.text_area(key="cargar_texto_1").value == ""                 # listo para otro archivo

    # Un nombre que TALLY no conoce: por omisión se crea como subcategoría nueva en VARIOS.
    at.text_area(key="cargar_texto_1").input(TEXTO_CON_DESCONOCIDA).run()
    sin_errores(at)
    assert any(m.value.startswith("**CAFECITOS**") for m in at.markdown)
    boton(at, "Cargar 2 movimiento(s)").click().run()
    sin_errores(at)
    cafecitos = categorias.buscar(sesion_en(raiz).libro, "cafecitos")
    assert categorias.etiqueta(sesion_en(raiz).libro, cafecitos.id) == "VARIOS › CAFECITOS"


def test_cargar_datos_con_errores_no_carga_nada(raiz, con_datos):
    at = abrir(_pagina("cargar"))
    at.text_area(key="cargar_texto_0").input(
        "CUENTA: Débito Ficticio\nFECHA\tDESCRIPCION\tSUBCATEGORIA\tCARGO\tABONO\n31/02/2026\tMal\tDespensa\t5\t\n"
        "01/07/2026\tBien\tDespensa\t5\t\n").run()
    assert any("Línea 3" in e.value for e in at.error)
    assert boton(at, "Cargar 1 movimiento(s)").disabled


def test_empezar_de_cero_desde_respaldos(raiz, con_datos):
    at = abrir(_pagina("respaldos"))
    assert boton(at, "Borrar todo y empezar de cero").disabled
    at.text_input(key="confirmar_empezar_de_cero").input("borrar").run()
    boton(at, "Borrar todo y empezar de cero").click().run()
    assert not at.exception
    assert at.title[0].value.startswith("¡Hola!")                         # como recién instalado
    lib = sesion_en(raiz).libro
    assert lib.perfil is None and lib.cuentas() == []
    (respaldo,) = (raiz / "Respaldos").glob("TALLY_antes_de_empezar_de_cero_*.zip")
    assert respaldos.inspeccionar(respaldo).movimientos == 6


def test_estado_de_tarjeta_en_resumen_y_cuentas(raiz, con_datos):
    s = sesion_en(raiz)
    with s.cambio() as lib:
        movimientos.registrar_gasto(lib, lib.hoy(), con_datos["tdc"], con_datos["cat"]["DESPENSA"], 500, "Súper")
    for pagina in (None, _pagina("cuentas")):
        at = abrir(pagina)
        sin_errores(at)
        metricas = {m.label: m.value for m in at.metric}
        assert metricas["Línea de crédito"] == "$2,000.00"
        assert metricas["Disponible"] == "$1,500.00"
        assert any("Usas el 25% de tu línea" in str(p.proto) for p in at.get("progress"))


def test_descargar_respaldo_en_un_clic(raiz, con_datos):
    at = abrir(_pagina("respaldos"))
    sin_errores(at)
    (descarga,) = [b for b in at.get("download_button") if "Descargar respaldo" in str(b.proto)]
    assert ".zip" in str(descarga.proto)
    from portal.componentes import respaldo as componente
    from portal.componentes.sesion import sesion as sesion_actual

    capturado = {}
    real = componente.st.download_button
    componente.st.download_button = lambda etiqueta, datos, **_: capturado.setdefault("datos", datos)
    try:
        import streamlit as st
        st.session_state.clear()
        componente.sesion = lambda: sesion_en(raiz)
        componente.boton_descargar("prueba")
    finally:
        componente.st.download_button = real
        componente.sesion = sesion_actual
    contenido = capturado["datos"]()
    assert contenido[:2] == b"PK"                                         # un .zip de verdad
    assert not list((raiz / "Respaldos").glob("TALLY_descargado_*.zip"))   # sin copia en la carpeta


def test_el_respaldo_automatico_del_dia(raiz, con_datos):
    at = abrir()                                       # se hace en segundo plano: TALLY no lo espera
    respaldos.esperar_en_curso()
    (automatico,) = (raiz / "Respaldos").glob("TALLY_automatico_*.zip")
    assert respaldos.inspeccionar(automatico).movimientos == 6
    at.run()                                           # ya terminó: no hay aviso de error
    assert not at.toast
    abrir()
    respaldos.esperar_en_curso()
    assert len(list((raiz / "Respaldos").glob("TALLY_automatico_*.zip"))) == 1   # uno por día


def test_si_el_respaldo_del_dia_falla_se_avisa(raiz, con_datos, monkeypatch):
    def falla(*_, **__):
        raise OSError("disco lleno (ficticio)")

    monkeypatch.setattr(respaldos, "_crear_desde", falla)
    at = abrir()
    sin_errores(at)                                    # TALLY abre igual
    respaldos.esperar_en_curso()
    at.run()
    assert any("disco lleno (ficticio)" in t.value for t in at.toast)
    assert not list((raiz / "Respaldos").glob("TALLY_automatico_*"))


@pytest.mark.parametrize("formato", ["zip", "db"])
def test_instalacion_nueva_recupera_un_respaldo_o_un_tally_db(raiz, tmp_path, formato):
    """Lo que hace la bienvenida con «Ya usaba TALLY»: sirve el .zip descargado o el tally.db de la otra PC."""
    from motor.respaldos import copiar_archivo_de_datos
    from portal.componentes import respaldo

    otra = Sesion(tmp_path / "otra_pc" / "tally.db")
    with otra.cambio() as lib:
        perfil.configurar(lib, "Usuario Ficticio")
        cuentas.crear(lib, "Débito de la otra PC", "debito", saldo_inicial=777)
    archivo = (respaldos.crear(otra, tmp_path / "usb") if formato == "zip"
               else copiar_archivo_de_datos(otra.almacen.ruta, tmp_path / "usb" / "tally.db"))
    assert formato in respaldo.TIPOS

    nueva = sesion_en(raiz)
    assert perfil.necesita_bienvenida(nueva.libro)
    assert respaldos.inspeccionar(archivo).perfil == "Usuario Ficticio"
    respaldos.restaurar(nueva, archivo)
    lib = sesion_en(raiz).libro
    assert not perfil.necesita_bienvenida(lib)
    assert cuentas.saldo(lib, cuentas.buscar(lib, "Débito de la otra PC").id) == 777


def test_bienvenida_ofrece_ya_usaba_tally(raiz):
    at = abrir()
    at.segmented_control(key="bienvenida_eleccion").set_value("Ya usaba TALLY: tengo un respaldo").run()
    sin_errores(at)
    assert at.subheader[0].value == "Recupera tus datos"
    assert not [t for t in at.text_input if t.key == "bienvenida_nombre"]


def test_configuracion(raiz, con_datos):
    at = abrir(_pagina("configuracion"))
    sin_errores(at)
    next(t for t in at.text_input if t.label == "Nombre").input("Apodo Ficticio")
    next(b for b in at.button if b.label == "Guardar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert lib.perfil.nombre == "Apodo Ficticio"

    next(s for s in at.selectbox if s.label == "Periodo que se muestra al abrir").set_value("anio")
    [b for b in at.button if b.label == "Guardar"][-1].click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.periodo_inicial == "anio"
    at.switch_page(_pagina("inicio")).run()
    assert at.title[0].value == "¡Hola, Apodo Ficticio!"
    assert at.segmented_control(key="_w_inicio_periodo").value == "anio"


def test_copia_en_el_nas_desde_configuracion(raiz, con_datos, tmp_path, monkeypatch):
    from motor import copia_externa
    from portal.componentes import carpetas

    datos = raiz / "Datos" / "tally.db"
    nas = tmp_path / "NAS Ficticio"
    nas.mkdir()
    at = abrir(_pagina("configuracion"))
    sin_errores(at)
    assert at.button(key="copia_ahora").disabled                     # sin carpeta guardada, aún no
    at.text_input(key="copia_carpeta").input(str(tmp_path / "no-existe")).run()
    at.button(key="copia_probar").click().run()
    assert any("No encuentro la carpeta" in e.value for e in at.error)

    monkeypatch.setattr(carpetas, "elegir_carpeta", lambda titulo, inicial="": str(nas))    # la ventana de Windows
    at.button(key="copia_elegir").click().run()
    assert at.text_input(key="copia_carpeta").value == str(nas)
    at.segmented_control(key="copia_frecuencia").set_value("semanal")
    at.number_input(key="copia_conservar").set_value(2)
    at.button(key="copia_guardar").click().run()
    sin_errores(at)
    c = copia_externa.leer(datos)
    assert (c.carpeta, c.frecuencia, c.conservar) == (str(nas), "semanal", 2)
    assert any("Todavía no hay ninguna copia" in x.value for x in at.caption)
    assert any("no tienen contraseña" in x.value for x in at.caption)

    at.button(key="copia_ahora").click().run()
    sin_errores(at)
    (hecha,) = nas.glob("TALLY_copia_*.zip")
    assert any("Última copia: hoy" in x.value and hecha.name in x.value for x in at.caption)

    monkeypatch.setattr(carpetas, "elegir_carpeta", lambda titulo, inicial="": None)       # sin ventana
    at.button(key="copia_elegir").click().run()
    assert any("No se pudo abrir la ventana" in w.value for w in at.warning)

    at.text_input(key="copia_carpeta").input("")                     # ya no copiar
    at.button(key="copia_guardar").click().run()
    sin_errores(at)
    assert not copia_externa.leer(datos).activa


def test_la_copia_al_abrir_y_el_aviso_del_resumen(raiz, con_datos, tmp_path):
    from datetime import datetime, timedelta

    from motor import copia_externa

    datos = raiz / "Datos" / "tally.db"
    nas = tmp_path / "NAS Ficticio"
    nas.mkdir()
    copia_externa.configurar(datos, str(nas), "diaria", 3)
    at = abrir()                                                      # al abrir TALLY, si toca, en segundo plano
    copia_externa._EN_CURSO.esperar(30)
    assert len(list(nas.glob("TALLY_copia_*.zip"))) == 1
    assert not any("no se puede copiar" in w.value for w in at.warning)

    hace_ocho = datetime.now() - timedelta(days=8)
    copia_externa._anotar(datos, error="No encuentro la carpeta «\\\\MiNAS\\Respaldos».", intento=hace_ocho,
                          fallando_desde=hace_ocho)
    at = abrir()
    sin_errores(at)
    assert any("Hace 8 días que no se puede copiar" in w.value and "\\\\\\\\MiNAS" in w.value
               for w in at.warning)


@pytest.fixture
def fecha_de_proyeccion(monkeypatch):
    # Con los gastos ficticios, el día 1 la proyección mensual genera una alerta legítima.
    from motor.libro import Libro
    monkeypatch.setattr(Libro, "hoy", lambda self: date(2026, 7, 20))


@pytest.mark.usefixtures("fecha_de_proyeccion")
def test_tu_moneda_cambia_como_se_ve_todo(raiz, con_datos):
    from motor import monedas

    at = abrir(_pagina("configuracion"))
    next(s for s in at.selectbox if s.label == "Moneda").set_value("EUR")
    next(b for b in at.button if b.label == "Guardar" and "moneda" in str(b.form_id)).click().run()
    sin_errores(at)
    try:
        assert sesion_en(raiz).libro.perfil.moneda == "EUR"
        at.switch_page(_pagina("inicio")).run()
        sin_errores(at)
        metricas = {m.label: m.value for m in at.metric}
        assert metricas["Ingresos"] == "4.000,00 €" and metricas["Gastos"] == "380,00 €"
        for pagina in ("presupuestos", "graficas", "cierre", "inversiones", "impuestos", "registrar"):
            at.switch_page(_pagina(pagina)).run()
            sin_errores(at)
    finally:
        monedas.usar(None)


# ------------------------------------------------------------------ fase 4


def test_tablas_dinamicas(raiz, con_datos):
    at = abrir(_pagina("pivots"))
    sin_errores(at)
    tabla = at.dataframe[0].value
    assert list(tabla.columns)[0] == "Categoría" and tabla.iloc[-1, 0] == "Suma total"
    assert tabla.iloc[-1]["Total"] == "$380.00"                # 300 de comida + 80 de taxi; el pago de TDC no
    for rapida in ("Total por categoría", "Ingresos y gastos por mes", "Gasto por cuenta", "Por clasificación"):
        boton(at, rapida).click().run()
        sin_errores(at)
    assert at.dataframe[0].value.shape[0] >= 1


def test_graficas_de_todos_los_tipos(raiz, con_datos):
    from portal.paginas import graficas

    at = abrir(_pagina("graficas"))
    sin_errores(at)
    for tipo in graficas.TIPOS:
        at.selectbox[0].set_value(tipo)
        boton(at, "Visualizar gráfica").click().run()
        sin_errores(at)
        assert at.subheader[0].value


@pytest.mark.usefixtures("fecha_de_proyeccion")
def test_presupuestos_y_aviso_en_el_resumen(raiz, con_datos):
    from motor import categorias as cats

    s = sesion_en(raiz)
    with s.cambio() as lib:
        cats.fijar_presupuesto(lib, cats.buscar_rubro(lib, "Alimentación").id, 250)
    at = abrir(_pagina("presupuestos"))
    sin_errores(at)
    assert any("te pasaste por" in m.value and "ALIMENTACION" in m.value for m in at.markdown)
    at = abrir()
    assert any(s.value == "Presupuestos del mes" for s in at.subheader)


def test_estado_de_cuenta_desde_cuentas(raiz, con_datos):
    at = abrir(_pagina("cuentas"))
    next(b for b in at.button if b.key == f"ver_{con_datos['debito']}").click().run()
    sin_errores(at)
    assert at.title[0].value == "Débito Ficticio"
    tabla = at.dataframe[0].value
    assert list(tabla.columns) == ["Fecha", "Descripción", "Subcategoría o cuenta", "Entrada", "Salida", "Saldo"]
    assert tabla.iloc[0]["Saldo"] == "$7,620.00"                  # 5000 + 4000 − 80 − 1000 − 300, saldo corrido
    assert boton(at, "Agregar movimiento")
    at.selectbox(key="cuenta_orden").set_value("antiguos").run()
    sin_errores(at)
    tabla = at.dataframe[0].value
    assert tabla.iloc[0]["Saldo"] == "$5,000.00" and tabla.iloc[-1]["Saldo"] == "$7,620.00"   # de arriba abajo
    boton(at, "← Todas mis cuentas").click().run()
    assert at.title[0].value == "Cuentas"


def test_agregar_movimiento_abre_siempre_en_gasto(raiz, con_datos):
    from motor.modelo import TipoOperacion

    at = abrir(_pagina("cuentas"))
    next(b for b in at.button if b.key == f"ver_{con_datos['debito']}").click().run()
    tipo = f"dialogo_{con_datos['debito']}_tipo"
    at.session_state[tipo] = TipoOperacion.TRANSFERENCIA          # lo que quedó de la vez anterior (cerrada con la X)
    boton(at, "Agregar movimiento").click().run()
    sin_errores(at)
    assert next(w for w in at.get("button_group") if w.key == tipo).value is TipoOperacion.GASTO


def _gasto_en_registrar(at: AppTest, cuenta: str, importe: float, subcategoria: str) -> None:
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(subcategoria)
    next(s for s in at.selectbox if s.label == "Pagado con").set_value(cuenta)
    next(n for n in at.number_input if n.label == "Importe").set_value(importe)


def _avisos_de_registrar(at: AppTest) -> list[str]:
    return [w.value for w in at.warning if "Todavía no se guardó" in w.value]


def test_registrar_avisa_si_una_cuenta_quedaria_en_negativo(raiz, con_datos):
    at = abrir(_pagina("registrar"))
    _gasto_en_registrar(at, con_datos["debito"], 10_000.0, con_datos["cat"]["ALIMENTOS"])
    next(t for t in at.text_input if t.label == "Descripción").input("Compra grande")
    boton(at, "Guardar").click().run()
    sin_errores(at)
    (aviso,) = _avisos_de_registrar(at)
    assert "Débito Ficticio» quedaría en -" in aviso and "2,380.00" in aviso       # tenía $7,620.00
    assert not at.error                                       # la primera vez basta con el aviso
    movimientos_antes = len(sesion_en(raiz).libro.operaciones())
    boton(at, "Guardar").click().run()                                             # sin confirmar: no se guarda
    assert len(sesion_en(raiz).libro.operaciones()) == movimientos_antes
    assert any("Todavía no se guardó: corrige los datos, o marca «Sí, está bien así»" in e.value for e in at.error)
    assert next(n for n in at.number_input if n.label == "Importe").value == 10_000.0   # lo escrito se queda
    next(c for c in at.checkbox if c.label == "Sí, está bien así").check()
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert len(sesion_en(raiz).libro.operaciones()) == movimientos_antes + 1
    assert cuentas.saldo(sesion_en(raiz).libro, con_datos["debito"]) == -2_380
    assert next(n for n in at.number_input if n.label == "Importe").value is None    # y el formulario, limpio
    assert not _avisos_de_registrar(at)


def test_registrar_corregir_quita_el_aviso(raiz, con_datos):
    at = abrir(_pagina("registrar"))
    _gasto_en_registrar(at, con_datos["debito"], 76_200.0, con_datos["cat"]["ALIMENTOS"])   # un cero de más
    boton(at, "Guardar").click().run()
    assert _avisos_de_registrar(at)
    next(n for n in at.number_input if n.label == "Importe").set_value(762.0)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert not _avisos_de_registrar(at)
    assert cuentas.saldo(sesion_en(raiz).libro, con_datos["debito"]) == 7_620 - 762


def test_registrar_avisa_del_limite_de_la_tarjeta_y_de_una_fecha_lejana(raiz, con_datos):
    from datetime import timedelta

    at = abrir(_pagina("registrar"))
    _gasto_en_registrar(at, con_datos["tdc"], 2_500.0, con_datos["cat"]["ALIMENTOS"])
    next(d for d in at.date_input if d.label == "Fecha").set_value(date.today() + timedelta(days=400))
    boton(at, "Guardar").click().run()
    sin_errores(at)
    (aviso,) = _avisos_de_registrar(at)
    assert "dentro de 1 año" in aviso
    assert "TDC Ficticia» pasaría su límite de" in aviso and "2,000.00" in aviso and "2,500.00" in aviso
    assert "tu deuda quedaría en" in aviso
    assert not cuentas.saldo(sesion_en(raiz).libro, con_datos["tdc"])               # nada guardado aún
    at.segmented_control(key="registrar_tipo").set_value("ingreso").run()           # un ingreso no tiene avisos
    next(n for n in at.number_input if n.label == "Importe").set_value(10.0)
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_datos["cat"]["NOMINA"])
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert not _avisos_de_registrar(at)


def test_registrar_pide_lo_que_falta_antes_de_avisar(raiz, con_datos):
    at = abrir(_pagina("registrar"))
    next(s for s in at.selectbox if s.label == "Pagado con").set_value(con_datos["debito"])
    next(n for n in at.number_input if n.label == "Importe").set_value(10_000.0)          # daría aviso…
    boton(at, "Guardar").click().run()
    assert not _avisos_de_registrar(at)                                        # …pero primero falta la subcategoría
    assert [e.value for e in at.error] == ["Elige la subcategoría."]
    next(n for n in at.number_input if n.label == "Importe").set_value(None)
    boton(at, "Guardar").click().run()
    assert [e.value for e in at.error] == ["Elige la subcategoría y escribe el importe."]


def test_repartir_con_renglones_a_medias():
    from portal.paginas.registrar import _renglones

    por_etiqueta = {"DESPENSA": "d", "LIMPIEZA": "l"}
    filas = [{"Subcategoría": "DESPENSA", "Importe": 30.0}, {"Subcategoría": None, "Importe": float("nan")},
             {"Subcategoría": "LIMPIEZA", "Importe": float("nan")}, {"Subcategoría": None, "Importe": 5.0}]
    assert _renglones(filas, por_etiqueta) == ([("d", 30.0)], 2)            # los vacíos no cuentan; a medias, dos
    assert _renglones(filas[:2], por_etiqueta) == ([("d", 30.0)], 0)


def test_transferencia_guardada(raiz, con_datos):
    at = abrir(_pagina("registrar"))
    at.segmented_control(key="registrar_tipo").set_value("transferencia").run()
    next(s for s in at.selectbox if s.label == "Hacia la cuenta").set_value(con_datos["ahorro"])
    next(s for s in at.selectbox if s.label == "Desde la cuenta").set_value(con_datos["debito"])
    next(n for n in at.number_input if n.label == "Importe").set_value(100.0)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("Transferencia de $100.00 guardada" in t.value for t in at.toast)


def test_registrar_a_meses_sin_intereses(raiz, con_datos):
    from motor import tarjetas as tdc

    at = abrir(_pagina("registrar"))
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_datos["cat"]["CELULARES Y TABLETS"])
    next(s for s in at.selectbox if s.label == "Pagado con").set_value(con_datos["tdc"])
    next(n for n in at.number_input if n.label == "Importe").set_value(1200.0)
    next(n for n in at.number_input if n.label == "Meses sin intereses").set_value(6)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    (compra,) = tdc.compras_a_msi(sesion_en(raiz).libro, con_datos["tdc"])
    assert (compra.meses, compra.mensualidad) == (6, 200)


def test_historial_ofrece_repetir_el_movimiento(raiz, con_datos):
    """Al elegir un movimiento aparece la pestaña Repetir (la acción se prueba en tests/test_analisis.py)."""
    at = abrir(_pagina("historial"))
    at.session_state["historial_tabla"] = {"selection": {"rows": [0], "columns": []}}
    at.run()
    sin_errores(at)
    assert boton(at, "Repetir este movimiento")
    assert any(d.label == "Fecha del nuevo" for d in at.date_input)


def test_historial_pasar_un_gasto_a_la_cuenta_en_dolares(raiz, con_datos):
    from motor import divisas

    s = sesion_en(raiz)
    with s.cambio() as lib:
        divisas.guardar_tipo(lib, "USD", date(lib.hoy().year, 1, 1), 16)
        dolares = cuentas.crear(lib, "Dólares Ficticios", "ahorro", fecha_creacion=date(lib.hoy().year, 1, 1),
                                moneda="USD").id
    at = abrir(_pagina("historial"))
    at.text_input(key="_w_historial_texto").input("Taxi").run()

    def elegido(accion=None):
        at.session_state["historial_tabla"] = {"selection": {"rows": [0], "columns": []}}
        (accion() if accion else at).run()
        sin_errores(at)

    elegido()
    next(x for x in at.selectbox if x.label == "Cuenta").set_value(dolares)
    elegido(boton(at, "Guardar cambios").click)
    (taxi,) = [op for op in sesion_en(raiz).libro.operaciones(cuenta_id=dolares)]
    assert [(p.importe, p.original) for p in taxi.partidas_de_cuenta()] == [(-80_00, -5_00)]   # $80 = US$5


def test_historial_no_repite_en_una_cuenta_eliminada(raiz, con_datos):
    with sesion_en(raiz).cambio() as lib:
        cuentas.archivar(lib, con_datos["ahorro"])
    at = abrir(_pagina("historial"))
    at.text_input(key="_w_historial_texto").input("Al ahorro").run()
    at.session_state["historial_tabla"] = {"selection": {"rows": [0], "columns": []}}
    at.run()
    sin_errores(at)
    assert any("«Ahorro Ficticio» está eliminada" in i.value for i in at.info)
    assert boton(at, "Repetir este movimiento").disabled


def test_historial_borrar_un_aporte_lo_quita_de_la_meta(raiz, con_datos):
    from motor import metas

    s = sesion_en(raiz)
    with s.cambio() as lib:
        meta = metas.crear(lib, "Viaje", 5_000, cuenta_id=con_datos["ahorro"])
        aporte = metas.aportar(lib, meta.id, 1_000, desde=con_datos["debito"]).aportes[-1].operacion_id
    at = abrir(_pagina("historial"))
    at.text_input(key="_w_historial_texto").input("Aporte a la meta").run()

    def con_el_aporte_elegido(accion=None):
        at.session_state["historial_tabla"] = {"selection": {"rows": [0], "columns": []}}
        (accion() if accion else at).run()
        sin_errores(at)

    con_el_aporte_elegido()
    assert any("Es parte de tu meta **Viaje**" in c.value for c in at.caption)
    con_el_aporte_elegido(at.checkbox(key=f"confirmar_{aporte}").check)
    con_el_aporte_elegido(boton(at, "Eliminar movimiento").click)
    assert metas.ahorrado(sesion_en(raiz).libro.meta(meta.id)) == 0


def test_apariencia_tema_oscuro_e_icono(raiz, con_datos):
    at = abrir(_pagina("configuracion"))
    at.radio(key="configuracion_tema").set_value("oscuro").run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.tema == "oscuro"
    assert any("invert" in str(h.proto) for h in at.get("html"))
    next(b for b in at.button if b.key == "configuracion_icono_acento").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.icono == "acento"


def test_el_icono_violeta_se_llama_asi(raiz, con_datos):
    at = abrir(_pagina("configuracion"))
    etiquetas = [b.label for b in at.button if b.key and b.key.startswith("configuracion_icono_")]
    assert "Usar violeta" in etiquetas and not any("acento" in e.lower() for e in etiquetas)


def test_eliminar_tarjeta_guarda_su_historial(raiz, con_datos):
    at = abrir(_pagina("cuentas"))
    sin_errores(at)
    next(b for b in at.button if b.key == f"eliminar_{con_datos['tdc']}").click().run()     # abre su ventana
    clave = f"dialogo_eliminar_{con_datos['tdc']}"
    at.checkbox(key=f"{clave}_confirmar").check().run()
    next(b for b in at.button if b.key == f"{clave}_eliminar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert not lib.cuenta(con_datos["tdc"]).activa
    assert not any(b.key == f"{clave}_eliminar" for b in at.button)            # la ventana se cerró
    assert any(op for op in lib.operaciones() if any(p.cuenta_id == con_datos["tdc"] for p in op.partidas))
    assert not any(b.key == f"ver_{con_datos['tdc']}" for b in at.button)       # ya no sale en la lista

    at.toggle(key="cuentas_mostrar_archivadas").set_value(True).run()
    next(b for b in at.button if b.key == f"restaurar_{con_datos['tdc']}").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.cuenta(con_datos["tdc"]).activa


def test_administrar_cuenta_desde_su_tarjeta(raiz, con_datos):
    at = abrir(_pagina("cuentas"))
    assert not any(s.value == "Administrar una cuenta" for s in at.subheader)    # ya no hay que bajar a elegirla
    next(b for b in at.button if b.key == f"administrar_{con_datos['debito']}").click().run()
    sin_errores(at)
    assert [t.label for t in at.tabs] == ["Editar", "Actualizar saldo", "Saldo inicial"]
    next(t for t in at.text_input if t.label == "Nombre" and t.value == "Débito Ficticio").set_value(
        "Débito Renombrada")
    next(b for b in at.button if b.label == "Guardar cambios").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.cuenta(con_datos["debito"]).nombre == "Débito Renombrada"
    assert not at.tabs                                                          # se cerró al guardar

    next(b for b in at.button if b.key == f"administrar_{con_datos['ahorro']}").click().run()
    next(n for n in at.number_input if n.label == "Saldo que dice tu banco").set_value(12_345.0)
    next(r for r in at.radio if r.label == "¿Qué explica la diferencia?").set_value(
        "Ajuste (no es ingreso ni gasto)")
    next(b for b in at.button if b.label == "Actualizar saldo").click().run()
    sin_errores(at)
    from motor import cuentas as motor_cuentas
    assert motor_cuentas.saldo(sesion_en(raiz).libro, con_datos["ahorro"]) == 12_345
    assert not at.tabs


def test_cuenta_eliminada_se_ve_sin_agregar_movimientos(raiz, con_datos):
    s = sesion_en(raiz)
    with s.cambio() as lib:
        cuentas.eliminar_cuenta(lib, con_datos["ahorro"])
    at = abrir(_pagina("cuentas"))
    at.toggle(key="cuentas_mostrar_archivadas").set_value(True).run()
    next(b for b in at.button if b.key == f"ver_{con_datos['ahorro']}").click().run()
    sin_errores(at)
    assert at.title[0].value == "Ahorro Ficticio"
    assert not any(b.label == "Agregar movimiento" for b in at.button)


def test_cargo_temporal_se_registra_y_se_devuelve(raiz, con_datos):
    from motor import reportes, temporales

    at = abrir(_pagina("registrar"))
    at.toggle(key="registrar_temporal").set_value(True).run()
    sin_errores(at)
    assert not any(s.label == "Subcategoría" for s in at.selectbox)
    next(s for s in at.selectbox if s.label == "¿Dónde te lo cobraron?").set_value(con_datos["tdc"])
    next(n for n in at.number_input if n.label == "Importe").set_value(1.0)
    next(t for t in at.text_input if t.label == "Descripción").input("Verificación ficticia")
    boton(at, "Guardar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (cargo,) = temporales.pendientes(lib)
    assert reportes.resumen(lib, *reportes.rango_periodo(lib, "mes_actual")).gastos == 380

    at.switch_page(_pagina("inicio")).run()
    sin_errores(at)
    assert any(s.value == "Por recuperar" for s in at.subheader)
    next(b for b in at.button if b.key == f"devuelto_{cargo.operacion_id}").click().run()
    sin_errores(at)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert temporales.pendientes(sesion_en(raiz).libro) == []


def test_cargo_temporal_vencido_avisa_y_se_pasa_a_gasto(raiz, con_datos):
    from datetime import timedelta

    from motor import temporales

    s = sesion_en(raiz)
    with s.cambio() as lib:
        cargo = temporales.registrar(lib, lib.hoy() - timedelta(days=60), con_datos["debito"], 50, "Depósito ficticio")
    at = abrir(_pagina("inicio"))
    assert any("Conviene reclamarlo" in w.value for w in at.warning)
    next(b for b in at.button if b.key == f"no_devuelto_{cargo.id}").click().run()
    boton(at, "Pasar a gasto").click().run()
    sin_errores(at)
    assert temporales.pendientes(sesion_en(raiz).libro) == []


def test_clasificaciones_como_cajas_con_sus_subcategorias(raiz, con_datos):
    s = sesion_en(raiz)
    grupo = {g.nombre: g.id for g in s.libro.grupos()}
    snacks = next(c.id for c in s.libro.categorias() if c.nombre == "SNACKS Y ANTOJOS")
    at = abrir(_pagina("categorias"))
    en_pestana(at, "Clasificaciones")
    sin_errores(at)

    def caja(nombre):                       # la clave lleva una versión que cambia tras cada ajuste
        return next(m for m in at.multiselect if m.key.startswith(f"clasif_{grupo[nombre]}_"))

    assert snacks in caja("Antojos").value

    # Ponerla en Disfrute sin quitarla de Antojos: no se deja y se explica.
    caja("Disfrute").select(snacks).run()
    assert any("ya está en «Antojos»" in e.value for e in at.error)
    assert sesion_en(raiz).libro.categoria(snacks).grupo_id == grupo["Antojos"]

    # Quitarla de Antojos y luego agregarla en Disfrute sí.
    caja("Antojos").unselect(snacks).run()
    assert sesion_en(raiz).libro.categoria(snacks).grupo_id is None
    caja("Disfrute").select(snacks).run()
    sin_errores(at)
    assert sesion_en(raiz).libro.categoria(snacks).grupo_id == grupo["Disfrute"]


def test_rubros_contables_como_cajas_en_categorias(raiz, con_datos):
    from motor import rubros_contables as rc
    from motor.modelo import RC_FINANCIEROS, RC_VIDA

    s = sesion_en(raiz)
    alimentos = next(c.id for c in s.libro.categorias() if c.nombre == "ALIMENTOS")
    at = abrir(_pagina("categorias"))
    en_pestana(at, "Contabilidad")
    sin_errores(at)

    def caja(rubro_id):                     # la clave lleva una versión que cambia tras cada ajuste
        return next(m for m in at.multiselect if m.key.startswith(f"rc_{rubro_id}_"))

    assert alimentos in caja(RC_VIDA).value and alimentos not in caja(RC_FINANCIEROS).value
    # Agregarla en otro rubro la mueve (sale de donde estaba).
    caja(RC_FINANCIEROS).select(alimentos).run()
    sin_errores(at)
    assert rc.de(sesion_en(raiz).libro, alimentos).id == RC_FINANCIEROS
    assert alimentos in caja(RC_FINANCIEROS).value and alimentos not in caja(RC_VIDA).value
    # Con la ✕ regresa a donde la acomoda TALLY.
    caja(RC_FINANCIEROS).unselect(alimentos).run()
    assert sesion_en(raiz).libro.categoria(alimentos).rubro_contable_id is None
    assert alimentos in caja(RC_VIDA).value
    # Quitar una que TALLY ya pone ahí: se queda y se explica.
    caja(RC_VIDA).unselect(alimentos).run()
    assert any("se queda aquí" in i.value for i in at.info) and alimentos in caja(RC_VIDA).value

    # Un rubro propio, de gasto.
    next(t for t in at.text_input if t.label == "Nombre" and t.placeholder.startswith("Ej. Gastos del negocio")) \
        .input("Vivienda ficticia")
    boton(at, "Agregar rubro").click().run()
    sin_errores(at)
    (vivienda,) = sesion_en(raiz).libro.rubros_contables_propios()
    assert vivienda.nombre == "Vivienda ficticia" and vivienda.clase.value == "gasto"
    caja(vivienda.id).select(alimentos).run()
    assert rc.de(sesion_en(raiz).libro, alimentos).id == vivienda.id

    # En Contabilidad técnica, el Estado de Resultados ya va por rubro.
    at.switch_page(_pagina("contabilidad")).run()
    en_pestana(at, "Resultados", "contabilidad")
    sin_errores(at)
    conceptos = [c.strip() for c in at.dataframe[0].value["Concepto"]]
    assert "Vivienda ficticia" in conceptos and "Ingresos por tu trabajo" in conceptos
    en_pestana(at, "Balanza de comprobación", "contabilidad")
    assert "Rubro" in at.dataframe[0].value.columns                     # la Balanza dice dónde cae cada renglón


def test_los_rubros_de_tally_se_editan_en_categorias(raiz, con_datos):
    from motor import categorias
    from motor import rubros_contables as rc
    from motor.modelo import RC_FINANCIEROS, RC_IMPUESTOS, RC_VIDA

    at = abrir(_pagina("categorias"))
    en_pestana(at, "Contabilidad")
    sin_errores(at)
    # Todos tienen su botón Editar, como en Clasificaciones (también los de TALLY).
    assert all(any(b.key == f"rc_renombrar_{r.id}" for b in at.button) for r in rc.todos(sesion_en(raiz).libro))
    assert not any(b.key == f"rc_borrar_{RC_VIDA}" for b in at.button)          # Gastos de vida no se borra
    at.text_input(key=f"rc_nombre_{RC_IMPUESTOS}").input("Pagos al SAT").run()
    next(b for b in at.button if b.key == f"rc_renombrar_{RC_IMPUESTOS}").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.rubro_contable(RC_IMPUESTOS).nombre == "Pagos al SAT"

    next(b for b in at.button if b.key == f"rc_borrar_{RC_IMPUESTOS}").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert [r.id for r in rc.borrados(lib)] == [RC_IMPUESTOS]
    assert not any(m.key.startswith(f"rc_{RC_IMPUESTOS}_") for m in at.multiselect)
    # Las cajas se arman de nuevo: IMPUESTOS (de FINANZAS) aparece en Gastos financieros y PREDIAL en Gastos de vida.
    cajas = {r: next(m for m in at.multiselect if m.key.startswith(f"rc_{r}_")).value for r in (RC_FINANCIEROS, RC_VIDA)}
    assert categorias.buscar(lib, "IMPUESTOS").id in cajas[RC_FINANCIEROS]
    assert categorias.buscar(lib, "PREDIAL").id in cajas[RC_VIDA]
    next(b for b in at.button if b.key == f"rc_recuperar_{RC_IMPUESTOS}").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert rc.borrados(lib) == [] and lib.rubro_contable(RC_IMPUESTOS).nombre == "Impuestos"
    assert not any(b.key.startswith("rc_recuperar_") for b in at.button if b.key)


def test_rubro_contable_al_crear_y_editar_una_subcategoria(raiz, con_datos):
    from motor import rubros_contables as rc

    at = abrir(_pagina("categorias"))
    abrir_desplegable(at, "cat_nueva_sub_gasto")
    finanzas = next(r.id for r in sesion_en(raiz).libro.rubros() if r.nombre == "FINANZAS")
    at.selectbox[0].set_value(finanzas)                                   # «Dentro de la categoría» (Gastos)
    next(t for t in at.text_input if t.label == "Nombre de la subcategoría").input("Cargo por pago tardío")
    boton(at, "Agregar subcategoría").click().run()
    sin_errores(at)
    assert any("«Gastos financieros»" in t.value for t in at.toast)        # por su categoría
    nueva = next(c for c in sesion_en(raiz).libro.categorias() if c.nombre == "CARGO POR PAGO TARDIO")

    at.text_input(key="buscar_gasto").input("pago tardío").run()
    next(b for b in at.button if b.key == f"administrar_sub_{nueva.id}").click().run()
    contable = next(x for x in at.selectbox if x.label == "Rubro contable")
    assert contable.value == "rc-financieros"
    contable.set_value("rc-impuestos")
    boton(at, "Guardar cambios").click().run()
    sin_errores(at)
    assert rc.de(sesion_en(raiz).libro, nueva.id).id == "rc-impuestos"


def test_titulos_en_una_cuenta_de_inversion(raiz, monkeypatch):
    import json

    from motor import cotizaciones, portafolio

    s = sesion_en(raiz)
    with s.cambio() as lib:
        perfil.configurar(lib, "Usuario Ficticio")
        inv = cuentas.crear(lib, "Inversión Ficticia", "inversion", saldo_inicial=1000, fecha_creacion=date(2026, 1, 1)).id
        portafolio.registrar_compra(lib, inv, date(2026, 7, 2), "FICT.MX", 10, 100)
        portafolio.registrar_plazo(lib, inv, "Cetes ficticios", date(2026, 7, 1), 500, 10, 28)
    enviados = []

    def falso(simbolo):
        enviados.append(simbolo)
        return json.dumps({"chart": {"result": [{"meta": {"currency": "MXN", "regularMarketPrice": 112.5}}]}})

    monkeypatch.setattr(cotizaciones, "enviar", falso)
    at = abrir(_pagina("cuentas"))
    next(b for b in at.button if b.key == f"ver_{inv}").click().run()
    sin_errores(at)
    assert any(h.value == "Tus títulos e inversiones a plazo" for h in at.subheader)
    next(b for b in at.button if b.key == f"consultar_{inv}").click().run()
    sin_errores(at)
    assert enviados == ["FICT.MX"]                                       # solo el símbolo
    assert not any(b.key == f"registrar_rendimiento_{inv}" for b in at.button)   # primero, el valor oficial
    at.number_input(key=f"oficial_valor_{inv}").set_value(1123.45)
    next(b for b in at.button if b.label == "Revisar diferencia").click().run()
    sin_errores(at)
    assert any("se registra un rendimiento de **+" in i.value for i in at.info)
    next(b for b in at.button if b.key == f"registrar_rendimiento_{inv}").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert cuentas.saldo(lib, inv) == Decimal("1123.45")                # igual que la app oficial, al centavo
    assert lib.cuenta(inv).plusvalia_registrada == 12345


def test_precios_automaticos_solo_si_el_usuario_los_activa(raiz, monkeypatch):
    import json

    from motor import cotizaciones, portafolio

    s = sesion_en(raiz)
    with s.cambio() as lib:
        perfil.configurar(lib, "Usuario Ficticio")
        inv = cuentas.crear(lib, "Inversión Ficticia", "inversion", saldo_inicial=1000, fecha_creacion=date(2026, 1, 1)).id
        portafolio.registrar_compra(lib, inv, date(2026, 7, 2), "FICT.MX", 10, 100)
    enviados = []

    def falso(simbolo):
        enviados.append(simbolo)
        return json.dumps({"chart": {"result": [{"meta": {"currency": "MXN", "regularMarketPrice": 101}}]}})

    monkeypatch.setattr(cotizaciones, "enviar", falso)
    at = abrir(_pagina("cuentas"))
    next(b for b in at.button if b.key == f"ver_{inv}").click().run()
    sin_errores(at)
    assert enviados == []                                    # apagado por omisión: no sale nada al abrir

    at.toggle(key=f"auto_precios_{inv}").set_value(True).run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.actualizar_precios
    assert enviados == ["FICT.MX"]                           # una consulta, solo el símbolo
    at.run()
    assert enviados == ["FICT.MX"]                           # no vuelve a consultar en la misma visita
    assert any("Última actualización" in c.value for c in at.caption)
    assert cotizaciones.ultimos()[0]["FICT.MX"].valor == 101   # guardado en la PC para usarlo sin internet


def test_graficas_dicen_que_hay_dentro_de_otros(raiz, con_datos):
    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    nombres = ["RENTA", "LUZ", "GASOLINA", "DENTISTA", "CINE", "ROPA", "IMPUESTOS", "VUELOS", "VETERINARIO", "REGALOS"]
    with s.cambio() as lib:
        cat = {c.nombre: c.id for c in lib.categorias()}
        for i, nombre in enumerate(nombres):
            movimientos.registrar_gasto(lib, hoy, con_datos["debito"], cat[nombre], 10 + i, f"Ficticio {nombre}")
    at = abrir(_pagina("graficas"))
    sin_errores(at)
    importes = at.dataframe[0].value
    assert "dentro de OTROS" in set(importes["En la gráfica"])
    at.selectbox(key="grafica_detalle").set_value("OTROS").run()
    sin_errores(at)
    assert any(m.value.startswith("#### Detalle de OTROS") for m in at.markdown)
    por_categoria, movimientos_tabla = at.dataframe[1].value, at.dataframe[2].value
    assert set(por_categoria["Categoría"]) == {n for n in importes["Categoría"]
                                                if importes.set_index("Categoría").loc[n, "En la gráfica"] ==
                                                "dentro de OTROS"}
    assert len(movimientos_tabla) >= len(por_categoria)
    at.selectbox(key="grafica_detalle").set_value("HOGAR").run()
    assert "Subcategoría" in at.dataframe[1].value.columns                      # una categoría se abre en subcategorías


def test_inversiones_rendimiento_en_el_tiempo(raiz, monkeypatch):
    import json
    from datetime import datetime, timezone

    from motor import cotizaciones, portafolio

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    inicio = date(hoy.year - 1, hoy.month, 1)
    with s.cambio() as lib:
        perfil.configurar(lib, "Usuario Ficticio")
        gbm = cuentas.crear(lib, "Casa de Bolsa Ficticia", "inversion", saldo_inicial=5000, fecha_creacion=inicio).id
        cetes = cuentas.crear(lib, "Cetes Ficticios", "inversion", saldo_inicial=2000, fecha_creacion=inicio).id
        portafolio.registrar_compra(lib, gbm, inicio, "FICTA", 10, 100)
        portafolio.registrar_compra(lib, gbm, inicio, "FICTB", 5, 10, moneda="USD", tipo_cambio=20)
        portafolio.registrar_plazo(lib, cetes, "Cetes 28 días", inicio, 1000, 10, 28)
        portafolio.ajustar_a_valor_oficial(lib, gbm, 5100, hoy)
    enviados = []

    def falso(simbolo, rango):
        enviados.append((simbolo, rango))
        tiempo = int(datetime(hoy.year, hoy.month, hoy.day, 15, tzinfo=timezone.utc).timestamp())
        precio, moneda = {"FICTA": (120, "MXN"), "FICTB": (11, "USD"), "USDMXN=X": (19, "MXN")}[simbolo]
        return json.dumps({"chart": {"result": [{"meta": {"currency": moneda, "gmtoffset": 0}, "timestamp": [tiempo],
                                                 "indicators": {"quote": [{"close": [precio]}]}}]}})

    monkeypatch.setattr(cotizaciones, "enviar_historial", falso)
    at = abrir(_pagina("inversiones"))
    sin_errores(at)
    assert enviados == []                                    # nada sale a internet sin pedirlo
    assert any(m.label == "Ganancia del periodo" for m in at.metric)
    assert any("Sin historial de precios todavía" in c.value for c in at.caption)

    next(b for b in at.button if b.key == "inv_actualizar").click().run()
    sin_errores(at)
    assert sorted(s for s, _ in enviados) == ["FICTA", "FICTB", "USDMXN=X"]   # solo símbolos y periodo
    assert {r for _, r in enviados} <= {"1y", "2y"}                    # periodo estándar, no la fecha exacta
    detalle = at.dataframe[0].value
    assert list(detalle["Título o inversión"]) == ["FICTA", "FICTB", "Cetes 28 días (a plazo)"]
    assert list(detalle["Valor al final"])[:2] == ["$1,200.00", "$1,045.00"]          # 10 × 120; 5 × 11 × 19
    at.toggle(key="inv_separar").set_value(True).run()                # una línea por título
    sin_errores(at)

    at.multiselect(key="inv_instrumentos").set_value(["FICTB"]).run()
    sin_errores(at)
    assert list(at.dataframe[0].value["Título o inversión"]) == ["FICTB"]
    at.multiselect(key="inv_cuentas").set_value([cetes]).run()      # FICTB ya no está en esa cuenta: se quita
    sin_errores(at)
    assert list(at.dataframe[0].value["Título o inversión"]) == ["Cetes 28 días (a plazo)"]
    at.selectbox(key="inv_periodo").set_value("todo").run()
    sin_errores(at)

    at.radio(key="inv_vista").set_value("oficial").run()
    at.multiselect(key="inv_cuentas").set_value([]).run()
    sin_errores(at)
    por_cuenta = at.dataframe[0].value
    assert list(por_cuenta["Cuenta"]) == ["Casa de Bolsa Ficticia", "Cetes Ficticios"]
    assert list(por_cuenta["Ganancia"])[0] == "$100.00"                 # el ajuste al valor oficial


def test_inversiones_sin_cuentas_de_inversion(con_datos):
    at = abrir(_pagina("inversiones"))
    sin_errores(at)
    assert any("Aún no tienes cuentas de inversión" in i.value for i in at.info)


def seleccionar(at: AppTest, clave: str, fila: int) -> AppTest:
    """Simula el clic en un renglón de una tabla."""
    at.session_state[clave] = {"selection": {"rows": [fila], "columns": [], "cells": []}}
    return at.run()


def test_contabilidad_tecnica(raiz, con_datos):
    at = abrir(_pagina("contabilidad"))
    sin_errores(at)
    assert [t.label for t in at.tabs] == ["Situación financiera", "Resultados", "Flujo de efectivo",
                                          "Balanza de comprobación", "Bienes"]
    assert any("Activo = Pasivo + Patrimonio" in s.value for s in at.success)
    assert not any("Sumas iguales" in s.value for s in at.success)     # solo se arma la pestaña que está a la vista
    assert any(m.label == "Lo que vales (Patrimonio)" for m in at.metric)
    situacion = at.dataframe[0].value
    fila = list(situacion["Concepto"]).index("\u2003\u2003Débito Ficticio")
    seleccionar(at, "conta_sel_situacion", fila)
    sin_errores(at)
    assert any(m.value == "#### Detalle de Débito Ficticio" for m in at.markdown)
    for pestana in ("Resultados", "Flujo de efectivo", "Bienes", "Balanza de comprobación"):
        en_pestana(at, pestana, "contabilidad")
        sin_errores(at)
    assert any("Sumas iguales" in s.value for s in at.success)
    balanza = next(d.value for d in at.dataframe if "Cuenta" in d.value.columns and "Debe" in d.value.columns)
    assert balanza["Cuenta"].iloc[-1] == "SUMAS IGUALES"
    assert balanza["Debe"].iloc[-1] == balanza["Haber"].iloc[-1]
    seleccionar(at, "conta_sel_balanza", list(balanza["Cuenta"]).index("Débito Ficticio"))
    sin_errores(at)
    assert any(set(d.value.columns) >= {"Debe", "Haber", "Contrapartida"} for d in at.dataframe)
    at.toggle(key="conta_subcuentas").set_value(True).run()
    en_pestana(at, "Resultados", "contabilidad")
    at.toggle(key="conta_resultados_sub").set_value(True).run()
    sin_errores(at)
    en_pestana(at, "Balanza de comprobación", "contabilidad")
    for periodo in ("anio_pasado", "mes", "mes_pasado", "12m"):
        at.selectbox(key="conta_periodo").set_value(periodo).run()
        sin_errores(at)
    def columnas_balanza():
        return next(d.value for d in at.dataframe if "Debe" in d.value.columns).columns

    at.selectbox(key="conta_comparar").set_value("anterior").run()
    assert {"Saldo final (anterior)", "Diferencia vs. anterior", "Cambio en el periodo"} <= set(columnas_balanza())
    at.selectbox(key="conta_comparar").set_value("no").run()
    sin_errores(at)
    assert "Saldo final (anterior)" not in columnas_balanza()          # «No comparar» ya no compara
    at.selectbox(key="conta_periodo").set_value("rango").run()
    sin_errores(at)


def test_bienes_desde_contabilidad_tecnica(raiz, con_datos):
    at = abrir(_pagina("contabilidad"))
    en_pestana(at, "Bienes", "contabilidad")
    at.selectbox(key="bien_nuevo_clase").set_value("auto").run()
    formulario = [t for t in at.text_input if t.label == "Nombre"][0]
    formulario.set_value("Auto Ficticio")
    [n for n in at.number_input if n.label == "Lo que vale hoy"][0].set_value(200_000)
    boton(at, "Agregar bien").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (bien,) = lib.bienes()
    assert lib.cuenta(bien.cuenta_id).nombre == "Auto Ficticio" and bien.tasa_anual == 15
    assert any(m.label == "Tus bienes valen hoy" for m in at.metric)
    [n for n in at.number_input if n.label == "Valor según el avalúo"][0].set_value(210_000)
    boton(at, "Guardar avalúo").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.bien(bien.cuenta_id).avaluos[0].valor == 21_000_000
    en_pestana(at, "Situación financiera", "contabilidad")                  # con el bien, todo sigue cuadrando
    assert any(s.value.startswith("Cuadra") for s in at.success)


def test_convertir_un_gasto_en_un_bien_desde_el_historial(raiz, con_datos):
    from motor import movimientos as mov

    s = sesion_en(raiz)
    with s.cambio() as lib:
        gasto = mov.registrar_gasto(lib, lib.hoy(), con_datos["debito"], con_datos["cat"]["ALIMENTOS"], 999,
                                    "Laptop ficticia")
    at = abrir(_pagina("historial"))
    tabla = at.dataframe[0].value
    seleccionar(at, "historial_tabla", list(tabla["Descripción"]).index("Laptop ficticia"))
    sin_errores(at)
    assert "Convertir en un bien" in [t.label for t in at.tabs]
    fila = list(tabla["Descripción"]).index("Laptop ficticia")
    at.selectbox(key=f"bien_clase_{gasto.id}").set_value("computadora")
    next(b for b in at.button if b.key == f"convertir_bien_{gasto.id}").click()
    seleccionar(at, "historial_tabla", fila)                  # la tabla conserva el renglón elegido
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert lib.operacion(gasto.id).tipo.value == "transferencia" and len(lib.bienes()) == 1


def test_acreedor_diverso_desde_el_portal(raiz, con_datos):
    at = abrir(_pagina("deudas"))
    abrir_desplegable(at, "deudas_tercero")
    next(s for s in at.selectbox if s.label == "¿Cada cuándo pagarás?").set_value("personalizado").run()
    next(t for t in at.text_input if t.label == "Concepto").set_value("Compra compartida")
    next(t for t in at.text_input if t.label == "¿Quién pagó?").set_value("Persona de prueba")
    next(s for s in at.selectbox if s.label == "Subcategoría del gasto").set_value(con_datos["cat"]["ALIMENTOS"])
    for etiqueta, valor in [("Importe que te toca devolver", 1200), ("Importe de cada abono", 500),
                            ("Días entre abonos", 10)]:
        next(n for n in at.number_input if n.label == etiqueta).set_value(valor)
    boton(at, "Registrar gasto y deuda").click().run()
    sin_errores(at)
    assert not any(s.label == "Subcategoría de los cargos" for s in at.selectbox)
    next(s for s in at.selectbox if s.label == "Con qué cuenta pagaste").set_value(con_datos["debito"])
    boton(at, "Registrar abono").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (p,) = lib.prestamos()
    assert p.intervalo_dias == 10 and cuentas.saldo(lib, p.id) == -700
    abrir_desplegable(at, f"administrar_acuerdo_{p.id}")
    next(t for t in at.text_input if t.label == "Nombre del adeudo").set_value("Compra actualizada")
    next(t for t in at.text_input if t.label == "Nombre del acreedor").set_value("Acreedor actualizado")
    next(s for s in at.selectbox if s.label == "Frecuencia del acuerdo").set_value("mensual")
    next(n for n in at.number_input if n.label == "Cuota acordada").set_value(300)
    boton(at, "Guardar cambios del acuerdo").click().run()
    sin_errores(at)
    actualizado = sesion_en(raiz).libro
    assert actualizado.cuenta(p.id).nombre == "Compra actualizada"
    assert actualizado.cuenta(p.id).institucion == "Acreedor actualizado"
    assert actualizado.prestamo(p.id).frecuencia_abono == "mensual"
    assert actualizado.prestamo(p.id).cuota_abono == 30000
    assert cuentas.saldo(actualizado, p.id) == -700
    assert actualizado.operaciones() == lib.operaciones()


def test_deudas_tarjetas_y_prestamos(raiz, con_datos):
    from motor import categorias, prestamos

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    with s.cambio() as lib:
        cuentas.editar(lib, con_datos["tdc"], tasa_anual=60, cat=80)
        categorias.editar(lib, con_datos["cat"]["NOMINA"], principal=True)
        perfil.ajustar(lib, ingreso_esperado=20_000)
    at = abrir(_pagina("deudas"))
    sin_errores(at)
    assert any(m.label == "Parte de tu ingreso" for m in at.metric)
    assert any(m.label == "Pago mínimo estimado" for m in at.metric)
    # Agregar un préstamo desde el formulario.
    [t for t in at.text_input if t.label == "Nombre"][0].set_value("Préstamo Ficticio")
    [n for n in at.number_input if n.label == "Monto que solicitaste"][0].set_value(30_000)
    [n for n in at.number_input if n.label == "Tasa de interés anual (%)"][-1].set_value(24)   # la de la tarjeta va antes
    boton(at, "Agregar préstamo").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (p,) = lib.prestamos()
    assert cuentas.saldo(lib, p.cuenta_id) == -30_000 and p.plazo_meses == 12
    assert any(m.label == "Debes hoy" and m.value == "$30,000.00" for m in at.metric)
    boton(at, "Registrar pago").click().run()                 # con el pago mensual e intereses sugeridos
    sin_errores(at)
    assert -30_000 < cuentas.saldo(sesion_en(raiz).libro, p.cuenta_id) < -27_000
    assert any(t.label == "Simulador" for t in at.tabs)
    assert prestamos.estado(sesion_en(raiz).libro, p.cuenta_id, hoy).pagado > 0


@pytest.mark.usefixtures("fecha_de_proyeccion")
def test_presupuestos_sugeridos_y_proyeccion(raiz, con_datos):
    at = abrir(_pagina("presupuestos"))
    sin_errores(at)
    assert [t.label for t in at.tabs][:2] == ["¿Cuánto puedes gastar?", "Proyección del mes"]
    assert any(m.label == "Gasto proyectado al cierre" for m in at.metric)


def test_ingresos_quincenas_distintas_y_registrar_la_nomina(raiz, con_datos):
    at = abrir(_pagina("ingresos"))
    sin_errores(at)
    assert [t.label for t in at.tabs][:2] == ["📆 ¿Cuánto te tiene que durar?", "💼 Tu ingreso principal"]
    en_pestana(at, "💼 Tu ingreso principal", "ingresos")
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_datos["cat"]["NOMINA"])
    next(n for n in at.number_input if n.label == "1.ª quincena (la del 15)").set_value(5000.73)
    next(n for n in at.number_input if n.label == "2.ª quincena (la de fin de mes)").set_value(5000.56)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (r,) = lib.recurrentes()
    assert (r.monto, r.monto_2, r.frecuencia, r.fin_de_semana) == (500073, 500056, "quincenal", "antes")
    assert lib.categoria(con_datos["cat"]["NOMINA"]).principal
    en_pestana(at, "📆 ¿Cuánto te tiene que durar?", "ingresos")
    assert any(m.label == "Te pagan" for m in at.metric)
    en_pestana(at, "🎯 Tu ingreso al mes", "ingresos")
    assert any(m.label == "Ingreso esperado al mes" for m in at.metric)

    at.switch_page(_pagina("registrar")).run()
    at.segmented_control(key="registrar_tipo").set_value("ingreso").run()
    sin_errores(at)
    assert next(s for s in at.selectbox if s.label == "¿Es uno de tus ingresos fijos?").value == r.id
    at.date_input(key="registrar_fecha_fijo").set_value(date(2026, 3, 31)).run()
    assert next(n for n in at.number_input if n.label == "Importe").value == 5000.56
    assert any("2.ª quincena" in c.value for c in at.caption)
    at.date_input(key="registrar_fecha_fijo").set_value(date(2026, 3, 13)).run()
    assert next(n for n in at.number_input if n.label == "Importe").value == 5000.73
    next(n for n in at.number_input if n.label == "Importe").set_value(5000.74)     # este pago fue distinto
    boton(at, "Guardar").click().run()
    sin_errores(at)
    (op,) = sesion_en(raiz).libro.operaciones(date(2026, 3, 13), date(2026, 3, 13))
    assert op.descripcion == "NOMINA" and sum(p.importe for p in op.partidas if p.cuenta_id) == 500074


def test_ingresos_con_un_ingreso_fijo_cuya_subcategoria_se_borro(raiz, con_datos):
    from motor import categorias, ingresos

    s = sesion_en(raiz)
    with s.cambio() as lib:
        renta = categorias.crear(lib, "Renta ficticia", categorias.buscar_rubro(lib, "Inversiones y rentas").id).id
        ingresos.guardar(lib, "Renta del depa", renta, 4_000, con_datos["debito"], "mensual")
        categorias.eliminar(lib, renta)
    at = abrir(_pagina("ingresos"))
    en_pestana(at, "➕ Otros ingresos fijos", "ingresos")
    sin_errores(at)
    tabla = next(d.value for d in at.dataframe if "Subcategoría" in d.value.columns)
    assert list(tabla["Subcategoría"]) == ["❓ Elige la subcategoría"]


def test_iva_en_configuracion(raiz, con_datos):
    at = abrir(_pagina("configuracion"))
    [n for n in at.number_input if n.label == "IVA / VAT (%)"][0].set_value(21)
    next(b for b in at.button if b.label == "Guardar" and "iva" in str(b.form_id)).click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.iva == 21


# ------------------------------------------------------------ contraseña


@pytest.fixture
def scrypt_rapido(monkeypatch):
    from motor import cifrado

    monkeypatch.setattr(cifrado, "SCRYPT", {"n": 2 ** 10, "r": 8, "p": 1})


def campo(at: AppTest, etiqueta: str):
    return [t for t in at.text_input if t.label == etiqueta][-1]


def _con_contrasena(raiz, contrasena="mi perro come tacos"):
    from motor import cifrado, seguridad

    kit = cifrado.nuevo_kit()
    seguridad.activar(sesion_en(raiz), contrasena, contrasena, kit, kit, carpeta_respaldos=raiz / "Respaldos")
    return kit


def test_poner_contrasena_paso_a_paso(raiz, con_datos, scrypt_rapido):
    at = abrir(_pagina("configuracion"))
    assert "Seguridad" in [t.label for t in at.tabs]
    boton(at, "Establecer una contraseña para TALLY").click().run()
    sin_errores(at)
    # Paso 1: contraseñas distintas → aviso claro; iguales → siguiente.
    campo(at, "Contraseña").input("mi perro come tacos")
    campo(at, "Escríbela otra vez").input("mi perro come churros")
    boton(at, "Siguiente").click().run()
    assert any("no son iguales" in e.value for e in at.error)
    campo(at, "Contraseña").input("mi perro come tacos")
    campo(at, "Escríbela otra vez").input("mi perro come tacos")
    campo(at, "Pista (opcional)").input("mi mascota y su comida")
    boton(at, "Siguiente").click().run()
    sin_errores(at)
    kit = at.session_state["_seg_kit"]
    assert any(c.value == kit for c in at.code)
    # Paso 2: no se puede seguir sin confirmar que se guardó el Kit.
    assert next(b for b in at.button if b.key == "seg_kit_siguiente").disabled
    at.checkbox(key="seg_kit_guardado").check().run()
    next(b for b in at.button if b.key == "seg_kit_siguiente").click().run()
    # Paso 3: una llave equivocada no avanza; la correcta (en minúsculas y sin guiones) sí.
    campo(at, "Escribe la llave de tu Kit").input(kit[:-1] + ("A" if kit[-1] != "A" else "B"))
    campo(at, "Escribe tu contraseña otra vez").input("mi perro come tacos")
    boton(at, "Comprobar").click().run()
    assert at.error
    campo(at, "Escribe la llave de tu Kit").input(kit.lower().replace("-", ""))
    campo(at, "Escribe tu contraseña otra vez").input("mi perro come tacos")
    boton(at, "Comprobar").click().run()
    sin_errores(at)
    # Paso 4: activar.
    assert sesion_en(raiz).libro.perfil.nombre == "Usuario Ficticio"
    next(b for b in at.button if b.key == "seg_activar").click().run()
    sin_errores(at)
    assert any("ya tiene contraseña" in str(t.value) for t in at.toast)
    assert b"Usuario Ficticio" not in (raiz / "Datos" / "tally.db").read_bytes()
    assert "_seg_contrasena" not in at.session_state                 # la contraseña no se queda en memoria
    assert [t.label for t in at.tabs if t.label == "Quitar la contraseña"]
    # Bloquear ahora → pide contraseña.
    next(b for b in at.button if b.key == "bloquear_ahora").click().run()
    assert at.title[0].value == "🔒 Tus datos están protegidos"
    assert not [b for b in at.button if b.label == "Bloquear ahora"]


def test_pantalla_de_entrada(raiz, con_datos, scrypt_rapido):
    _con_contrasena(raiz)
    at = abrir()
    assert at.title[0].value == "🔒 Tus datos están protegidos"
    assert not any("Usuario Ficticio" in str(m.value) for m in at.markdown)       # nada visible sin contraseña
    campo(at, "Contraseña").input("no es esta para nada")
    boton(at, "Entrar").click().run()
    assert any("no es la contraseña" in e.value for e in at.error)
    campo(at, "Contraseña").input("mi perro come tacos")
    boton(at, "Entrar").click().run()
    sin_errores(at)
    assert at.title[0].value != "🔒 Tus datos están protegidos"
    at.switch_page(_pagina("historial")).run()
    sin_errores(at)
    # Bloqueo automático: tras 10 minutos sin usar TALLY.
    from portal.componentes import candado

    candado._estado_de(str(raiz / "Datos" / "tally.db")).ultimo_uso -= 11 * 60
    at.run()
    assert at.title[0].value == "🔒 Tus datos están protegidos"


def test_bloqueo_automatico_se_elige_en_configuracion(raiz, con_datos, scrypt_rapido):
    from motor import seguridad
    from portal.componentes import candado

    def bloqueo() -> int:
        return seguridad.config(raiz / "Datos" / "tally.db").bloqueo_minutos

    _con_contrasena(raiz)
    at = abrir()
    campo(at, "Contraseña").input("mi perro come tacos")
    boton(at, "Entrar").click().run()
    at.switch_page(_pagina("configuracion")).run()
    sin_errores(at)
    assert at.toggle(key="seg_bloqueo_activo").value is True and bloqueo() == 10      # viene encendido
    assert at.selectbox(key="seg_bloqueo").options == ["5 minutos", "10 minutos", "15 minutos", "25 minutos",
                                                       "30 minutos", "45 minutos", "1 hora"]
    at.selectbox(key="seg_bloqueo").set_value(25).run()
    sin_errores(at)
    assert bloqueo() == 25
    assert any(c.value == "✅ TALLY se bloquea solo tras 25 minutos sin usarlo." for c in at.caption)
    at.switch_page(_pagina("inicio")).run()                                  # ir a otra página y volver
    at.switch_page(_pagina("configuracion")).run()
    assert at.toggle(key="seg_bloqueo_activo").value is True and at.selectbox(key="seg_bloqueo").value == 25
    at.toggle(key="seg_bloqueo_activo").set_value(False).run()
    sin_errores(at)
    assert bloqueo() == 0 and not [s for s in at.selectbox if s.key == "seg_bloqueo"]
    candado._estado_de(str(raiz / "Datos" / "tally.db")).ultimo_uso -= 3 * 60 * 60   # apagado: no se bloquea
    at.run()
    assert at.title[0].value != "🔒 Tus datos están protegidos"
    at.toggle(key="seg_bloqueo_activo").set_value(True).run()
    assert bloqueo() == 10
    at.selectbox(key="seg_bloqueo").set_value(60).run()
    assert bloqueo() == 60
    candado._estado_de(str(raiz / "Datos" / "tally.db")).ultimo_uso -= 61 * 60       # pasó la hora: pide contraseña
    at.run()
    assert at.title[0].value == "🔒 Tus datos están protegidos"
    assert any("se bloqueó solo" in i.value for i in at.info)                      # y explica por qué
    campo(at, "Contraseña").input("mi perro come tacos")
    boton(at, "Entrar").click().run()
    next(b for b in at.button if b.key == "bloquear_ahora").click().run()
    assert not any("se bloqueó solo" in i.value for i in at.info)                  # con el botón, no


def test_configuracion_abierta_en_dos_pestanas_no_regresa_el_bloqueo(raiz, con_datos, scrypt_rapido):
    from motor import seguridad

    def bloqueo() -> int:
        return seguridad.config(raiz / "Datos" / "tally.db").bloqueo_minutos

    _con_contrasena(raiz)
    pestanas = []
    for _ in range(2):
        at = abrir()
        if any(t.label == "Contraseña" for t in at.text_input):    # la segunda ya entra: comparten la sesión
            campo(at, "Contraseña").input("mi perro come tacos")
            boton(at, "Entrar").click().run()
        at.switch_page(_pagina("configuracion")).run()
        pestanas.append(at)
    vieja, nueva = pestanas
    nueva.selectbox(key="seg_bloqueo").set_value(45).run()
    assert bloqueo() == 45
    vieja.run()                                        # cualquier clic en la pestaña vieja: muestra lo vigente…
    sin_errores(vieja)
    assert vieja.selectbox(key="seg_bloqueo").value == 45 and bloqueo() == 45            # …y no lo regresa a 10
    nueva.toggle(key="seg_bloqueo_activo").set_value(False).run()
    vieja.run()
    assert vieja.toggle(key="seg_bloqueo_activo").value is False and bloqueo() == 0


def test_sin_contrasena_el_bloqueo_automatico_no_se_puede_activar(con_datos):
    at = abrir(_pagina("configuracion"))
    sin_errores(at)
    interruptor = at.toggle(key="seg_bloqueo_sin_contrasena")
    assert interruptor.disabled and interruptor.value is False
    assert not [t for t in at.toggle if t.key == "seg_bloqueo_activo"]
    assert interruptor.label == "Bloquear TALLY cuando no lo uso"
    assert any("se prende solo cuando le pones contraseña" in c.value for c in at.caption)


def test_entrar_con_varios_intentos_fallidos_pide_esperar(raiz, con_datos, scrypt_rapido):
    _con_contrasena(raiz)
    at = abrir()
    for _ in range(3):
        campo(at, "Contraseña").input("no es esta para nada")
        boton(at, "Entrar").click().run()
    assert any("Olvidaste tu contraseña" in c.value for c in at.caption)
    campo(at, "Contraseña").input("mi perro come tacos")
    boton(at, "Entrar").click().run()
    assert any("espera" in w.value for w in at.warning)                # aun con la buena, hay que esperar
    from portal.componentes import candado

    candado._estado_de(str(raiz / "Datos" / "tally.db")).intentos.acierto()


def test_olvide_mi_contrasena_con_el_kit(raiz, con_datos, scrypt_rapido):
    kit = _con_contrasena(raiz)
    at = abrir()
    campo(at, "Llave de tu Kit de emergencia").input(" " + kit.lower() + " ")
    campo(at, "Contraseña nueva").input("frase nueva y larga")
    campo(at, "Escríbela otra vez").input("frase nueva y larga")
    boton(at, "Poner mi contraseña nueva y entrar").click().run()
    sin_errores(at)
    assert at.title[0].value != "🔒 Tus datos están protegidos"
    from motor import seguridad

    assert seguridad.entrar(raiz / "Datos" / "tally.db", "frase nueva y larga")


def test_cambiar_y_quitar_la_contrasena_desde_configuracion(raiz, con_datos, scrypt_rapido):
    from motor import seguridad
    from portal.componentes import candado

    kit = _con_contrasena(raiz)
    ruta = raiz / "Datos" / "tally.db"
    candado._estado_de(str(ruta)).llave = seguridad.entrar(ruta, "mi perro come tacos")
    at = abrir(_pagina("configuracion"))
    sin_errores(at)
    campo(at, "Contraseña actual (o la llave de tu Kit)").input("mi perro come tacos")
    campo(at, "Contraseña nueva").input("frase nueva y larga")
    campo(at, "Escríbela otra vez").input("frase nueva y larga")
    boton(at, "Cambiar contraseña").click().run()
    sin_errores(at)
    assert seguridad.entrar(ruta, "frase nueva y larga")
    campo(at, "Llave de tu Kit").input(kit)
    boton(at, "Comprobar").click().run()
    assert any("Tu Kit abre tus datos" in s.value for s in at.success)
    campo(at, "Escribe tu contraseña (o la llave de tu Kit)").input("frase nueva y larga")
    boton(at, "Quitar la contraseña").click().run()
    assert any("Marca la casilla" in e.value for e in at.error)
    campo(at, "Escribe tu contraseña (o la llave de tu Kit)").input("frase nueva y larga")
    next(c for c in at.checkbox if c.label == "Sí, quiero quitar la contraseña").check()
    boton(at, "Quitar la contraseña").click().run()
    sin_errores(at)
    assert seguridad.config(ruta) is None
    assert b"Usuario Ficticio" in ruta.read_bytes() or sesion_en(raiz).libro.perfil.nombre == "Usuario Ficticio"
    at.switch_page(_pagina("historial")).run()
    sin_errores(at)


def _restaurar_app(ruta: str) -> None:
    from pathlib import Path

    from portal.componentes import respaldo

    respaldo.revisar_y_restaurar(Path(ruta), "prueba", pedir_confirmacion=False)


def test_restaurar_respaldo_con_contrasena_en_tally_nuevo(raiz, tmp_path_factory, scrypt_rapido):
    from motor import seguridad

    vieja = tmp_path_factory.mktemp("pc_vieja")
    s = Sesion(vieja / "Datos" / "tally.db")
    with s.cambio() as lib:
        perfil.configurar(lib, "Usuario Ficticio")
        cuentas.crear(lib, "Débito de la otra PC", "debito", saldo_inicial=777)
    kit = _con_contrasena(vieja)
    s = Sesion(vieja / "Datos" / "tally.db", llave=seguridad.entrar(vieja / "Datos" / "tally.db",
                                                                      "mi perro come tacos"))
    respaldo = respaldos.crear(s, vieja / "Respaldos")

    at = AppTest.from_function(_restaurar_app, args=(str(respaldo),), default_timeout=30)
    at.run()
    sin_errores(at)
    assert any("Este respaldo tiene contraseña" in i.value for i in at.info)
    assert not [b for b in at.button if b.label == "Restaurar este respaldo"]       # primero la contraseña
    at.text_input(key="prueba_secreto_respaldo").input("no es la buena").run()
    assert any("No coincide" in e.value for e in at.error)
    at.text_input(key="prueba_secreto_respaldo").input(kit.lower()).run()
    sin_errores(at)
    assert any(m.label == "Perfil" and m.value == "Usuario Ficticio" for m in at.metric)
    boton(at, "Restaurar este respaldo").click().run()
    sin_errores(at)
    ruta = raiz / "Datos" / "tally.db"
    assert seguridad.config(ruta) is not None                          # adoptó la contraseña del respaldo
    llave = seguridad.entrar(ruta, "mi perro come tacos")
    lib = Sesion(ruta, llave=llave).libro
    assert cuentas.saldo(lib, cuentas.buscar(lib, "Débito de la otra PC").id) == 777


# ------------------------------------------------------------ importar del banco

MOVS_BANCO = ("Fecha\tDescripción\tCargos\tAbonos\n"
              "15/07/2026\tCOMPRA OXXO 1234\t85.50\t\n"
              "16/07/2026\tPAGO NOMINA FICTICIA\t\t15,000.00\n"
              "17/07/2026\tSPEI ENVIADO FICTICIO\t500.00\t\n")


def _banco(raiz, texto=MOVS_BANCO) -> AppTest:
    at = abrir(_pagina("cargar"))
    assert [t.label for t in at.tabs][:2] == ["🏦 Desde tu banco", "📄 Con la plantilla de TALLY"]
    at.selectbox(key="banco_cuenta").set_value(cuentas.buscar(sesion_en(raiz).libro, "Débito Ficticio").id).run()
    at.text_area(key="banco_texto_0").input(texto).run()
    sin_errores(at)
    return at


def _editar(at: AppTest, cambios: dict) -> None:
    """Simula cambios en la tabla editable (AppTest no la maneja directamente)."""
    clave = at.session_state["_banco_clave"]
    at.session_state[f"banco_editor_{clave}"] = {"edited_rows": cambios, "added_rows": [], "deleted_rows": []}


def test_importar_del_banco_pegando_la_tabla(raiz, con_datos):
    at = _banco(raiz)
    assert {m.label: m.value for m in at.metric if m.label in ("Movimientos", "Salió", "Entró")} == {
        "Movimientos": "3", "Salió": "$585.50", "Entró": "$15,000.00"}
    assert any("Te falta elegir" in w.value for w in at.warning)                 # el SPEI no se adivina
    assert next(b for b in at.button if b.key == "banco_importar").disabled
    cambios = {2: {"Subcategoría o cuenta": "↔ Ahorro Ficticio"}}
    _editar(at, cambios)
    at.run()
    assert any("1 transferencia" in m.value and "1 gasto" in m.value for m in at.markdown)
    _editar(at, cambios)
    next(b for b in at.button if b.key == "banco_importar").click().run()
    sin_errores(at)
    assert any("Se importaron 3" in str(t.value) for t in at.toast)
    lib = sesion_en(raiz).libro
    nuevos = {op.descripcion: op.tipo.value for op in lib.operaciones() if op.descripcion.isupper()}
    assert nuevos == {"COMPRA OXXO 1234": "gasto", "PAGO NOMINA FICTICIA": "ingreso",
                      "SPEI ENVIADO FICTICIO": "transferencia"}
    assert at.text_area(key="banco_texto_1").value == ""                        # el formulario quedó vacío
    # Pegar lo mismo otra vez: todo aparece como «ya está» y no se marca para cargar.
    at.text_area(key="banco_texto_1").input(MOVS_BANCO).run()
    assert any("No hay movimientos marcados" in i.value for i in at.info)


def test_importar_del_banco_lo_que_falte_a_otros(raiz, con_datos):
    at = _banco(raiz)
    next(c for c in at.checkbox if c.key and c.key.startswith("banco_otros_")).check().run()
    boton_ = next(b for b in at.button if b.key == "banco_importar")
    assert boton_.label == "Importar 3 movimiento(s)" and not boton_.disabled
    boton_.click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    spei = next(op for op in lib.operaciones() if op.descripcion == "SPEI ENVIADO FICTICIO")
    assert spei.tipo.value == "gasto"


def test_importar_del_banco_signo_y_columnas(raiz, con_datos):
    texto = "Fecha\tConcepto\tImporte\n15/07/2026\tCOMPRA FICTICIA\t-100.00\n16/07/2026\tDEPOSITO FICTICIO\t50.00\n"
    at = _banco(raiz, texto)
    radio = next(r for r in at.radio if r.key and r.key.startswith("banco_signo_"))
    assert radio.value == 0
    assert next(m for m in at.metric if m.label == "Salió").value == "$100.00"
    radio.set_value(1).run()                                                    # «al revés»
    assert next(m for m in at.metric if m.label == "Salió").value == "$50.00"
    assert any(e.label.startswith("¿Leí mal alguna columna?") for e in at.expander)


def test_importar_del_banco_texto_que_no_es_estado_de_cuenta(raiz, con_datos):
    at = abrir(_pagina("cargar"))
    at.text_area(key="banco_texto_0").input("hola\nesto no tiene movimientos").run()
    assert any("No encontré movimientos" in e.value for e in at.error)


def test_importar_estado_de_tarjeta_que_cuadra_y_grupos_por_elegir(raiz, con_datos):
    from test_bancos import estado_tdc

    at = abrir(_pagina("cargar"))
    at.selectbox(key="banco_cuenta").set_value(con_datos["tdc"]).run()
    at.text_area(key="banco_texto_0").input(estado_tdc()).run()
    sin_errores(at)
    assert any(s.value.startswith("Cuadra con tu estado de cuenta: debías") for s in at.success)
    assert any("TALLY no reconoce 3 movimiento(s)" in m.value for m in at.markdown)
    clave = at.session_state["_banco_clave"]
    at.selectbox(key=f"banco_grupo_{clave}_0").set_value("↔ Débito Ficticio").run()       # los dos pagos
    assert next(b for b in at.button if b.key == "banco_importar").disabled               # falta la tienda
    otros = next(o for o in at.selectbox(key=f"banco_grupo_{clave}_1").options if o.endswith("OTROS GASTOS"))
    at.selectbox(key=f"banco_grupo_{clave}_1").set_value(otros).run()
    boton_ = next(b for b in at.button if b.key == "banco_importar")
    assert boton_.label == "Importar 7 movimiento(s)" and not boton_.disabled
    boton_.click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    importadas = [op for op in lib.operaciones() if op.fecha.month == 9 and op.fecha.year == 2026]
    assert sorted(op.tipo.value for op in importadas) == ["gasto"] * 5 + ["pago_tarjeta"] * 2


def test_importar_agregar_a_mano_el_movimiento_que_falta(raiz, con_datos):
    from test_bancos import estado_tdc

    at = abrir(_pagina("cargar"))
    at.selectbox(key="banco_cuenta").set_value(con_datos["tdc"]).run()
    at.text_area(key="banco_texto_0").input(estado_tdc(sin=("21/09/2026",))).run()
    sin_errores(at)
    assert any(w.value.startswith("No cuadra con tu estado de cuenta") for w in at.warning)
    clave = at.session_state["_banco_clave"]
    at.selectbox(key=f"banco_grupo_{clave}_0").set_value("↔ Débito Ficticio").run()
    next(t for t in at.text_input if t.label == "Descripción").input("TIENDA DESCONOCIDA FICTICIA")
    next(n for n in at.number_input if n.label == "Importe").set_value(300.0)
    next(d for d in at.date_input if d.label == "Fecha").set_value(date(2026, 9, 21))
    otros = next(o for o in next(s for s in at.selectbox if s.label == "Subcategoría o cuenta").options
                 if o.endswith("OTROS GASTOS"))
    next(s for s in at.selectbox if s.label == "Subcategoría o cuenta").set_value(otros)
    boton(at, "Agregar").click().run()
    sin_errores(at)
    assert any("ya cuadra" in s.value for s in at.success)
    boton_ = next(b for b in at.button if b.key == "banco_importar")
    assert boton_.label == "Importar 7 movimiento(s)"
    boton_.click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    agregado = next(op for op in lib.operaciones() if op.descripcion == "TIENDA DESCONOCIDA FICTICIA")
    assert agregado.fecha == date(2026, 9, 21) and agregado.tipo.value == "gasto"


# ------------------------------------------------------------ calendario


def test_calendario_agregar_un_pago_fijo_y_registrarlo(raiz, con_datos):
    from motor import recurrentes

    at = abrir(_pagina("calendario"))
    sin_errores(at)
    assert [t.label for t in at.tabs][:2] == ["📅 Próximos 30 días", "🔁 Mis pagos fijos y suscripciones"]
    en_pestana(at, "🔁 Mis pagos fijos y suscripciones", "calendario")
    campo_ = [t for t in at.text_input if t.label == "Nombre"][-1]
    campo_.input("Internet Ficticio")
    [n for n in at.number_input if n.label == "Importe (aproximado)"][-1].set_value(599.0)
    sub = [s for s in at.selectbox if s.label == "Subcategoría"][-1]
    sub.set_value(next(o for o in sub.options if o.endswith("INTERNET")))
    [c for c in at.checkbox if c.label.startswith("Es una suscripción")][-1].check()
    boton(at, "Agregar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (r,) = lib.recurrentes()
    assert (r.nombre, r.monto, r.suscripcion, r.inicio) == ("Internet Ficticio", 59_900, True, lib.hoy())
    assert any(m.label == "Suscripciones al mes" and m.value == "$599.00" for m in at.metric)
    # En el calendario, hoy toca: se registra con un clic.
    en_pestana(at, "📅 Próximos 30 días", "calendario")
    assert any("Internet Ficticio" in str(v) for v in at.dataframe[0].value["Qué"])
    boton(at, "Registrar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert any(op.descripcion == "Internet Ficticio" for op in lib.operaciones())
    eventos = [e for e in recurrentes.calendario(lib) if e.recurrente_id == r.id]
    assert eventos[0].estado == recurrentes.PAGADO


def test_calendario_sugerencias_y_aviso_en_el_resumen(raiz, con_datos):
    from datetime import timedelta

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    with s.cambio() as lib:
        for meses in (3, 2, 1):
            fecha = hoy - timedelta(days=30 * meses - 2)
            movimientos.registrar_gasto(lib, fecha, con_datos["tdc"],
                                        con_datos["cat"]["STREAMING DE VIDEO"], 219, "STREAMING FICTICIO")
            # Liquida cada cargo para que Inicio muestre la sugerencia sin avisos de mora.
            registrar_pago_tarjeta(lib, fecha, con_datos["debito"], con_datos["tdc"], 219, "Pago de tarjeta")
    at = abrir(_pagina("calendario"))
    assert "✨ Sugerencias (1)" in [t.label for t in at.tabs]
    en_pestana(at, "✨ Sugerencias (1)", "calendario")
    next(b for b in at.button if b.key == "cal_sugerencia_0").click().run()
    sin_errores(at)
    (r,) = sesion_en(raiz).libro.recurrentes()
    assert r.suscripcion and r.monto == 21_900 and r.cuenta_id == con_datos["tdc"]
    assert (r.inicio - hoy).days <= 3
    at.switch_page(_pagina("inicio")).run()
    sin_errores(at)
    assert any("Próximos pagos" in m.value and "STREAMING FICTICIO" in m.value for m in [*at.info, *at.warning])


def test_calendario_avisa_si_te_quedarias_en_negativo(raiz, con_datos):
    from motor import recurrentes

    s = sesion_en(raiz)
    with s.cambio() as lib:
        recurrentes.crear(lib, "Renta Ficticia", "gasto", 50_000, con_datos["debito"], "mensual", lib.hoy(),
                          categoria_id=con_datos["cat"]["RENTA"])
    at = abrir(_pagina("calendario"))                                # (abrir revisa que no haya excepciones)
    assert [e.value for e in at.error if e.value.startswith("**Ojo:**")]


# ------------------------------------------------------------ metas


def test_metas_fondo_de_emergencia_y_una_meta(raiz, con_datos):
    from motor import metas

    at = abrir(_pagina("metas"))
    sin_errores(at)
    assert at.subheader[0].value == "🛟 Fondo de emergencia"
    # Crear el fondo.
    abrir_desplegable(at, "metas_crear_fondo")
    nombre = next(t for t in at.text_input if t.value == "Fondo de emergencia")
    assert nombre
    objetivo = [n for n in at.number_input if n.label == "¿Cuánto quieres juntar?"][0]
    objetivo.set_value(30_000.0)
    [n for n in at.number_input if n.label == "¿Ya tienes algo apartado?"][0].set_value(1_000.0)
    [b for b in at.button if b.label == "Crear meta"][0].click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    (fondo,) = lib.metas()
    assert fondo.emergencia and fondo.objetivo == 3_000_000 and metas.ahorrado(fondo) == 100_000
    # Una meta guardada en la cuenta de ahorro, con aporte desde el débito.
    [t for t in at.text_input if t.label == "Nombre"][-1].input("Viaje Ficticio")
    [n for n in at.number_input if n.label == "¿Cuánto quieres juntar?"][-1].set_value(5_000.0)
    [s for s in at.selectbox if s.label == "¿Dónde guardas ese dinero?"][-1].set_value(con_datos["ahorro"])
    [b for b in at.button if b.label == "Crear meta"][-1].click().run()
    sin_errores(at)
    viaje = next(m for m in sesion_en(raiz).libro.metas() if m.nombre == "Viaje Ficticio")
    ahorro_antes = sesion_en(raiz).libro.saldo_centavos(con_datos["ahorro"])
    abrir_desplegable(at, f"meta_acciones_{viaje.id}")
    aporte = [n for n in at.number_input if n.label == "¿Cuánto?"]
    origen = [s for s in at.selectbox if s.label == "¿De qué cuenta sale?"]
    aporte[-2].set_value(5_000.0)                                       # la tarjeta del viaje (última meta)
    origen[-1].set_value(con_datos["debito"])
    [b for b in at.button if b.label == "Aportar"][-1].click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert metas.ahorrado(lib.meta(viaje.id)) == 500_000
    assert lib.saldo_centavos(con_datos["ahorro"]) == ahorro_antes + 500_000
    assert any("Lograste tu meta" in str(t.value) for t in at.toast)


# ------------------------------------------------------------ impuestos


def test_impuestos_deducibles_y_recibo_hechos_a_mano_y_borrables(raiz, con_datos):
    from datetime import date
    from decimal import Decimal as Dec

    from motor import impuestos
    from motor import movimientos as mov
    from motor.modelo import Impuesto

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    with s.cambio() as lib:
        dentista = next(c.id for c in lib.categorias() if c.nombre == "DENTISTA")
        mov.registrar_gasto(lib, date(hoy.year, 2, 3), con_datos["debito"], dentista, 1_500, "Dentista")
        impuestos.guardar_perfil(lib, "Honorarios ficticios", [
            Impuesto("IVA", Dec(16)), Impuesto("Retención ISR", Dec(10), retenido=True),
            Impuesto("Retención IVA", Dec(2) / Dec(3) * 100, "IVA", retenido=True)])
    at = abrir(_pagina("impuestos"))
    sin_errores(at)
    assert [t.label for t in at.tabs][:4] == ["🧾 Gastos deducibles", "🧮 Calcular y revisar un recibo",
                                              "📅 Pagos al fisco", "⚙️ Configurar"]
    en_pestana(at, "⚙️ Configurar", "impuestos")
    assert not any(k.key and "plantilla" in k.key for k in at.selectbox)            # sin plantillas
    next(t for t in at.text_input if t.label == "Nombre").input("Médicos")
    next(m for m in at.multiselect if m.label == "Subcategorías que cuentan").set_value([dentista])
    boton(at, "Agregar concepto").click().run()
    sin_errores(at)
    en_pestana(at, "🧾 Gastos deducibles", "impuestos")
    assert any(m.label == "Gastos deducibles" and m.value == "$1,500.00" for m in at.metric)
    en_pestana(at, "🧮 Calcular y revisar un recibo", "impuestos")
    at.number_input(key="imp_monto").set_value(10_000.0).run()
    tabla = next(d.value for d in at.dataframe if "Concepto" in d.value.columns and "Importe" in d.value.columns
                 and "Subtotal" in list(d.value["Concepto"]))
    assert list(tabla["Importe"]) == ["$10,000.00", "$1,600.00", "-$1,000.00", "-$1,066.67", "$9,533.33"]
    # Revisar un recibo con la retención de ISR equivocada.
    [n for n in at.number_input if n.label == "Subtotal del recibo"][0].set_value(10_000.0)
    [n for n in at.number_input if n.label == "IVA"][0].set_value(1_600.0)
    [n for n in at.number_input if n.label == "Retención ISR"][0].set_value(125.0)
    [n for n in at.number_input if n.label == "Retención IVA"][0].set_value(1_066.67)
    boton(at, "Revisar").click().run()
    assert any("Retención ISR: dice" in e.value for e in at.error)
    # Todo lo que agregaste se puede borrar.
    en_pestana(at, "⚙️ Configurar", "impuestos")
    fiscal = sesion_en(raiz).libro.fiscal
    (perfil,), (concepto,) = fiscal.perfiles, fiscal.conceptos
    next(b for b in at.button if b.key == f"imp_borrar_perfil_{perfil.id}").click().run()
    sin_errores(at)
    impuestos_ = sesion_en(raiz).libro.fiscal
    assert impuestos_.perfiles == () and impuestos_.conceptos == (concepto,)
    next(b for b in at.button if b.key == "imp_quitar_deducibles").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.fiscal.conceptos == ()


def test_perfil_de_impuestos_con_renglones_normales(raiz, con_datos):
    """Antes era una tabla editable que confundía (había que dar clic en la celda; la casilla seleccionaba el
    renglón y escondía el ➕). Ahora cada impuesto es un renglón con campos normales."""
    from decimal import Decimal as Dec

    at = abrir(_pagina("impuestos"))
    en_pestana(at, "⚙️ Configurar", "impuestos")
    at.text_input(key="imp_nuevo_nombre_perfil").input("RESICO ficticio")
    at.text_input(key="imp_nuevo_0_nombre").input("IVA")
    at.text_input(key="imp_nuevo_0_tasa").input("16")
    at.button(key="imp_nuevo_agregar").click().run()
    sin_errores(at)
    at.text_input(key="imp_nuevo_1_nombre").input("Retención IVA")
    at.text_input(key="imp_nuevo_1_tasa").input("2/3").run()
    assert at.selectbox(key="imp_nuevo_1_sobre").options == ["(el subtotal)", "IVA"]   # el de arriba, sin escribirlo
    at.selectbox(key="imp_nuevo_1_sobre").set_value("IVA")
    at.selectbox(key="imp_nuevo_1_efecto").set_value("Se retiene (se resta)")
    at.button(key="imp_nuevo_guardar").click().run()
    sin_errores(at)
    (perfil,) = sesion_en(raiz).libro.fiscal.perfiles
    assert perfil.nombre == "RESICO ficticio"
    assert [(i.nombre, i.tasa.quantize(Dec("0.01")), i.sobre, i.retenido) for i in perfil.impuestos] == [
        ("IVA", Dec("16.00"), "", False), ("Retención IVA", Dec("66.67"), "IVA", True)]
    abrir_desplegable(at, "imp_perfil_nuevo")                    # ya hay un perfil: «➕ Nuevo perfil» empieza cerrado
    assert at.text_input(key="imp_nuevo_nombre_perfil").value == ""                   # el formulario se limpia

    # Al editarlo aparecen sus renglones; se puede quitar uno.
    abrir_desplegable(at, f"imp_perfil_{perfil.id}")
    assert at.text_input(key=f"imp_{perfil.id}_1_nombre").value == "Retención IVA"
    at.button(key=f"imp_{perfil.id}_1_quitar").click().run()
    at.button(key=f"imp_{perfil.id}_guardar").click().run()
    sin_errores(at)
    assert [i.nombre for i in sesion_en(raiz).libro.fiscal.perfiles[0].impuestos] == ["IVA"]


def test_recordatorio_de_pago_al_fisco(raiz, con_datos):
    from motor import impuestos
    from motor.modelo import Impuesto

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    mes_pasado = hoy.replace(day=1) - timedelta(days=1)
    with s.cambio() as lib:
        honorarios = next(c.id for c in lib.categorias() if c.nombre == "HONORARIOS")
        movimientos.registrar_ingreso(lib, mes_pasado.replace(day=10), con_datos["debito"], honorarios, 10_000,
                                      "Cliente ficticio")
        perfil_ = impuestos.guardar_perfil(lib, "RESICO ficticio", [Impuesto("ISR", Decimal("1.25"), a_cargo=True),
                                                                    Impuesto("IVA", Decimal(16))])
    # Se configura desde el formulario del perfil.
    at = abrir(_pagina("impuestos"))
    en_pestana(at, "⚙️ Configurar", "impuestos")
    abrir_desplegable(at, f"imp_perfil_{perfil_.id}")
    at.selectbox(key=f"imp_{perfil_.id}_frecuencia").set_value("mensual").run()
    at.multiselect(key=f"imp_{perfil_.id}_subcategorias").set_value([honorarios])
    at.radio(key=f"imp_{perfil_.id}_registro").set_value("subtotal")
    at.number_input(key=f"imp_{perfil_.id}_meses").set_value(2)
    at.button(key=f"imp_{perfil_.id}_guardar").click().run()
    sin_errores(at)
    guardado = sesion_en(raiz).libro.fiscal.perfiles[0]
    assert (guardado.frecuencia, guardado.subcategorias, guardado.registro) == ("mensual", (honorarios,), "subtotal")

    # El Resumen lo recuerda; «Ya lo pagué» solo deja de recordarlo.
    at = abrir()
    (aviso,) = [w.value.replace("\\$", "$") for w in at.warning if "al fisco" in w.value]
    assert "$1,725.00 al fisco" in aviso and "ISR $125.00 · IVA $1,600.00" in aviso
    at.button(key=f"fisco_pagado_{perfil_.id}:{mes_pasado:%Y-%m}").click().run()
    sin_errores(at)
    assert not [w for w in at.warning if "al fisco" in w.value]
    assert len(sesion_en(raiz).libro.operaciones()) == 7                     # no registró nada

    at.switch_page(_pagina("impuestos")).run()
    en_pestana(at, "📅 Pagos al fisco", "impuestos")
    tabla = next(d.value for d in at.dataframe if "A pagar" in d.value.columns)
    assert list(tabla["Estado"])[:2] == ["En curso", "Pagado ✓"] and list(tabla["A pagar"])[1] == "$1,725.00"


def test_pagos_al_fisco_en_el_calendario(raiz, con_datos):
    from motor import impuestos
    from motor.modelo import Impuesto

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    mes_pasado = hoy.replace(day=1) - timedelta(days=1)
    with s.cambio() as lib:
        honorarios = next(c.id for c in lib.categorias() if c.nombre == "HONORARIOS")
        movimientos.registrar_ingreso(lib, mes_pasado.replace(day=10), con_datos["debito"], honorarios, 10_000,
                                      "Cliente ficticio")
        impuestos.guardar_perfil(lib, "RESICO ficticio", [Impuesto("ISR", Decimal("1.25"), a_cargo=True),
                                                          Impuesto("IVA", Decimal(16))], frecuencia="mensual",
                                 subcategorias=[honorarios], registro="subtotal", dia_limite=hoy.day)   # vence hoy
    at = abrir(_pagina("calendario"))
    sin_errores(at)
    tabla = at.dataframe[0].value
    fila = tabla[tabla["Qué"].str.contains("Pago al fisco")]
    assert len(fila) == 1 and "1,725.00" in fila.iloc[0]["Importe"] and fila.iloc[0]["Cuenta"] == "—"
    assert fila.iloc[0]["Estado"] == "⏳ Pendiente" and "ISR e IVA" in fila.iloc[0]["Detalle"]
    assert any("Pago al fisco: RESICO ficticio" in m.value for m in at.markdown)

    next(b for b in at.button if (b.key or "").startswith("cal_fisco_")).click().run()     # «Ya lo pagué»
    sin_errores(at)
    tabla = at.dataframe[0].value
    assert tabla[tabla["Qué"].str.contains("Pago al fisco")].iloc[0]["Estado"] == "✅ Pagado"
    assert not any((b.key or "").startswith("cal_fisco_") for b in at.button)
    assert len(sesion_en(raiz).libro.operaciones()) == 7                     # no registró nada


def test_impuestos_con_un_deducible_que_apunta_a_una_subcategoria_borrada(raiz, con_datos):
    """Datos que quedaron así antes del arreglo (TALLY 0.17.0): la página abre y ya no ofrece la que no existe."""
    from dataclasses import replace

    from motor.modelo import ConceptoDeducible

    s = sesion_en(raiz)
    with s.cambio() as lib:
        dentista = next(c.id for c in lib.categorias() if c.nombre == "DENTISTA")
        lib.fiscal = replace(lib.fiscal, conceptos=(ConceptoDeducible("medicos", "Médicos", ("borrada", dentista)),))
    at = abrir(_pagina("impuestos"))
    en_pestana(at, "⚙️ Configurar", "impuestos")
    sin_errores(at)
    assert any(m.value == [dentista] for m in at.multiselect if m.label == "Subcategorías que cuentan")


def test_el_formulario_de_un_perfil_de_impuestos_no_se_vacia_al_regresar(raiz, con_datos):
    """Streamlit olvida los campos que dejan de verse (otra página u otra pestaña): al regresar, el perfil se vuelve
    a llenar con lo guardado. Antes aparecía vacío y «Guardar cambios» lo dejaba sin nombre."""
    from motor import impuestos
    from motor.modelo import Impuesto

    s = sesion_en(raiz)
    with s.cambio() as lib:
        perfil_ = impuestos.guardar_perfil(lib, "RESICO ficticio", [Impuesto("IVA", Decimal(16))])
    at = abrir(_pagina("impuestos"))
    en_pestana(at, "⚙️ Configurar", "impuestos")
    abrir_desplegable(at, f"imp_perfil_{perfil_.id}")
    assert at.text_input(key=f"imp_{perfil_.id}_nombre_perfil").value == "RESICO ficticio"
    at.switch_page(_pagina("inicio")).run()
    at.switch_page(_pagina("impuestos")).run()                       # vuelve a la pestaña donde estaba
    sin_errores(at)
    assert at.text_input(key=f"imp_{perfil_.id}_nombre_perfil").value == "RESICO ficticio"
    assert at.text_input(key=f"imp_{perfil_.id}_0_nombre").value == "IVA"
    en_pestana(at, "🧾 Gastos deducibles", "impuestos")
    en_pestana(at, "⚙️ Configurar", "impuestos")
    assert at.text_input(key=f"imp_{perfil_.id}_0_tasa").value == "16"


# ------------------------------------------------------------ cierre de mes


def test_cierre_de_mes_cerrar_avisar_y_volver_a_cerrar(raiz, con_datos):
    from motor import cierre

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    anio, mes = cierre.anterior(hoy)
    with s.cambio() as lib:
        movimientos.registrar_ingreso(lib, date(anio, mes, 15), con_datos["debito"], con_datos["cat"]["NOMINA"], 9_000)
        movimientos.registrar_gasto(lib, date(anio, mes, 16), con_datos["debito"], con_datos["cat"]["RENTA"], 3_000)
    if hoy.day <= cierre.DIAS_AVISO:
        at = abrir()
        assert any("ya terminó" in i.value for i in at.info)
    at = abrir(_pagina("cierre"))
    sin_errores(at)
    assert at.selectbox(key="cierre_mes").value == (anio, mes)
    metricas = {m.label: m.value for m in at.metric}
    assert metricas["Entró"] == "$9,000.00" and metricas["Ahorraste"] == "$6,000.00"
    next(b for b in at.button if b.key == "cierre_cerrar").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.cierre(cierre.clave(anio, mes)) is not None
    assert any("No ha cambiado nada" in x.value for x in at.success)

    at.switch_page(_pagina("registrar")).run()                     # un gasto olvidado de ese mes
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_datos["cat"]["ALIMENTOS"])
    next(n for n in at.number_input if n.label == "Importe").set_value(250.0)
    next(d for d in at.date_input if d.label == "Fecha").set_value(date(anio, mes, 20))
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("ya cerraste" in str(t.value) for t in at.toast)

    at.switch_page(_pagina("cierre")).run()
    sin_errores(at)
    assert any("Desde entonces cambió" in w.value for w in at.warning)
    next(b for b in at.button if b.key == "cierre_volver").click().run()
    assert any("No ha cambiado nada" in x.value for x in at.success)
    next(b for b in at.button if b.key == "cierre_reabrir").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.cierres() == []


def test_cierre_avisa_si_cambio_el_valor_de_una_cuenta_en_dolares(raiz, con_datos):
    from motor import cierre, divisas

    s = sesion_en(raiz)
    anio, mes = cierre.anterior(s.libro.hoy())
    with s.cambio() as lib:
        divisas.guardar_tipo(lib, "USD", date(anio, mes, 1), 17)
        cuentas.crear(lib, "Dólares Ficticios", "ahorro", saldo_inicial=100, fecha_creacion=date(anio, mes, 1),
                      moneda="USD")
        movimientos.registrar_ingreso(lib, date(anio, mes, 5), con_datos["debito"], con_datos["cat"]["NOMINA"], 900)
        cierre.cerrar(lib, anio, mes)
        divisas.guardar_tipo(lib, "USD", date(anio, mes, 20), 18)          # el dólar subió ese mes: +$100
    at = abrir(_pagina("cierre"))
    sin_errores(at)
    assert at.selectbox(key="cierre_mes").value == (anio, mes)
    (aviso,) = [w.value for w in at.warning if "Desde entonces cambió" in w.value]
    assert "el valor de tus cuentas en otra moneda" in aviso and r"patrimonio +\$100.00" in aviso


def test_cierre_ajustar_gastos_hormiga(raiz, con_datos):
    from motor import cierre

    s = sesion_en(raiz)
    anio, mes = cierre.anterior(s.libro.hoy())
    cat = con_datos["cat"]
    with s.cambio() as lib:                       # $3,190 de gastos: automático, menos de $20
        movimientos.registrar_ingreso(lib, date(anio, mes, 1), con_datos["debito"], cat["NOMINA"], 9_000, "Nómina")
        movimientos.registrar_gasto(lib, date(anio, mes, 2), con_datos["debito"], cat["RENTA"], 3_000, "Renta")
        for dia in range(1, 13):
            movimientos.registrar_gasto(lib, date(anio, mes, dia), con_datos["debito"], cat["CAFETERIAS"], 15, "Café")
        movimientos.registrar_gasto(lib, date(anio, mes, 20), con_datos["debito"], cat["CASETAS"], 10, "Caseta")
    at = abrir(_pagina("cierre"))
    sin_errores(at)
    assert any("13 gastos de menos de \\$20.00" in m.value for m in at.markdown)
    assert any("el 1 % de lo que gastaste" in c.value and "Te los recomienda si tienes 15 o más" in c.value
               for c in at.caption)

    at.button(key="cierre_hormiga_ajustar").click().run()
    sin_errores(at)
    at.radio(key="hormiga_modo").set_value("fijo").run()
    at.number_input(key="hormiga_tope").set_value(100.0)
    at.multiselect(key="hormiga_fuera").set_value([cat["CASETAS"]])
    at.number_input(key="hormiga_veces").set_value(0)
    at.number_input(key="hormiga_porcentaje").set_value(0)
    at.button(key="hormiga_guardar").click().run()
    sin_errores(at)
    p = sesion_en(raiz).libro.perfil
    assert (p.hormiga_tope, p.hormiga_fuera, p.hormiga_veces, p.hormiga_porcentaje) == (10_000, (cat["CASETAS"],), 0, 0)
    assert "_cierre_hormiga" not in at.session_state                # se cerró la ventana
    assert any("12 gastos de menos de \\$100.00" in m.value for m in at.markdown)
    assert any("el monto que elegiste" in c.value and "Sin contar MOVILIDAD › CASETAS" in c.value
               and "no te los recomienda" in c.value for c in at.caption)

    at.button(key="cierre_hormiga_ajustar").click().run()           # y de vuelta a lo de TALLY
    assert at.radio(key="hormiga_modo").value == "fijo" and at.number_input(key="hormiga_tope").value == 100.0
    at.button(key="hormiga_original").click().run()
    sin_errores(at)
    assert cierre.ajustes_hormiga(sesion_en(raiz).libro) == cierre.AjustesHormiga()
    assert any("13 gastos de menos de \\$20.00" in m.value for m in at.markdown)

    at.button(key="cierre_hormiga_ajustar").click().run()           # muchas fuera: solo se nombran 3
    at.multiselect(key="hormiga_fuera").set_value(
        [cat[n] for n in ("CASETAS", "CAFETERIAS", "ESTACIONAMIENTO", "TRANSPORTE PUBLICO")])
    at.button(key="hormiga_guardar").click().run()
    assert any("Sin contar MOVILIDAD › CASETAS, ALIMENTACION › CAFETERIAS, MOVILIDAD › ESTACIONAMIENTO y 1 más."
               in c.value for c in at.caption)


# ------------------------------------------------------------ reglas automáticas de categorías


def test_reglas_automaticas_desde_categorias(raiz, con_datos):
    from motor import reglas_categorias

    at = abrir(_pagina("categorias"))
    en_pestana(at, "⚡ Reglas automáticas")
    assert "⚡ Reglas automáticas" in [t.label for t in at.tabs]
    assert any("Todavía no tienes reglas" in i.value for i in at.info)
    next(t for t in at.text_input if t.label == "Si la descripción dice…").input("pizza")
    next(s for s in at.selectbox if s.label == "…va a la subcategoría").set_value(con_datos["cat"]["RESTAURANTES"])
    next(b for b in at.button if b.label == "Agregar regla").click().run()
    sin_errores(at)
    assert any("Regla agregada: «PIZZA»" in str(t.value) and "1 movimiento" in str(t.value) for t in at.toast)
    (regla,) = sesion_en(raiz).libro.reglas()
    assert (regla.texto, regla.categoria_id, regla.cuenta_id) == ("PIZZA", con_datos["cat"]["RESTAURANTES"], None)

    # Probar una descripción.
    at.text_input(key="regla_probar").input("PIZZA FICTICIA 123").run()
    assert any("por tu regla «PIZZA»" in m.value and "Si es un gasto" in m.value for m in at.markdown)

    # Corregir el historial: la «Pizza» que ya estaba en ALIMENTOS pasa a RESTAURANTES.
    abrir_desplegable(at, "regla_revisar")
    at.checkbox(key="regla_historial_confirmar").check().run()
    at.button(key="regla_historial_aplicar").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    pizza = next(op for op in lib.operaciones() if op.descripcion == "Pizza")
    assert movimientos.describir(pizza).categoria_id == con_datos["cat"]["RESTAURANTES"]
    assert reglas_categorias.pendientes(lib) == []

    # Pausarla y borrarla.
    at.selectbox(key="regla_elegida").set_value(regla.id).run()
    next(c for c in at.checkbox if c.label == "Activa").uncheck()
    next(b for b in at.button if b.label == "Guardar cambios" and regla.id in str(b.form_id)).click().run()
    sin_errores(at)
    assert not sesion_en(raiz).libro.regla(regla.id).activa
    at.checkbox(key=f"regla_confirmar_{regla.id}").check().run()
    at.button(key=f"regla_borrar_{regla.id}").click().run()
    sin_errores(at)
    assert sesion_en(raiz).libro.reglas() == []


def test_reglas_sugeridas_y_al_registrar(raiz, con_datos):
    s = sesion_en(raiz)
    with s.cambio() as lib:
        for i in range(3):
            movimientos.registrar_gasto(lib, lib.hoy(), con_datos["debito"], con_datos["cat"]["TRANSPORTE"], 50,
                                        f"UBER FICTICIO {i}")
    at = abrir(_pagina("categorias"))
    en_pestana(at, "⚡ Reglas automáticas")
    assert any(e.label.startswith("💡 Sugerencias de reglas") for e in at.expander)
    at.button(key="regla_sugerida_0").click().run()
    sin_errores(at)
    (regla,) = sesion_en(raiz).libro.reglas()
    assert (regla.texto, regla.categoria_id) == ("UBER", con_datos["cat"]["TRANSPORTE"])

    # Al registrar sin elegir subcategoría, la regla la decide.
    at.switch_page(_pagina("registrar")).run()
    next(s for s in at.selectbox if s.label == "Pagado con").set_value(con_datos["debito"])
    next(n for n in at.number_input if n.label == "Importe").set_value(75.0)
    next(t for t in at.text_input if t.label == "Descripción").input("Uber al aeropuerto")
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("por tu regla «UBER»" in str(t.value) for t in at.toast)
    nuevo = next(op for op in sesion_en(raiz).libro.operaciones() if op.descripcion == "Uber al aeropuerto")
    assert movimientos.describir(nuevo).categoria_id == con_datos["cat"]["TRANSPORTE"]


def test_importar_del_banco_crea_una_regla_con_un_clic(raiz, con_datos):
    at = _banco(raiz)
    clave = at.session_state["_banco_clave"]
    grupo = next(s for s in at.selectbox if s.key and s.key.startswith(f"banco_grupo_{clave}_")
                 and "SPEI" in s.label)
    assert at.button(key=grupo.key.replace("banco_grupo_", "banco_regla_")).disabled     # falta elegir
    etiqueta = next(o for o in grupo.options if o.endswith("› TRANSPORTE"))
    grupo.set_value(etiqueta).run()
    at.button(key=grupo.key.replace("banco_grupo_", "banco_regla_")).click().run()
    sin_errores(at)
    assert any("Regla creada: «FICTICIO»" in str(t.value) for t in at.toast)
    # Ya no hace falta elegir: la regla lo reconoce.
    assert not any(s.key and s.key.startswith("banco_grupo_") and "SPEI" in s.label for s in at.selectbox)
    assert not any("Te falta elegir" in w.value for w in at.warning)


def test_plan_para_salir_de_deudas(raiz, con_datos):
    from motor import plan_deudas

    s = sesion_en(raiz)
    with s.cambio() as lib:
        cuentas.editar(lib, con_datos["tdc"], tasa_anual=60)
        movimientos.registrar_gasto(lib, lib.hoy(), con_datos["tdc"], con_datos["cat"]["ALIMENTOS"], 1500, "Súper")
        otra = cuentas.crear(lib, "TDC Ficticia Dos", "credito", deuda_inicial=800, limite_credito=3000, dia_corte=10,
                             dia_pago=30, fecha_creacion=lib.hoy())
        cuentas.editar(lib, otra.id, tasa_anual=40)
    at = abrir(_pagina("deudas"))
    sin_errores(at)
    assert any(s.value == "🎯 Plan para salir de deudas" for s in at.subheader)
    at.number_input(key="plan_deudas_monto").set_value(10.0).run()
    assert any("no alcanzas ni lo mínimo" in e.value for e in at.error)
    at.number_input(key="plan_deudas_monto").set_value(1000.0).run()
    sin_errores(at)
    tabla = next(d.value for d in at.dataframe if "Pagar este mes" in d.value.columns)
    assert tabla["Deuda"].tolist()[0] == "🎯 TDC Ficticia"                      # avalancha: la de 60 % primero
    at.segmented_control(key="plan_deudas_estrategia").set_value(plan_deudas.BOLA_DE_NIEVE).run()
    tabla = next(d.value for d in at.dataframe if "Pagar este mes" in d.value.columns)
    assert tabla["Deuda"].tolist()[0] == "🎯 TDC Ficticia Dos"                  # bola de nieve: la que debes menos
    at.button(key="plan_deudas_guardar").click().run()
    sin_errores(at)
    assert plan_deudas.guardado_de(sesion_en(raiz).libro) == (Decimal(1000), plan_deudas.BOLA_DE_NIEVE)

    # El Resumen te dice cuánto pagar a cada una.
    at.switch_page(_pagina("inicio")).run()
    sin_errores(at)
    assert any(s.value == "🎯 Tu plan para salir de deudas" for s in at.subheader)
    assert any("aquí va lo extra" in m.value and "TDC Ficticia Dos" in m.value for m in at.markdown)

    at.switch_page(_pagina("deudas")).run()
    at.button(key="plan_deudas_quitar").click().run()
    sin_errores(at)
    assert plan_deudas.guardado_de(sesion_en(raiz).libro) is None


# ------------------------------------------------------------ comprobantes adjuntos

FOTO_FICTICIA = b"\xff\xd8\xff\xe0" + b"ticket ficticio" * 4
PDF_FICTICIO = b"%PDF-1.4\n" + b"factura ficticia" * 4


def test_comprobantes_desde_el_historial(raiz, con_datos):
    from motor import comprobantes

    at = abrir(_pagina("historial"))
    fila = list(at.dataframe[0].value["Descripción"]).index("Pizza")

    def elegida() -> AppTest:                     # la tabla conserva el renglón elegido en cada vuelta
        return seleccionar(at, "historial_tabla", fila)

    elegida()
    assert "📎 Comprobantes" in [t.label for t in at.tabs]
    pizza = next(op for op in sesion_en(raiz).libro.operaciones() if op.descripcion == "Pizza")
    at.file_uploader(key=f"comp_subir_{pizza.id}_0").set_value(
        [("ticket.jpg", FOTO_FICTICIA, "image/jpeg"), ("factura.pdf", PDF_FICTICIO, "application/pdf")])
    elegida()
    at.button(key=f"comp_adjuntar_{pizza.id}").click()
    elegida()
    sin_errores(at)
    s = sesion_en(raiz)
    assert sorted(c.nombre for c in s.libro.comprobantes(pizza.id)) == ["factura.pdf", "ticket.jpg"]
    assert {comprobantes.contenido(s, c.id) for c in s.libro.comprobantes()} == {FOTO_FICTICIA, PDF_FICTICIO}
    assert "📎 Comprobantes (2)" in [t.label for t in at.tabs]
    assert at.dataframe[0].value["📎"].tolist().count("2") == 1                # la columna del Historial

    # Un archivo que no es lo que dice: no se adjunta nada.
    at.file_uploader(key=f"comp_subir_{pizza.id}_1").set_value(("falso.pdf", b"hola", "application/pdf"))
    elegida()
    at.button(key=f"comp_adjuntar_{pizza.id}").click()
    elegida()
    assert any("no parece ser un archivo PDF" in e.value for e in at.error)
    assert len(sesion_en(raiz).libro.comprobantes()) == 2

    ticket = next(c for c in sesion_en(raiz).libro.comprobantes() if c.nombre == "ticket.jpg")
    at.button(key=f"comp_quitar_{ticket.id}").click()
    elegida()
    sin_errores(at)
    assert [c.nombre for c in sesion_en(raiz).libro.comprobantes()] == ["factura.pdf"]


def test_registrar_con_comprobante(raiz, con_datos):
    at = abrir(_pagina("registrar"))
    _gasto_en_registrar(at, con_datos["debito"], 250.0, con_datos["cat"]["ALIMENTOS"])
    next(t for t in at.text_input if t.label == "Descripción").input("Súper con ticket")
    next(f for f in at.file_uploader if f.label.startswith("📎")).set_value(
        ("ticket.jpg", FOTO_FICTICIA, "image/jpeg"))
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("con 1 comprobante(s)" in str(t.value) for t in at.toast)
    lib = sesion_en(raiz).libro
    op = next(op for op in lib.operaciones() if op.descripcion == "Súper con ticket")
    assert [c.nombre for c in lib.comprobantes(op.id)] == ["ticket.jpg"]


def test_comprobantes_de_deducibles_en_impuestos(raiz, con_datos):
    from motor import comprobantes, impuestos

    s = sesion_en(raiz)
    with s.cambio() as lib:
        impuestos.guardar_concepto(lib, "Comida ficticia deducible", [con_datos["cat"]["ALIMENTOS"]])
        pizza = next(op for op in lib.operaciones() if op.descripcion == "Pizza")
        comprobantes.adjuntar(lib, pizza.id, "factura.pdf", PDF_FICTICIO)
        movimientos.registrar_gasto(lib, lib.hoy(), con_datos["debito"], con_datos["cat"]["ALIMENTOS"], 90,
                                    "Sin factura")
    at = abrir(_pagina("impuestos"))
    sin_errores(at)
    assert any("1 de 2 pago(s) deducibles" in m.value for m in at.markdown)
    assert any(e.label == "Ver los 1 sin comprobante" for e in at.expander)
    assert any(b.label == "Descargar los comprobantes del año (.zip)" for b in at.get("download_button"))


# ------------------------------------------------------------ salud de los datos


def test_salud_de_los_datos_y_aviso_en_el_resumen(raiz, con_datos):
    s = sesion_en(raiz)
    with s.cambio() as lib:
        for _ in range(2):                                             # el mismo gasto, dos veces
            movimientos.registrar_gasto(lib, lib.hoy(), con_datos["debito"], con_datos["cat"]["ALIMENTOS"], 77,
                                        "Tacos ficticios")
    at = abrir()
    sin_errores(at)
    assert any("Revisa tus datos" in w.value and "duplicados" in w.value for w in at.warning)

    at.switch_page(_pagina("salud")).run()
    sin_errores(at)
    assert {m.label: m.value for m in at.metric}["🟠 Por revisar"] == "1"
    assert any(e.label.startswith("**Movimientos que parecen duplicados**") for e in at.expander)
    boton_borrar = next(b for b in at.button if b.key and b.key.startswith("salud_borrar_duplicado:"))
    boton_borrar.click().run()
    sin_errores(at)
    assert sum(op.descripcion == "Tacos ficticios" for op in sesion_en(raiz).libro.operaciones()) == 1
    assert {m.label: m.value for m in at.metric}["🟠 Por revisar"] == "0"

    # «Está bien así» con otro hallazgo: a la tarjeta le falta su tasa.
    clave = next(b.key for b in at.button if b.key and b.key.startswith("salud_ignorar_tarjeta:"))
    at.button(key=clave).click().run()
    sin_errores(at)
    assert not any(b.key == clave for b in at.button)
    assert sesion_en(raiz).libro.perfil.salud_ignorados[-1] == clave.removeprefix("salud_ignorar_")
    at.button(key="salud_mostrar_todo").click().run()
    assert any(b.key == clave for b in at.button)


# ------------------------------------------------------------ guía y ayuda


def test_guia_de_primeros_pasos_y_ayuda(raiz, con_datos):
    at = abrir()
    sin_errores(at)
    assert any(m.value.startswith("**🚀 Primeros pasos**") for m in at.markdown)

    at.switch_page(_pagina("ayuda")).run()
    sin_errores(at)
    assert at.title[0].value == "Guía y ayuda"
    assert any(e.label == "Pagar mi tarjeta de crédito" for e in at.expander)
    at.text_input(key="ayuda_buscar").input("tícket").run()
    assert [e.label for e in at.expander] == ["Guardar el ticket o la factura de un gasto"]
    at.text_input(key="ayuda_buscar").input("").run()

    at.toggle(key="guia_en_resumen").set_value(False).run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.guia_oculta
    at.switch_page(_pagina("inicio")).run()
    assert not any(m.value.startswith("**🚀 Primeros pasos**") for m in at.markdown)


# ------------------------------------------------------------ sacar efectivo


def test_retiro_de_efectivo_va_a_la_cuenta_de_efectivo(raiz, con_datos):
    from motor import efectivo

    s = sesion_en(raiz)
    with s.cambio() as lib:
        cartera = cuentas.crear(lib, "Efectivo Ficticio", "efectivo", fecha_creacion=lib.hoy() - timedelta(days=30)).id
        retiro = efectivo.subcategoria(lib)
        viejo = movimientos.registrar_gasto(lib, lib.hoy(), con_datos["debito"], retiro, 300, "Cajero de antes").id

    # Al registrar: gasto en RETIROS DE EFECTIVO → pasa a la cuenta de efectivo.
    at = abrir(_pagina("registrar"))
    _gasto_en_registrar(at, con_datos["debito"], 500.0, retiro)
    next(t for t in at.text_input if t.label == "Descripción").input("Cajero ficticio")
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("Retiro de efectivo de $500.00 guardado" in str(t.value) for t in at.toast)
    lib = sesion_en(raiz).libro
    nuevo = next(op for op in lib.operaciones() if op.descripcion == "Cajero ficticio")
    assert nuevo.tipo.value == "transferencia" and cuentas.saldo(lib, cartera) == 500

    # El que ya estaba como gasto: Salud de tus datos lo pasa con un clic.
    at.switch_page(_pagina("salud")).run()
    sin_errores(at)
    at.button(key="salud_efectivo_efectivo:1").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert lib.operacion(viejo).tipo.value == "transferencia" and cuentas.saldo(lib, cartera) == 800


def test_historial_ofrece_pasar_un_retiro_a_efectivo(raiz, con_datos):
    from motor import efectivo

    s = sesion_en(raiz)
    with s.cambio() as lib:
        cartera = cuentas.crear(lib, "Efectivo Ficticio", "efectivo", fecha_creacion=lib.hoy() - timedelta(days=30)).id
        retiro = movimientos.registrar_gasto(lib, lib.hoy(), con_datos["debito"], efectivo.subcategoria(lib), 250,
                                             "Cajero ficticio").id
    at = abrir(_pagina("historial"))
    fila = list(at.dataframe[0].value["Descripción"]).index("Cajero ficticio")
    seleccionar(at, "historial_tabla", fila)
    assert any("sacar efectivo" in i.value for i in at.info)
    at.button(key=f"a_efectivo_{retiro}").click()
    seleccionar(at, "historial_tabla", fila)
    sin_errores(at)
    lib = sesion_en(raiz).libro
    assert lib.operacion(retiro).tipo.value == "transferencia" and cuentas.saldo(lib, cartera) == 250


def test_historial_pasa_un_gasto_a_transferencia_entre_mis_cuentas(raiz, con_datos):
    s = sesion_en(raiz)
    with s.cambio() as lib:
        gasto = movimientos.registrar_gasto(lib, lib.hoy(), con_datos["debito"], con_datos["cat"]["ALIMENTOS"], 400,
                                            "Al ahorro ficticio").id
    at = abrir(_pagina("historial"))
    fila = list(at.dataframe[0].value["Descripción"]).index("Al ahorro ficticio")
    seleccionar(at, "historial_tabla", fila)
    assert "↔ Entre mis cuentas" in [t.label for t in at.tabs]
    at.selectbox(key=f"a_transferencia_{gasto}").set_value(con_datos["ahorro"])
    seleccionar(at, "historial_tabla", fila)
    at.button(key=f"a_transferencia_boton_{gasto}").click()
    seleccionar(at, "historial_tabla", fila)
    sin_errores(at)
    assert any("ahora es una transferencia a Ahorro Ficticio" in str(t.value) for t in at.toast)
    lib = sesion_en(raiz).libro
    assert lib.operacion(gasto).tipo.value == "transferencia" and cuentas.saldo(lib, con_datos["ahorro"]) == 1400


def test_registrar_dice_transferencia_entre_mis_cuentas(con_datos):
    at = abrir(_pagina("registrar"))
    assert "Transferencia entre mis cuentas" in at.segmented_control(key="registrar_tipo").options


def test_lo_que_te_sobro_usa_el_nombre_de_tu_ingreso_principal(raiz, con_datos):
    from motor import ingresos

    s = sesion_en(raiz)
    with s.cambio() as lib:
        movimientos.registrar_ingreso(lib, lib.hoy() - timedelta(days=15), con_datos["debito"],
                                      con_datos["cat"]["NOMINA"], 4000, "Pago anterior")
        ingresos.guardar(lib, "Honorarios ficticios", con_datos["cat"]["NOMINA"], 4000, con_datos["debito"],
                         "quincenal", inicio=lib.hoy() - timedelta(days=60), es_principal=True)
    at = abrir()
    sin_errores(at)
    assert any(h.value == "Lo que te sobró antes de cada pago de Honorarios ficticios · Débito Ficticio"
               for h in at.subheader)


def test_el_menu_dice_que_todo_esta_guardado(raiz, con_datos):
    at = abrir()
    sin_errores(at)
    textos = [c.value for c in at.sidebar.caption]
    assert any(t.startswith(":green[✓ Todo guardado] · último cambio hoy ") for t in textos), textos


# ------------------------------------------------------------------ cuentas en otra moneda


@pytest.fixture
def con_dolares(raiz, con_datos):
    """Además, una cuenta de ahorro en dólares ficticia: 1,000 dólares a 17, que hoy valen 18."""
    from motor import divisas

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    with s.cambio() as lib:
        divisas.guardar_tipo(lib, "USD", date(hoy.year, 1, 1), 17)
        divisas.guardar_tipo(lib, "USD", hoy, 18)
        dolares = cuentas.crear(lib, "Dólares Ficticios", "ahorro", saldo_inicial=1000,
                                fecha_creacion=date(hoy.year, 1, 1), moneda="USD").id
    return {**con_datos, "dolares": dolares}


@pytest.fixture
def sin_internet(monkeypatch):
    """Los tipos de cambio «de internet», ficticios: ninguna prueba sale a la red."""
    from motor import divisas

    pedidos = []

    def falso(pedidos_, base, hoy, enviar=None):
        pedidos.append(dict(pedidos_))
        return divisas.Consulta({m: {hoy: Decimal("18.25")} for m in pedidos_})

    monkeypatch.setattr(divisas, "consultar", falso)
    return pedidos


def test_crear_una_cuenta_en_dolares_con_su_tipo_de_cambio(raiz, con_datos, sin_internet):
    from motor import divisas

    at = abrir(_pagina("cuentas"))
    abrir_desplegable(at, "cuentas_nueva")
    at.selectbox(key="cuentas_tipo_nueva").set_value("ahorro").run()
    at.selectbox(key="cuentas_moneda_nueva").set_value("USD").run()
    next(t for t in at.text_input if t.label == "Nombre" and not t.value).input("Ahorro en Dólares")
    next(n for n in at.number_input if n.label.startswith("¿Cuánto tienes") and "USD" in n.label).set_value(1200.0)
    next(n for n in at.number_input if n.label.startswith("Tipo de cambio")).set_value(18.5)
    next(c for c in at.checkbox if c.label.startswith("Traer el tipo de cambio")).uncheck()
    boton(at, "Agregar cuenta").click().run()
    sin_errores(at)
    lib = sesion_en(raiz).libro
    cuenta = cuentas.buscar(lib, "Ahorro en Dólares")
    assert cuenta.moneda == "USD" and cuentas.saldo(lib, cuenta.id) == 1200
    assert divisas.tipo(lib, "USD") == Decimal("18.5") and not lib.perfil.tipos_por_internet
    assert any(m.value == "US$1,200.00" for m in at.metric)
    assert any("≈ \\$22,200.00 · 1 USD = 18.5 MXN" in c.value for c in at.caption)
    assert not sin_internet                                                   # no se activó: no se consultó


def test_registrar_en_dolares_y_entre_monedas(raiz, con_dolares):
    at = abrir(_pagina("registrar"))
    next(s for s in at.selectbox if s.label == "Subcategoría").set_value(con_dolares["cat"]["ALIMENTOS"])
    next(s for s in at.selectbox if s.label == "Pagado con").set_value(con_dolares["dolares"])
    next(n for n in at.number_input if n.label == "Importe (en la moneda de la cuenta)").set_value(50.0)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("Gasto de US$50.00 guardado (≈ $900.00)" in t.value for t in at.toast)

    at.segmented_control(key="registrar_tipo").set_value("transferencia").run()
    next(s for s in at.selectbox if s.label == "Hacia la cuenta").set_value(con_dolares["dolares"])
    next(s for s in at.selectbox if s.label == "Desde la cuenta").set_value(con_dolares["debito"])
    next(n for n in at.number_input if n.label.startswith("Importe que sale")).set_value(1800.0)
    next(n for n in at.number_input if n.label.startswith("Lo que llegó")).set_value(99.0)
    boton(at, "Guardar").click().run()
    sin_errores(at)
    assert any("Transferencia de $1,800.00 guardada (llegaron US$99.00)" in t.value for t in at.toast)
    lib = sesion_en(raiz).libro
    assert cuentas.saldo(lib, con_dolares["dolares"]) == Decimal(1049)

    at = abrir(_pagina("historial"))
    sin_errores(at)
    tabla = at.dataframe[0].value
    assert "US$50.00" in list(tabla["En su moneda"]) and "US$99.00" in list(tabla["En su moneda"])


def test_ver_una_cuenta_en_dolares_y_el_resumen(raiz, con_dolares):
    at = abrir()
    sin_errores(at)
    assert any("$1,000.00 por tipo de cambio" in c.value for c in at.caption)     # 1,000 dólares de 17 a 18
    at = abrir(_pagina("cuentas"))
    next(b for b in at.button if b.key == f"ver_{con_dolares['dolares']}").click().run()
    sin_errores(at)
    assert any(m.label == "Saldo" and m.value == "US$1,000.00" for m in at.metric)
    assert any("Aquí todo va en USD" in c.value for c in at.caption)
    at = abrir(_pagina("contabilidad"))
    sin_errores(at)
    situacion = at.dataframe[0].value
    assert any("Diferencia por tipo de cambio · Dólares Ficticios" in c for c in situacion["Concepto"])
    for pestana in ("Resultados", "Flujo de efectivo", "Balanza de comprobación"):
        en_pestana(at, pestana, "contabilidad")
        sin_errores(at)
    for pagina in ("calendario", "inversiones", "salud", "graficas", "cierre"):
        sin_errores(abrir(_pagina(pagina)))


def test_configuracion_tipos_de_cambio(raiz, con_dolares, sin_internet):
    from motor import divisas

    at = abrir(_pagina("configuracion"))
    sin_errores(at)
    assert any(m.label == "USD" and m.value == "1 USD = 18 MXN" for m in at.metric)
    next(n for n in at.number_input if n.label == "Cuántos MXN vale 1").set_value(18.4)
    next(b for b in at.button if b.label == "Guardar" and "tipo_manual" in str(b.id)).click().run()
    sin_errores(at)
    assert divisas.tipo(sesion_en(raiz).libro, "USD") == Decimal("18.4")
    boton(at, "Traer ahora de internet").click().run()
    sin_errores(at)
    assert sin_internet and divisas.tipo(sesion_en(raiz).libro, "USD") == Decimal("18.4")   # lo tuyo manda
    at.toggle(key="configuracion_tipos_internet").set_value(True).run()
    sin_errores(at)
    assert sesion_en(raiz).libro.perfil.tipos_por_internet


def test_los_tipos_de_cambio_se_traen_solos_en_segundo_plano(raiz, con_dolares, sin_internet):
    from motor import divisas

    s = sesion_en(raiz)
    hoy = s.libro.hoy()
    with s.cambio() as lib:
        lib.quitar_tipo_cambio(f"USD:{hoy.isoformat()}")
        perfil.ajustar(lib, tipos_por_internet=True)
    at = abrir()
    from portal.componentes import divisas as portal_divisas

    en_curso = at.session_state[portal_divisas._HECHO]
    en_curso._hilo.join(5)
    at.run()                                                                 # al siguiente clic se guardan
    sin_errores(at)
    assert sin_internet == [{"USD": date(hoy.year, 1, 1)}]
    assert divisas.tipo(sesion_en(raiz).libro, "USD") == Decimal("18.25")
    assert at.session_state[portal_divisas._HECHO] == hoy                    # una vez al día
