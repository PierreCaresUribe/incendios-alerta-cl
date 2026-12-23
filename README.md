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