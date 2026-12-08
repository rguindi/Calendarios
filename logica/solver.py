# -*- coding: utf-8 -*-
"""
M2 — Solver de asignación de guardias (§5 del PLAN.md, Rev. 2).

Port de `referencia/solver_2027.py` a módulo genérico con las diferencias
Rev. 2:

- pool de parejas = TODOS los sábados (incl. sábados-festivo, D11),
- bloqueos de 72 h alrededor de cada guardia de sábado en `libre()` (D11),
- cuotas fijas 6/6/6 con festivos `f` y relleno LMX por debajo del objetivo
  (D9/D10),
- compensación de parejas con jueves festivo (+1 jueves normal, §5-F4c).

Fases: F1 calendario (en `calendario.py`) · F3 cuotas (`cuotas.py`) ·
F4 equipo (parejas → resto de categorías → compensación) · F5 área ·
F6 bolsa. La validación F7 vive en `validar_resultado.py`.
"""

from __future__ import annotations

import datetime
import collections
import random
from dataclasses import dataclass, field

from .calendario import Calendario, Dia
from .cuotas import Cuotas, calcular_cuotas, factibilidad

LETRAS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
VACIO = "#vacio"        # entidad «Vacío» en el reparto de especiales (R20b)


# ---------------------------------------------------------------------------
# Estado por enfermera
# ---------------------------------------------------------------------------

class Estado:
    """Contadores de cuotas y horas de UNA enfermera."""

    def __init__(self) -> None:
        self.fechas: set[datetime.date] = set()
        self.cont: dict[str, int] = {"S": 0, "D": 0, "V": 0, "J": 0, "F": 0, "LMX": 0}
        self.horas: int = 0

    @property
    def total(self) -> int:
        return sum(self.cont.values())

    def put(self, dia: Dia) -> None:
        """Registra una guardia y acumula su categoría de cuota (Rev. 2)."""
        self.fechas.add(dia.fecha)
        self.horas += dia.horas
        self.cont[categoria_dia(dia)] += 1


def categoria_dia(dia: Dia) -> str:
    """Categoría de cuota de un día (Rev. 2): sábado-festivo → 'S' (D11);
    festivo no sábado → 'F'; resto por weekday."""
    if dia.weekday == 5:
        return "S"                       # todo sábado, festivo o no, es un "sábado"
    if dia.festivo:
        return "F"
    if dia.weekday == 6:
        return "D"
    if dia.weekday == 4:
        return "V"
    if dia.weekday == 3:
        return "J"
    return "LMX"


def libre(estados: dict[str, Estado], nombre: str, fecha: datetime.date) -> bool:
    """¿Puede `nombre` tener guardia ese día? — descanso de 72 h alrededor de
    los sábados propios (D11) y no-consecutividad (§3.5), a nivel de día:

    - respecto de un SÁBADO propio existente: bloqueados −2, −1 y +1…+4
      (el jueves +5 es su pareja y está permitido),
    - respecto de un JUEVES propio existente: bloqueados −1, +1 y el sábado +2,
    - el resto de guardias existentes: bloqueados ±1 (no consecutivos).
    """
    st = estados[nombre]
    if fecha in st.fechas:
        return False
    for dd_ in st.fechas:
        k = (fecha - dd_).days
        wd = dd_.weekday()
        if wd == 5:                                   # sábado propio existente
            if k in (-2, -1, 1, 2, 3, 4):
                return False
        elif wd == 3:                                 # jueves propio existente
            if k in (-1, 1, 2):
                return False
        elif k in (-1, 1):                            # resto: no consecutivos
            return False
    return True


def elegir(candidatas: list[str], estados: dict[str, Estado], clave: str,
           fecha: datetime.date) -> str:
    """Enfermera con menos guardias de la categoría (empate: menos total y,
    a igualdad, la MÁS ESPACIADA — mayor distancia a su guardia más próxima;
    nota 2 del 17/11/2026: el desempate del modelo 2027 prefería la menor
    distancia, lo que agrupaba las guardias)."""
    def orden(n: str) -> tuple:
        st = estados[n]
        gap = min((abs((fecha - f).days) for f in st.fechas), default=999)
        return (st.cont[clave], st.total, -gap, n)
    return min(candidatas, key=orden)


def reparto_proporcional(conts: dict[str, dict[str, int]]) -> bool:
    """True si el reparto de categorías entre las enfermeras es proporcional:
    la menor ≥ 70 % de la mayor en cada categoría (atrapa el caso «23
    sábados y 10 domingos»); tolera categorías con pocas celdas libres
    (menos de 8 en total) y grupos de una sola enfermera."""
    for clave in ("S", "D", "V", "J", "F", "LMX"):
        valores = [c.get(clave, 0) for c in conts.values()]
        if max(valores) >= 8 and min(valores) * 10 < max(valores) * 7:
            return False
    return True


# ---------------------------------------------------------------------------
# Resultado
# ---------------------------------------------------------------------------

@dataclass
class Asignacion:
    """Salida del solver: celdas por enfermera + bolsa «Vacío» (D5)."""

    anio: int
    equipo: dict[str, list[str]]      # letra → fechas ISO ordenadas
    area: dict[str, list[str]]        # 'R1'… → fechas ISO ordenadas
    bolsa: list[dict]                 # [{'fecha': ISO, 'celda': i, 'horas': h}]
    festivos: list[str]               # festivos efectivos del año (ISO)
    informe: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------

def _pares_seguidos(fechas: set[datetime.date]) -> int:
    """Nº de parejas de días consecutivos dentro de un conjunto de fechas."""
    return sum(1 for f in fechas
               if f + datetime.timedelta(days=1) in fechas)


def findes_del_mes(anio: int, mes: int) -> list[frozenset[datetime.date]]:
    """R28: los viernes-sábado-domingo cuyos tres días caen en el mes."""
    salida = []
    d = datetime.date(anio, mes, 1)
    while d.month == mes:
        trio = [d + datetime.timedelta(days=k) for k in range(3)]
        if d.weekday() == 4 and trio[-1].month == mes:
            salida.append(frozenset(trio))
        d += datetime.timedelta(days=1)
    return salida


