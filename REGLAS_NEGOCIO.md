# REGLAS DE NEGOCIO — Generador de calendarios de guardias

> Documento para el cliente. Cada regla tiene un código (**R1, R2, …**) para poder pedir
> cambios concretos: *"modifica la R7"*.

---

## 1. Datos que se piden en el formulario

- **R1.** Nº de enfermeras de equipo (**mínimo 4**). Se les asignan letras: A, B, C, D…
- **R2.** Nº de enfermeras de área (**mínimo 1**). Se les asigna: R1, R2, R3…
- **R3.** Módulos de guardia: **1 o 2**. Es el número de personas de guardia el mismo día.
- **R4.** Horas objetivo por enfermera de equipo (**mínimo 1**).
- **R5.** Horas objetivo por enfermera de área (**mínimo 1**).
- **R6.** El formulario incluye el **año** del calendario (por defecto, **el siguiente al
  actual**). Los festivos nacionales y autonómicos de ese año se precargan
  automáticamente, y el usuario añade los **festivos locales**; el conjunto de ambos es
  el que usa la aplicación.

El calendario se genera para **cualquier año**.

**Valores por defecto del formulario:** 11 enfermeras de equipo, 3 de área, 2 módulos,
884 h de equipo y 1460 h de área, con los festivos locales **25 de mayo** y
**8 de septiembre** del año elegido.

---

## 2. Cuántas horas vale cada guardia

- **R7.** Día laborable de lunes a viernes (no festivo): **17 horas**.
- **R8.** Sábado (no festivo): **24 horas**.
- **R9.** Domingo: **24 horas**.
- **R10.** Festivo (cualquiera): **24 horas**, aunque caiga en sábado, domingo o laborable.
  **El festivo prevalece sobre el día de la semana.**

---

## 3. Festivos especiales

- **R11.** Son festivos especiales: **1 de enero**, **24, 25 y 31 de diciembre** y el
  **jueves y viernes santo** (Semana Santa). Las fechas cambian cada año y se calculan
  automáticamente. Sábado y domingo de Pascua **no** son especiales.
- **R12.** De cada festivo **no especial**, **la mitad de las guardias son para el equipo
  y la otra mitad para el área**. Si hay un solo módulo de guardia, los festivos se
  alternan entre equipo y área.
- **R12b.** Los festivos especiales se reparten **aparte** de los demás: **la mitad para
  el equipo y la mitad para el área**. Con un solo módulo, equipo y área se alternan por
  día, empezando por el equipo; los sábados y jueves de especial son siempre del equipo.
  **El equipo nunca puede tener más celdas de especial que letras** (R12c): si el plan le
  da más, las celdas de equipo más tardías de días no forzados pasan al **área** (sábados
  y jueves forzados solo al final, si aún sobraran).
- **R12c.** Cada enfermera de **equipo** hace **máximo un festivo especial al año**: si
  hace uno, de Navidad o de Semana Santa, ya no hace otro. Solo cuando es
  **matemáticamente imposible** (más celdas de especial para el equipo que letras
  disponibles) repetirá una — y será la que menos especiales tenga.
- **R12d.** En el **área** (y en el «Vacío», que es un área más) el número total de
  especiales se reparte **lo más equilibrado posible** entre las enfermeras (por ejemplo,
  6 celdas entre 3 enfermeras → **2/2/2**). Además, si una enfermera acaba con **dos**
  especiales, se procura que sean **uno de Navidad y otro de Semana Santa**; cuando es
  **matemáticamente imposible** (por ejemplo, 4 Navidades y 2 Semanas Santas entre 3
  enfermeras), una repetirá grupo, pero **nunca se acumulan tres especiales en una y uno
  en otra**.

---

## 4. Reglas para el equipo (las letras)

- **R13.** Cada enfermera de equipo hace **exactamente 6 viernes, 6 sábados, 6 domingos
  y 6 jueves**. Los festivos que caigan en sábado cuentan como uno de los 6 sábados; si
  un jueves de pareja cae en festivo, se compensa con otro jueves para mantener los 6
  jueves (R22). Si con el nº de enfermeras del formulario no fuera posible (p. ej.,
  plantillas muy grandes), la aplicación lo informa.
- **R14.** **Cada sábado de guardia lleva el jueves siguiente (+5 días) a la misma
  enfermera.** La necesidad real es que la enfermera descanse **72 horas alrededor de cada
  sábado**: no trabaja el **jueves y viernes anteriores**, ni del **domingo al miércoles
  posteriores** — por eso su siguiente guardia tras el sábado es el jueves. Esta es la
  norma que la aplicación aplica **siempre** (la variante de guardar el jueves *anterior*
  solo se usa a mano cuando hay puente).
- **R15.** Ninguna enfermera de equipo tiene **dos guardias seguidas** (días consecutivos).
- **R16.** El resto de días laborables (lunes, martes y miércoles) se reparte también
  equitativamente, hasta aproximarse a las horas objetivo.
