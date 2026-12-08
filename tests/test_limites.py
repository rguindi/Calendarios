# -*- coding: utf-8 -*-
"""Casos límite (§8) + validaciones del contrato (§9.3)."""

import collections
import datetime
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from logica.calendario import Calendario            # noqa: E402
from logica.solver import categoria_dia, resolver_plan  # noqa: E402
from logica.validar_resultado import validar_resultado  # noqa: E402
from logica.verificar_libro import emular_formula, verificar_libro  # noqa: E402
from logica.generador import GeneradorExcel, FILA_INICIO_RESUMEN  # noqa: E402
from logica.excel_logica import procesar, validar   # noqa: E402
from logica.cuotas import factibilidad              # noqa: E402
from logica.festivos_precarga import festivos_precargados, mezclar  # noqa: E402


def run(anio, fest, n_eq, n_ar, mod, he):
    cal = Calendario(anio, [datetime.date.fromisoformat(x) for x in fest])
    asign, err, cuotas = resolver_plan(cal, n_eq, n_ar, mod, he)
    return cal, asign, err, cuotas


def _resuelto(cal, asign, err, cuotas, mod, he):
    ok, _ = validar_resultado(cal, asign, cuotas, mod, he)
    wb = GeneradorExcel(cal, asign, len(asign.equipo), len(asign.area),
                        mod).construir()
    return ok, verificar_libro(wb, cal, asign, mod)


class TestBisiesto(unittest.TestCase):
    def test_2028_resuelve_y_verifica(self):
        cal_f = festivos_precargados(2028)
        cal = Calendario(2028, cal_f)
        asign, err, cuotas = resolver_plan(cal, 8, 2, 2, 850)
        self.assertEqual(err, "")
        ok, fallos = _resuelto(cal, asign, err, cuotas, 2, 850)
        self.assertTrue(ok)
        self.assertEqual(fallos, [])
        _, msg = validar_resultado(cal, asign, cuotas, 2, 850)
        self.assertIn("AVISO R28", msg)
        dias_anio = 366
        celdas = (sum(len(x) for x in asign.equipo.values())
                  + sum(len(x) for x in asign.area.values()) + len(asign.bolsa))
        self.assertEqual(celdas, dias_anio * 2)


class TestRepartoEspecialesArea(unittest.TestCase):
    """Nota del 18/11/2026: el caso 11 EAP · 3 área · 840 h repartía los
    especiales 3/2/1 (R2 con 3 y R1 con 1). Debe quedar 2/2/2."""

    def test_caso_840_reparto_2_2_2(self):
        fest, _, _ = mezclar([datetime.date(2027, 5, 25),
                              datetime.date(2027, 9, 8)], 2027)
        cal = Calendario(2027, fest)
        asign, err, cuotas = resolver_plan(cal, 11, 3, 2, 840, 1460)
        self.assertEqual(err, "")
        cuenta = [sum(1 for f in fs
                      if cal.por_fecha(datetime.date.fromisoformat(f))
                      .grupo_especial)
                  for fs in asign.area.values()]
        vacio = sum(1 for b in asign.bolsa
                    if cal.por_fecha(datetime.date.fromisoformat(b["fecha"]))
                    .grupo_especial)
        # R20b: el «Vacío» es un área más → 6 especiales entre 4 entidades
        self.assertEqual(sorted(cuenta + [vacio]), [1, 1, 2, 2])
        self.assertGreaterEqual(vacio, 1)
        ok, fallos = _resuelto(cal, asign, err, cuotas, 2, 840)
        self.assertTrue(ok)
        self.assertEqual(fallos, [])