class Solver:
    def __init__(self, cal: Calendario, n_equipo: int, n_area: int, modulos: int,
                 horas_equipo: int, cuotas: Cuotas, horas_area: int = 0):
        self.cal = cal
        self.n_equipo = n_equipo
        self.n_area = n_area
        self.modulos = modulos
        self.horas_equipo = horas_equipo
        self.horas_area = horas_area        # 0 = sin límite (cubren celdas libres)
        self.cuotas = cuotas
        # Semilla fija por año para que el resultado sea reproducible.
        # (Los rellenos ya no usan orden aleatorio: procesan los días de más
        # aislados a más rodeados, `_orden_espaciado`, nota del 17/11/2026;
        # el rng queda para la sonda y los intentos del área.)
        self.rng = random.Random(cal.anio)
        self.equipo = [LETRAS[i] for i in range(n_equipo)]
        self.area = [f"R{i + 1}" for i in range(n_area)]
        self.eq: dict[str, Estado] = {n: Estado() for n in self.equipo}
        self.ar: dict[str, Estado] = {n: Estado() for n in self.area}
        # Rev. 7: ya no hay grupos NAV/SS entre las letras — cada enfermera
        # de equipo hace MÁXIMO UN especial al año (R12c), y en el área quien
        # acabe con dos los reparte entre Navidad y Semana Santa (R12d).
        self.plan_eq: dict[datetime.date, int] = cal.celdas_equipo_especiales(
            modulos, n_equipo)

        # celdas por fecha: lista de `modulos` casillas None ('eq', n) / ('ar', n)
        self.celdas: dict[datetime.date, list[tuple[str, str] | None]] = {
            dd.fecha: [None] * modulos for dd in cal.dias}
        self.finde = {m: findes_del_mes(cal.anio, m) for m in range(1, 13)}

    # -- registro ----------------------------------------------------------
    def put(self, grupo: str, nombre: str, fecha: datetime.date) -> None:
        dia = self.cal.por_fecha(fecha)
        (self.eq if grupo == "eq" else self.ar)[nombre].put(dia)
        celdas = self.celdas[fecha]
        i = next(i for i, v in enumerate(celdas) if v is None)
        celdas[i] = (grupo, nombre)

    def equipo_en_dia(self, fecha: datetime.date) -> list[str]:
        return [c[1] for c in self.celdas[fecha] if c and c[0] == "eq"]

    def area_en_dia(self, fecha: datetime.date) -> list[str]:
        return [c[1] for c in self.celdas[fecha] if c and c[0] == "ar"]

    def hueco(self, fecha: datetime.date) -> bool:
        return any(v is None for v in self.celdas[fecha])

    def eq_permitidas(self, dia: Dia) -> int:
        """Celdas de EQUIPO del día: m; en festivos especiales, el reparto
        mitad/mitad del plan (R12)."""
        if dia.grupo_especial is not None:
            return self.plan_eq[dia.fecha]
        return self.modulos

    def area_max(self, dia: Dia) -> int:
        """Celdas de ÁREA admisibles: en especiales, las que no son de equipo."""
        if dia.grupo_especial is not None:
            return self.modulos - self.plan_eq[dia.fecha]
        return self.modulos

    def cabe_eq(self, dia: Dia) -> bool:
        return len(self.equipo_en_dia(dia.fecha)) < self.eq_permitidas(dia)

    def puede_eq(self, nombre: str, dia: Dia) -> bool:
        """R12c (Rev. 7): una enfermera de equipo hace MÁXIMO UN festivo
        especial al año (NAV o SS, indistinto). El caso imposible (más
        celdas de especial que letras) lo resuelve `especiales` con su
        reserva; aquí se bloquea a quien ya tenga uno."""
        if (dia.grupo_especial is not None
                and self.n_especiales(self.eq[nombre].fechas) >= 1):
            return False
        return (self.cabe_eq(dia)
                and nombre not in self.equipo_en_dia(dia.fecha)
                and libre(self.eq, nombre, dia.fecha))

    # -- F4a: parejas sábado → jueves +5 ------------------------------------
    def _orden_espaciado(self, dias: list[Dia]) -> list[Dia]:
        """Nota del 17/11/2026: orden de procesamiento de los días de un
        relleno por sucesión de baja discrepancia (razón áurea): cualquier
        PREFIJO del orden queda repartido uniformemente por todo el año.
        Así, se agoten las cuotas donde se agoten, las guardias del equipo
        — y los días que quedan libres para el área y la bolsa «Vacío», que
        son el resto del orden — quedan lo más separadas posibles. (El
        shuffle aleatorio anterior agrupaba los días libres; la inserción
        max-min sesgaba hacia el principio del año.) Determinista."""
        phi = 0.6180339887498949
        return sorted(dias, key=lambda dd: ((dd.fecha.toordinal() * phi) % 1,
                                            dd.fecha))

    def parejas(self) -> None:
        """Pareja emblemática (§3.3): TODO sábado del pool lleva su jueves +5
        de la misma enfermera; los sábados-festivo también (D11)."""
        fin = datetime.date(self.cal.anio, 12, 31)
        pool = list(self.cal.dias_de("S"))      # sábados emparejables (cronológico)
        npairs = self.cuotas.sabados * self.n_equipo
        dobles = max(0, npairs - len(pool))
        if self.modulos == 2 and dobles:
            paso = len(pool) / dobles
            con_doble = {pool[int(round((k + 0.5) * paso))].fecha
                         for k in range(dobles)}
        else:
            con_doble = set()
        # nota del 17/11/2026: sábados de más aislados a más rodeados, para
        # que los sábados con pareja — y los que quedan libres — se repartan
        pool = self._orden_espaciado(pool)

        for dd in pool:
            sat = dd.fecha
            jt = sat + datetime.timedelta(days=5)
            if jt > fin:
                continue
            dia_jt = self.cal.por_fecha(jt)
            k = 2 if sat in con_doble else 1
            k = min(k, self.modulos, self.eq_permitidas(dd), self.eq_permitidas(dia_jt))
            cands = [n for n in self.equipo
                     if self.eq[n].cont["S"] < self.cuotas.sabados
                     and self.puede_eq(n, dd) and self.puede_eq(n, dia_jt)]
            # desempate espaciado (nota 2): preferir la enfermera cuya guardia
            # más próxima esté más lejos del sábado
            cands.sort(key=lambda n: (
                self.eq[n].cont["S"], self.eq[n].total,
                -min((abs((sat - f).days) for f in self.eq[n].fechas),
                     default=999), n))
            for n in cands[:k]:
                self.put("eq", n, sat)
                self.put("eq", n, jt)

        self.parejas_reparacion(pool)
        # Nota del 18/11/2026: las parejas que se completan en la pasada de
        # reparación también pueden caer en jueves festivo y hay que
        # compensarlas (R22). Se recalculan todas al final en vez de fiarse
        # del registro de la primera pasada: así ninguna enfermera se queda
        # con 5 jueves porque su pareja festiva entró en la reparación.
        jueves_fest = {
            n: sum(1 for f in self.eq[n].fechas
                   if f.weekday() == 3
                   and self.cal.por_fecha(f).festivo)
            for n in self.equipo}
        self.compensar_jueves_festivo(jueves_fest)

    def parejas_reparacion(self, pool: list[Dia]) -> None:
        """Pasada de reparación: enfermeras con sábados pendientes → completar
        en sábados con hueco cuyo jueves +5 esté libre, aunque haya que relajar
        un bloqueo del jueves (la guardia del sábado se mantiene)."""
        fin = datetime.date(self.cal.anio, 12, 31)
        for n in self.equipo:
            while self.eq[n].cont["S"] < self.cuotas.sabados:
                sats_propios = {f for f in self.eq[n].fechas if f.weekday() == 5}
                libres = []
                for dd in pool:
                    s, jt = dd.fecha, dd.fecha + datetime.timedelta(days=5)
                    if (s > fin or s in sats_propios or s in self.eq[n].fechas
                            or jt > fin or jt in self.eq[n].fechas):
                        continue
                    dj = self.cal.por_fecha(jt)
                    if (self.cabe_eq(dd) and self.cabe_eq(dj)
                            and self.puede_eq(n, dd) and self.puede_eq(n, dj)):
                        libres.append(dd)
                if not libres:
                    break
                self.put("eq", n, libres[0].fecha)
                self.put("eq", n, libres[0].fecha + datetime.timedelta(days=5))

    def compensar_jueves_festivo(self, jueves_fest: dict[str, int]) -> None:
        """Pareja con jueves festivo → +1 jueves ORDINARIO para la misma
        enfermera (precedente 2027: sáb 20/3 → jue 25/3, compensada con
        otro jueves; §3.3 y §5-F4c).

        Se prefiere un jueves cuyos días vecinos NO sean festivos de pool F:
        un jueves junto a un festivo (p. ej. 30/12 → bloquearía el 31/12)
        quemaría la única celta festiva que le queda a la enfermera."""
        if not jueves_fest:
            return
        pool_f = {dd.fecha for dd in self.cal.dias_de("F")}
        orden = self.cal.dias_de("Jordinarios")
        for n, cuantos in jueves_fest.items():
            for _ in range(cuantos):
                if self.eq[n].cont["J"] >= self.cuotas.jueves:
                    break
                cands = [dd for dd in orden if self.puede_eq(n, dd)]
                if not cands:
                    break

                def penal(dd: Dia) -> tuple:
                    vecinos = {dd.fecha + datetime.timedelta(days=o)
                               for o in (-2, -1, 1, 2)}
                    vecinos.add(dd.fecha + datetime.timedelta(days=2))
                    quema = sum(1 for f_ in vecinos if f_ in pool_f)
                    lejos = min((dd.fecha - f).days for f in self.eq[n].fechas)
                    return (quema, -abs(lejos), dd.fecha)

                dd = min(cands, key=penal)
                self.put("eq", n, dd.fecha)

    # -- F4b: resto de categorías -------------------------------------------
    def especiales(self) -> None:
        """Festivos especiales (R11/R12b): cada celda de equipo asignada según el
        plan mitad/mitad. Va tras las parejas, para que sus sábados y jueves
        ya estén cubiertos, y antes del resto de categorías.

        Rev. 7 (R12c): cada letra hace MÁXIMO UN especial al año, de cualquier
        grupo — se cubren las celdas con las letras a cero y solo cuando
        sobran celdas para las letras (matemáticamente imposible el reparto
        de 1 por letra, p. ej. 5 celdas y 4 letras) repite la que menos
        especiales tenga."""
        dias = [dd for dd in self.cal.dias_de("F") if dd.grupo_especial is not None]
        self.rng.shuffle(dias)
        for dd in dias:
            while len(self.equipo_en_dia(dd.fecha)) < self.eq_permitidas(dd):
                cands = [n for n in self.equipo
                         if self.cabe_eq(dd)
                         and n not in self.equipo_en_dia(dd.fecha)
                         and libre(self.eq, n, dd.fecha)]
                if not cands:
                    break
                # equilibrio: primero quien tenga menos festivos especiales;
                # si alguna va a repetir (R12c: imposible el reparto 1 por
                # letra), que su segundo especial sea del OTRO grupo (R12d)
                minimo = min(self.n_especiales(self.eq[n].fechas) for n in cands)
                cands = [n for n in cands
                         if self.n_especiales(self.eq[n].fechas) == minimo]
                if minimo >= 1:
                    sin_grupo = [n for n in cands
                                 if not any(self.cal.por_fecha(f).grupo_especial
                                            == dd.grupo_especial
                                            for f in self.eq[n].fechas)]
                    cands = sin_grupo or cands
                self.put("eq", elegir(cands, self.eq, "F", dd.fecha), dd.fecha)

    def rellenar(self, clave: str, dias: list[Dia], metas: dict[str, int]) -> None:
        """Asigna 1 guardia por día (más 'dobles' repartidas uniformemente,
        heurística del modelo 2027) respetando metas por enfermera, celdas
        permitidas, bloqueos 72 h y no-consecutividad. Termina con una pasada
        de reparación para las metas pendientes."""
        necesidad = sum(metas.values()) - sum(self.eq[n].cont[clave]
                                              for n in self.equipo)
        dobles = max(0, necesidad - len(dias))
        con_doble: set[int] = set()
        if dobles > 0 and len(dias) > 0:
            paso = len(dias) / dobles
            con_doble = {int(round((k + 0.5) * paso)) for k in range(dobles)}
        dias = list(dias)
        con_doble = {dias[i].fecha for i in con_doble if i < len(dias)}
        # nota del 17/11/2026: en vez de un orden aleatorio (que dejaba los
        # días libres agrupados), procesarlos de más aislados a más rodeados:
        # las guardias del equipo y los días que quedan para el área y la
        # bolsa «Vacío» quedan lo más separados posible por todo el año
        dias = self._orden_espaciado(dias)
        for dd in dias:
            k = 1 + (1 if dd.fecha in con_doble else 0)
            for _ in range(k):
                if not self.cabe_eq(dd):
                    break
                cands = [n for n in self.equipo
                         if self.eq[n].cont[clave] < metas.get(n, 0)
                         and self.puede_eq(n, dd)]
                if not cands:
                    break
                self.put("eq", elegir(cands, self.eq, clave, dd.fecha), dd.fecha)
        self.reparar(clave, dias, metas)

    def reparar(self, clave: str, dias: list[Dia], metas: dict[str, int]) -> None:
        """Enfermeras con meta pendiente: completarlas en días con hueco de
        equipo (mayor déficit primero). Se detiene si no hay progreso."""
        for _ in range(4 * len(dias) + 8):
            faltanos = [n for n in self.equipo
                        if self.eq[n].cont[clave] < metas.get(n, 0)]
            if not faltanos:
                return
            faltanos.sort(key=lambda n: (metas.get(n, 0) - self.eq[n].cont[clave], n),
                          reverse=True)
            progreso = False
            for n in faltanos:
                factibles = [dd for dd in dias if self.puede_eq(n, dd)]
                if not factibles:
                    continue
                # nota 2 (17/11/2026): colocar a la enfermera en el día que la
                # deje más espaciada (mayor distancia a su guardia más próxima)
                def separacion(dd: Dia) -> int:
                    return min((abs((dd.fecha - f).days)
                                for f in self.eq[n].fechas), default=999)
                mejor = max(factibles,
                            key=lambda d_: (separacion(d_),
                                            -d_.fecha.toordinal()))
                self.put("eq", n, mejor.fecha)
                progreso = True
                break                         # reevaluar el orden de déficit
            if not progreso:
                return

    def resto_categorias(self) -> None:
        """F4b: domingos, viernes, relleno LMX (D10) y festivos (§3.4)."""
        self.rellenar("D", self.cal.dias_de("D"),
                      {n: self.cuotas.domingos for n in self.equipo})
        self.rellenar("V", self.cal.dias_de("V"),
                      {n: self.cuotas.viernes for n in self.equipo})
        self.rellenar("F", [dd for dd in self.cal.dias_de("F")
                            if dd.grupo_especial is None],
                      metas_festivos(self))
        self.rellenar("LMX", self.cal.dias_de("LMX"), metas_lmx(self))
        self._equilibrar_meses_equipo()

    # -- reparto mensual del equipo (nota 5 del 18/11/2026) ------------------
    def _items_equipo(self, n: str) -> list[tuple[tuple[datetime.date, ...],
                                                  tuple[str, ...],
                                                  tuple[str | None, ...]]]:
        """Agrupa las guardias de `n` en piezas intercambiables: cada sábado
        con su jueves +5 (R14) va junto para no romper la pareja; el resto
        (domingos, viernes, festivos y LMX) va suelto. La firma
        (categorías, grupos especiales) identifica piezas equivalentes: al
        intercambiarlas no cambian las cuotas 6/6/6/6, las horas ni el
        reparto de festivos especiales."""
        fs = self.eq[n].fechas
        usados: set[datetime.date] = set()
        piezas = []
        for s in sorted(f for f in fs if f.weekday() == 5):
            jt = s + datetime.timedelta(days=5)
            if jt in fs and jt.weekday() == 3:
                ds = self.cal.por_fecha(s)
                dj = self.cal.por_fecha(jt)
                piezas.append(((s, jt),
                               (categoria_dia(ds), categoria_dia(dj)),
                               (ds.grupo_especial, dj.grupo_especial)))
                usados.update((s, jt))
        for f in sorted(fs - usados):
            dd = self.cal.por_fecha(f)
            piezas.append(((f,), (categoria_dia(dd),), (dd.grupo_especial,)))
        return piezas

    @staticmethod
    def _separacion_ok(fs: set[datetime.date]) -> bool:
        """Misma regla de descanso que `libre`, comprobada sobre un conjunto
        completo (sábado: −4…−1 y +1…+4; jueves: −1 y +1/+2; resto: ±1)."""
        orden = sorted(fs)
        for i, a in enumerate(orden):
            for b in orden[i + 1:]:
                k = (b - a).days
                if k == 1:
                    return False                      # consecutivos
                if a.weekday() == 5 and k in (2, 3, 4):
                    return False                      # después del sábado
                if b.weekday() == 5 and k in (1, 2):
                    return False                      # antes del sábado
                if a.weekday() == 3 and k in (1, 2):
                    return False                      # después del jueves
                if b.weekday() == 3 and k == 1:
                    return False                      # antes del jueves
        return True

    def _mover_equipo(self, de: str, a: str,
                      fechas: tuple[datetime.date, ...]) -> None:
        """Cambia de dueño una guardia de equipo conservando la celda del día."""
        for f in fechas:
            dia = self.cal.por_fecha(f)
            cat = categoria_dia(dia)
            st_de, st_a = self.eq[de], self.eq[a]
            st_de.fechas.remove(f)
            st_de.cont[cat] -= 1
            st_de.horas -= dia.horas
            st_a.fechas.add(f)
            st_a.cont[cat] += 1
            st_a.horas += dia.horas
            cs = self.celdas[f]
            i = cs.index(("eq", de))
            cs[i] = ("eq", a)

    def _equilibrar_meses_equipo(self) -> None:
        """Nota 5 del 18/11/2026: «hay meses que enfermeras tienen 6 guardias
        y otra 2; intenta hacer el reparto lo más equitativo posible durante
        el año (siempre las condiciones por delante)».

        Se intercambian guardias EQUIVALENTES entre dos enfermeras de equipo
        (misma categoría y mismo grupo de festivo especial, con el sábado y
        su jueves +5 siempre juntos): las cuotas 6/6/6/6, las horas y los
        festivos no cambian, y se comprueba el descanso de 72 h (R14/R15).
        Objetivo: acercar el nº de guardias de cada enfermera en cada mes al
        reparto medio de ese mes, sin tocar ninguna condición dura."""
        if not self.n_equipo:
            return
        equipo = self.equipo
        piezas = {n: self._items_equipo(n) for n in equipo}
        firmas: dict[tuple, list[tuple[str, tuple[datetime.date, ...]]]] = {}
        for n in equipo:
            for fs, cats, grps in piezas[n]:
                firmas.setdefault((cats, grps), []).append((n, fs))
        total_mes = {m: sum(1 for n in equipo
                            for f in self.eq[n].fechas if f.month == m)
                     for m in range(1, 13)}
        objetivo = {m: total_mes[m] / len(equipo) for m in range(1, 13)}

        def cuenta() -> dict[str, collections.Counter]:
            return {n: collections.Counter(f.month for f in self.eq[n].fechas)
                    for n in equipo}

        for _ in range(400):
            c = cuenta()
            excesos = sorted(
                ((c[n][m] - objetivo[m], n, m) for n in equipo
                 for m in range(1, 13) if c[n][m] - objetivo[m] > 1),
                reverse=True)
            if not excesos:
                return
            mejor: tuple | None = None
            for _ex, n, m_ex in excesos:
                deficits = sorted(
                    ((objetivo[m] - c[n][m], m) for m in range(1, 13)
                     if objetivo[m] - c[n][m] > 0.5), reverse=True)
                for _de, m_de in deficits:
                    for fs_n, cats, grps in piezas[n]:
                        meses_n = {f.month for f in fs_n}
                        if m_ex not in meses_n:
                            continue
                        for otro, fs_b in firmas.get((cats, grps), []):
                            if otro == n:
                                continue
                            meses_b = {f.month for f in fs_b}
                            if m_de not in meses_b or meses_b == meses_n:
                                continue
                            # coste (solo las dos enfermeras implicadas)
                            cn = {m: c[n][m] for m in range(1, 13)}
                            co = {m: c[otro][m] for m in range(1, 13)}
                            for f in fs_n:
                                cn[f.month] -= 1
                            for f in fs_b:
                                cn[f.month] += 1
                            for f in fs_b:
                                co[f.month] -= 1
                            for f in fs_n:
                                co[f.month] += 1
                            nuevo = sum(
                                (cn[m] - objetivo[m]) ** 2
                                + (co[m] - objetivo[m]) ** 2
                                for m in range(1, 13))
                            viejo = sum(
                                (c[n][m] - objetivo[m]) ** 2
                                + (c[otro][m] - objetivo[m]) ** 2
                                for m in range(1, 13))
                            if nuevo >= viejo - 1e-9:
                                continue
                            # sin choques de fechas ni de descanso
                            resto_n = self.eq[n].fechas - set(fs_n)
                            resto_o = self.eq[otro].fechas - set(fs_b)
                            if set(fs_b) & resto_n or set(fs_n) & resto_o:
                                continue
                            if set(fs_n) & set(fs_b):
                                continue
                            if not (self._separacion_ok(
                                        resto_n | set(fs_b))
                                    and self._separacion_ok(
                                        resto_o | set(fs_n))):
                                continue
                            if mejor is None or nuevo < mejor[0]:
                                mejor = (nuevo, n, fs_n, otro, fs_b)
                    if mejor is not None:
                        break
                if mejor is not None:
                    break
            if mejor is None:
                return
            _, n, fs_n, otro, fs_b = mejor
            # quitar antes de poner para no duplicar celdas en días comunes
            self._mover_equipo(n, otro, fs_n)
            self._mover_equipo(otro, n, fs_b)
            piezas[n] = self._items_equipo(n)
            piezas[otro] = self._items_equipo(otro)
            # las firmas pueden contener piezas ya movidas; se reconstruyen
            firmas = {}
            for nn in equipo:
                for fs, cats, grps in piezas[nn]:
                    firmas.setdefault((cats, grps), []).append((nn, fs))

    def libres_en(self, fecha: datetime.date) -> int:
        """Celdas sin nadie (equipo ni área) ese día."""
        return sum(1 for v in self.celdas[fecha] if v is None)

    def n_especiales(self, fechas: set[datetime.date]) -> int:
        """Festivos especiales en un conjunto de guardias (para equilibrar)."""
        return sum(1 for f in fechas
                   if self.cal.por_fecha(f).grupo_especial is not None)

    # -- F5: área ------------------------------------------------------------
    def _pasada_area(self, dd: Dia, tope: int, dejar: int = 0) -> None:
        """Intenta cubrir celdas libres del día `dd` con enfermeras de área:
        se elige la de MENOS guardias de la categoría del día (reparto
        proporcional S/D/V/J/F/LMX), luego menos horas, menos guardias y
        nombre; nunca dos en el mismo día; NUNCA dos días seguidos (regla
        dura); con tope, solo si sigue por debajo del objetivo. `dejar`
        reserva celdas para la bolsa («Vacío»)."""
        ocupadas = self.area_en_dia(dd.fecha)
        # celdas libres para el área hoy, menos las reservadas para la bolsa
        # y sin superar el tope de área del día (festivos especiales)
        cupo = max(0, min(self.libres_en(dd.fecha) - dejar,
                          self.area_max(dd) - len(ocupadas)))
        for _ in range(cupo):
            if not self.hueco(dd.fecha):
                break
            cabe = [a for a in self.area
                    if a not in ocupadas
                    and (not tope or self.ar[a].horas + dd.horas <= tope)]
            if not cabe:
                break                 # todas se pasarían → bolsa
            vecindad = {dd.fecha + datetime.timedelta(days=1),
                        dd.fecha - datetime.timedelta(days=1)}
            # regla dura: sin dos días seguidos (si nadie cabe → bolsa)
            cands = [a for a in cabe
                     if not (self.ar[a].fechas & vecindad)]
            if not cands:
                break
            cat = categoria_dia(dd)
            especial = dd.grupo_especial is not None
            # nota 2 (17/11/2026): guardias lo más espaciadas posible sin
            # tocar los requisitos. Se elige dentro de la banda de equidad
            # (horas ≤ mínima + 1 guardia, R18 «mismo total aproximado») la
            # enfermera con MÁS días de descanso desde su guardia más próxima;
            # el reparto proporcional por categorías sigue antes.
            min_h = min(self.ar[x].horas for x in cands)

            def clave_area(x: str) -> tuple:
                descanso = min((abs((dd.fecha - f).days)
                                for f in self.ar[x].fechas), default=999)
                # R12d (Rev. 7): si una enfermera de área acaba con dos
                # especiales, uno de Navidad y otro de Semana Santa —
                # primero quien no tenga ya ese grupo
                repite = (especial
                          and any(self.cal.por_fecha(f).grupo_especial
                                  == dd.grupo_especial
                                  for f in self.ar[x].fechas))
                return (
                    1 if repite else 0,
                    self.n_especiales(self.ar[x].fechas) if especial else 0,
                    self.ar[x].cont[cat],
                    self.ar[x].horas > min_h + dd.horas,
                    -descanso,
                    self.ar[x].horas, self.ar[x].total, x)
            a = min(cands, key=clave_area)
            self.put("ar", a, dd.fecha)
            ocupadas.append(a)            # evita duplicar en el mismo día

    def rellenar_area(self) -> None:
        """F5: cubre celdas libres con el área; las restantes van a la bolsa
        «Vacío».

        La bolsa se reparte por todo el año como si fuera otro miembro del
        área (nota 3 del 17/11/2026): una pasada sonda mide la capacidad real
        del área y las celdas que quedará sin cubrir se reservan en
        posiciones cronológicas ~equidistantes y sin adyacencias (best effort:
        si la bolsa supera la mitad de los días, es imposible). Se hacen hasta
        3 intentos (cada uno prueba VARIOS órdenes de llenado) y se queda el
        sin categorías desproporcionadas (R18), con menos bolsa y menos días
        de bolsa seguidos, con menos guardias de área apretadas (nota 2) y
        con la bolsa más uniformemente repartida (Σ huecos² mínima)."""
        tope = self.horas_area
        dias = list(self.cal.dias)

        # -- pasada sonda: ¿cuántas celdas puede cubrir el área de verdad? --
        sondeo = list(dias)
        self.rng.shuffle(sondeo)
        for dd in sondeo:
            self._pasada_area(dd, tope)
        cubiertas_sonda = sum(len(st.fechas) for st in self.ar.values())
        f_total = cubiertas_sonda + sum(self.libres_en(dd.fecha) for dd in dias)
        self._reset_area()

        # -- intentos: reservar la bolsa en días SIN adyacencias y cubrir el --
        # resto (los días reservados se intentan al final, por si sobra
        # capacidad real). Cada intento se llena con TRES órdenes de días
        # (nota 2 del 17/11/2026): especiales primero, el de la sonda y
        # cronológico; el voraz deriva según el orden cuando los bloqueos de
        # vecinos se encadenan, así que se elige el mejor por la clave.
        # nota del 17/11/2026 (caso 4 EAP · 1 área · 1 módulo): con orden
        # aleatorio el área agotaba sus horas antes de acabar el año y los
        # días libres que ya no podía cubrir se acumulaban en noviembre-
        # diciembre (8 y 6 «Vacío») mientras en enero apenas quedaban (2).
        # Con el orden de baja discrepancia el consumo de horas es uniforme
        # y los «Vacío» heredan ese reparto en todos los meses.
        orden = self._orden_espaciado(dias)
        # los festivos especiales van primero: son pocos y el equilibrio
        # entre áreas depende de asignarlos antes de que se bloqueen.
        # Nota del 18/11/2026 (caso 840 h): en orden de razón áurea los
        # especiales se procesaban salteados (1/1, 25/12, 25/3, 24/12…) y
        # el voraz podía dar 3 especiales a un área y 1 a otra. Se procesan
        # en orden CRONOLÓGICO: el mínimo de especiales por enfermera que ya
        # aplica `_pasada_area` mantiene el reparto 2/2/2 (o lo más parecido
        # que permitan las noconsecutividades).
        especiales = sorted((dd for dd in orden if dd.grupo_especial is not None),
                            key=lambda dd: dd.fecha)
        orden = especiales + [dd for dd in orden
                              if dd.grupo_especial is None]
        # el segundo intento repite la prioridad cronológica de especiales
        orden2 = self._orden_espaciado(dias)
        orden2 = (sorted((dd for dd in orden2 if dd.grupo_especial is not None),
                         key=lambda dd: dd.fecha)
                  + [dd for dd in orden2 if dd.grupo_especial is None])
        ordenes = [orden, orden2, sorted(dias, key=lambda d: d.fecha)]
        pend = f_total - cubiertas_sonda          # celdas que quedará sin cubrir
        mejor = None                              # ((pares, bolsa, desvío, dispersión), instantánea)
        for _ in range(3):
            mejor_intento = None
            for orden_int in ordenes:
                saltar = self._reservar_bolsa(orden_int, pend)
                for dd in orden_int:
                    self._pasada_area(dd, tope, saltar.get(dd.fecha, 0))
                for dd in orden_int:              # último intento en reservados
                    # (los especiales reservados SON la parte del «Vacío»:
                    # no se le ofrecen al área)
                    if dd.fecha in saltar and dd.grupo_especial is None:
                        self._pasada_area(dd, tope, 0)
                cubiertas = sum(len(st.fechas) for st in self.ar.values())
                bolsa = f_total - cubiertas
                # notas 2 y 3 (17/11/2026): gana el intento sin categorías
                # desproporcionadas (R18, regla dura), con menos bolsa y menos
                # pares de bolsa, con MENOS guardias de área apretadas (un solo
                # día de descanso) y la bolsa más uniformemente repartida
                clave = (self._fallos_proporcional(), self._pares_bolsa(),
                         bolsa, self._desbalance_especiales_area(),
                         self._apiñamiento_area(),
                         self._dispersion_bolsa())
                if mejor_intento is None or clave < mejor_intento[0]:
                    mejor_intento = (clave, self._snapshot())
                self._reset_area()
            if mejor is None or mejor_intento[0] < mejor[0]:
                mejor = mejor_intento
            if mejor_intento[0][1] == 0:          # bolsa lograda a cero
                break
            pend = mejor_intento[0][1]            # reintentar con el nuevo objetivo

        if mejor is not None:
            self._restaurar(mejor[1])
        self._reparar_pares()
        self._ceder_especiales_a_bolsa()     # su parte de especiales al «Vacío»
        self._nivelar_parte_bolsa()          # la parte del «Vacío» por categorías
        self._equilibrar_vacio()             # y su reparto entre meses
        self._equilibrar_especiales_area()   # reparto justo de especiales del área
        self._reparar_finde_area()           # R28: fin de semana libre cada mes

    def _deficit_finde(self, fechas: set[datetime.date]) -> int:
        """R28: meses sin viernes-sábado-domingo libre, medido como guardias
        que faltan para liberar el mejor fin de semana de cada mes."""
        return sum(min(len(fechas & t) for t in self.finde[m])
                   for m in range(1, 13))

    def _reparar_finde_area(self) -> None:
        """R28: cada enfermera de área tiene un viernes, sábado y domingo
        libres (dentro del mes) en cada mes. Intercambia una guardia de una
        enfermera de área por otra de otra enfermera de área de la MISMA
        categoría y del mismo grupo de especial: no cambian horas, cuotas por
        categoría, especiales por enfermera ni la bolsa; solo se mueve el
        calendario. Cada intercambio debe reducir el déficit total y no crear
        días seguidos."""
        while True:
            defi = {n: self._deficit_finde(self.ar[n].fechas) for n in self.area}
            if not any(defi.values()):
                return
            mejor = None
            for n in self.area:
                if not defi[n]:
                    continue
                for g in sorted(self.ar[n].fechas):
                    dg = self.cal.por_fecha(g)
                    for y in self.area:
                        if y == n:
                            continue
                        for d in sorted(self.ar[y].fechas):
                            dd = self.cal.por_fecha(d)
                            if (categoria_dia(dd) != categoria_dia(dg)
                                    or dd.grupo_especial != dg.grupo_especial):
                                continue
                            if d in self.ar[n].fechas or g in self.ar[y].fechas:
                                continue
                            nuevo_n = (self.ar[n].fechas - {g}) | {d}
                            nuevo_y = (self.ar[y].fechas - {d}) | {g}
                            if _pares_seguidos(nuevo_n) or _pares_seguidos(nuevo_y):
                                continue
                            delta = ((defi[n] + defi[y])
                                     - (self._deficit_finde(nuevo_n)
                                        + self._deficit_finde(nuevo_y)))
                            if delta <= 0:
                                continue
                            api = (self._apiñamiento_de(nuevo_n)
                                   + self._apiñamiento_de(nuevo_y)
                                   - self._apiñamiento_de(self.ar[n].fechas)
                                   - self._apiñamiento_de(self.ar[y].fechas))
                            clave = (-delta, api, g, d, n, y)
                            if mejor is None or clave < mejor:
                                mejor = clave
            if mejor is None:
                return                    # sin intercambio que mejore: se informa
            _, _, g, d, n, y = mejor
            self._quitar_guardia(n, g)
            self._quitar_guardia(y, d)
            self.put("ar", n, d)
            self.put("ar", y, g)

    def _fallos_proporcional(self) -> int:
        """Nº de categorías con reparto DESPROPORCIONADO entre las enfermeras
        de área (R18, regla dura: la menor ≥ 70 % de la mayor; tolera las de
        menos de 8 celdas). Va PRIMERO en la clave: un intento que la incumpla
        no pasaría la validación F7 aunque tenga menos bolsa."""
        if not self.ar:
            return 0
        fallos = 0
        for cat in ("S", "D", "V", "J", "F", "LMX"):
            valores = [st.cont[cat] for st in self.ar.values()]
            if max(valores) >= 8 and min(valores) * 10 < max(valores) * 7:
                fallos += 1
        return fallos

    def _desbalance_especiales_area(self) -> int:
        """Diferencia entre el área con más y con menos festivos especiales
        (nota del 18/11/2026). Con 6 celdas y 3 enfermeras el reparto justo
        es 2/2/2; si las noconsecutividades lo impiden, el menor desbalance
        posible. Se usa para desempatar los intentos de `rellenar_area`."""
        if not self.ar:
            return 0
        valores = [self.n_especiales(st.fechas) for st in self.ar.values()]
        return max(valores) - min(valores)

    def _repes_grupo(self, fechas: set[datetime.date]) -> int:
        """Nº de especiales «repetidos» de un mismo grupo (R12d). Con 4
        Navidades y 2 Semana Santa entre 3 áreas, alguien tiene que repetir
        grupo; se minimiza cuántos."""
        cuenta = collections.Counter(
            self.cal.por_fecha(f).grupo_especial for f in fechas
            if self.cal.por_fecha(f).grupo_especial is not None)
        return sum(max(0, v - 1) for v in cuenta.values())

    def _apiñamiento_de(self, fechas: set[datetime.date]) -> int:
        fs = sorted(fechas)
        return sum(1 for a, b in zip(fs, fs[1:]) if (b - a).days == 2)

    def _fechas_ent(self, e: str) -> set[datetime.date]:
        """Días de una entidad: sus guardias (enfermera de área) o los días
        con alguna celda libre («Vacío», que es un área más, R20b)."""
        if e == VACIO:
            return {f for f, celdas in self.celdas.items()
                    if any(c is None for c in celdas)}
        return self.ar[e].fechas

    def _cuenta_ent(self, e: str) -> int:
        """Festivos especiales de la entidad: guardias (enfermera) o celdas
        libres en festivo especial («Vacío»)."""
        if e == VACIO:
            return sum(self.libres_en(dd.fecha) for dd in self.cal.dias
                       if dd.grupo_especial is not None)
        return self.n_especiales(self.ar[e].fechas)

    def _candidatos_swap_especial(
            self, n_hi: str, n_lo: str
    ) -> list[tuple[tuple, datetime.date, datetime.date]]:
        """Intercambios válidos entre dos entidades del área (o «Vacío»):
        `n_hi` cede un especial `d_s` a `n_lo` y `n_lo` cede un día ordinario
        `d_o` a `n_hi`, con las MISMAS horas (no cambia la cobertura total).
        Devuelve (clave, d_s, d_o). Con el «Vacío» la celda libre pasa a la
        enfermera y viceversa. Si cambia la categoría de una enfermera, el
        reparto por categorías debe seguir proporcional (R18)."""
        salida = []
        fh = self._fechas_ent(n_hi)
        fl = self._fechas_ent(n_lo)
        v_set = self._fechas_ent(VACIO)
        for d_s in sorted(f for f in fh if self.cal.por_fecha(f).grupo_especial):
            dd_s = self.cal.por_fecha(d_s)
            for d_o in sorted(f for f in fl
                              if self.cal.por_fecha(f).grupo_especial is None):
                dd_o = self.cal.por_fecha(d_o)
                if dd_o.horas != dd_s.horas:
                    continue
                if n_hi != VACIO and (d_o in fh or d_o == d_s):
                    continue
                if n_lo != VACIO and (d_s in fl or d_s == d_o):
                    continue
                # noconsecutividad de las enfermeras tras el movimiento
                if n_hi != VACIO:
                    resto_hi = fh - {d_s}
                    if any(d_o + datetime.timedelta(days=k) in resto_hi
                           for k in (-1, 1)):
                        continue
                if n_lo != VACIO:
                    resto_lo = fl - {d_o}
                    if any(d_s + datetime.timedelta(days=k) in resto_lo
                           for k in (-1, 1)):
                        continue
                # el «Vacío» no puede quedar con días seguidos
                # (no se crean parejas NUEVAS de «Vacío» seguidos; si la
                # bolsa es mayor que la mitad del año, R20b lo hace imposible)
                if VACIO in (n_hi, n_lo):
                    if n_hi == VACIO:
                        perdidos, ganados = {d_s}, {d_o}
                    else:
                        perdidos, ganados = {d_o}, {d_s}
                    v_after = (v_set - perdidos) | ganados
                    if _pares_seguidos(v_after) > _pares_seguidos(v_set):
                        continue
                cat_s = categoria_dia(dd_s)
                cat_o = categoria_dia(dd_o)
                cambio_cat = 0 if cat_s == cat_o else 1
                if cambio_cat:
                    conts = {m: dict(self.ar[m].cont) for m in self.area}
                    if n_hi != VACIO:
                        conts[n_hi][cat_s] -= 1
                        conts[n_hi][cat_o] += 1
                    if n_lo != VACIO:
                        conts[n_lo][cat_o] -= 1
                        conts[n_lo][cat_s] += 1
                    if not reparto_proporcional(conts):
                        continue
                reps = 0
                api_antes = api_despues = 0
                if n_hi != VACIO:
                    reps += self._repes_grupo(resto_hi | {d_o})
                    api_antes += self._apiñamiento_de(fh)
                    api_despues += self._apiñamiento_de(resto_hi | {d_o})
                if n_lo != VACIO:
                    reps += self._repes_grupo(resto_lo | {d_s})
                    api_antes += self._apiñamiento_de(fl)
                    api_despues += self._apiñamiento_de(resto_lo | {d_s})
                clave = (reps, cambio_cat,
                         max(0, api_despues - api_antes),
                         abs((d_s - d_o).days), d_s, n_lo)
                salida.append((clave, d_s, d_o))
        return salida

    def _aplicar_swap_especial(self, n_hi: str, d_s: datetime.date,
                               n_lo: str, d_o: datetime.date) -> None:
        if n_hi != VACIO:
            self._quitar_guardia(n_hi, d_s)
        if n_lo != VACIO:
            self._quitar_guardia(n_lo, d_o)
            self.put("ar", n_lo, d_s)
        if n_hi != VACIO:
            self.put("ar", n_hi, d_o)

    def _buscar_equilibrio_especiales(self, profundidad: int,
                                      camino: set[tuple]) -> bool:
        """Búsqueda en profundidad de intercambios que igualen los especiales
        del área y del «Vacío». `profundidad` permite cadenas de 2-3 pasos
        (p. ej. una enfermera con 2 no puede ceder directamente a una con 0
        por noconsecutividad, pero sí a otra con 1, que luego cede)."""
        entidades = list(self.area) + [VACIO]
        cuentas = {e: self._cuenta_ent(e) for e in entidades}
        if max(cuentas.values()) - min(cuentas.values()) <= 1:
            return True
        if profundidad == 0:
            return False
        firma = tuple(cuentas[e] for e in entidades)
        if firma in camino:
            return False
        camino = camino | {firma}
        media = sum(cuentas.values()) / len(entidades)
        movimientos = []
        for n_hi in entidades:
            for n_lo in entidades:
                if n_hi == n_lo or cuentas[n_hi] <= cuentas[n_lo]:
                    continue
                for clave, d_s, d_o in self._candidatos_swap_especial(n_hi, n_lo):
                    nuevas = dict(cuentas)
                    nuevas[n_hi] -= 1
                    nuevas[n_lo] += 1
                    if max(nuevas.values()) > max(cuentas.values()):
                        continue
                    potencial = sum((v - media) ** 2 for v in nuevas.values())
                    movimientos.append((potencial, clave,
                                        n_hi, d_s, n_lo, d_o))
        movimientos.sort(key=lambda t: (t[0], t[1]))
        for _, _, n_hi, d_s, n_lo, d_o in movimientos[:60]:
            snap = self._snapshot()
            self._aplicar_swap_especial(n_hi, d_s, n_lo, d_o)
            if self._buscar_equilibrio_especiales(profundidad - 1, camino):
                return True
            self._restaurar(snap)
        return False

    def _equilibrar_especiales_area(self) -> None:
        """Post-optimización (nota del 18/11/2026, caso 840 h): reparte los
        festivos especiales del área lo más equitativamente posible (2/2/2
        con 6 celdas y 3 enfermeras) y, según R20b, el «Vacío» cuenta como
        una entidad más: recibe su parte de especiales.

        Intercambia un especial de una entidad por un día ORDINARIO de otra,
        con las MISMAS horas: no cambia horas ni la cobertura total. Si cambia
        de categoría una enfermera, exige que el reparto por categorías siga
        proporcional (R18). Comprueba la noconsecutividad y que el «Vacío» no
        quede con días seguidos. Si el intercambio directo no es posible,
        prueba cadenas cortas de 2-3 intercambios."""
        if not self.area:
            return
        self._buscar_equilibrio_especiales(min(3, len(self.area) + 1), set())

    def _apiñamiento_area(self) -> int:
        """Nº de parejas de guardias del área separadas solo 2 días (un solo
        día de descanso entre ellas, la queja del cliente): a igualdad de
        fallos, pares y bolsa, gana el intento con MENOS (nota 2 del
        17/11/2026: guardias lo más espaciadas posible)."""
        total = 0
        for st in self.ar.values():
            fs = sorted(st.fechas)
            total += sum(1 for a, b in zip(fs, fs[1:]) if (b - a).days == 2)
        return total

    def _reparar_pares(self) -> None:
        """Post-optimización: rompe parejas de días de bolsa SEGUIDOS moviendo
        una guardia de área desde otro día cuyos vecinos quedan cubiertos
        hacia uno de los días del par. No cambia el total de celdas cubiertas
        y respeta el tope de horas y la no-consecutividad. Termina cuando
        ningún par es rompible (imposibilidad estructural)."""
        tope = self.horas_area
        fs = sorted(f for f, v in self.celdas.items()
                    if any(c is None for c in v))
        # los intercambios nunca crean pares nuevos (el día donante exige
        # vecinos cubiertos), así que basta una pasada por los pares iniciales
        for a, b in zip(fs, fs[1:]):
            if (b - a).days != 1:
                continue
            while True:                       # agota este par: cubre a y luego b
                if self._cubrir_con_swap(a, tope):
                    continue
                if self._cubrir_con_swap(b, tope):
                    continue
                break

    def _cubrir_con_swap(self, objetivo: datetime.date, tope: int,
                         donantes_mes: int | None = None,
                         donar_especiales: bool = True,
                         solo_misma_cat: bool = False) -> bool:
        """Intenta cubrir una celda de `objetivo` (día con celda en bolsa)
        moviendo una guardia de área: una enfermera deja un día `x` (cuyos
        vecinos quedan cubiertos, para no crear un par nuevo) y toma
        `objetivo`. Devuelve True si lo logra. Con `donantes_mes`, el día
        cedido debe estar en ese mes (nota del 17/11/2026: así el
        intercambio traspasa horas de un mes a otro)."""
        da = self.cal.por_fecha(objetivo)
        if not self.hueco(objetivo):
            return False                      # ya no queda celda libre
        if len(self.area_en_dia(objetivo)) >= self.area_max(da):
            return False                      # tope de área del día (R12)
        cat_obj = categoria_dia(da)
        bolsa_antes = {f for f, v in self.celdas.items()
                       if any(c is None for c in v)}
        misma_cat: list[tuple[str, datetime.date]] = []
        otras: list[tuple[int, str, datetime.date]] = []
        for n in self.area:
            st = self.ar[n]
            if objetivo in st.fechas:
                continue
            for x in sorted(st.fechas):
                if x == objetivo or x in bolsa_antes:
                    continue      # el donante debe estar totalmente cubierto
                if donantes_mes is not None and x.month != donantes_mes:
                    continue      # solo donantes del mes pedido
                dx = self.cal.por_fecha(x)
                if not donar_especiales and dx.grupo_especial is not None:
                    continue      # no mover los especiales de la enfermera
                if tope > 0 and st.horas - dx.horas + da.horas > tope:
                    continue                  # se pasaría del objetivo
                # sin dos días seguidos tras el movimiento (x ya no cuenta)
                resto = st.fechas - {x}
                if (objetivo + datetime.timedelta(days=1) in resto
                        or objetivo - datetime.timedelta(days=1) in resto):
                    continue
                # x queda sin esa guardia: vecinos deben seguir cubiertos
                if any(v in bolsa_antes and v != objetivo
                       for v in (x - datetime.timedelta(days=1),
                                 x + datetime.timedelta(days=1))):
                    continue
                if categoria_dia(dx) == cat_obj:
                    misma_cat.append((n, x))  # el reparto no cambia
                    continue
                if solo_misma_cat:
                    continue                  # no alterar la parte por categorías
                # donante de otra categoría: solo si el reparto por
                # categorías sigue proporcional tras el movimiento
                cont_nuevo = {m: dict(self.ar[m].cont) for m in self.area}
                cat_x = categoria_dia(dx)
                cont_nuevo[n][cat_x] -= 1
                cont_nuevo[n][cat_obj] += 1
                if reparto_proporcional(cont_nuevo):
                    otras.append((st.cont[cat_x], n, x))
        def clave(p: tuple[str, datetime.date]) -> tuple:
            """R12d (Rev. 7): para especiales, primero quien no tenga ya ese
            grupo (un 2.º especial de área reparte Navidad y Semana Santa);
            luego quien menos especiales tenga tras ceder `x` (equilibrio)."""
            n, x = p
            repite = any(self.cal.por_fecha(f).grupo_especial == da.grupo_especial
                         for f in self.ar[n].fechas)
            return (1 if repite else 0,
                    self.n_especiales(self.ar[n].fechas)
                    - (1 if self.cal.por_fecha(x).grupo_especial else 0))

        if misma_cat:
            n, x = (min(misma_cat, key=clave) if da.grupo_especial
                    else misma_cat[0])
        elif otras:
            if da.grupo_especial:
                _, n, x = min(otras, key=lambda t: clave((t[1], t[2])))
            else:
                _, n, x = max(otras)
        else:
            return False
        self._quitar_guardia(n, x)
        self.put("ar", n, objetivo)
        return True

    def _quitar_guardia(self, n: str, fecha: datetime.date) -> None:
        """Retira la guardia de área de `n` en `fecha` (estado y celda)."""
        st = self.ar[n]
        dia = self.cal.por_fecha(fecha)
        st.fechas.discard(fecha)
        st.horas -= dia.horas
        st.cont[categoria_dia(dia)] -= 1
        celdas = self.celdas[fecha]
        i = next(i for i, v in enumerate(celdas) if v == ("ar", n))
        celdas[i] = None

    def _equilibrar_vacio(self) -> None:
        """Nota del 17/11/2026 (caso 4 EAP · 1 área · 1 módulo): el área
        agota sus horas según avanza el año y puede dejar los «Vacío»
        acumulados en los meses finales (8 en noviembre, 6 en diciembre)
        mientras en enero apenas quedan (2), aunque el total sea el mismo.
        Este pase traspasa horas de los meses con menos «Vacío» a los que
        tienen más: cubre un «Vacío» del mes más cargado cediendo una
        guardia del mes más descargado (`_cubrir_con_swap` con donantes del
        mes pobre), hasta que ningún mes se desvía en más de 1 del reparto
        medio o no queda ningún intercambio válido. Como donante y objetivo
        comparten categoría y horas, el tope, la equidad y el reparto por
        categorías no cambian; tampoco se crean «Vacío» seguidos."""
        tope = self.horas_area
        for _ in range(400):
            por_mes = {m: 0 for m in range(1, 13)}
            for fecha, celdas in self.celdas.items():
                if any(c is None for c in celdas):
                    por_mes[fecha.month] += 1
            rico = max(por_mes, key=lambda m: (por_mes[m], m))
            pobre = min(por_mes, key=lambda m: (por_mes[m], -m))
            if por_mes[rico] - por_mes[pobre] <= 1:
                return
            # los «Vacío» en festivos especiales son la parte que corresponde
            # a la bolsa: no se cubren (y tampoco se piden especiales como
            # donantes), para no deshacer ese reparto. Se prueban TODOS los
            # meses más descargados (no solo el peor) y, si la misma
            # categoría no da intercambio, otra categoría con la guarda
            # proporcional R18 de `_cubrir_con_swap`
            objetivos = sorted(f for f, celdas in self.celdas.items()
                               if any(c is None for c in celdas)
                               and f.month == rico
                               and self.cal.por_fecha(f).grupo_especial is None)
            logrado = False
            for pobre in sorted(por_mes, key=lambda m: (por_mes[m], -m)):
                if por_mes[pobre] >= por_mes[rico]:
                    break          # ya no quedan meses más descargados
                for f in objetivos:
                    if (self._cubrir_con_swap(f, tope, pobre,
                                              donar_especiales=False,
                                              solo_misma_cat=True)
                            or self._cubrir_con_swap(f, tope, pobre,
                                                     donar_especiales=False)):
                        logrado = True
                        break
                if logrado:
                    break
            if not logrado:
                return

    def _ceder_especiales_a_bolsa(self) -> None:
        """Nota del 17/11/2026: el «Vacío» es un área más y le tocan SUS
        festivos especiales. Si el área acabó trabajando un especial (con
        celda única), la enfermera lo cede a la bolsa a cambio de un día
        VECINO de bolsa: al cubrirlo desaparece el riesgo de «Vacío» seguido
        y el especial queda libre para la bolsa. El tope de horas sí puede
        variar en el intercambio (se comprueba). R12d (Rev. 7): si al
        «Vacío» le tocan dos especiales, uno de Navidad y otro de Semana
        Santa — se ceden primero los del grupo que aún no tenga."""
        grupos_bolsa = {dd.grupo_especial for dd in self.cal.dias
                        if dd.grupo_especial is not None
                        and self.libres_en(dd.fecha) > 0}
        for dd in sorted((d for d in self.cal.dias
                          if d.grupo_especial is not None),
                         key=lambda d: (d.grupo_especial in grupos_bolsa,
                                        d.fecha)):
            if self.libres_en(dd.fecha) > 0:
                continue          # la bolsa ya tiene celda ese día
            vacío = {f for f, celdas in self.celdas.items()
                     if any(c is None for c in celdas)}
            for n in list(self.area_en_dia(dd.fecha)):
                st = self.ar[n]
                for d2 in (dd.fecha - datetime.timedelta(days=1),
                           dd.fecha + datetime.timedelta(days=1)):
                    # el vecino debe ser un día de bolsa PURO (todas las
                    # celdas libres): si la enfermera ya trabajara allí el
                    # put duplicaría la celda
                    if (d2 not in vacío
                            or self.libres_en(d2) != self.modulos):
                        continue
                    dd2 = self.cal.por_fecha(d2)
                    if len(self.area_en_dia(d2)) >= self.area_max(dd2):
                        continue
                    if self.horas_area > 0 and (st.horas - dd.horas
                                                + dd2.horas > self.horas_area):
                        continue
                    resto = st.fechas - {dd.fecha}
                    if (d2 + datetime.timedelta(days=1) in resto
                            or d2 - datetime.timedelta(days=1) in resto):
                        continue          # sin dos días seguidos
                    # el OTRO vecino del especial debe quedar cubierto, o la
                    # bolsa tendría dos días seguidos
                    otro = (dd.fecha - datetime.timedelta(days=1)
                            if d2 == dd.fecha + datetime.timedelta(days=1)
                            else dd.fecha + datetime.timedelta(days=1))
                    if otro in vacío:
                        continue
                    self._quitar_guardia(n, dd.fecha)
                    self.put("ar", n, d2)
                    break

    def _nivelar_parte_bolsa(self) -> None:
        """Nota del 17/11/2026: el «Vacío» se trata como un área más, así que
        de cada categoría (S, D, V, J, F, LMX — sus festivos y especiales
        incluidos) le corresponde una parte proporcional de las celdas. Si
        tras los intentos la bolsa quedó por debajo en alguna (el área la
        absorbió al recuperar horas), se corrige: la enfermera cede un día
        de esa categoría —festivos especiales primero— y toma a cambio un
        día de bolsa con las MISMAS horas, prefiriendo las categorías donde
        la bolsa tiene exceso. Al ser de la misma duración, el tope y las
        horas de cada enfermera no cambian; el reparto por categorías se
        comprueba con la tolerancia R18."""
        for _ronda in range(30):
            vac_c = {c: 0 for c in ("S", "D", "V", "J", "F", "LMX")}
            disp_c = {c: 0 for c in ("S", "D", "V", "J", "F", "LMX")}
            for dd in self.cal.dias:
                cat = categoria_dia(dd)
                disp_c[cat] += (len(self.area_en_dia(dd.fecha))
                                + self.libres_en(dd.fecha))
                vac_c[cat] += self.libres_en(dd.fecha)
            n_vac = sum(vac_c.values())
            n_ar = sum(disp_c.values()) - n_vac
            if n_vac == 0 or n_ar == 0:
                return
            meta_c = {c: round(disp_c[c] * n_vac / (n_vac + n_ar))
                      for c in vac_c}
            vacío = {f for f, celdas in self.celdas.items()
                     if any(c is None for c in celdas)}
            hecho = False
            # categorías con la bolsa por debajo de su parte, peor primero;
            # si una no tiene intercambio válido se prueba con la siguiente
            for cat in sorted(vac_c, key=lambda c: (meta_c[c] - vac_c[c], c),
                              reverse=True):
                if meta_c[cat] - vac_c[cat] <= 0:
                    break                  # no quedan categorías deficitarias
                # la enfermera cede un día de esa categoría
                # (festivos especiales primero, luego cronológico)
                donantes = sorted(
                    ((dd.grupo_especial is None, dd.fecha, n)
                     for dd in self.cal.dias if categoria_dia(dd) == cat
                     for n in self.area_en_dia(dd.fecha)),
                    key=lambda t: (t[0], t[1]))
                for _comun, d_star, n in donantes:
                    dd_s = self.cal.por_fecha(d_star)
                    st = self.ar[n]
                    # día de bolsa con las MISMAS horas y de una categoría
                    # donde la bolsa tiene EXCESO (el cambio la acerca a su
                    # parte en las dos categorías). Los especiales que le
                    # corresponden a la bolsa los gestiona antes
                    # `_ceder_especiales_a_bolsa`, con su propio mecanismo
                    d2s = sorted(
                        (f for f in vacío
                         if self.cal.por_fecha(f).horas == dd_s.horas
                         and f != d_star
                         and self.libres_en(f) == self.modulos
                         and f not in st.fechas
                         and vac_c[categoria_dia(self.cal.por_fecha(f))]
                         - meta_c[categoria_dia(self.cal.por_fecha(f))] > 0),
                        key=lambda f: (meta_c[categoria_dia(self.cal.por_fecha(f))]
                                       - vac_c[categoria_dia(self.cal.por_fecha(f))],
                                       f))
                    for d2 in d2s:
                        dd2 = self.cal.por_fecha(d2)
                        if len(self.area_en_dia(d2)) >= self.area_max(dd2):
                            continue
                        # d* pasa a la bolsa: vecinos deben quedar cubiertos
                        if any(v in (vacío - {d2}) for v in
                               (d_star - datetime.timedelta(days=1),
                                d_star + datetime.timedelta(days=1))):
                            continue
                        resto = st.fechas - {d_star}
                        if (d2 + datetime.timedelta(days=1) in resto
                                or d2 - datetime.timedelta(days=1) in resto):
                            continue      # sin dos días seguidos
                        cont_nuevo = {m: dict(self.ar[m].cont)
                                      for m in self.area}
                        cont_nuevo[n][cat] -= 1
                        cont_nuevo[n][categoria_dia(dd2)] += 1
                        if not reparto_proporcional(cont_nuevo):
                            continue
                        self._quitar_guardia(n, d_star)
                        self.put("ar", n, d2)
                        hecho = True
                        break
                    if hecho:
                        break
                if hecho:
                    break                  # recalcula con el estado nuevo
            if not hecho:
                return                    # nada corregible: parte estructural

    def _pares_bolsa(self) -> int:
        """Nº de parejas de días CONSECUTIVOS con celdas en bolsa."""
        fs = sorted(f for f, v in self.celdas.items()
                    if any(c is None for c in v))
        return sum(1 for a, b in zip(fs, fs[1:]) if (b - a).days == 1)

    def _reservar_bolsa(self, orden: list[Dia], pend: int
                        ) -> dict[datetime.date, int]:
        """Elige `pend` celdas para dejar en bolsa REPARTIÉNDOLAS por todo el
        año como si fueran las guardias de otra enfermera de área (nota 3 del
        17/11/2026): posiciones cronológicas ~equidistantes y sin días
        adyacentes entre sí; 2.ª pasada greedy completa lo que falte
        (imposible cuando la bolsa > mitad de los días)."""
        saltar: dict[datetime.date, int] = {}     # fecha → celdas a dejar vacías
        dias = sorted((dd for dd in orden if self.libres_en(dd.fecha) > 0),
                      key=lambda d: d.fecha)
        if pend > 0 and dias:
            # nota del 17/11/2026: el «Vacío» se trata como una enfermera de
            # área MÁS: de cada categoría (S, D, V, J, F, LMX — los festivos
            # especiales son S/F) recibe su parte proporcional, repartida de
            # forma homogénea —equidistante— dentro de la categoría. Así le
            # tocan SUS festivos (incluidos los especiales, que antes el área
            # absorbía todos), sus fines de semana y sus laborables como a
            # cualquier otra, quedándose solo con las horas restantes
            for cat in ("S", "D", "V", "J", "F", "LMX"):
                de_cat = [dd for dd in dias if categoria_dia(dd) == cat]
                k_cat = min(len(de_cat),
                            round(len(de_cat) * pend / len(dias)))
                if k_cat <= 0:
                    continue
                paso_cat = len(de_cat) / k_cat
                for pos in sorted((j + 0.5) * paso_cat for j in range(k_cat)):
                    dd = self._dia_bolsa_cercano(de_cat, pos, saltar)
                    if dd is None:
                        continue
                    n = min(self.libres_en(dd.fecha), pend)
                    saltar[dd.fecha] = n
                    pend -= n
                    if pend <= 0:
                        return saltar
            # posiciones ideales equidistantes a lo largo del año (k + 0.5)
            paso = len(dias) / pend
            for pos in sorted((k + 0.5) * paso for k in range(pend)):
                dd = self._dia_bolsa_cercano(dias, pos, saltar)
                if dd is None:
                    continue
                n = min(self.libres_en(dd.fecha), pend)
                saltar[dd.fecha] = n
                pend -= n
                if pend <= 0:
                    break
        for dd in orden:                          # 2.ª pasada: como se pueda
            if pend <= 0:
                break
            libres_hoy = self.libres_en(dd.fecha)
            ya = saltar.get(dd.fecha, 0)
            n = min(libres_hoy - ya, pend)
            if n > 0:
                saltar[dd.fecha] = ya + n
                pend -= n
        return saltar

    def _dia_bolsa_cercano(self, dias: list[Dia], pos: float,
                           saltar: dict[datetime.date, int]) -> Dia | None:
        """Día con celdas libres más cercano a la posición ideal `pos` (índice
        cronológico en `dias`) que no toque a otro día ya reservado para la
        bolsa; None si no queda ninguno (bolsa > mitad de los días)."""
        i = min(range(len(dias)), key=lambda k: abs(k - pos))
        for salto in range(len(dias)):
            for k in (i - salto, i + salto):
                if not 0 <= k < len(dias):
                    continue
                f = dias[k].fecha
                if f in saltar:
                    continue
                if (f + datetime.timedelta(days=1) in saltar
                        or f - datetime.timedelta(days=1) in saltar):
                    continue
                return dias[k]
        return None

    def _dispersion_bolsa(self) -> int:
        """Suma de los cuadrados de los huecos entre días de bolsa
        consecutivos: a IGUAL nº de pares y de celdas, cuanto MENOR, más
        uniformemente repartida está la bolsa por el año (nota 3 del
        17/11/2026). Desempate entre intentos de `rellenar_area`."""
        fs = sorted(f for f, v in self.celdas.items()
                    if any(c is None for c in v))
        return sum((b - a).days ** 2 for a, b in zip(fs, fs[1:]))

    def _snapshot(self) -> tuple:
        """Copia del estado del área (para conservar el mejor intento)."""
        ar = {n: (set(st.fechas), dict(st.cont), st.horas)
              for n, st in self.ar.items()}
        celdas = {f: list(v) for f, v in self.celdas.items()}
        return ar, celdas

    def _restaurar(self, snap: tuple) -> None:
        ar, celdas = snap
        for n, (fechas, cont, horas) in ar.items():
            st = Estado()
            st.fechas = set(fechas)
            st.cont = dict(cont)
            st.horas = horas
            self.ar[n] = st
        for f, v in celdas.items():
            self.celdas[f] = list(v)

    def _reset_area(self) -> None:
        """Deshace las guardias de área (quedan solo las del equipo)."""
        self.ar = {n: Estado() for n in self.area}
        for f, v in self.celdas.items():
            self.celdas[f] = [c if (c is not None and c[0] == "eq") else None
                              for c in v]

    # -- F6: bolsa -----------------------------------------------------------
    def celdas_bolsa(self) -> list[dict]:
        """Celdas sin cubrir → «Vacío» (bolsa de horas manual, D5)."""
        salida = []
        for dd in self.cal.dias:
            for i, v in enumerate(self.celdas[dd.fecha]):
                if v is None:
                    salida.append({"fecha": dd.fecha.isoformat(), "celda": i,
                                   "horas": dd.horas})
        return salida

    # -- resolución completa --------------------------------------------------
    def resolver(self) -> Asignacion:
        if self.n_equipo:
            self.parejas()
            self.especiales()
            self.resto_categorias()
        self.rellenar_area()
        return self._asignacion()

    def _asignacion(self) -> Asignacion:
        return Asignacion(
            anio=self.cal.anio,
            equipo={n: sorted(d.isoformat() for d in self.eq[n].fechas)
                    for n in self.equipo},
            area={n: sorted(d.isoformat() for d in self.ar[n].fechas)
                  for n in self.area},
            bolsa=self.celdas_bolsa(),
            festivos=sorted(d.isoformat() for d in self.cal.festivos),
        )


