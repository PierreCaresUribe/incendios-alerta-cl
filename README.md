# Alerta Preventiva de Incendios (`incendios-alerta-cl`)

Pipeline diario a costo $0 que cruza **CONAF Botón Rojo**, **NASA FIRMS** (`VIIRS_NOAA20_NRT`) y **Open-Meteo** para enviar avisos preventivos por **Telegram** sobre **San Javier, Maule** mediante **GitHub Actions**.

> **Aviso:** Proyecto educativo. No reemplaza las alertas oficiales de SENAPRED. Emergencias: **130 (CONAF)** y **132 (Bomberos)**.

## Decisiones técnicas clave
- **Integridad y contratos:** validación de esquema en CONAF/FIRMS y hash **SHA-256** del Excel contra `indice.json`.
- **Geolocalización y tiempo:** distancia real por **Haversine**; lógica en UTC y salida en `America/Santiago`.
- **Seguridad:** credenciales en `.env` / **GitHub Secrets** y carpeta `data/` excluida de Git (no se redistribuyen archivos de CONAF).
- **Resiliencia:** si falla una fuente, el mensaje la reporta explícitamente y las demás siguen corriendo.

## Uso local (Windows)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Completar .env y ejecutar:
python src\alerta.py
```
## Arquitectura Medallion en Databricks (Delta Lake)

Los archivos crudos descargados diariamente por GitHub Actions (`conaf_*.xlsx`, `firms.csv`, `open_meteo.json` y `estado_ejecucion.json`) se almacenan en un volumen privado de Unity Catalog (`/Volumes/workspace/default/raw/fecha=YYYY-MM-DD/`), evitando exponer las planillas de CONAF en el repositorio público.

Los notebooks en `databricks/` procesan el histórico en tres capas Delta (`workspace.incendios`):

* **Bronze (`01_bronze_incendios`):** ingesta cruda con metadatos de origen (`_metadata.file_path`, `fecha_particion`, `ingested_at_utc`) en `bronze_boton_rojo`, `bronze_firms`, `bronze_open_meteo` y `bronze_estado_ejecucion`.
* **Silver (`02_silver_incendios`):** tipado estricto, extracción de campos desde JSON, cálculo de distancia Haversine a San Javier y deduplicación por clave natural en `silver_*`.
* **Gold (`03_gold_incendios`):** tablas analíticas listas para consumo:
  * `gold_boton_rojo_comunas`: resumen diario por comuna (superficie y % de vegetación).
  * `gold_resumen_diario_piloto`: vista unificada de San Javier (`com_id = 7406`) cruzando Botón Rojo, clima, focos FIRMS a 10 km y estado del pipeline.