class TestFestivos(unittest.TestCase):
    """Festivo en sábado / en jueves: se empareja igual (D11) y 24 h."""

    def test_festivo_en_sabado(self):
        # 2027-05-01 cae en sábado: el pool S lo absorbe (D11)
        cal = Calendario(2027, [datetime.date(2027, 5, 1)])
        asign, err, cuotas = resolver_plan(cal, 11, 3, 2, 880)
        self.assertEqual(err, "")
        ok, fallos = _resuelto(cal, asign, "", cuotas, 2, 880)
        self.assertTrue(ok)
        self.assertEqual(fallos, [])

    def test_festivo_en_jueves(self):
        # 2027-03-25 es jueves (Semana Santa): pareja con su sábado +5? no:
        # la pareja es sáb→jue+5; el jueves festivo se compensa del pool F.
        cal = Calendario(2027, [datetime.date(2027, 3, 25)])
        asign, err, cuotas = resolver_plan(cal, 11, 0, 2, 880)
        self.assertEqual(err, "")
        ok, fallos = _resuelto(cal, asign, "", cuotas, 2, 880)
        self.assertTrue(ok)
        self.assertEqual(fallos, [])


class TestPlantillas(unittest.TestCase):
    def test_r13_plantilla_mayor_que_capacidad(self):
        # 52 sábados · 1 módulo · 10 enfermeras: imposible (R13)
        cal = Calendario(2027, [])
        _, err, _ = resolver_plan(cal, 10, 0, 1, 880)
        self.assertIn("admisible", err)

    def test_factibilidad_mensaje_maximo(self):
        cal = Calendario(2026, [])
        ok, msg = factibilidad(cal, 9, 1)
        self.assertFalse(ok)
        self.assertIn("Máximo de enfermeras de equipo admisible: 8", msg)


class TestObjetivoHoras(unittest.TestCase):
    def test_objetivo_menor_base_492(self):
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-12-25", "2027-01-01"]])
        asign, err, cuotas = resolver_plan(cal, 11, 0, 2, 400)
        self.assertEqual(err, "")
        self.assertEqual(cuotas.lmx, 0)
        self.assertTrue(cuotas.avisos)      # aviso de objetivo insuficiente
        # uniformes salvo redondeo de festivos (±24 h por f redondeado a alumna)
        horas = [sum(cal.por_fecha(datetime.date.fromisoformat(f)).horas
                     for f in fs) for fs in asign.equipo.values()]
        self.assertLessEqual(max(horas) - min(horas), 24)
        self.assertGreater(horas[0], 400)            # base obligatoria 492 h

    def test_demanda_menor_que_oferta_bolsa_cero(self):
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-01-01", "2027-12-25"]])
        asign, err, cuotas = resolver_plan(cal, 11, 3, 2, 880)
        self.assertEqual(err, "")
        self.assertEqual(len(asign.bolsa), 0)

    def test_bolsa_manual_cuando_oferta_corta(self):
        # m=2, 1 sola enfermera de equipo y 0 de área: la bolsa queda enorme
        cal = Calendario(2027, [])
        asign, err, cuotas = resolver_plan(cal, 1, 0, 2, 492)
        self.assertEqual(err, "")
        self.assertGreater(len(asign.bolsa), 0)
        self.assertGreater(sum(b["horas"] for b in asign.bolsa), 0)


class TestTopeArea(unittest.TestCase):
    """horas_area > 0 limita el relleno del área; el resto va a la bolsa."""

    def test_area_no_supera_objetivo(self):
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-01-01", "2027-12-25"]])
        asign, err, cuotas = resolver_plan(cal, 4, 2, 2, 600, 900)
        self.assertEqual(err, "")
        horas = [sum(cal.por_fecha(datetime.date.fromisoformat(f)).horas
                     for f in fs) for fs in asign.area.values()]
        self.assertTrue(all(h <= 900 + 24 for h in horas))   # soft cap ≤ +24 h
        self.assertGreater(len(asign.bolsa), 0)              # resto → bolsa
        ok, fallos = _resuelto(cal, asign, "", cuotas, 2, 600)
        self.assertTrue(ok)
        self.assertEqual(fallos, [])

    def test_sin_objetivo_no_para_por_horas(self):
        # horas_area = 0 → sin límite de horas: el área no se detiene por
        # cuota, solo por la regla dura de no-consecutivos (con 2 enfermeras
        # y m=2 quedan celdas para la bolsa los días alternos)
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-01-01", "2027-12-25"]])
        asign, err, _ = resolver_plan(cal, 4, 2, 2, 600, 0)
        self.assertEqual(err, "")
        horas = [sum(cal.por_fecha(datetime.date.fromisoformat(f)).horas
                     for f in fs) for fs in asign.area.values()]
        self.assertGreater(min(horas), 900)   # sin tope: sigue rellenando
        for fs in asign.area.values():
            fset = {datetime.date.fromisoformat(x) for x in fs}
            for f in fset:
                self.assertNotIn(f + datetime.timedelta(days=1), fset)


