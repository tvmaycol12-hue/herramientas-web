# Arquitectura y decisiones técnicas

## Estructura

```
blackjack-ai/
  backend/blackjack_ai/
    engine/              cartas, reglas configurables, mano, zapato, máquina de estados de la ronda
    strategy/            ev.py (análisis combinatorio), basic.py (estrategia básica generada + ventaja de la casa),
                         deviations.py (Illustrious 18 / Fab 4), policies.py, decision.py (Decision Engine)
    counting/            Hi-Lo: Running Count, True Count, barajas restantes, cartas desconocidas
    rng_analyzer/        ventaja de la casa, efecto de cada regla, comparación de mesas, pruebas de barajado
    live_analyzer/       sesión en vivo: registro de cartas visibles, carta oculta, zapatos, deshacer
    opportunity_detector/clasificación FAVORABLE / DESFAVORABLE / NEUTRAL / INFORMACIÓN INSUFICIENTE
    bankroll/            sistemas de apuesta, riesgo de ruina, drawdown, límites
    simulation/          Monte Carlo paralelo y reproducible
    agent/               agente autónomo (bucle de juego, también usado por el simulador)
    vision/              reconocimiento de cartas (experimental) + tracker anti-duplicados
    analytics/           informes JSON / CSV / PDF
    storage/             SQLite local
    api/                 FastAPI (sirve también el dashboard)
  backend/tests/         132 pruebas pytest
  mobile/                dashboard PWA (HTML/CSS/JS sin dependencias), instalable en iPhone
  datasets/              base de datos SQLite (ignorada en git), plantillas de cartas reales
  reports/               informes generados (ejemplos incluidos)
  documentation/         este documento, API.md, VISION.md
```

## Decisiones importantes

1. **Subproyecto independiente.** El repositorio contenía un sitio Next.js de calculadoras ("Herramientas Gratis")
   sin nada relacionado con Blackjack. Para no romperlo ni mezclar dominios, Blackjack AI vive en `blackjack-ai/`
   y no modifica el sitio (solo se añade `blackjack-ai/**` a los ignorados de ESLint).
2. **Dashboard como PWA en lugar de Expo.** El prompt pedía Expo "si ya formaba parte del proyecto"; no era así.
   Una PWA servida por el propio backend se abre en Safari del iPhone sin compilar, sin cuenta de desarrollador
   y sin App Store, y puede añadirse a la pantalla de inicio. La API es la misma, de modo que una app Expo futura
   podría reutilizarla sin cambios.
3. **Estrategia calculada, no copiada.** La estrategia básica se genera con el calculador de EV para cada
   conjunto de reglas. Las pruebas comprueban 42 celdas contra la tabla publicada para 6 barajas S17 DAS LS, y la
   ventaja de la casa contra valores publicados (H17 ≈ +0,2 %, 6:5 ≈ +1,36 %).
4. **Tres niveles de precisión del EV** (`strategy/ev.py`):
   * `exact`: eliminación completa de cartas para jugador y crupier (0,1–4 s por decisión con 6 barajas).
   * `fast`: eliminación exacta de las cartas del jugador; el crupier roba con la composición al inicio de su turno
     (≤0,35 s; diferencia con `exact` ≤ 0,003 en las pruebas).
   * `first_order`: probabilidades fijas tras retirar las cartas visibles (milisegundos; tablas y ventaja de la casa).
   `auto` usa `exact` con 1–2 barajas y `fast` con más.
5. **Aproximaciones documentadas:** la carta oculta se condiciona a "no blackjack" en la distribución del crupier
   pero no se descuenta de los robos del jugador (práctica estándar; error ~1e-4); en divisiones cada mano se evalúa
   de forma independiente y las re-divisiones con una recursión acotada. Los índices Hi-Lo vienen de la literatura
   (Schlesinger) y el simulador permite medir su efecto real.
6. **Solo información visible.** El agente y las políticas reciben únicamente las cartas reveladas; la carta oculta
   se registra como "desconocida" (reduce barajas restantes, no el conteo) hasta que se revela. Hay una prueba
   (`test_agent_never_sees_hole_card`) que lo verifica con una política espía.
7. **Reproducibilidad.** El simulador divide el trabajo en bloques de 25.000 rondas con semilla
   `seed·1.000.003 + i`; el resultado es idéntico con 1 o N procesos (probado). Los sistemas de apuesta con estado
   (Kelly, martingala) se ejecutan en un único bloque secuencial.
8. **Dos métricas de EV en simulación:** por unidad de apuesta inicial (calidad de la estrategia) y por ronda
   ponderada por la apuesta (incluye la apuesta variable). El veredicto de significación usa la segunda.
9. **Clasificación conservadora de oportunidades:** margen de ±0,2 % para absorber el error del modelo;
   "INFORMACIÓN INSUFICIENTE" si el zapato no se siguió desde el barajado o las reglas no están verificadas.
   Las rachas se evalúan con una prueba z y se explica que no demuestran ventaja.
10. **Persistencia:** SQLite (fichero único `datasets/blackjack_ai.sqlite3`, configurable con `BJAI_DB`). Las sesiones
    en vivo se guardan como eventos y se reconstruyen tras reiniciar el servidor.

## Validación numérica (resultados reales de esta versión)

| Comprobación | Resultado |
|---|---|
| Ventaja de la casa 6B S17 DAS LS (analítica) | 0,331 % |
| Simulación 1.000.000 manos, misma mesa | −0,315 % ± 0,22 % (IC95) — coherente |
| Desviación típica por mano | 1,14 |
| Victorias / empates / derrotas | 42,4 % / 8,5 % / 49,1 % |
| Hi-Lo, 6B, penetración 80 %, rampa 1–12 (2M manos) | retorno +1,04 % sobre lo apostado; EV por TC creciente (~0,5 %/TC) |
| Mismo agente en RNG con rebarajado por ronda | TC siempre 0; retorno −0,28 % |
| Velocidad | ~43.000 rondas/s por núcleo; 1M manos en ~5,5 s con 4 núcleos |
