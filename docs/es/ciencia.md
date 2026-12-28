# Investigación: qué hace Runna y en qué se basa OpenRun

## 1. Qué hace Runna (2026)

Fuentes: [the5krunner – Runna](https://the5krunner.com/runna/), [the5krunner – Is Runna AI?](https://the5krunner.com/2026/09/28/is-runna-ai/), [endurance.biz – Runna 2026 updates](https://endurance.biz/2026/industry-news/runna-updates-beginner-and-return-to-running-training-plans/). Strava compró Runna en abril de 2025; sigue siendo una app independiente.

| Función Runna | OpenRun |
|---|---|
| Planes 5K / 10K / medio / maratón, principiante / vuelta a correr | ✅ 5K, 10K, medio, maratón, "base" (forma general / vuelta a correr), 3 niveles |
| Onboarding: marca reciente, días/semana, día de tirada larga, volumen actual, fecha de carrera, objetivo | ✅ mismo formulario |
| Ritmos personalizados por sesión | ✅ VDOT de Daniels, 10 zonas |
| Predicción de tiempo de carrera que se actualiza | ✅ al inicio, al final (estimada) y tras cada marca/test |
| **Pace Insights**: propone cambiar ritmos según cómo corres | ✅ "Nueva marca/test" y estimación de VDOT por FC (Swain); el coach IA puede recalibrar |
| Las sesiones completadas alimentan el plan | ✅ sync Garmin empareja actividad↔entreno; carga TRIMP/CTL/ATL |
| **"Not feeling 100%"**: bajar intensidad 3–14 días | ✅ mismo botón (reducir o descanso activo) |
| Fuerza, calentamiento, movilidad | ✅ fuerza 2×/sem según fase; calentamientos en cada sesión de calidad |
| Envío al reloj Garmin | ✅ Garmin Connect workout + calendario (se sincroniza al 265) |
| Mileage Insights / briefings de sesión | ✅ % baja intensidad por semana, descripción fisiológica por sesión; el coach IA analiza |
| Adapt for Heat | ➖ previsión informativa; los ritmos de entreno no cambian (solo estrategia de carrera) |
| Coach conversacional | ✅ Claude con herramientas sobre tus datos (Runna no lo tiene) |
| HRV / readiness | ✅ HRV de Garmin, Zepp o medición propia con la Helio Strap (Runna no lo usa) |

Nota: un reportaje del WSJ (febrero 2026) citado por the5krunner recogía fisioterapeutas viendo lesiones asociadas a Runna; por eso OpenRun limita progresión, intensidad y volumen por sesión y usa readiness.

## 2. Bases científicas del motor de planes

### Ritmos: VDOT (Daniels & Gilbert)
- Coste de O₂: `VO2 = -4.60 + 0.182258·v + 0.000104·v²` (v en m/min); fracción sostenible: `0.8 + 0.1894393·e^(-0.012778·t) + 0.2989558·e^(-0.1932605·t)`.
- Zonas (Daniels' Running Formula, 3ª ed.): E 59–74 % VDOT, M = ritmo maratón previsto, T 83–88 %, I 95–100 %, R ~105–110 %.
- Validado en tests: 5K 19:57 ≈ VDOT 50, T ≈ 4:15/km.

### Distribución de intensidad
- ~80 % baja / ~20 % moderada-alta; máximo 2 sesiones de calidad por semana. Seiler & Kjerland 2006; Seiler 2010; Stöggl & Sperlich 2014 (polarizado > umbral/volumen); Casado et al. 2022 (pirámide en fondistas de élite).
- Si la tirada larga lleva bloque a ritmo de carrera, la 2ª sesión de calidad pasa a suave + progresivos.
- Piramidal en base/desarrollo (más umbral) y más polarizado cerca de la carrera (VO₂máx y ritmo de carrera). Filipas et al. 2022: piramidal → polarizado dio la mayor mejora en 5K en 16 semanas.

### Volumen por sesión (Daniels)
- Umbral ~10 % del volumen semanal, I ~8 % (máx. 10 km); con pocos kilómetros o pocos días, donde esas partes se quedan en nada, hasta 12,5 % y 9,5 %; el umbral crece a lo largo del plan. I en repeticiones de 3–5 min con recuperación ≈ igual; R ≤ min(8 km, 5 %), recuperación completa.
- La tirada larga sale de la semana, no de la salida más larga del corredor: 25–34 % del volumen semanal con 4–7 días (Daniels: 30 % por debajo de ~65 km/semana, 25 % por encima), 40 % con 3 días, hasta 6 puntos más en el pico de maratón. Con poco volumen semanal eso se queda corto, así que desde 10K esa parte crece a lo largo del plan hasta que la tirada llega a un objetivo, siempre dentro del +10 % por sesión. Los principiantes llegan al final; el resto, a ~70 % de la carga, para repetir tiradas cerca del máximo. Evidencia: el plan de media [Novice 2](https://www.halhigdon.com/training-programs/half-marathon-training/novice-2-half-marathon/) de Higdon, de 4 días, llega a 12 millas (19 km) con 23 millas semanales; en 556 corredores, las tiradas más largas se asociaron a mejores tiempos en media y no a más lesiones, y los maratonianos con una tirada máxima de menos de 25 km acabaron ~13 min más lentos ([Fokkema et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7496388/); asociaciones, no prueba).

  | | Objetivo, principiante / intermedio / avanzado | Máximo de la semana, 3 / 4 / 5 / 6 / 7 días |
  |---|---|---|
  | 10K | 9 / 13 / 16 km | 46 / 40 / 35 / 31 / 28 % |
  | Media | 16 / 19 / 20 km | 50 / 48 / 42 / 37 / 34 % |
  | Maratón | 28 / 30 / 32 km | 56 / 53 / 46 / 40 / 36 % |

- Si el punto de partida no permite una tirada suficiente (7 km para un 10K, 14 para una media, 25 para un maratón), el plan lo avisa en vez de forzarla.
- Tope por objetivo y nivel (principiante / intermedio / avanzado): 5K 10 / 13 / 16 km; 10K 12 / 16 / 19 km; media 18 / 21 / 24 km; maratón 30 / 32 / 35 km. Un 10K no necesita tiradas de 20 km: el plan intermedio de 10K de Higdon llega a 8 millas (13 km) y la mayoría de planes usan 8–14 millas o 1,5–2 h.
- Las tiradas con ritmo (cambios, progresiva) son ~10 % más cortas y, al llegar al tope, la distancia alterna entre el tope y ~10 % menos. En semanas de descarga y afinamiento baja con la semana.
- Los días suaves no son iguales: más cortos el día después de una sesión dura (≤ 70 % de la tirada) y la víspera de la tirada (≤ 65 %), y una semana sí y otra no uno pasa a ser un rodaje medio-largo (Pfitzinger). Lo que no cabe va a calentamientos y vueltas a la calma más largos.
- Ninguna salida más de ~10 % más larga que la más larga hasta la fecha. Frandsen et al. 2025 (BJSM, 5.205 corredores con datos de Garmin): los picos de una sola sesión > 10 % sobre la salida más larga de los 30 días previos aumentaron las lesiones por sobrecarga (+64 % con 10–30 %, ×2,3 por encima del 100 %); el cambio semanal no.

### Variedad de sesiones
- Cada estímulo tiene varios formatos que rotan (primero el menos usado, nunca el mismo en 2 semanas si se puede evitar). El orden se baraja por atleta: dos amigos con los mismos datos reciben planes distintos pero estables.
  - Cuestas: sprints de 8–10 s, 60 s, 90 s, cuestas largas de 2′30–3′; como mucho una semana sí y otra no. Barnes et al. 2013: todos los formatos en cuesta mejoraron el 5K. Sin cuestas cerca, se cambian por fartlek.
  - Fartlek: 1′/1′, pirámide 1-2-3-2-1′, "Mona" (90-60-30-15 s).
  - Umbral: intervalos cruise, tempo continuo, 2–3 bloques largos, tempo progresivo, tempo + 200 m rápidos (Daniels), alternancias de 1 km a ritmo 10K / 1 km a ritmo maratón (Canova).
  - VO₂máx: 800–1200 m, series de 3′, pirámide 400-800-1200-800-400, 4×4 noruego (4′ al 90–95 % de la FC máx. / 3′ de recuperación activa; Helgerud et al. 2007), series 30/30 s. Las series largas y las cortas mejoran el VO₂máx (Billat 2001; Rønnestad et al. 2015; Wen et al. 2019, meta-análisis).
  - Tiradas largas: suave, con rectas, con cambios de 1′, progresiva o con final a ritmo objetivo (pico de media/maratón).
  - VO₂máx (además): 400 m con 200 m «flotando» a ritmo sostenido (De Castella).
  - Rodajes: normal, por sensaciones (sin mirar el ritmo), por terreno blando, medio-largo, con rectas, con cambios cortos de 30 s o con sprints en cuesta.
- La poca variación de un día a otro ("monotonía") se asocia a enfermedad y estancamiento (Foster 1998).
- Sesiones duras por semana además de la tirada larga: una hasta con 4 días de carrera (dos para avanzados con 4), dos con 5 o más. Aproximadamente 1 de cada 5 sesiones debe ser dura (Seiler 2010) y los planes intermedios de Higdon usan una sola sesión de calidad por semana. Con una sola, otro rodaje lleva un extra ligero (rectas, cambios cortos, sprints en cuesta, fartlek corto).
- El día duro cambia entre los días que dejan un día suave a cada lado, alternando de una semana a otra, para que el mismo rodaje no caiga siempre el mismo día.

### Sustituir una sesión
- Cualquier entreno de carrera planificado se puede cambiar desde su pantalla de detalle. Las alternativas salen del mismo motor: primero otros formatos del mismo estímulo (un tempo por unos intervalos cruise), después un estímulo parecido y al final una opción más suave (rodaje con rectas, rodaje suave).
- Las alternativas tienen un tamaño parecido al original, así la carga de la semana y el reparto 80/20 se mantienen. Si la sesión ya estaba en Garmin, se reemplaza la copia del reloj.

### Días de carrera (1–7)
- El atleta elige los días de la semana y el de la tirada larga. Los días de calidad se separan lo máximo posible y nunca la víspera de la tirada larga si se puede evitar; con 6–7 días, el día después de la tirada larga es regenerativo.
- Menos días → menos volumen sostenible (35 % del pico típico con 1 día, 55 % con 2, 70 % con 3, 85 % con 4) y más peso de la tirada larga. 1 día: la tirada larga lleva el estímulo (cambios, progresiva). 2–3 días: una sesión de calidad que alterna estímulos cada semana. Los planes de media o maratón con 1–2 días avisan de ello.
- Límite opcional de km semanales: el volumen nunca lo supera; las sesiones de calidad se recortan para caber (≤ ~25 % de la semana cada una).

### Modos de esfuerzo
El modo cambia cuánto se entrena, nunca los ritmos (que salen de la forma actual).

| | Suave | Medio | Exigente |
|---|---|---|---|
| Primera semana vs km actuales | 90 % | 100 % | 100 % |
| Subida semanal | ≤ 5 % | ≤ 8 % | ≤ 10 % |
| Volumen pico | −15 % | referencia | +15 % |
| Semana de descarga | cada 3 (−25 %) | cada 4 como mucho (−25 %) | cada 4 como mucho (−20 %) |
| Sesiones duras además de la tirada | 1 | 1–2 | 1–2 (dos desde 4 días si cabe un día suave o de descanso entre ellas) |
| Trabajo duro por sesión | −20 % | referencia | +15 % |
| Tirada larga | relajada, techo −10 % | referencia | techo +10 % |

- Límites que se mantienen en los tres: +10 % sobre la carrera más larga reciente, tope de km semanal, límite de tiempo de la tirada, máximo 2 sesiones de calidad, parte dura ajustada para rondar el 80/20 y descarga cada 3 semanas en principiantes y > 50 años.
- Los porcentajes son decisiones de entrenador. Los ensayos no dan un ritmo de subida seguro único: subir < 10 % dio las mismas lesiones que subir más rápido en noveles (Buist et al. 2008), y progresar en volumen o en intensidad no cambió el riesgo en populares (Ramskov et al. 2018, Run Clever). Por eso "exigente" añade trabajo poco a poco y no un tercer día duro.
- Al cambiar una sesión, los mismos tres modos la ofrecen más corta, igual o más larga (una tirada, como mucho un 10 %).

### Progresión y carga
- Modo medio: ≤ +8 %/semana con semana de descarga (−25 %) cada 4 semanas como mucho (cada 3 en principiantes y > 50 años). La descarga cierra una fase cuando se puede y no cae en las semanas específicas previas al afinamiento. Nielsen et al. 2014 (lesión en noveles con incrementos > 30 %/2 sem); Gabbett 2016 (ACWR 0,8–1,3).
- El ACWR se muestra solo como guía orientativa: su valor predictivo está discutido (Impellizzeri et al. 2020).
- TRIMP de Banister (1991); fitness/fatiga como EWMA de 42/7 días.

### Periodización y taper
- Base (~40 %) → desarrollo (~35 %) → específico (~25 %) → afinamiento. Issurin 2010.
- Taper: −40–60 % de volumen manteniendo intensidad y frecuencia, ~2 semanas (3 en maratón, 1 en 5K/10K). Bosquet et al. 2007 (meta-análisis); Mujika & Padilla 2003. Wang et al. 2023 ([metaanálisis](https://pmc.ncbi.nlm.nih.gov/articles/PMC10171681/)): lo que mejor funciona es −41–60 % durante 8–14 días y con ≥ 60 % ya no ayuda, así que la semana de carrera mantiene ~40 % de la semana pico además de la carrera. Cada semana de afinamiento baja respecto a la anterior ([Smyth y Lawlor 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8506252/)). En los dos días previos a la carrera solo hay rodaje suave, 5 km como mucho.
- La subida semanal es la de los planes publicados: +5 a +9 % por semana en 92 planes de maratón ([Knopp et al. 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11065819/)). A los corredores populares les va al menos igual de bien un reparto piramidal (más umbral que VO₂máx) que uno polarizado ([Rosenblat et al. 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11329428/)).

### Cómo se comprueban los planes
- [`backend/tests/plan_quality.py`](../../backend/tests/plan_quality.py) genera 540 planes para corredores distintos y puntúa cada uno en seguridad (picos, subida semanal, días duros juntos, parte suave, descarga, tamaño de las sesiones, semana de carrera) y en eficacia (tiradas, volumen, ritmo objetivo, progreso, estímulo, afinamiento, variedad). Los tests fallan si los planes empeoran. Las fuentes anteriores marcan la mayoría de límites; los pesos y tolerancias son de OpenRun, así que una nota alta significa "sigue la evidencia que hemos encontrado", no un resultado probado en carrera.

### Ritmo objetivo realista
- La mejora esperada se limita a +0,1–0,3 VDOT/semana según nivel; si el objetivo excede lo alcanzable, se avisa y se entrena con la forma actual (re-calibrando con resultados reales), no con el objetivo.

### Readiness guiada por HRV
- Media 7 días de ln(RMSSD) frente a línea base de 60 días ± 0,5 DE (cambio mínimo relevante). Kiviniemi 2007; Plews et al. 2013; Vesterinen 2016; Javaloyes 2019; Düking 2021 (meta-análisis).
- Ámbar → −30 % del volumen de calidad manteniendo intensidad. Rojo → regenerativo.
- FC reposo +5 ppm sobre la media o mal sueño también bajan la readiness.
- Medición propia con la Helio Strap: 3 min tumbado, se descartan los primeros 30 s; filtro de artefactos (>20 % de cambio entre RR).

### Fuerza
- Fuerza pesada + pliometría 2×/semana mejora la economía de carrera 2–8 % sin perjudicar el VO₂máx. Blagrove et al. 2018 (revisión sistemática); Støren 2008; Llanos-Lagos et al. 2024 (meta-análisis: cargas ≥ 80 % 1RM, la mejora más clara).
- Opcional, 1–3 días a la semana en los días que elija el atleta (por defecto, los de calidad). Primero correr y después fuerza (Doma & Deakin 2013). La fuerza de piernas empeora la carrera intensa durante 24–72 h (Doma et al. 2017), así que la víspera de una sesión de calidad o de la tirada larga la sesión es de mantenimiento, más ligera.

### Estimación de forma por FC
- %FCR ≈ %VO₂R (Swain 1997): `VO2max ≈ (VO2(v) − 3,5) / %FCR + 3,5` en rodajes continuos > 20 min al 60–90 % FCR; se usa la mediana de ≥ 3 rodajes. Es orientativa (deriva cardiaca, desnivel, calor).

## 3. Integraciones

### Garmin Forerunner 265
- La API oficial de Garmin es solo para empresas aprobadas. OpenRun usa [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) (≥ 0.3, ya sin garth): login SSO móvil con MFA, tokens guardados en `~/.openrun/garmin`, auto-refresh.
- Datos: actividades, HRV nocturna, sueño, FC en reposo, body battery, training readiness, LTHR, VO₂máx, predicciones.
- Entrenos: `upload_workout` (JSON de pasos con objetivos de ritmo en m/s) + `schedule_workout` → calendario de Connect → el 265 los descarga al sincronizar.
- Los pasos suaves (rodaje, recuperación, ritmo de tirada larga, calentamiento y enfriamiento) van sin objetivo: el reloj no pita en los rodajes; el rango de ritmo va en la nota del paso como guía. Series, tempo, ritmo de carrera y finales rápidos mantienen la alerta de ritmo.
- Es una API no oficial: Garmin puede cambiarla sin aviso.

### Amazfit Helio Strap
- Zepp no tiene API pública. La banda emite el perfil BLE estándar de FC (0x180D) con intervalos RR.
- En carrera: emparejar como sensor de FC externo en el 265 → la FC de la banda queda en la actividad de Garmin.
- HRV matinal: Web Bluetooth (Chrome/Edge) → RMSSD calculado en el backend.
- Histórico: importación del export de datos de Zepp (.zip/CSV).

## 4. Récords, predicciones y carreras

- **Récords**: Garmin incluye en cada actividad el tramo más rápido de 1 km, milla, 5 km y 10 km (`fastestSplit_*`). Si falta (p. ej. un "10K" de 9,95 km), se usa la actividad completa (−0,5 %/+5 % de la distancia) escalada al ritmo y marcada como aproximada. El histórico "Siempre" se completa con los PR que guarda Garmin.
- **Predicciones**: VDOT de Daniels del mejor esfuerzo ≥ 1 milla en 90 días; Riegel (1981) `T2 = T1·(D2/D1)^1,06` desde el esfuerzo de distancia más cercana; predictor de Garmin; VDOT por FC (Swain). Consenso = mediana. Las predicciones de media/maratón asumen volumen y tiradas largas suficientes (Riegel y VDOT sobreestiman a corredores de poco volumen).
- **Carreras durante la preparación**: A = objetivo (plan periodizado hacia ella). B = preparatoria: mini-taper de 3 días (calidad → suave + progresivos, víspera activación) siguiendo la lógica de reducir volumen manteniendo intensidad (Mujika & Padilla 2003; Bosquet 2007), y recuperación de ~1 día suave por cada 3 km (Daniels). C = de entreno: sin taper, cuenta como sesión de calidad. Quitar una carrera restaura el plan original.
- **Calendario**: [Orycron Sport](https://www.orycronsport.com/competiciones/?proximas=1) no tiene API; se lee el listado público (HTML) y la ficha de cada prueba (día, lugar, recorrido), con caché de 12 h. Filtra BTT/marchas/ciclismo.

## 5. Importación del histórico

- Formatos: export completo de Strava (`activities.csv` + `activities/*.fit.gz|gpx|tcx`), export de Garmin (zips anidados) y archivos sueltos. FIT con `fitdecode`; GPX/TCX con la librería estándar.
- Mejores tramos: ventana deslizante sobre la serie distancia–tiempo con interpolación del punto de inicio exacto. Validado contra los `fastestSplit` de Garmin en dos FIT reales: diferencia ≤ 0,1 s en 1K, milla y 5K.
- GPX (solo GPS): media móvil de 5 puntos y descarte de saltos > 8,5 m/s. En las pruebas, los tramos salen un 0,2–1,2 % más lentos que con la distancia del reloj (conservador); se marcan como aproximados. Se descartan tiempos más rápidos que récords mundiales.
- Duplicados: misma fecha (±1 día, por diferencias UTC/local), distancia ±3 % y duración ±5 %, o mismo ID externo. Reimportar es idempotente.

## 6. Análisis post-entreno, ritmos automáticos y calor

- **Vuelta ↔ paso**: Garmin graba una vuelta por paso ejecutado (`wktStepIndex` = orden del paso − 1 en el entreno subido; las repeticiones comparten índice), así que cada serie se compara con su rango de ritmo. Tolerancia ±2 % fuera del rango.
- **Veredicto** (solo sesiones de calidad): «más fácil» si las series van de media ≥ 2 % más rápidas sin FC por encima de LTHR+2 % (en umbral/maratón; en I/R la FC va retrasada y no se usa); «más dura» si la mitad de las series van ≥ 3 % más lentas o la FC supera LTHR+5 % yendo a ritmo.
- **Ajuste de VDOT**: ±0,5 cuando 2 de las 3 últimas sesiones (21 días) coinciden; máximo una vez por semana y nunca en los 10 días previos a la carrera objetivo. Conservador para que un día bueno (o uno frío) no mueva todos los ritmos. Es la misma idea que *Pace Insights* de Runna, con reglas explícitas.
- **Calor**: el rendimiento cae al aumentar el estrés térmico (Ely et al. 2007; El Helou et al. 2012, óptimo ~4–10 °C; Mantzios et al. 2022). En los entrenos se muestra la temperatura y el punto de rocío previstos a tu hora, pero los ritmos no cambian: un ajuste del 1–2 % a 12–16 °C con aire húmedo está dentro del ruido diario y solo hacía que los rodajes suaves se sintieran raros; con calor, corre por sensaciones. Por encima de T + rocío 180 °F aparece un aviso (temprano, en cinta o suave). En la estrategia de carrera sí se ralentiza el objetivo con la regla de entrenadores T + punto de rocío (°F) (Hadley): ≤ 100 sin ajuste, 101–110 +0,5 %, … , 171–180 +11 %.

## 7. Readiness 0–100

- Partes: HRV (35 %, z-score de hoy y de la media de 7 días frente a la línea base; estado de HRV de Garmin si aún no hay base), sueño de anoche (20 %), FC en reposo frente a su media de 60 días (15 %), carga (15 %: forma/TSB y ACWR > 1,5) y un check-in de dos preguntas (15 %: sensación general y piernas, 1–5).
- El bienestar subjetivo responde a la carga al menos tan bien como los marcadores objetivos (Saw, Main & Gastin 2016, revisión sistemática): por eso pesa junto a los fisiológicos.
- Las partes que faltan se omiten y los pesos se reparten; sin datos, no hay nota. ≥ 65 verde, 45–64 ámbar, < 45 rojo. La nota solo puede endurecer el estado por HRV, nunca relajarlo.
- "Estoy enfermo/a" en el check-in: descanso o muy suave hoy ("regla del cuello", Eichner 1993).

## 8. Reajuste del plan

- **Rodajes suaves perdidos**: se dejan pasar; recuperarlos amontona fatiga en los días siguientes.
- **Sesión clave perdida** (calidad o tirada larga): se propone en el primer día de los 4 siguientes (3 en tiradas largas, y como mucho 6 días después de la perdida) con rodaje suave o libre y sin día duro antes ni después; sustituye a ese rodaje. Si no hay hueco, se deja pasar: una sesión perdida no cuesta nada medible y juntar dos días duros sí (principio duro/suave; Seiler 2010).
- Una carrera hecha uno o dos días tarde, en un día sin nada planificado, cuenta para la sesión perdida.
- **Vuelta tras un parón**: menos de una semana apenas desentrena; 2–4 semanas cuestan ~4–7 % de VO₂máx; más de 8 semanas, mucho más (Mujika & Padilla 2000; Coyle 1984). Siguiendo a Daniels: ≤ 5 días sin cambio de VDOT; 6–28 días hasta −7 %; 29–56 días hasta −14 %; más, −15 % y conviene un plan nuevo. Primero días solo suaves (tras enfermedad, tantos como días enfermo; tras lesión, dos más) y luego volumen reducido (−20–40 %) el resto de una o dos semanas. Con fiebre o síntomas en el pecho, nada de correr hasta 24–48 h sin síntomas (Eichner 1993; Nieman).

- **Esfuerzo percibido**: tras correr se valora de 1 a 10 (RPE de la sesión, Foster et al. 2001, *J Strength Cond Res* 15:109–115). Sin pulso, RPE × minutos da la carga (×0,4). Rangos esperados: suave 2–4, larga 3–5, moderada 4–7, intensa 6–9. Si las dos últimas sesiones valoradas, o tres de las cuatro últimas, pasan de su rango, se proponen cuatro días más suaves (−20 % de volumen, calidad → suave). Los rangos y el número de sesiones son umbrales propios, no salen de un estudio. Decide el atleta y los ritmos no cambian.
- **Dolor y vuelta a correr**: escala 0–10 con el modelo de control del dolor. En un ensayo con 38 pacientes con tendinopatía de Aquiles, correr con dolor tolerable mejoró igual que el reposo (Silbernagel et al. 2007, *Am J Sports Med* 35:897–906). Como es un solo tendón, aquí se es más prudente: 1–2 → tres días sin velocidad ni cuestas; 3–5 → una semana suave a −30 %; más de 5 o cojera → sin correr. Se vuelve cuando al andar duele 2/10 o menos, alternando correr y andar con un día entre medias: 10×(1′/1′), 8×(2′/1′), 5×(4′/1′), 3×(8′/1′), 25′ seguidos y una semana a −30 %. El paso inicial depende de los días parado; con dolor 3–5 se repite dos días después. La vuelta gradual sigue a Warden, Davis y Fredericson 2014 (*JOSPT* 44:749–765); los pasos exactos son propios. Es orientación general, no un diagnóstico.

- **Entrenamiento cruzado**: una carrera se puede hacer en bici, elíptica, nadando o corriendo en agua profunda, con los mismos minutos y estructura, por esfuerzo en vez de por ritmo. Correr en agua profunda mantiene el rendimiento aeróbico hasta 6 semanas en deportistas entrenados (Reilly, Dowzer y Cable 2003, *J Sports Sci* 21:959–972). El plan puede incluir sesiones suaves (30–60 min) en días sin correr; no cuentan como km y desaparecen en el afinamiento.
- **De un plan al siguiente**: tras una carrera, primero solo rodaje suave: 1 semana tras 5K o 10K, 2 tras media y 3 tras maratón, con 1, 2, 3 y 7 días iniciales sin correr. Daniels pide más o menos un día suave por cada 3 km de carrera; los volúmenes (25–70 % de la semana habitual) son propios. Si la siguiente carrera queda lejos, se rellena con semanas de base.

## 9. Fuerza y movilidad

- Fuerza pesada (≥ 80 % 1RM) y pliometría 2×/semana mejoran la economía de carrera un 2–8 % sin perjudicar el VO₂máx (Blagrove et al. 2018; Balsalobre-Fernández et al. 2016; Støren et al. 2008).
- Capacidad del sóleo (soporta ~6–8 veces el peso corporal por zancada): elevaciones de gemelo con rodilla flexionada y carga (Dorn et al. 2012). Fuerza de abductores y control a una pierna se relacionan con el riesgo de lesión (Willy & Davis 2011). El Copenhagen reduce lesiones de aductores (Harøy 2019).
- El mismo día que la calidad y después de ella; volumen de mantenimiento en el pico y nada en la semana de carrera (Beattie 2014).
- Sin estiramientos estáticos antes de correr (no previenen lesiones y pueden restar potencia); calentamiento dinámico sí (Behm 2016). Movilidad corta y suave después.

## 10. Estrategia de carrera

- Esfuerzo constante, no ritmo constante: en recorridos con desnivel lo más rápido es mantener la potencia metabólica (Minetti et al. 2002; Townshend et al. 2010).
- Los costes de laboratorio de Minetti exageran el efecto a ritmo de carrera (modelos de ritmo ajustado por pendiente como el GAP de Strava de 2017 penalizan menos la subida) y el ahorro en bajada no se aprovecha entero: se toma el 80 % del coste en subida y el 50 % del ahorro en bajada, con pendientes limitadas a −12…+15 %.
- Primer o segundo km algo prudentes (Abbiss & Laursen 2008); el total se mantiene en el objetivo.
- Hidratos: 30–60 g/h en esfuerzos de 1–2,5 h y enjuague o gel antes de 75 min (Jeukendrup 2014; ACSM 2016); carga de 7–10 g/kg/día 24–36 h antes en carreras de más de 90 min (Burke 2011).