class TestBolsaNoSeguida(unittest.TestCase):
    """La bolsa «Vacío» se reparte por el año y sus días no quedan seguidos."""

    def test_bolsa_pequeña_sin_seguidos(self):
        # golden-like: 2 celdas de bolsa en días no consecutivos
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-01-01", "2027-12-25"]])
        asign, err, _ = resolver_plan(cal, 11, 3, 2, 880, 1460)
        self.assertEqual(err, "")
        fechas = sorted(datetime.date.fromisoformat(b["fecha"])
                        for b in asign.bolsa)
        self.assertGreaterEqual(len(fechas), 1)
        for a, b in zip(fechas, fechas[1:]):
            self.assertGreater((b - a).days, 1,
                               f"bolsa en días seguidos: {a} y {b}")

    def test_bolsa_moderada_sin_seguidos(self):
        # 133 días de bolsa repartidos sin adyacencias (best effort)
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-01-01", "2027-12-25"]])
        asign, err, _ = resolver_plan(cal, 9, 3, 2, 860, 1300)
        self.assertEqual(err, "")
        fechas = sorted({datetime.date.fromisoformat(b["fecha"])
                         for b in asign.bolsa})
        self.assertGreater(len(fechas), 100)
        pares = [b for a, b in zip(fechas, fechas[1:]) if (b - a).days == 1]
        self.assertLessEqual(len(pares), 2,
                             f"demasiados días de bolsa seguidos: {pares[:5]}")

    def test_caso_10_2_tope_1460_sin_seguidos(self):
        # caso real de usuario: 10 enfermeras · 2 de área · tope 1460:
        # el fallo del relleno caía junto a un día reservado → par seguido
        cal = Calendario(2027, festivos_precargados(2027))
        asign, err, _ = resolver_plan(cal, 10, 2, 2, 880, 1460)
        self.assertEqual(err, "")
        fechas = sorted({datetime.date.fromisoformat(b["fecha"])
                         for b in asign.bolsa})
        self.assertGreater(len(fechas), 50)
        pares = [b for a, b in zip(fechas, fechas[1:]) if (b - a).days == 1]
        self.assertEqual(pares, [], f"días de bolsa seguidos: {pares[:5]}")

    def test_bolsa_masiva_mejor_esfuerzo(self):
        # con falta de personal la bolsa supera la mitad de los días: no se
        # puede garantizar la no-adyacencia, pero el solver no se cuelga
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in
                                ["2027-01-01", "2027-12-25"]])
        asign, err, _ = resolver_plan(cal, 6, 2, 2, 700, 900)
        self.assertEqual(err, "")
        self.assertGreater(len(asign.bolsa), 300)


