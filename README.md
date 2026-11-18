# Calendarios

Formulario web (Streamlit) para capturar parámetros y modificar un Excel.

## Estructura

```
Calendarios/
├── app.py                     # Formulario (front)
├── config/
│   ├── parametros.py          # Parámetros definidos DECLARATIVAMENTE (incluye campo «anio»)
│   └── version.py             # APP_VERSION (nota 4): sube con CUALQUIER cambio de código
├── logica/
│   ├── excel_logica.py        # Contrato: validar() + procesar() → Resultado
│   ├── calendario.py          # M1: días del año, categorías, horas, Pascua (Butcher)
│   ├── cuotas.py              # M1: cuotas fijas 6/6/6/6 (R13), f/LMX, mitades de festivos
│   ├── solver.py              # M2: parejas sáb→jue+5, descanso 72 h, bolsa
│   ├── validar_resultado.py   # M3: comprobación de reglas sobre la asignación
│   ├── generador.py           # M4: libro Excel (maqueta, fórmulas, colores, detalles)
│   ├── verificar_libro.py     # Emulación de las fórmulas del libro (§9.4)
│   └── festivos_precarga.py   # M6: precarga de festivos Estado/CL + 24·12 y 31·12
├── referencia/                # Scripts validados del modelo 2027 + golden congelado
├── tests/                     # Golden 2027, límites §8 y parámetros (unittest)
├── .streamlit/
│   └── config.toml            # Tema y colores
├── requirements.txt
└── README.md
```

## Puesta en marcha

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Pruebas

```bash
.venv/bin/python -m unittest discover -s tests
```

## Versión y caché del navegador (nota 4 del 17/11/2026)

Cada cambio de código debe subir `APP_VERSION` en `config/version.py`
(p. ej. `1.1` → `1.2`). La versión aparece:

- al final del mensaje de resultado de la app (`*v1.1*`),
- en la esquina A1 de la hoja principal del Excel (gris pequeño),
- en las propiedades del libro.

Así se comprueba de un vistazo que el archivo descargado es el NUEVO y no
una copia servida por la caché del navegador.

## Notas de calidad del solver (17/11/2026)

- **Autoajuste de anchos**: todas las hojas ajustan el ancho de sus columnas
  al texto (nota 1), salvo la rejilla del calendario (E–AN) para no alterar
  la maqueta; en los detalles los valores largos se combinan B:V con ajuste
  de texto.
- **Guardias espaciadas** (nota 2): los desempates del solver prefieren la
  enfermera con más días de descanso desde su guardia más próxima, sin tocar
  las reglas (la proporcionalidad R18 sigue primero en la clave del área).
- **Bolsa repartida** (nota 3): los días «Vacío» se reservan en posiciones
  cronológicas ~equidistantes, como si fueran otra enfermera de área, y el
  solver elige el intento con la bolsa más uniformemente repartida.


## División de trabajo

- **Sesión Front (esta)**: formulario, parámetros, UX. Los parámetros se
  definen en `config/parametros.py` (campos numéricos, fechas dinámicas y
  validaciones cruzadas); añadir uno nuevo no requiere tocar `app.py`.
- **Sesión de lógica**: implementar `validar()` y `procesar()` en
  `logica/excel_logica.py`, devolviendo un `Resultado`.

La sesión de lógica NO debe tocar `app.py`; solo el módulo de lógica.