# ---------------------------------------------------------------------------
# Metas dinámicas (D9/D10)
# ---------------------------------------------------------------------------

def metas_festivos(solver: Solver) -> dict[str, int]:
    """Meta f por enfermera (regla de tope sobre el contador total):
    los festivos que baja de las parejas (jueves festivos) ya cuentan hacia
    la misma cuota, así que el relleno completa hasta f en total."""
    return {n: solver.cuotas.festivos for n in solver.equipo}


def metas_lmx(solver: Solver) -> dict[str, int]:
    """Relleno LMX: nunca por encima del objetivo de horas (D10). Por
    enfermera: restar del objetivo las horas ya comprometidas (incluida la
    base 6/6/6) y los festivos que aún puede recibir (24 h cada uno)."""
    if not solver.n_equipo:
        return {}
    metas_f = metas_festivos(solver)
    salida = {}
    for n in solver.equipo:
        horas_actuales = solver.eq[n].horas
        pendiente_fest = max(0, metas_f[n] - solver.eq[n].cont["F"])
        reserva_fest = 24 * pendiente_fest
        hueco_horas = solver.horas_equipo - horas_actuales - reserva_fest
        salida[n] = max(0, min(solver.cuotas.lmx, hueco_horas // 17))
    return salida


# ---------------------------------------------------------------------------
# Orquestación F2..F6
# ---------------------------------------------------------------------------

def resolver_plan(cal: Calendario, n_equipo: int, n_area: int, modulos: int,
                  horas_equipo: int, horas_area: int = 0
                  ) -> tuple[Asignacion | None, str, Cuotas]:
    """Devuelve (asignación, error, cuotas): error ≠ "" ⇒ no se genera (R13)."""
    cuotas = calcular_cuotas(cal, n_equipo, modulos, horas_equipo)
    ok, msg = factibilidad(cal, n_equipo, modulos)
    if not ok:
        return None, msg, cuotas
    solver = Solver(cal, n_equipo, n_area, modulos, horas_equipo, cuotas,
                    horas_area)
    asign = solver.resolver()
    asign.informe["cuotas_f"] = cuotas.festivos
    asign.informe["cuotas_lmx"] = cuotas.lmx
    asign.informe["avisos"] = list(cuotas.avisos)
    asign.informe["desvio"] = cuotas.desvio
    return asign, "", cuotas