class TestAreaProporcional(unittest.TestCase):
    """Las enfermeras de área reparten las categorías de forma proporcional."""

    FEST = ["2027-01-01", "2027-12-25"]

    def _reparto(self, n_eq, n_ar, m, he, ha):
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in self.FEST])
        asign, err, cuotas = resolver_plan(cal, n_eq, n_ar, m, he, ha)
        self.assertEqual(err, "")
        cats = {}
        for n, fs in asign.area.items():
            fset = {datetime.date.fromisoformat(x) for x in fs}
            cats[n] = collections.Counter(
                categoria_dia(cal.por_fecha(f)) for f in fset)
        return cal, asign, cuotas, cats

    def test_golden_proporcional(self):
        _, _, _, cats = self._reparto(11, 3, 2, 880, 1460)
        # Tolerancia 4 (no 3) en este fixture de 2 festivos: la regla de
        # festivos especiales añade una celda de bolsa y desplaza el reparto
        # del área. El golden real de 2027 sigue en diferencia 0.
        for clave in ("S", "D", "V", "J", "F", "LMX"):
            valores = [c.get(clave, 0) for c in cats.values()]
            self.assertLessEqual(max(valores) - min(valores), 4,
                                 f"{clave} desequilibrado: {valores}")

    def test_validador_detecta_desequilibrio(self):
        # el validador interno falla con un reparto claramente desproporcionado
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in self.FEST])
        _, asign, cuotas, _ = self._reparto(11, 3, 2, 880, 1460)
        ok, msg = validar_resultado(cal, asign, cuotas, 2, 880)
        self.assertTrue(ok)                       # el caso normal está equilibrado
        asign.area["R1"] = [f for f in asign.area["R1"]
                            if cal.por_fecha(datetime.date.fromisoformat(f))
                            .weekday != 5]
        ok, msg = validar_resultado(cal, asign, cuotas, 2, 880)
        self.assertFalse(ok)
        self.assertIn("desproporcionado de S", msg)


class TestValidarContrato(unittest.TestCase):
    BASE = {"anio": 2027, "enfermeras": 11, "enfermeras_area": 3,
            "modulos_guardia": 2, "horas_equipo": 880, "horas_area": 1460,
            "festivos": ["2027-01-01", "2027-12-25"]}

    def test_ok(self):
        self.assertIsNone(validar(self.BASE))

    def test_modulos(self):
        for mal in (0, 3):
            p = dict(self.BASE, modulos_guardia=mal)
            self.assertIsNotNone(validar(p))

    def test_negativas(self):
        p = dict(self.BASE, horas_area=-1)
        self.assertIsNotNone(validar(p))

    def test_anio_fuera(self):
        self.assertIsNotNone(validar(dict(self.BASE, anio=2110)))
        self.assertIsNotNone(validar(dict(self.BASE, anio="abc")))

    def test_duplicados(self):
        p = dict(self.BASE, festivos=["2027-01-01", "2027-01-01"])
        self.assertIn("duplicados", str(validar(p)))

    def test_anios_mezclados(self):
        p = dict(self.BASE, festivos=["2027-01-01", "2028-01-01"])
        self.assertIn("otro año", str(validar(p)))

    def test_procesar_rechaza_r13(self):
        r = procesar(dict(self.BASE, festivos=[], modulos_guardia=1,
                          enfermeras=10))
        self.assertFalse(r.ok)
        self.assertIn("Máximo", r.mensaje)

    def test_procesar_genera_bytes(self):
        r = procesar(self.BASE)
        self.assertTrue(r.ok)
        self.assertTrue(r.contenido.startswith(b"PK"))   # xlsx zip


