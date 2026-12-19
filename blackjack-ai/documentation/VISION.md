# Vision Engine — estado y hoja de ruta

**Estado: EXPERIMENTAL.** El pipeline funciona de extremo a extremo (foto → detección → lectura → tracker →
registro en la sesión en vivo), pero solo está validado con imágenes sintéticas. No se debe considerar terminado
para mesas reales.

## Qué hay implementado

* `vision/recognizer.py` — pipeline clásico con OpenCV:
  umbral Otsu → contornos cuadriláteros con proporción de carta → corrección de perspectiva (200×280) →
  recorte de la esquina → separación rango/palo por componentes conectados → comparación con plantillas
  (correlación normalizada) → `(rango, palo, confianza)`. Se prueban las dos orientaciones (0° y 180°).
  El color (rojo/negro) restringe el palo candidato.
* Plantillas sintéticas generadas con la fuente DejaVu, con variantes reescaladas y desenfocadas.
* `render_table()` genera escenas sintéticas (tapete, rotación de ±20°, ruido, JPEG) para pruebas y datasets.
* `vision/tracker.py` — una carta solo se confirma tras `min_frames` fotogramas consecutivos con confianza media
  ≥ `min_conf`; cada pista se emite una sola vez (no se registra la misma carta por fotogramas consecutivos).
  Avisa si una carta exacta aparece más veces que barajas hay. Las detecciones dudosas quedan "pendientes de revisión".
* API: `POST /api/vision/detect` (foto), `POST /api/vision/frame` (fotograma + tracker + registro opcional),
  `POST /api/vision/new-round`. En el dashboard, cada detección se confirma o corrige a mano antes de registrarla.

## Resultados medidos

* Escenas sintéticas (1–5 cartas, JPEG, rotación ±20°): **180/180** cartas correctas, 0 omitidas.
* Una lectura errónea con confianza 0,45 fue rechazada por el tracker (umbral 0,6), como se espera.

## Limitaciones conocidas

* Las plantillas usan una fuente distinta a la de las barajas de casino: con fotos reales la precisión será menor.
* No separa cartas solapadas (abanicos), habituales en mesas en vivo.
* Sensible a reflejos y a tapetes claros (el umbral asume cartas más claras que el fondo).

## Cómo mejorarlo

1. **Plantillas reales:** fotografiar cada carta de la baraja usada, normalizarla a 200×280 y guardarla como
   `datasets/card_templates/<rango>_<palo>.png` (p. ej. `10_H.png`, `K_S.png`). La API las carga automáticamente.
2. **Detector entrenado:** etiquetar fotos reales (formato YOLO) y entrenar un detector ligero (p. ej. YOLOv8n
   exportado a ONNX, ejecutable con `cv2.dnn`). La interfaz `CardRecognizer.detect()` es el punto de sustitución:
   debe devolver objetos `Detection` con rango, palo, confianza y caja.
3. **Evaluación:** medir precisión/recall por carta en un conjunto de validación real antes de usarlo sin
   confirmación manual.

Uso permitido: imágenes capturadas en entornos de prueba o autorizados. No se integra con plataformas de casino.
