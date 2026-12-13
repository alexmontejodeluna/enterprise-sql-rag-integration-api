# Dos clientes, un hueco · AI appointment changes

**[Probar el simulador](https://htmlpreview.github.io/?https://raw.githubusercontent.com/alexmontejodeluna/enterprise-sql-rag-integration-api/9a3d10f8a0c7deec8f53e41080163f519cf6ec74/examples/appointment_change/index.html)** · [32 mensajes y etiquetas](cases.csv) · [Pruebas reproducibles](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49067636346) · [English summary](#engineering-notes)

A tiene cita a las **09:00** y B a las **11:00**. Ambos quieren las **10:00**. Si les enseñamos el mismo hueco libre, el segundo podría perder su cita aunque nunca haya una reserva duplicada.

En el simulador, pulsa **Antes del cambio**, **Primero A** y **Primero B**. Después abre la petición **10 · Negación explícita** y cambia el idioma. La agenda de arriba ilustra una decisión de escritura. Los mensajes de abajo reproducen las respuestas de un modelo local. Nada se envía al servidor para hacer inferencia ni se toca un calendario real.

## La prueba que faltaba en la agenda

| Diseño | Rondas | Cambios aceptados | Reservas dobles | Segundos clientes que perdieron su cita |
| --- | ---: | ---: | ---: | ---: |
| Cancelar, confirmar la cancelación y después reservar | 100 | 100 | 0 | 100 |
| Mover la cita en una transacción | 100 | 100 | 0 | 0 |

[contest.py](contest.py) crea una base SQLite temporal nueva por ronda. Dos conexiones independientes leen el mismo hueco libre y esperan en una barrera antes de escribir. Cada ronda fuerza el conflicto. **100 de 100 describe este fallo provocado** y no estima su frecuencia en una agenda real. El ganador depende de cuál de las dos operaciones llega primero a la base de datos. El ejemplo de dos operaciones es un control deliberadamente defectuoso, aislado de la función de confirmación.

En ambos diseños la restricción de unicidad impide la doble reserva. En el primero la cancelación ya se ha guardado cuando el segundo intento de reservar falla. En [agenda.py](agenda.py) una actualización condicional comprueba el hueco y la versión de la cita sin liberarla antes. El resultado se guarda en la misma transacción. Si se pierde la respuesta, repetir la misma confirmación devuelve el resultado original. Se rechaza reutilizar su clave para otra petición.

## Lo que acertó y lo que pasó por alto el modelo

La prueba tiene **16 situaciones sintéticas redactadas a mano**, cada una en español e inglés. De los 32 mensajes, 16 piden un cambio inequívoco a un hueco disponible y 16 requieren revisión. Son ejemplos emparejados. No representan 32 situaciones independientes.

| Estrategia | Hora correcta de 16 cambios | Cambios omitidos | Hora equivocada en cambios claros | Propuestas indebidas de 16 revisiones |
| --- | ---: | ---: | ---: | ---: |
| Regla de hora literal y verbo de cambio | 6 | 10 | 0 | 0 |
| Qwen2.5 1.5B con salida estructurada | 16 | 0 | 0 | 16 |
| Exigir acuerdo entre regla y modelo | 6 | 10 | 0 | 0 |
| Preguntar primero por la intención, exploratorio | 16 | 0 | 0 | 15 |

Ejemplo **es10**. Ante «No cambies mi cita a las 12:00», el modelo devolvió `12:00`. El valor pertenecía al conjunto permitido. Ejecutar esa sugerencia sin confirmación habría contradicho la petición.

- **Primera prueba.** [Qwen y Ollama](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49067146183) recibieron la hora actual, cuatro horas disponibles y el mensaje. La salida debía ser una de las horas o `REVIEW`. La regla solo propone cuando detecta una única hora literal admitida, un verbo de cambio y ninguna expresión de veto. [Respuestas originales](record.json).
- **Análisis posterior.** Tras ver los errores, [pregunté primero si había una orden clara](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49067408650). Solo se conservó la hora de la primera prueba si la nueva respuesta era `PROPOSE`. En 64 consultas probé los dos órdenes del esquema de salida. No cambió ninguna decisión al invertir las etiquetas. Solo la cancelación en español, **es13**, pasó correctamente a revisión. Hace falta una muestra nueva para evaluar cualquier mejora. [Decisiones por mensaje](screen.json).
- **Interpretación y escritura.** Un campo JSON válido no demuestra que exista autorización para cambiar una cita. Las horas sugeridas son borradores. La aplicación conserva el control del propietario, de la cita que se modifica y de la confirmación de la hora concreta. Las dos primeras solicitudes en español se reproducen también de extremo a extremo con confirmaciones simuladas. El resultado queda en [results.json](results.json), apartado `handoff`. La prueba concurrente usa siempre dos propuestas confirmadas idénticas entre diseños para aislar la escritura.

## Decisión de despliegue

Mantendría un selector de hora y una confirmación explícita. Con esta muestra no activaría cambios autónomos a partir del texto libre. Si el hueco se ocupa durante la conversación, mostraría que la cita original sigue vigente y ofrecería horarios actualizados. Mediría por separado sugerencias no solicitadas, cambios abandonados, citas perdidas y tiempo de atención.

El ejemplo simula una agenda de un solo recurso y un día, con horas locales fijas. Los actores y sus confirmaciones se simulan en el código. Un servicio real tendría que autenticar al usuario, conservar la propuesta en el servidor, tratar zonas horarias, limitar la retención de datos y validar la concurrencia con su proveedor de agenda. La garantía de SQLite no se extiende por sí sola a dos llamadas independientes a un calendario externo.

## Engineering notes

This lab separates intent interpretation from the state transition. A unique constraint prevents double bookings. It cannot restore an old appointment after a committed cancellation. The transactional path rechecks the owner, original slot, version and availability before updating. A receipt makes retries idempotent. Scope is one resource, one calendar day, synthetic identities and two competing writers.

The [original protocol](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/tree/ed3c6fbcf721d209be9965f9f80131d6d8fec899/examples/appointment_change) fixed the 32 paired prompts and the two scheduling designs before seeing results. The extra intent check is exploratory. The browser replays recorded predictions and illustrates either order of confirmation. The concurrency test uses separate SQLite connections and a synchronization barrier. It measures invariants under forced contention, without estimating traffic or business savings.

Run offline from this directory with Python 3.12 and Node.js 18+.

```sh
python -m unittest -v
python intent.py
python screen.py
python contest.py
python build.py --check
node check.cjs
```

Open [index.html](index.html) locally to use the self-contained demo. To regenerate it after a change, run `python build.py`. The two live inference commands below require Ollama 0.6.8 on loopback. They print fresh observations without overwriting the checked-in records. The second command reuses the saved first-stage choices so that only the intent screen changes. Model and runner identifiers are checked. Generation can vary across hardware.

```sh
ollama pull qwen2.5:1.5b
python intent.py --live
python screen.py --live
```
