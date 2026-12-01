"""Conversión entre entidades del motor y diccionarios JSON.

Es el formato estable que usan la base de datos, los respaldos y la
bitácora. Fechas en ISO 8601, importes en centavos enteros.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal

from motor.errores import ErrorDatos
from motor.libro import Libro
from motor.modelo import (
    Avaluo,
    Bien,
    Categoria,
    ClaseCategoria,
    Cuenta,
    Grupo,
    InversionPlazo,
    MetodoDepreciacion,
    Operacion,
    Meta,
    CierreMes,
    Comprobante,
    Regla,
    Aporte,
    ConceptoDeducible,
    Fiscal,
    Impuesto,
    PerfilImpuestos,
    Prestamo,
    Recurrente,
    OperacionValor,
    Partida,
    Perfil,
    Rubro,
    RUBROS_CONTABLES_BASE,
    RUBROS_CONTABLES_FIJOS,
    RubroContable,
    TipoCambio,
    TipoCuenta,
    TipoOperacion,
    TipoOperacionValor,
)

# Tipos de entidad, en el orden en que se cargan.
ENTIDADES = ("perfil", "grupo", "rubro", "categoria", "cuenta", "operacion", "valor", "plazo", "bien",
             "prestamo", "recurrente", "meta", "fiscal", "cierre", "regla", "comprobante", "rubro_contable",
             "tipo_cambio")
ID_PERFIL = "perfil"
ID_FISCAL = "fiscal"


def _fecha(valor: str | None) -> date | None:
    return date.fromisoformat(valor) if valor else None


def _momento(valor: str | None) -> datetime | None:
    return datetime.fromisoformat(valor) if valor else None


def _iso(valor: date | datetime | None) -> str | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.isoformat(timespec="seconds")
    return valor.isoformat()


# ---------------------------------------------------------------- a dict


def perfil_a_dict(p: Perfil) -> dict:
    return {"nombre": p.nombre, "moneda": p.moneda, "creado_en": _iso(p.creado_en),
            "respaldo_diario": p.respaldo_diario, "respaldos_a_conservar": p.respaldos_a_conservar,
            "periodo_inicial": p.periodo_inicial, "tema": p.tema, "icono": p.icono,
            "dias_para_reclamar": p.dias_para_reclamar, "clasificaciones": p.clasificaciones,
            "actualizar_precios": p.actualizar_precios, "tipos_por_internet": p.tipos_por_internet, "iva": str(p.iva), "ingreso_esperado": p.ingreso_esperado,
            "meta_ahorro": p.meta_ahorro, "plan_deudas": p.plan_deudas, "estrategia_deudas": p.estrategia_deudas,
            "salud_ignorados": list(p.salud_ignorados), "guia_oculta": p.guia_oculta,
            "hormiga_tope": p.hormiga_tope, "hormiga_fuera": list(p.hormiga_fuera), "hormiga_veces": p.hormiga_veces,
            "hormiga_porcentaje": p.hormiga_porcentaje}


def grupo_a_dict(g: Grupo) -> dict:
    return {"id": g.id, "nombre": g.nombre, "orden": g.orden}


def rubro_a_dict(r: Rubro) -> dict:
    return {"id": r.id, "nombre": r.nombre, "clase": r.clase.value, "orden": r.orden,
            **({"presupuesto": r.presupuesto} if r.presupuesto is not None else {})}


def categoria_a_dict(c: Categoria) -> dict:
    return {
        "id": c.id, "nombre": c.nombre, "clase": c.clase.value, "grupo_id": c.grupo_id,
        "activa": c.activa, "principal": c.principal, "orden": c.orden, "rubro_id": c.rubro_id,
        **({"secundario": True} if c.secundario else {}),
        **({"rubro_contable_id": c.rubro_contable_id} if c.rubro_contable_id else {}),
    }


def rubro_contable_a_dict(r: RubroContable) -> dict:
    return {"id": r.id, "nombre": r.nombre, "clase": r.clase.value, "orden": r.orden,
            **({"borrado": True} if r.borrado else {})}


def cuenta_a_dict(c: Cuenta) -> dict:
    return {
        "id": c.id, "nombre": c.nombre, "tipo": c.tipo.value, "fecha_creacion": _iso(c.fecha_creacion),
        "en_disponible": c.en_disponible, "activa": c.activa,
        "institucion": c.institucion, "notas": c.notas, "orden": c.orden,
        **({"divisa": c.moneda} if c.moneda else {}),
        "limite_credito": c.limite_credito, "dia_corte": c.dia_corte, "dia_pago": c.dia_pago,
        "dias_para_pagar": c.dias_para_pagar, "dias_habiles": c.dias_habiles, "recorrer_inhabil": c.recorrer_inhabil,
        **({"plusvalia_registrada": c.plusvalia_registrada} if c.plusvalia_registrada else {}),
        **({"tasa_anual": str(c.tasa_anual)} if c.tasa_anual is not None else {}),
        **({"cat": str(c.cat)} if c.cat is not None else {}),
        **({"tasa_incluye_iva": True} if c.tasa_incluye_iva else {}),
    }


def valor_a_dict(v: OperacionValor) -> dict:
    return {"id": v.id, "cuenta_id": v.cuenta_id, "fecha": _iso(v.fecha), "tipo": v.tipo.value, "simbolo": v.simbolo,
            "titulos": str(v.titulos), "precio": str(v.precio), "moneda": v.moneda,
            "tipo_cambio": str(v.tipo_cambio), "comision": str(v.comision), "notas": v.notas}


def plazo_a_dict(p: InversionPlazo) -> dict:
    return {"id": p.id, "cuenta_id": p.cuenta_id, "nombre": p.nombre, "fecha_inicio": _iso(p.fecha_inicio),
            "monto": p.monto, "tasa_anual": str(p.tasa_anual), "plazo_dias": p.plazo_dias, "notas": p.notas}


def operacion_a_dict(op: Operacion) -> dict:
    return {
        "id": op.id, "fecha": _iso(op.fecha), "tipo": op.tipo.value,
        "partidas": [
            {"importe": p.importe, "cuenta_id": p.cuenta_id, "categoria_id": p.categoria_id,
             **({"original": p.original} if p.original is not None else {})} for p in op.partidas
        ],
        "descripcion": op.descripcion, "notas": op.notas, "secuencia": op.secuencia,
        "creado_en": _iso(op.creado_en), "modificado_en": _iso(op.modificado_en),
        **({"msi": op.msi} if op.msi else {}),
        **({"liquida": op.liquida} if op.liquida else {}),
    }


# ---------------------------------------------------------------- desde dict


def perfil_desde_dict(d: dict) -> Perfil:
    return Perfil(nombre=d["nombre"], moneda=d.get("moneda", "MXN"), creado_en=_momento(d["creado_en"]),
                  respaldo_diario=d.get("respaldo_diario", True),
                  respaldos_a_conservar=d.get("respaldos_a_conservar", 10),
                  periodo_inicial=d.get("periodo_inicial", "mes_actual"), tema=d.get("tema", "claro"),
                  icono=d.get("icono", "claro"), dias_para_reclamar=d.get("dias_para_reclamar", 45),
                  clasificaciones=d.get("clasificaciones", 1),
                  actualizar_precios=d.get("actualizar_precios", False),
                  tipos_por_internet=d.get("tipos_por_internet", False), iva=Decimal(d.get("iva", "16")),
                  ingreso_esperado=d.get("ingreso_esperado"), meta_ahorro=d.get("meta_ahorro", 10),
                  plan_deudas=d.get("plan_deudas"), estrategia_deudas=d.get("estrategia_deudas", ""),
                  salud_ignorados=tuple(d.get("salud_ignorados", ())), guia_oculta=d.get("guia_oculta", False),
                  hormiga_tope=d.get("hormiga_tope"), hormiga_fuera=tuple(d.get("hormiga_fuera", ())),
                  hormiga_veces=d.get("hormiga_veces", 15), hormiga_porcentaje=d.get("hormiga_porcentaje", 10))


def grupo_desde_dict(d: dict) -> Grupo:
    return Grupo(id=d["id"], nombre=d["nombre"], orden=d.get("orden", 0))


def rubro_desde_dict(d: dict) -> Rubro:
    return Rubro(id=d["id"], nombre=d["nombre"], clase=ClaseCategoria(d["clase"]), orden=d.get("orden", 0),
                 presupuesto=d.get("presupuesto"))


def categoria_desde_dict(d: dict) -> Categoria:
    return Categoria(
        id=d["id"], nombre=d["nombre"], clase=ClaseCategoria(d["clase"]), grupo_id=d.get("grupo_id"),
        activa=d.get("activa", True), principal=d.get("principal", False), orden=d.get("orden", 0),
        rubro_id=d.get("rubro_id"),   # los datos anteriores a la 0.4 no tienen rubros (motor/catalogo.py)
        secundario=d.get("secundario", False), rubro_contable_id=d.get("rubro_contable_id"),
    )


def rubro_contable_desde_dict(d: dict) -> RubroContable:
    return RubroContable(id=d["id"], nombre=d["nombre"], clase=ClaseCategoria(d["clase"]), orden=d.get("orden", 0),
                         borrado=d.get("borrado", False))


def cuenta_desde_dict(d: dict) -> Cuenta:
    return Cuenta(
        id=d["id"], nombre=d["nombre"], tipo=TipoCuenta(d["tipo"]), fecha_creacion=_fecha(d["fecha_creacion"]),
        # Antes de TALLY 0.32 «moneda» no se usaba (siempre MXN): la de la cuenta va en «divisa» ("" = tu moneda).
        en_disponible=d["en_disponible"], moneda=d.get("divisa", ""), activa=d.get("activa", True),
        institucion=d.get("institucion", ""), notas=d.get("notas", ""), orden=d.get("orden", 0),
        limite_credito=d.get("limite_credito"), dia_corte=d.get("dia_corte"), dia_pago=d.get("dia_pago"),
        dias_para_pagar=d.get("dias_para_pagar"), dias_habiles=d.get("dias_habiles", False),
        recorrer_inhabil=d.get("recorrer_inhabil", True), plusvalia_registrada=d.get("plusvalia_registrada", 0),
        tasa_anual=Decimal(d["tasa_anual"]) if d.get("tasa_anual") is not None else None,
        cat=Decimal(d["cat"]) if d.get("cat") is not None else None,
        tasa_incluye_iva=d.get("tasa_incluye_iva", False),
    )


def valor_desde_dict(d: dict) -> OperacionValor:
    return OperacionValor(
        id=d["id"], cuenta_id=d["cuenta_id"], fecha=_fecha(d["fecha"]), tipo=TipoOperacionValor(d["tipo"]),
        simbolo=d["simbolo"], titulos=Decimal(d["titulos"]), precio=Decimal(d["precio"]), moneda=d.get("moneda", "MXN"),
        tipo_cambio=Decimal(d.get("tipo_cambio", "1")), comision=Decimal(d.get("comision", "0")), notas=d.get("notas", ""),
    )


def bien_a_dict(b: Bien) -> dict:
    return {"id": b.cuenta_id, "cuenta_id": b.cuenta_id, "clase": b.clase, "metodo": b.metodo.value,
            "vida_anios": str(b.vida_anios), "tasa_anual": str(b.tasa_anual), "rescate": str(b.rescate),
            "avaluos": [{"fecha": _iso(a.fecha), "valor": a.valor} for a in b.avaluos],
            "fecha_baja": _iso(b.fecha_baja) if b.fecha_baja else None, "operaciones_baja": list(b.operaciones_baja)}


def bien_desde_dict(d: dict) -> Bien:
    return Bien(
        cuenta_id=d["cuenta_id"], clase=d.get("clase", "otro"), metodo=MetodoDepreciacion(d["metodo"]),
        vida_anios=Decimal(d.get("vida_anios", "0")), tasa_anual=Decimal(d.get("tasa_anual", "0")),
        rescate=Decimal(d.get("rescate", "0")),
        avaluos=tuple(Avaluo(_fecha(a["fecha"]), a["valor"]) for a in d.get("avaluos", [])),
        fecha_baja=_fecha(d["fecha_baja"]) if d.get("fecha_baja") else None,
        operaciones_baja=tuple(d.get("operaciones_baja", [])),
    )


def prestamo_a_dict(p: Prestamo) -> dict:
    return {"id": p.cuenta_id, "cuenta_id": p.cuenta_id, "clase": p.clase, "monto": p.monto,
            "tasa_anual": str(p.tasa_anual), "plazo_meses": p.plazo_meses, "fecha_inicio": _iso(p.fecha_inicio),
            "iva": str(p.iva) if p.iva is not None else None, "pago_pactado": p.pago_pactado,
            "dia_pago": p.dia_pago, "cat": str(p.cat) if p.cat is not None else None,
            "primer_abono": _iso(p.primer_abono), "gasto_origen_id": p.gasto_origen_id,
            "frecuencia_abono": p.frecuencia_abono, "intervalo_dias": p.intervalo_dias, "cuota_abono": p.cuota_abono}


def recurrente_a_dict(r: Recurrente) -> dict:
    return {"id": r.id, "nombre": r.nombre, "tipo": r.tipo.value, "monto": r.monto, "cuenta_id": r.cuenta_id,
            "frecuencia": r.frecuencia, "inicio": _iso(r.inicio), "categoria_id": r.categoria_id,
            "destino_id": r.destino_id, "fin": _iso(r.fin), "suscripcion": r.suscripcion, "activa": r.activa,
            "notas": r.notas, "monto_2": r.monto_2, "fin_de_semana": r.fin_de_semana}


def recurrente_desde_dict(d: dict) -> Recurrente:
    return Recurrente(
        id=d["id"], nombre=d["nombre"], tipo=TipoOperacion(d["tipo"]), monto=d["monto"], cuenta_id=d["cuenta_id"],
        frecuencia=d["frecuencia"], inicio=_fecha(d["inicio"]), categoria_id=d.get("categoria_id"),
        destino_id=d.get("destino_id"), fin=_fecha(d.get("fin")), suscripcion=d.get("suscripcion", False),
        activa=d.get("activa", True), notas=d.get("notas", ""), monto_2=d.get("monto_2"),
        fin_de_semana=d.get("fin_de_semana", ""),
    )


def meta_a_dict(m: Meta) -> dict:
    return {"id": m.id, "nombre": m.nombre, "objetivo": m.objetivo, "cuenta_id": m.cuenta_id,
            "fecha_limite": _iso(m.fecha_limite), "emergencia": m.emergencia, "creada": _iso(m.creada),
            "activa": m.activa, "notas": m.notas,
            "aportes": [{"fecha": _iso(a.fecha), "centavos": a.centavos, "operacion_id": a.operacion_id}
                        for a in m.aportes]}


def meta_desde_dict(d: dict) -> Meta:
    return Meta(
        id=d["id"], nombre=d["nombre"], objetivo=d["objetivo"], cuenta_id=d.get("cuenta_id"),
        fecha_limite=_fecha(d.get("fecha_limite")), emergencia=d.get("emergencia", False),
        creada=_fecha(d.get("creada")), activa=d.get("activa", True), notas=d.get("notas", ""),
        aportes=tuple(Aporte(_fecha(a["fecha"]), a["centavos"], a.get("operacion_id", ""))
                      for a in d.get("aportes", [])),
    )


def _decimal(valor) -> Decimal | None:
    return Decimal(valor) if valor is not None else None


def comprobante_a_dict(c: Comprobante) -> dict:
    return {"id": c.id, "operacion_id": c.operacion_id, "nombre": c.nombre, "tipo": c.tipo, "tamano": c.tamano,
            "huella": c.huella, "agregado": _iso(c.agregado)}


def comprobante_desde_dict(d: dict) -> Comprobante:
    return Comprobante(id=d["id"], operacion_id=d["operacion_id"], nombre=d["nombre"], tipo=d["tipo"],
                       tamano=int(d["tamano"]), huella=d["huella"], agregado=_momento(d.get("agregado")))


def regla_a_dict(r: Regla) -> dict:
    return {"id": r.id, "texto": r.texto, "categoria_id": r.categoria_id, "cuenta_id": r.cuenta_id,
            "activa": r.activa, "creada": _iso(r.creada)}


def regla_desde_dict(d: dict) -> Regla:
    return Regla(id=d["id"], texto=d["texto"], categoria_id=d["categoria_id"], cuenta_id=d.get("cuenta_id"),
                 activa=d.get("activa", True), creada=_fecha(d.get("creada")))


def cierre_a_dict(c: CierreMes) -> dict:
    return {"id": c.id, "cerrado_en": c.cerrado_en.isoformat(), "ingresos": c.ingresos, "gastos": c.gastos,
            "patrimonio": c.patrimonio, "movimientos": c.movimientos, "notas": c.notas}


def cierre_desde_dict(d: dict) -> CierreMes:
    return CierreMes(id=d["id"], cerrado_en=_momento(d["cerrado_en"]), ingresos=d["ingresos"], gastos=d["gastos"],
                     patrimonio=d["patrimonio"], movimientos=d["movimientos"], notas=d.get("notas", ""))


def fiscal_a_dict(f: Fiscal) -> dict:
    return {
        "id": ID_FISCAL, "tope_total": f.tope_total,
        "tope_porcentaje": str(f.tope_porcentaje) if f.tope_porcentaje is not None else None, "notas": f.notas,
        "conceptos": [{"id": c.id, "nombre": c.nombre, "subcategorias": list(c.subcategorias),
                       "porcentaje": str(c.porcentaje), "tope": c.tope, "sin_efectivo": c.sin_efectivo,
                       "notas": c.notas, "fuera_del_tope": c.fuera_del_tope} for c in f.conceptos],
        "perfiles": [{"id": p.id, "nombre": p.nombre, "notas": p.notas,
                      "impuestos": [{"nombre": i.nombre, "tasa": str(i.tasa), "sobre": i.sobre,
                                     "retenido": i.retenido, **({"a_cargo": True} if i.a_cargo else {})}
                                    for i in p.impuestos],
                      **({"subcategorias": list(p.subcategorias), "registro": p.registro,
                          "frecuencia": p.frecuencia, "dia_limite": p.dia_limite, "meses_despues": p.meses_despues,
                          "recordatorio_desde": _iso(p.recordatorio_desde) if p.recordatorio_desde else None}
                         if p.frecuencia or p.subcategorias else {})} for p in f.perfiles],
        **({"pagados": list(f.pagados)} if f.pagados else {}),
    }


def fiscal_desde_dict(d: dict) -> Fiscal:
    return Fiscal(
        conceptos=tuple(ConceptoDeducible(c["id"], c["nombre"], tuple(c.get("subcategorias", [])),
                                          Decimal(c.get("porcentaje", "100")), c.get("tope"),
                                          c.get("sin_efectivo", False), c.get("notas", ""),
                                          c.get("fuera_del_tope", False))
                        for c in d.get("conceptos", [])),
        perfiles=tuple(PerfilImpuestos(p["id"], p["nombre"],
                                       tuple(Impuesto(i["nombre"], Decimal(i["tasa"]), i.get("sobre", ""),
                                                      i.get("retenido", False), i.get("a_cargo", False))
                                             for i in p.get("impuestos", [])),
                                       p.get("notas", ""), tuple(p.get("subcategorias", ())),
                                       p.get("registro", "recibido"), p.get("frecuencia", ""),
                                       int(p.get("dia_limite", 17)), int(p.get("meses_despues", 1)),
                                       _fecha(p["recordatorio_desde"]) if p.get("recordatorio_desde") else None)
                       for p in d.get("perfiles", [])),
        tope_total=d.get("tope_total"), tope_porcentaje=_decimal(d.get("tope_porcentaje")), notas=d.get("notas", ""),
        pagados=tuple(d.get("pagados", ())),
    )


def tipo_cambio_a_dict(t: TipoCambio) -> dict:
    return {"id": t.id, "moneda": t.moneda, "fecha": _iso(t.fecha), "tipo": str(t.tipo),
            **({"manual": True} if t.manual else {})}


def tipo_cambio_desde_dict(d: dict) -> TipoCambio:
    return TipoCambio(moneda=d["moneda"], fecha=_fecha(d["fecha"]), tipo=Decimal(d["tipo"]),
                      manual=d.get("manual", False))


def prestamo_desde_dict(d: dict) -> Prestamo:
    return Prestamo(
        cuenta_id=d["cuenta_id"], clase=d.get("clase", "otro"), monto=d["monto"],
        tasa_anual=Decimal(d["tasa_anual"]), plazo_meses=d["plazo_meses"], fecha_inicio=_fecha(d["fecha_inicio"]),
        iva=Decimal(d["iva"]) if d.get("iva") is not None else None, pago_pactado=d.get("pago_pactado"),
        dia_pago=d.get("dia_pago"), cat=Decimal(d["cat"]) if d.get("cat") is not None else None,
        primer_abono=_fecha(d.get("primer_abono")), gasto_origen_id=d.get("gasto_origen_id", ""),
        frecuencia_abono=d.get("frecuencia_abono", "quincenal"), intervalo_dias=d.get("intervalo_dias", 0),
        cuota_abono=d.get("cuota_abono", 0),
    )


def plazo_desde_dict(d: dict) -> InversionPlazo:
    return InversionPlazo(
        id=d["id"], cuenta_id=d["cuenta_id"], nombre=d["nombre"], fecha_inicio=_fecha(d["fecha_inicio"]),
        monto=d["monto"], tasa_anual=Decimal(d["tasa_anual"]), plazo_dias=d["plazo_dias"], notas=d.get("notas", ""),
    )


def operacion_desde_dict(d: dict) -> Operacion:
    return Operacion(
        id=d["id"], fecha=_fecha(d["fecha"]), tipo=TipoOperacion(d["tipo"]),
        partidas=tuple(
            Partida(importe=p["importe"], cuenta_id=p.get("cuenta_id"), categoria_id=p.get("categoria_id"),
                    original=p.get("original"))
            for p in d["partidas"]
        ),
        descripcion=d.get("descripcion", ""), notas=d.get("notas", ""), secuencia=d.get("secuencia", 0),
        creado_en=_momento(d.get("creado_en")), modificado_en=_momento(d.get("modificado_en")),
        msi=d.get("msi", 0),
        liquida=d.get("liquida", ""),
    )


# ---------------------------------------------------------------- libro

Instantanea = dict[str, dict[str, dict]]
"""``{tipo_de_entidad: {id: datos}}``: el estado completo de un libro."""


class Memoria:
    """Recuerda la versión en diccionario de cada movimiento, por identidad del objeto (los movimientos son
    inmutables: si cambian, el libro guarda un objeto nuevo). Así guardar un cambio no vuelve a convertir los
    miles de movimientos que no cambiaron, y deshacer reutiliza los mismos objetos."""

    def __init__(self) -> None:
        self._ops: dict[str, tuple[Operacion, dict]] = {}

    def a_dict(self, op: Operacion) -> dict:
        previo = self._ops.get(op.id)
        if previo is not None and previo[0] is op:
            return previo[1]
        datos = operacion_a_dict(op)
        self._ops[op.id] = (op, datos)
        return datos

    def desde_dict(self, datos: dict) -> Operacion:
        previo = self._ops.get(datos.get("id"))
        if previo is not None and previo[1] is datos:
            return previo[0]
        op = operacion_desde_dict(datos)
        self._ops[op.id] = (op, datos)
        return op

    def olvidar_otros(self, ids) -> None:
        """Deja solo los movimientos que siguen existiendo."""
        if len(self._ops) > len(ids):
            self._ops = {i: v for i, v in self._ops.items() if i in ids}


def instantanea(libro: Libro, memoria: Memoria | None = None) -> Instantanea:
    if memoria is not None:
        operaciones = {op.id: memoria.a_dict(op) for op in libro.operaciones()}
        memoria.olvidar_otros(operaciones)
    else:
        operaciones = {op.id: operacion_a_dict(op) for op in libro.operaciones()}
    return {
        "perfil": {ID_PERFIL: perfil_a_dict(libro.perfil)} if libro.perfil else {},
        "grupo": {g.id: grupo_a_dict(g) for g in libro.grupos()},
        "rubro": {r.id: rubro_a_dict(r) for r in libro.rubros()},
        "categoria": {c.id: categoria_a_dict(c) for c in libro.categorias()},
        "cuenta": {c.id: cuenta_a_dict(c) for c in libro.cuentas()},
        "operacion": operaciones,
        "valor": {v.id: valor_a_dict(v) for v in libro.valores()},
        "plazo": {p.id: plazo_a_dict(p) for p in libro.plazos()},
        "bien": {b.id: bien_a_dict(b) for b in libro.bienes()},
        "prestamo": {p.id: prestamo_a_dict(p) for p in libro.prestamos()},
        "recurrente": {r.id: recurrente_a_dict(r) for r in libro.recurrentes()},
        "meta": {m.id: meta_a_dict(m) for m in libro.metas()},
        "fiscal": {ID_FISCAL: fiscal_a_dict(libro.fiscal)} if libro.fiscal != Fiscal() else {},
        "cierre": {c.id: cierre_a_dict(c) for c in libro.cierres()},
        "regla": {r.id: regla_a_dict(r) for r in libro.reglas()},
        "comprobante": {c.id: comprobante_a_dict(c) for c in libro.comprobantes()},
        "rubro_contable": {r.id: rubro_contable_a_dict(r) for r in libro.rubros_contables_propios()},
        "tipo_cambio": {t.id: tipo_cambio_a_dict(t) for t in libro.tipos_cambio()},
    }


def libro_desde_instantanea(
    datos: Instantanea, secuencia: int = 0, *, reloj: Callable[[], datetime] | None = None,
    memoria: Memoria | None = None,
) -> Libro:
    """Reconstruye un libro y verifica que esté íntegro; si no, ``ErrorDatos``."""
    try:
        perfil = datos.get("perfil", {}).get(ID_PERFIL)
        libro = Libro.desde_estado(
            perfil=perfil_desde_dict(perfil) if perfil else None,
            grupos=[grupo_desde_dict(d) for d in datos.get("grupo", {}).values()],
            categorias=[categoria_desde_dict(d) for d in datos.get("categoria", {}).values()],
            rubros=[rubro_desde_dict(d) for d in datos.get("rubro", {}).values()],
            cuentas=[cuenta_desde_dict(d) for d in datos.get("cuenta", {}).values()],
            operaciones=[(memoria.desde_dict if memoria else operacion_desde_dict)(d)
                         for d in datos.get("operacion", {}).values()],
            valores=[valor_desde_dict(d) for d in datos.get("valor", {}).values()],
            plazos=[plazo_desde_dict(d) for d in datos.get("plazo", {}).values()],
            bienes=[bien_desde_dict(d) for d in datos.get("bien", {}).values()],
            prestamos=[prestamo_desde_dict(d) for d in datos.get("prestamo", {}).values()],
            recurrentes=[recurrente_desde_dict(d) for d in datos.get("recurrente", {}).values()],
            metas=[meta_desde_dict(d) for d in datos.get("meta", {}).values()],
            fiscal=fiscal_desde_dict(datos["fiscal"][ID_FISCAL]) if datos.get("fiscal") else None,
            cierres=[cierre_desde_dict(d) for d in datos.get("cierre", {}).values()],
            reglas=[regla_desde_dict(d) for d in datos.get("regla", {}).values()],
            comprobantes=[comprobante_desde_dict(d) for d in datos.get("comprobante", {}).values()],
            rubros_contables=[rubro_contable_desde_dict(d) for d in datos.get("rubro_contable", {}).values()],
            tipos_cambio=[tipo_cambio_desde_dict(d) for d in datos.get("tipo_cambio", {}).values()],
            secuencia=secuencia,
            reloj=reloj,
        )
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as error:
        raise ErrorDatos(f"Los datos guardados están dañados o incompletos ({error}).") from error
    problemas = verificar_integridad(libro)
    if problemas:
        raise ErrorDatos("Los datos guardados no cuadran: " + "; ".join(problemas[:5]))
    return libro


def verificar_integridad(libro: Libro) -> list[str]:
    """Problemas estructurales del libro (vacía si todo está bien)."""
    problemas = []
    cuentas = {c.id for c in libro.cuentas()}
    categorias = {c.id for c in libro.categorias()}
    grupos = {g.id for g in libro.grupos()}
    rubros = {r.id: r for r in libro.rubros()}
    for rubro in rubros.values():
        if rubro.clase is ClaseCategoria.SISTEMA:
            problemas.append(f"la categoría «{rubro.nombre}» no puede ser del sistema")
    contables = {r.id: r for r in libro.rubros_contables()}
    base = {r.id: r for r in RUBROS_CONTABLES_BASE}
    for rubro in libro.rubros_contables_propios():
        if rubro.clase not in (ClaseCategoria.INGRESO, ClaseCategoria.GASTO):
            problemas.append(f"el rubro contable «{rubro.nombre}» debe ser de ingreso o de gasto")
        elif rubro.id in base and rubro.clase is not base[rubro.id].clase:
            problemas.append(f"el rubro contable «{rubro.nombre}» de TALLY cambió de tipo")
        elif rubro.borrado and rubro.id not in base:
            problemas.append(f"el rubro contable «{rubro.nombre}» está borrado pero no es de TALLY")
        elif rubro.borrado and rubro.id in RUBROS_CONTABLES_FIJOS:
            problemas.append(f"el rubro contable «{rubro.nombre}» no se puede borrar")
    for categoria in libro.categorias():
        if categoria.rubro_contable_id is not None:
            contable = contables.get(categoria.rubro_contable_id)
            if contable is None:
                problemas.append(f"la subcategoría «{categoria.nombre}» apunta a un rubro contable inexistente")
            elif contable.clase is not categoria.clase:
                problemas.append(f"la subcategoría «{categoria.nombre}» no es del mismo tipo que su rubro contable")
        if categoria.grupo_id is not None and categoria.grupo_id not in grupos:
            problemas.append(f"la subcategoría «{categoria.nombre}» apunta a una clasificación inexistente")
        if categoria.rubro_id is not None:
            rubro = rubros.get(categoria.rubro_id)
            if rubro is None:
                problemas.append(f"la subcategoría «{categoria.nombre}» apunta a una categoría inexistente")
            elif rubro.clase is not categoria.clase:
                problemas.append(f"la subcategoría «{categoria.nombre}» no es del mismo tipo que su categoría")
    for registro in [*libro.valores(), *libro.plazos()]:
        if registro.cuenta_id not in cuentas:
            problemas.append("una compra de títulos o inversión a plazo usa una cuenta inexistente")
    for prestamo in libro.prestamos():
        if libro.cuenta(prestamo.cuenta_id).tipo is not TipoCuenta.PRESTAMO:
            problemas.append(f"«{libro.cuenta(prestamo.cuenta_id).nombre}» tiene datos de préstamo pero no lo es")
    for bien in libro.bienes():
        if libro.cuenta(bien.cuenta_id).tipo is not TipoCuenta.BIEN:
            problemas.append(f"«{libro.cuenta(bien.cuenta_id).nombre}» tiene datos de bien pero no es un bien")
    operaciones = {op.id for op in libro.operaciones()}
    for c in libro.comprobantes():
        if c.operacion_id not in operaciones:
            problemas.append(f"el comprobante «{c.nombre}» es de un movimiento que ya no existe")
    for regla in libro.reglas():
        if regla.categoria_id not in categorias:
            problemas.append(f"la regla «{regla.texto}» usa una categoría inexistente")
        if regla.cuenta_id is not None and regla.cuenta_id not in cuentas:
            problemas.append(f"la regla «{regla.texto}» usa una cuenta inexistente")
    for op in libro.operaciones():
        if sum(p.importe for p in op.partidas) != 0:
            problemas.append(f"el movimiento del {op.fecha} no suma cero")
        for p in op.partidas:
            if p.cuenta_id is not None and p.cuenta_id not in cuentas:
                problemas.append(f"el movimiento del {op.fecha} usa una cuenta inexistente")
            if p.categoria_id is not None and p.categoria_id not in categorias:
                problemas.append(f"el movimiento del {op.fecha} usa una categoría inexistente")
    return problemas

