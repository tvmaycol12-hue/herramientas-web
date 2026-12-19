# API de Blackjack AI

Base: `http://<host>:8000`. Documentación interactiva generada automáticamente: **`/docs`** (Swagger) y **`/redoc`**.
Todas las respuestas son JSON salvo los informes (CSV/PDF). Los errores de validación devuelven `400 {"detail": "..."}`.

## Endpoints

| Método | Ruta | Grupo | Descripción |
|---|---|---|---|
| GET | `/api/health` | estado | Health |
| GET | `/api/presets` | mesa | Presets |
| POST | `/api/rules/validate` | mesa | Validate Rules |
| GET | `/api/tables` | mesa | List Tables |
| POST | `/api/tables` | mesa | Save Table |
| POST | `/api/strategy` | decisión | Strategy |
| POST | `/api/decision` | decisión | Decision |
| POST | `/api/ev` | decisión | Ev |
| POST | `/api/rng/analyze` | rng | Rng Analyze |
| POST | `/api/rng/compare` | rng | Rng Compare |
| POST | `/api/rng/shuffle-test` | rng | Rng Shuffle |
| GET | `/api/live/sessions` | live | Live List |
| POST | `/api/live/sessions` | live | Live Create |
| GET | `/api/live/sessions/{sid}` | live | Live Get |
| POST | `/api/live/sessions/{sid}/cards` | live | Live Card |
| POST | `/api/live/sessions/{sid}/undo` | live | Live Undo |
| POST | `/api/live/sessions/{sid}/new-shoe` | live | Live New Shoe |
| POST | `/api/live/sessions/{sid}/round/start` | live | Live Round Start |
| POST | `/api/live/sessions/{sid}/round/end` | live | Live Round End |
| POST | `/api/live/sessions/{sid}/split` | live | Live Split |
| GET | `/api/live/sessions/{sid}/count` | live | Live Count |
| GET | `/api/live/sessions/{sid}/recommend` | live | Live Recommend |
| GET | `/api/live/sessions/{sid}/advantage` | live | Live Advantage |
| GET | `/api/live/sessions/{sid}/opportunity` | live | Live Opportunity |
| GET | `/api/live/sessions/{sid}/events` | live | Live Events |
| POST | `/api/opportunity` | oportunidades | Opportunity |
| POST | `/api/simulations` | simulación | Simulate |
| GET | `/api/simulations` | simulación | Sim List |
| POST | `/api/simulations/compare` | simulación | Simulate Compare |
| GET | `/api/jobs/{job_id}` | simulación | Job |
| GET | `/api/jobs` | simulación | Job List |
| GET | `/api/simulations/{sid}` | simulación | Sim Get |
| GET | `/api/simulations/{sid}/report.{fmt}` | informes | Sim Report |
| POST | `/api/agent/run` | agente | Agent Run |
| GET | `/api/agent/sessions` | agente | Agent List |
| GET | `/api/agent/sessions/{aid}` | agente | Agent Get |
| GET | `/api/agent/sessions/{aid}/report.{fmt}` | informes | Agent Report |
| GET | `/api/stats` | historial | Stats |
| GET | `/api/history` | historial | History |
| GET | `/api/history/export.{fmt}` | informes | History Export |
| GET | `/api/reports` | informes | Report Index |
| POST | `/api/vision/detect` | visión | Vision Detect |
| POST | `/api/vision/frame` | visión | Vision Frame |
| POST | `/api/vision/new-round` | visión | Vision New Round |

## Objetos principales

**Reglas (`rules`)** — todas opcionales, con valores por defecto de una mesa de 6 barajas S17 DAS LS 3:2:

```json
{"num_decks": 6, "dealer_hits_soft_17": false, "double_after_split": true, "double_on": "any",
 "max_split_hands": 4, "resplit_aces": false, "hit_split_aces": false, "split_by_value": true,
 "surrender": "late", "blackjack_payout": 1.5, "dealer_peeks": true, "insurance_allowed": true,
 "shuffle_method": "shoe", "penetration": 0.75, "burn_cards": 1, "name": "Mi mesa"}
```