- **R16b.** El reparto se equilibra **a lo largo del año**: dentro de cada mes, el número
  de guardias de las enfermeras de equipo se procura igualar lo máximo que permitan las
  condiciones anteriores (en la práctica, la diferencia dentro de un mismo mes no supera
  2 guardias).
- **R17.** Si las horas pedidas no se alcanzan **exactamente**, el reparto se queda **por
  debajo del objetivo, nunca por encima**, y el resultado informa del desvío
  (p. ej. 880 h frente a 884 pedidas).

---

## 5. Reglas para el personal de área

- **R18.** Las enfermeras de área cubren las guardias que el equipo no ocupa, y las horas
  se reparten de forma **equitativa** entre todas (mismo total aproximado para cada una).
- **R18b.** Las guardias de cada enfermera se colocan **lo separadas que permita la carga
  del año**: a igualdad de condiciones se prefiere siempre a quien más días de descanso
  lleva desde su guardia anterior. Cuando la plantilla está casi llena (p. ej. 1 módulo con
  pocas enfermeras) hay poco margen y puede haber guardias con un solo día de descanso
  entre ellas: es lo máximo que permiten las horas pedidas.
- **R28.** Cada enfermera de área (R1, R2, …) tiene que descansar **al menos un fin de semana
  completo al mes**: viernes, sábado y domingo libres, todos dentro del mismo mes. Un
  sábado festivo asignado a esa enfermera cuenta como guardia y bloquea ese fin de semana.
  El calendario busca cumplirlo intercambiando guardias entre enfermeras de área de la misma
  categoría. Si con la plantilla del formulario no es posible, la generación **no se
  bloquea**: el informe muestra un aviso con los meses afectados.

---

## 6. Cuándo no se alcanzan las horas

- **R19.** Si se alcanza el objetivo de todas y **sobran** guardias por cubrir, esas celdas
  se marcan **"Vacío"**: son una **bolsa de horas** para asignar manualmente. La aplicación
  no las rellena.
- **R20.** Si el año **no da para más** (se piden más horas de las que existen), se reparte
  lo máximo posible de forma equitativa y el resultado informa de las **horas sin cubrir**.
- **R20b.** Los días **«Vacío»** de la bolsa se reparten por todo el año **de forma
  uniforme, como si fueran las guardias de otra enfermera de área**, y se evita que queden
  en **días seguidos** (si la bolsa es mayor que la mitad del año, es matemáticamente
  imposible y se hace lo mejor posible). Además se reparten de forma **equitativa entre los
  meses**: si un mes acumula más «Vacío» de los que le tocan (p. ej. porque las horas del
  área se agotan al final del año), la aplicación traspasa horas de los meses con menos
  «Vacío» hasta nivelarlos. El «Vacío» se trata como **un área más en todo el reparto**: de
  cada tipo de día (sábados, domingos, viernes, jueves, festivos y laborables) recibe su
  **parte proporcional**, incluidos sus **festivos y festivos especiales** (Navidad /
  Semana Santa). Las horas que quedan fuera de esa parte siguen siendo las horas restantes
  que puede repartir a mano.

---

## 7. Casos particulares del calendario

- **R21.** Si un festivo cae en **sábado**, puntúa como festivo (24 h) y **cuenta como uno
  de los 6 sábados** de esa enfermera; el resumen anual lo muestra en la columna de los
  sábados, no en la de festivos. Como todo sábado de guardia, **su jueves anterior queda
  de descanso** y **trabaja el jueves siguiente (+5 días)**, que lleva a la misma enfermera
  (misma regla de 72 h que la R14).
- **R22.** Si un festivo cae en **jueves** y ese jueves viene de una pareja de sábado, la
  pareja puntúa como festivo y a esa enfermera se le **compensa** con un jueves normal más,
  para mantener sus 6 jueves y no perder guardias respecto a sus compañeras.

---

## 8. Qué contiene el Excel generado

- **R23.** **Hoja principal**: calendario del año completo (12 meses), con las letras del
  equipo en su fila y el personal de área en la suya. Los festivos y las celdas de la bolsa
  de horas («Vacío») se distinguen visualmente del resto y hay una **leyenda de colores**
  (sábado/domingo, festivo, festivo especial y «Vacío»).
- **R24.** **Estadísticas mensuales** por enfermera (horas laborables / horas de fin de
  semana y festivos / total) y **resumen anual**: lunes a domingo, festivos, horas y número
  de guardias.
- **R25.** **Una hoja por enfermera**: su calendario del año resumido (solo con sus
  guardias) y el resumen de sus horas, festivos trabajados, etc.
- **R26.** Título del calendario con el número de profesionales y el año elegido.
- **R27.** El archivo descargado se nombra con los datos del formulario:
  **`<nº>EAP-<nº>AREA-<año>.xlsx`** (por ejemplo, `12EAP-4AREA-2027.xlsx`).

---

*Para pedir un cambio, indique el código de la regla. Ejemplo: "la R17 quiero que avise
en rojo en lugar de informar del desvío".*
