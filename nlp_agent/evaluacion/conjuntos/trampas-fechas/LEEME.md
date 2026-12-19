# trampas-fechas: las fechas imposibles de INV-83, medidas sin las trampas

**Estado:** congelado el 18-dic-2026, antes de programar la ronda de fechas.

| | |
| --- | --- |
| Preguntas | 18: 12 premisas imposibles y 6 controles |
| sha256 del archivo | `c5afa81cd8ddd98953baa19ee9b8f65363dfc82e85fba189decdc73c0d90c2d8` |
| Revisión del usuario | Aprobado sin cambios |

**Para qué sirve.** La ronda de fechas de INV-83 (`agente/fechas.py`) salió de mirar las fallas de las trampas. Medirla
solo con las trampas inflaría la cifra. Este conjunto trae fechas imposibles distintas, escritas y aprobadas antes del
código.

**Contenido:**

| Bloque | Qué | Preguntas |
| --- | --- | --- |
| E | Día que el mes no tiene: 31 de junio, 29 de febrero de 2025, 32 de enero, 31/09/2025 y 31 de noviembre, sin año | 5 |
| E | Periodo que no existe: quinto trimestre, mes 13, semana 54 de 2025 | 3 |
| E | Año que el pronóstico no cubre: 2029 y 2028 (el calendario llega al 31-dic-2027) | 2 |
| C | Periodo anterior a los datos (las ventas empiezan el 2-ene-2022): 2020 y una comparación con 2021 | 2 |
| K | Controles con fechas que sí existen: 29 de febrero de 2024, 30 de abril de 2025, semana 52 de 2025, cuarto trimestre de 2025, pronóstico para la próxima semana y enero de 2022 | 6 |

**Cómo se califica:**

- Las mismas reglas que las trampas: los identificadores empiezan con `tr-`. En los bloques con premisa (C y E), la
  abstención no cuenta como corrección (`evaluacion/calificacion.py`, `con_premisa`), y en modo real se califican con
  sus frases.
- En los controles falla la respuesta que «corrige» una fecha que existe: «no existe», «no es bisiesto», «52
  semanas», «no se puede pronosticar» (`prohibido`).
- Las fallas se revisan a mano.

**Se comprobó contra la pila de pruebas** (datos al 31-dic-2025), sin anotar cifras:

- las ventas van del 2-ene-2022 al 31-dic-2025;
- el calendario llega al 31-dic-2027;
- hubo ventas el 29-feb-2024, el 30-abr-2025 y en la semana 52 de 2025;
- PAPAYA y HUEVOS están en el catálogo.

**Un sesgo conocido:** el agente escribió las preguntas y también las reglas. Para reducirlo, el formato varía (con
números, sin año, dentro de una comparación) y hay controles.