`num_decks` ∈ {1,2,4,6,8} · `double_on` ∈ {any, 9-11, 10-11} · `surrender` ∈ {none, late, early} ·
`blackjack_payout` ∈ {1.5, 1.2, 1.0, 2.0} · `shuffle_method` ∈ {shoe, csm, rng_per_round}.

## Ejemplos

```bash
# Decisión (EV de cada acción) para 10-6 contra 10
curl -X POST localhost:8000/api/decision -H 'Content-Type: application/json' \
  -d '{"player_cards":["10","6"],"upcard":"10","rules":{"num_decks":6}}'

# Igual, pero descontando cartas ya vistas en el zapato
curl -X POST localhost:8000/api/decision -H 'Content-Type: application/json' \
  -d '{"player_cards":["10","2"],"upcard":"4","seen_cards":["2","3","5","6","4","5"]}'

# Simulación de 1.000.000 manos en segundo plano y seguimiento
curl -X POST localhost:8000/api/simulations -H 'Content-Type: application/json' \
  -d '{"hands":1000000,"strategy":"hilo","bet_system":{"name":"hilo_ramp"},"seed":7}'
curl localhost:8000/api/jobs/<id>             # progreso -> simulation_id
curl -OJ localhost:8000/api/simulations/1/report.pdf

# Sesión en vivo: registrar cartas visibles y pedir recomendación
curl -X POST localhost:8000/api/live/sessions -H 'Content-Type: application/json' -d '{"rules":{"num_decks":8}}'
curl -X POST localhost:8000/api/live/sessions/1/cards -H 'Content-Type: application/json' -d '{"card":"10H","role":"player"}'
curl -X POST localhost:8000/api/live/sessions/1/cards -H 'Content-Type: application/json' -d '{"card":"6S","role":"dealer_up"}'
curl -X POST localhost:8000/api/live/sessions/1/cards -H 'Content-Type: application/json' -d '{"card":"5D","role":"player"}'
curl -X POST localhost:8000/api/live/sessions/1/cards -H 'Content-Type: application/json' -d '{"role":"hole_hidden"}'
curl localhost:8000/api/live/sessions/1/recommend
```

### Roles de carta (`/api/live/sessions/{id}/cards`)

| rol | significado | afecta al Running Count |
|---|---|---|
| `player` | carta de una mano del jugador (`hand_index`) | sí |
| `dealer_up` | carta visible del crupier | sí |
| `dealer` | otras cartas robadas por el crupier | sí |
| `hole_hidden` | el crupier recibe la carta oculta (sin `card`) | no (cuenta como desconocida) |
| `hole_revealed` | se revela la carta oculta | sí (resuelve la desconocida) |
| `other` | cartas de otros jugadores | sí |
| `burn_unknown` | carta quemada boca abajo (sin `card`) | no (reduce barajas restantes) |
| `burn_visible` | carta quemada mostrada | sí |

### Estrategias (`strategy`) y sistemas de apuesta (`bet_system.name`)

* `basic`, `hilo`, `ev` (EV exacto por decisión; máx. 20.000 manos en simulación y 2.000 rondas en el agente), `mimic_dealer`, `never_bust` (referencias no óptimas).
* `flat` (`units`), `hilo_ramp` (`ramp`: `{"1":1,"2":2,"3":4,"4":8,"5":12}`), `kelly` (`fraction`, `edge_per_tc`), `martingale` (`max_units`, solo estudio).

### Campos clave del resultado de simulación

`ev_per_initial_unit` (EV de la estrategia por unidad de apuesta inicial) y su `ev_ci95`; `ev_units_per_round`
(resultado ponderado por la apuesta, incluye la apuesta variable) y `ev_units_ci95`; `std_*`; `counts` y `rates`
(victorias, derrotas, empates, blackjacks, dobles, divisiones, rendiciones); `net_money`, `wagered_money`,
`max_drawdown`, `risk_of_ruin_infinite`, `risk_of_ruin_horizon`; `by_true_count` (EV e IC95 por TC);
`bankroll_curve`; `interpretation`.
