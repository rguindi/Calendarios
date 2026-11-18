# -*- coding: utf-8 -*-
"""Parámetros declarativos: campo `anio` (D13) primero y con límites correctos."""

import datetime
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from config.parametros import CAMPOS_NUMERICOS, FESTIVOS_INICIALES  # noqa: E402


class TestValoresPorDefecto(unittest.TestCase):
    """Nota 1 (18/11/2026): calendario tipo Zamora 11 EAP + 3 área, 2 módulos,
    884 h de equipo (el área conserva 1460 h) y festivos 25/5 y 8/9."""

    def test_iniciales_del_caso_cliente(self):
        iniciales = {campo.clave: campo.inicial for campo in CAMPOS_NUMERICOS}
        self.assertEqual(iniciales["enfermeras"], 11)
        self.assertEqual(iniciales["enfermeras_area"], 3)
        self.assertEqual(iniciales["modulos_guardia"], 2)
        self.assertEqual(iniciales["horas_equipo"], 884)
        self.assertEqual(iniciales["horas_area"], 1460)

    def test_festivos_locales_por_defecto(self):
        self.assertEqual(tuple(FESTIVOS_INICIALES), ((5, 25), (9, 8)))


class TestCampoAnio(unittest.TestCase):
    def test_anio_primero(self):
        self.assertEqual(CAMPOS_NUMERICOS[0].clave, "anio")

    def test_limites_d13(self):
        anio = CAMPOS_NUMERICOS[0]
        self.assertEqual(anio.minimo, 2020)
        self.assertEqual(anio.maximo, 2100)

    def test_inicial_siguiente_anio(self):
        # tolerante a la medianoche de fin de año
        esperado = datetime.date.today().year + 1
        self.assertIn(CAMPOS_NUMERICOS[0].inicial, (esperado, esperado + 1))


if __name__ == "__main__":
    unittest.main()