class TestFestivosEspeciales(unittest.TestCase):
    """R11/R12b/R12c: Navidad y Semana Santa se reparten aparte."""

    # 2027: Semana Santa = jueves 25 y viernes 26 de marzo
    FEST = ["2027-01-01", "2027-03-25", "2027-03-26", "2027-12-25"]

    def test_equipo_maximo_un_especial_y_area_por_grupos(self):
        """R12c/R12d (Rev. 7): cada letra hace MÁXIMO UN especial al año
        (si es matemáticamente posible: celdas de especial ≤ nº de letras) y
        una enfermera de área no repite grupo (si hace dos, una de Navidad y
        otra de Semana Santa)."""
        cal, asign, err, _ = run(2027, self.FEST, 11, 3, 2, 880)
        self.assertEqual(err, "")
        celdas_eq = sum(cal.celdas_equipo_especiales(2)[dd.fecha]
                        for dd in cal.dias if dd.grupo_especial)
        for nombre, fechas in asign.equipo.items():
            esp = [f for f in fechas
                   if cal.por_fecha(datetime.date.fromisoformat(f)).grupo_especial]
            if celdas_eq <= len(asign.equipo):
                self.assertLessEqual(len(esp), 1,
                                     f"{nombre} hace {len(esp)} especiales")
        celdas_ar = {g: sum(1 for dd in cal.dias if dd.grupo_especial == g
                            and cal.celdas_equipo_especiales(2)[dd.fecha] < 2)
                     for g in ("NAV", "SS")}
        for nombre, fechas in asign.area.items():
            for g, n in celdas_ar.items():
                k = sum(1 for f in fechas
                        if cal.por_fecha(datetime.date.fromisoformat(f)).grupo_especial == g)
                if n <= len(asign.area):
                    self.assertLessEqual(k, 1,
                                         f"{nombre} repite grupo {g}")

    def test_mitad_equipo_mitad_area_con_dos_modulos(self):
        cal, asign, err, _ = run(2027, self.FEST, 11, 3, 2, 880)
        self.assertEqual(err, "")
        for dd in cal.dias:
            if dd.grupo_especial is None:
                continue
            n_eq = sum(dd.fecha.isoformat() in fs for fs in asign.equipo.values())
            n_ar = sum(dd.fecha.isoformat() in fs for fs in asign.area.values())
            self.assertEqual((n_eq, n_ar), (1, 1), dd.fecha)

    def test_plan_limita_especiales_de_equipo_a_n_letras(self):
        """R12c (Rev. 8): el plan no da al equipo más celdas de especial que
        letras (cada letra hace máximo UN especial); el exceso pasa al área
        empezando por el día no forzado más tardío (el 31/12 con 4 letras
        en 2027)."""
        fest6 = self.FEST + ["2027-12-24", "2027-12-31"]
        cal = Calendario(2027, [datetime.date.fromisoformat(x)
                                 for x in fest6])
        plan = cal.celdas_equipo_especiales(1, 4)
        self.assertEqual(sum(plan.values()), 4)      # tope: 4 celdas de equipo
        self.assertEqual(plan[datetime.date(2027, 12, 31)], 0)  # la que sobra
        self.assertEqual(plan[datetime.date(2027, 12, 24)], 0)  # alternancia
        for dd in cal.dias:
            if dd.grupo_especial and (dd.es_sabado or dd.es_jueves):
                self.assertEqual(plan[dd.fecha], 1, dd.fecha)  # R13 forzado
        plan2 = cal.celdas_equipo_especiales(1, 11)
        self.assertEqual(sum(plan2.values()), 5)   # sin tope: 5 de 6 (R12b)

    def test_un_modulo_alterna_equipo_y_area(self):
        cal = Calendario(2027, [datetime.date.fromisoformat(x) for x in self.FEST])
        celdas = cal.celdas_equipo_especiales(1)
        for dd in cal.dias:
            if dd.grupo_especial is None:
                continue
            self.assertIn(celdas[dd.fecha], (0, 1), dd.fecha)
            if dd.weekday in (5, 3):                  # sábado y jueves: siempre equipo
                self.assertEqual(celdas[dd.fecha], 1, dd.fecha)
        por_grupo = {"NAV": [], "SS": []}
        for dd in cal.dias:
            if dd.grupo_especial and dd.weekday not in (5, 3):
                por_grupo[dd.grupo_especial].append(celdas[dd.fecha])
        for grupo, valores in por_grupo.items():
            self.assertTrue(all(a != b for a, b in zip(valores, valores[1:])), grupo)

    def test_validar_rechaza_menos_de_minimos(self):
        base = {"anio": 2027, "enfermeras": 4, "enfermeras_area": 1,
                "modulos_guardia": 2, "horas_equipo": 880, "horas_area": 1460,
                "festivos": []}
        self.assertIsNone(validar(base))
        self.assertIn("al menos 4", validar({**base, "enfermeras": 3}))
        self.assertIn("al menos 1", validar({**base, "enfermeras_area": 0}))


