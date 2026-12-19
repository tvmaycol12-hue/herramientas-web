# datasets

* `blackjack_ai.sqlite3` — base de datos local (se crea al arrancar; ignorada en git). Ruta configurable con `BJAI_DB`.
* `card_templates/` — plantillas reales opcionales para el reconocimiento de cartas: `<rango>_<palo>.png`
  (p. ej. `10_H.png`, `K_S.png`), carta recortada y normalizada a 200×280. Ver `documentation/VISION.md`.
