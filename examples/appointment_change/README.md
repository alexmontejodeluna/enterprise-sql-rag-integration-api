# Dos clientes, un hueco · Appointment changes

El objetivo es comprobar si el asistente entiende una petición de cambio y si el sistema conserva la cita original cuando el nuevo hueco deja de estar disponible. Todas las peticiones y agendas son sintéticas. No hay conexión con clientes ni calendarios reales.

## Protocolo previo a los resultados

1. **Interpretación.** En [cases.csv](cases.csv) hay 16 situaciones escritas a mano en español e inglés. En cada idioma, ocho piden una hora concreta disponible y ocho requieren aclaración o quedan fuera del flujo. Comparamos una regla de hora literal, Qwen2.5 1.5B con salida estructurada y la coincidencia entre ambos. Medimos propuestas acertadas, omisiones, hora incorrecta y propuestas cuando correspondía revisar. Una propuesta nunca modifica la agenda.
2. **Confirmación.** Usaremos el mismo conflicto en los dos diseños. A y B tienen cita a las 09:00 y a las 11:00 y quieren las 10:00. Ambos ven el hueco libre antes de confirmar. En 100 rondas por diseño, dos conexiones SQLite competirán por una plaza. Compararemos liberar la cita antigua antes de reservar con moverla en una sola transacción. Mediremos duplicados, citas originales perdidas y cambios confirmados. Esta prueba controla las entradas para aislar el comportamiento del sistema de escritura de la calidad lingüística.

## Run the intent experiment

Use Python 3.12 and Ollama 0.6.8 on loopback. The model digest is checked before inference. No external inference API is used.

```sh
ollama pull qwen2.5:1.5b
python intent.py --live
```

[GitHub Actions](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/workflows/appointment-model.yml)
