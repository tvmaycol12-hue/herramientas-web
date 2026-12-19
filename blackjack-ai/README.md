# Blackjack AI

Sistema de análisis matemático y simulación de Blackjack con dos modalidades separadas:
**RNG** (digital) y **LIVE DEALER** (zapato físico). Calcula el valor esperado (EV) de cada acción,
cuenta cartas con Hi-Lo usando solo información visible, clasifica las mesas, simula millones de manos,
juega de forma autónoma dentro de su propio simulador y genera informes.

> Herramienta de estudio. No se conecta a casinos ni realiza apuestas reales. Ninguna estrategia garantiza
> ganancias: todos los resultados se muestran con su incertidumbre estadística.

## Puesta en marcha

Requisitos: Python 3.11+ (probado con 3.13).

```bash
cd blackjack-ai
./start.sh            # instala dependencias y arranca en el puerto 8000
```

o manualmente:

```bash
cd blackjack-ai/backend
pip install -r requirements.txt
python -m blackjack_ai serve --host 0.0.0.0 --port 8000
```

* Dashboard: <http://localhost:8000>
* API interactiva: <http://localhost:8000/docs> (resumen en `documentation/API.md`)

## Abrirlo desde el iPhone

1. Arranca el servidor en tu ordenador con `./start.sh` (escucha en `0.0.0.0`).
2. Conecta el iPhone a la **misma red Wi-Fi**. `start.sh` imprime la dirección, p. ej. `http://192.168.1.20:8000`.
3. Ábrela en **Safari**. Para usarla como app: botón Compartir → **Añadir a pantalla de inicio**.
4. Si no carga, permite conexiones entrantes a Python en el cortafuegos del ordenador.

Fuera de casa necesitas exponer el puerto de forma segura (p. ej. una VPN como Tailscale y la IP que asigna).
La cámara del panel de Conteo usa el selector de fotos de iOS, que funciona también por HTTP en la red local.

## Iniciar simulaciones

* **Dashboard → Simulación:** elige manos (10.000 / 100.000 / 1.000.000 / 5.000.000), estrategia, sistema de
  apuestas, semilla, bankroll y unidad. «Comparar estrategias» ejecuta básica, Hi-Lo y dos referencias con las
  mismas reglas y semilla.
* **Terminal:**

```bash
cd blackjack-ai/backend
python -m blackjack_ai simulate --hands 1000000 --decks 6 --strategy hilo --bets hilo_ramp \
       --pdf ../reports/sim.pdf --csv ../reports/sim.csv --json ../reports/sim.json --save
python -m blackjack_ai simulate --preset rng_online --mode rng --hands 1000000
python -m blackjack_ai decide 10 6 vs 10 --decks 6          # EV de cada acción
python -m blackjack_ai strategy --decks 6 --h17             # tabla de estrategia calculada
```

* **API:** `POST /api/simulations` (en segundo plano) → `GET /api/jobs/{id}` → `GET /api/simulations/{sid}`.

La misma semilla produce exactamente el mismo resultado (también con distinto número de procesos).

## Descargar informes

* **Dashboard → Informes**: PDF, CSV y JSON de cada simulación, y exportación del historial.
* Tras cada simulación aparecen los botones PDF / CSV / JSON; el agente exporta CSV / JSON.
* URLs directas: `/api/simulations/{id}/report.pdf|csv|json`, `/api/agent/sessions/{id}/report.csv|json`,
  `/api/history/export.json|csv`.
* En `reports/` hay un ejemplo real (200.000 manos, Hi-Lo con rampa) en los tres formatos.

## Pantallas del dashboard

Inicio · Modalidad (RNG/LIVE) · Mesa (reglas) · Análisis · Conteo · Decisión · Simulación · Agente ·
Oportunidad · Historial · Informes. Todas las cifras proceden de la API; si no hay datos se muestra «—».

## Pruebas

```bash
cd blackjack-ai/backend && python -m pytest
```

132 pruebas: cálculo de manos, ases, blackjack, divisiones, dobles, rendición (tardía y temprana), reglas del
crupier (S17/H17, peek, ENHC), seguro, estrategia básica frente a la tabla publicada, ventaja de la casa, EV,
Hi-Lo, True Count, reinicio de zapato, cartas ocultas, simulación (reproducibilidad y coincidencia con el valor
analítico), agente (incluida una prueba de que nunca ve la carta oculta), API de extremo a extremo y visión.

## Estado y pendientes

Terminado y probado: motor, Decision Engine, RNG Analyzer, Live Analyzer, Hi-Lo/True Count, Opportunity Detector,
bankroll, simulador, agente autónomo, API, persistencia, informes y dashboard.

Pendiente o limitado:
* **Visión:** experimental. Funciona con imágenes sintéticas (180/180); falta validación con barajas reales,
  plantillas reales o un detector entrenado, y el manejo de cartas solapadas (ver `documentation/VISION.md`).
* El EV de **dividir** usa una aproximación estándar (manos independientes, re-división recursiva acotada).
* Los índices de desviación (Illustrious 18 / Fab 4) son los publicados para S17 con varias barajas; no se
  recalculan por cada conjunto de reglas (la estrategia `ev` sí decide por EV exacto).
* No hay autenticación: pensado para uso en red local.

Más detalles: `documentation/ARCHITECTURE.md`.