class TestCuotasIntocables(unittest.TestCase):
    """Nota 5 (18/11/2026): 6 sábados, 6 domingos, 6 jueves y 6 viernes por
    enfermera de equipo, incluyendo los festivos que caen en sábado/jueves."""

    def test_6_6_6_6_en_anios_con_festivo_en_sabado_y_jueves(self):
        # 2027: 1/5 cae en sábado. 2031: 1/5 cae en jueves y una pareja
        # puede entrar por la reparación (caso D con 5 jueves visto antes).
        for anio in (2027, 2031):
            cal = Calendario(anio, festivos_precargados(anio))
            asign, err, cuotas = resolver_plan(cal, 11, 3, 2, 884, 1460)
            self.assertEqual(err, "", anio)
            for nombre, fechas in asign.equipo.items():
                cont = collections.Counter(
                    categoria_dia(cal.por_fecha(datetime.date.fromisoformat(f)))
                    for f in fechas)
                self.assertEqual((cont["S"], cont["D"], cont["V"], cont["J"]),
                                 (6, 6, 6, 6),
                                 f"{anio} {nombre}: "
                                 f"S/D/V/J={cont['S']}/{cont['D']}/"
                                 f"{cont['V']}/{cont['J']}")


class TestRepartoMensual(unittest.TestCase):
    """Nota 5 (18/11/2026): el reparto mensual debe ser lo más equitativo
    posible sin romper ninguna condición dura."""

    def test_meses_equilibrados_caso_cliente(self):
        cal = Calendario(2027, [datetime.date(2027, 5, 25),
                                datetime.date(2027, 9, 8)])
        asign, err, cuotas = resolver_plan(cal, 11, 3, 2, 884, 1460)
        self.assertEqual(err, "")
        cuenta = {n: collections.Counter(
            datetime.date.fromisoformat(f).month for f in fs)
            for n, fs in asign.equipo.items()}
        for mes in range(1, 13):
            valores = [c[mes] for c in cuenta.values()]
            self.assertLessEqual(max(valores) - min(valores), 2,
                                 f"mes {mes}: {valores}")
        ok, msg = validar_resultado(cal, asign, cuotas, 2, 884)
        self.assertTrue(ok, msg)


class TestResumenAnualFormato(unittest.TestCase):
    """Nota 6 (18/11/2026): sábados festivos en la columna S y relleno de
    N/P/R solo cuando hay valor; líneas de cuadrícula en las filas 3 y 76."""

    @classmethod
    def setUpClass(cls):
        cls.cal = Calendario(2027, [datetime.date(2027, 5, 1),
                                    datetime.date(2027, 5, 25),
                                    datetime.date(2027, 9, 8)])
        cls.asign, cls.err, cls.cuotas = resolver_plan(
            cls.cal, 11, 3, 2, 884, 1460)
        cls.wb = GeneradorExcel(cls.cal, cls.asign, 11, 3,
                               2).construir()
        cls.ws = cls.wb.worksheets[0]

    def test_sabado_festivo_cuenta_en_s(self):
        equipo = set(self.asign.equipo)
        fila = FILA_INICIO_RESUMEN + 1
        vistos = 0
        while True:
            nombre = self.ws.cell(row=fila, column=2).value
            if nombre not in equipo:
                break
            self.assertEqual(
                emular_formula(self.ws, self.ws[f"K{fila}"].value or 0), 6,
                f"{nombre}: la columna S debe mostrar 6 sábados")
            vistos += 1
            fila += 1
        self.assertEqual(vistos, 11)

    def test_relleno_condicional_en_n_p_r(self):
        rangos = {str(rng.sqref) for rng in
                  self.ws.conditional_formatting._cf_rules}
        for col in ("N", "P", "R"):
            self.assertIn(f"{col}{FILA_INICIO_RESUMEN + 1}:"
                          f"{col}{FILA_INICIO_RESUMEN + 14}", rangos)
        # las celdas de datos no llevan relleno fijo (solo el condicional)
        for fila in range(FILA_INICIO_RESUMEN + 1,
                          FILA_INICIO_RESUMEN + 15):
            for col in ("N", "P", "R"):
                self.assertIsNone(self.ws[f"{col}{fila}"].fill.fill_type)

    def test_cuadricula_filas_3_y_76(self):
        for fila in (3, 76):
            for col in range(44, 86):        # AR..CG (14 profesionales)
                self.assertEqual(
                    self.ws.cell(row=fila, column=col).border.bottom.style,
                    "thin", f"{fila}/{col} sin línea inferior")


if __name__ == "__main__":
    unittest.main()
