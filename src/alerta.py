import csv
import hashlib
import io
import json
import math
import os
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl
import requests
from dotenv import load_dotenv

# --- Configuración ---
load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
FIRMS_KEY = os.getenv("FIRMS_MAP_KEY", "").strip()
DATABRICKS_HOST = os.getenv("DATABRICKS_HOST", "").strip().rstrip("/")
DATABRICKS_TOKEN = os.getenv("DATABRICKS_TOKEN", "").strip()
DATABRICKS_VOLUME = os.getenv("DATABRICKS_VOLUME", "/Volumes/workspace/default/raw").strip().rstrip("/")

COM_ID = int(os.getenv("PILOT_COM_ID", "7406"))
COM_NAME = os.getenv("PILOT_COM_NAME", "San Javier")
LAT = float(os.getenv("PILOT_LAT", "-35.595"))
LON = float(os.getenv("PILOT_LON", "-71.735"))
RADIUS_KM = float(os.getenv("ALERT_RADIUS_KM", "10"))

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)
TZ_CL = ZoneInfo("America/Santiago")

BR_EXPECTED_COLS = [
    "FID", "horas", "date", "com_id", "SUM_br_ha", "reg_order",
    "reg", "prov", "com", "nom_minrel", "com_ha", "proportion"
]

FIRMS_EXPECTED_COLS = [
    "latitude", "longitude", "bright_ti4", "scan", "track",
    "acq_date", "acq_time", "satellite", "instrument",
    "confidence", "version", "bright_ti5", "frp", "daynight"
]


def _sanitize_error(err: Exception) -> str:
    msg = str(err)
    for secret in (FIRMS_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, DATABRICKS_TOKEN, DATABRICKS_HOST):
        if secret:
            msg = msg.replace(secret, "***")
    return msg


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def fetch_boton_rojo(today_str: str) -> dict:
    idx_url = "https://boton-rojo.conaf.cl/informes/indice.json"
    r = requests.get(idx_url, timeout=30)
    r.raise_for_status()
    indice = r.json()

    entry = next((item for item in indice.get("dias", []) if item.get("fecha") == today_str), None)
    if entry is None:
        return {"ok": False, "error": f"No hay corrida de Botón Rojo publicada para {today_str}."}

    estado = str(entry.get("estado", "")).strip().lower()
    if estado != "verificado":
        return {"ok": False, "error": f"Corrida de {today_str} con estado '{estado}' (no verificado)."}

    xlsx_info = entry.get("archivos", {}).get("xlsx", {})
    filename = xlsx_info.get("archivo")
    expected_sha = str(xlsx_info.get("sha256", "")).strip().lower()
    if not filename or not expected_sha:
        return {"ok": False, "error": f"Faltan metadatos del Excel en indice.json para {today_str}."}

    xlsx_url = f"https://boton-rojo.conaf.cl/informes/{filename}"
    resp = requests.get(xlsx_url, timeout=60)
    resp.raise_for_status()
    raw = resp.content

    actual_sha = hashlib.sha256(raw).hexdigest().lower()
    if actual_sha != expected_sha:
        return {"ok": False, "error": "El hash SHA-256 del Excel no coincide con indice.json."}

    xlsx_path = DATA_DIR / filename
    xlsx_path.write_bytes(raw)

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Print area cannot be set to Defined name",
            category=UserWarning,
        )
        wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)

    ws = wb["BR_lista_comunas"]
    rows = ws.iter_rows(min_row=7, values_only=True)
    header = [str(c).strip() if c is not None else "" for c in next(rows)]

    missing = [c for c in BR_EXPECTED_COLS if c not in header]
    if missing:
        wb.close()
        return {"ok": False, "error": f"Columnas faltantes en Botón Rojo: {missing}"}

    idx_com = header.index("com_id")
    idx_date = header.index("date")
    idx_horas = header.index("horas")
    idx_prop = header.index("proportion")

    hoy_rows = []
    proximos_dias = set()
    for row in rows:
        if row[idx_com] is None:
            continue
        if int(row[idx_com]) == COM_ID:
            d_val = str(row[idx_date])[:10]
            if d_val == today_str:
                hoy_rows.append((int(row[idx_horas]), float(row[idx_prop] or 0.0)))
            elif d_val > today_str:
                proximos_dias.add(d_val)
    wb.close()

    total_pct = round(sum(p for _, p in hoy_rows) * 100, 1)

    return {
        "ok": True,
        "hoy": len(hoy_rows) > 0,
        "max_revisiones": max((h for h, _ in hoy_rows), default=0),
        "total_pct": total_pct,
        "proximos_dias": sorted(proximos_dias),
        "sha256_ok": True,
        "filename": filename,
        "raw_bytes": raw,
    }


def fetch_firms(now_utc: datetime | None = None) -> dict:
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(hours=24)

    bbox = f"{LON - 0.5:.2f},{LAT - 0.4:.2f},{LON + 0.5:.2f},{LAT + 0.4:.2f}"
    # Se piden 2 días UTC porque /1 solo devuelve el día UTC en curso
    url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{FIRMS_KEY}/VIIRS_NOAA20_NRT/{bbox}/2"
    r = requests.get(url, timeout=30)
    r.raise_for_status()

    reader = csv.DictReader(io.StringIO(r.text))
    if not reader.fieldnames:
        return {"ok": False, "error": "FIRMS devolvió una respuesta vacía sin encabezados."}

    missing = [c for c in FIRMS_EXPECTED_COLS if c not in reader.fieldnames]
    if missing:
        return {"ok": False, "error": f"Columnas faltantes en FIRMS: {missing}"}

    cercanos = []
    for row in reader:
        acq_time = row["acq_time"].zfill(4)
        dt_utc = datetime.strptime(
            f"{row['acq_date']} {acq_time}", "%Y-%m-%d %H%M"
        ).replace(tzinfo=timezone.utc)
        if dt_utc < cutoff_utc:
            continue

        f_lat = float(row["latitude"])
        f_lon = float(row["longitude"])
        dist = haversine_km(LAT, LON, f_lat, f_lon)
        if dist <= RADIUS_KM:
            cercanos.append({
                "dist_km": round(dist, 1),
                "date": row["acq_date"],
                "time_utc": acq_time,
                "conf": row["confidence"],
            })

    return {
        "ok": True,
        "cercanos": sorted(cercanos, key=lambda x: x["dist_km"]),
        "raw_bytes": r.text.encode("utf-8"),
    }


def fetch_open_meteo() -> dict:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": LAT,
        "longitude": LON,
        "daily": "temperature_2m_max,wind_speed_10m_max,wind_direction_10m_dominant,relative_humidity_2m_min",
        "timezone": "America/Santiago",
        "forecast_days": 1,
    }
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    payload = r.json()
    d = payload.get("daily", {})
    return {
        "ok": True,
        "temp_max": d["temperature_2m_max"][0],
        "wind_max": d["wind_speed_10m_max"][0],
        "hum_min": d["relative_humidity_2m_min"][0],
        "raw_bytes": json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
    }


def upload_to_databricks(rel_path: str, content: bytes) -> None:
    url = f"{DATABRICKS_HOST}/api/2.0/fs/files{DATABRICKS_VOLUME}/{rel_path}?overwrite=true"
    r = requests.put(
        url,
        headers={"Authorization": f"Bearer {DATABRICKS_TOKEN}"},
        data=content,
        timeout=60,
    )
    r.raise_for_status()


def archive_run_to_databricks(
    today_str: str,
    now_utc: datetime,
    br: dict,
    firms: dict,
    meteo: dict,
    telegram_sent: bool,
    telegram_error: str | None = None,
) -> None:
    if not DATABRICKS_HOST or not DATABRICKS_TOKEN:
        print("[SKIP] Databricks no configurado (faltan DATABRICKS_HOST/DATABRICKS_TOKEN).")
        return

    prefix = f"fecha={today_str}"
    uploaded = []

    if br.get("ok") and br.get("raw_bytes"):
        path = f"{prefix}/conaf_{br['filename']}"
        upload_to_databricks(path, br["raw_bytes"])
        uploaded.append(path)

    if firms.get("ok") and firms.get("raw_bytes"):
        path = f"{prefix}/firms.csv"
        upload_to_databricks(path, firms["raw_bytes"])
        uploaded.append(path)

    if meteo.get("ok") and meteo.get("raw_bytes"):
        path = f"{prefix}/open_meteo.json"
        upload_to_databricks(path, meteo["raw_bytes"])
        uploaded.append(path)

    estado = {
        "fecha_cl": today_str,
        "timestamp_utc": now_utc.isoformat(),
        "comuna": COM_NAME,
        "com_id": COM_ID,
        "telegram_enviado": telegram_sent,
        "telegram_error": telegram_error,
        "fuentes": {
            "boton_rojo": {
                "ok": br.get("ok", False),
                "hoy": br.get("hoy"),
                "max_revisiones": br.get("max_revisiones"),
                "total_pct": br.get("total_pct"),
                "sha256_ok": br.get("sha256_ok"),
                "error": br.get("error"),
            },
            "firms": {
                "ok": firms.get("ok", False),
                "total_cercanos_km": len(firms.get("cercanos", [])) if firms.get("ok") else None,
                "error": firms.get("error"),
            },
            "open_meteo": {
                "ok": meteo.get("ok", False),
                "temp_max": meteo.get("temp_max"),
                "wind_max": meteo.get("wind_max"),
                "hum_min": meteo.get("hum_min"),
                "error": meteo.get("error"),
            },
        },
        "archivos_subidos": uploaded,
    }
    estado_path = f"{prefix}/estado_ejecucion.json"
    upload_to_databricks(estado_path, json.dumps(estado, ensure_ascii=False, indent=2).encode("utf-8"))
    uploaded.append(estado_path)

    print(f"[OK] Subidos a Databricks ({len(uploaded)} archivos): {', '.join(uploaded)}")


def send_telegram(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    r = requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=30)
    r.raise_for_status()


def main() -> None:
    now_utc = datetime.now(timezone.utc)
    now_cl = now_utc.astimezone(TZ_CL)
    today_str = now_cl.strftime("%Y-%m-%d")
    hora_str = now_cl.strftime("%H:%M")

    try:
        br = fetch_boton_rojo(today_str)
    except Exception as e:
        br = {"ok": False, "error": _sanitize_error(e)}

    try:
        firms = fetch_firms(now_utc=now_utc)
    except Exception as e:
        firms = {"ok": False, "error": _sanitize_error(e)}

    try:
        meteo = fetch_open_meteo()
    except Exception as e:
        meteo = {"ok": False, "error": _sanitize_error(e)}

    lines = [f"Aviso preventivo — {COM_NAME} ({today_str}, {hora_str} hora Chile)"]

    if br["ok"]:
        if br["hoy"]:
            lines.append(
                f"Botón Rojo HOY: SÍ (hasta {br['max_revisiones']}/5 revisiones, "
                f"{br['total_pct']}% de sup. con vegetación)."
            )
        else:
            lines.append("Botón Rojo HOY: No listado en esta corrida.")
        if br["proximos_dias"]:
            lines.append(f"Próximos días con condición: {', '.join(br['proximos_dias'])}.")
    else:
        lines.append(f"Botón Rojo (FALLA): {br['error']}")

    if meteo["ok"]:
        lines.append(
            f"Clima hoy (Open-Meteo): máx {meteo['temp_max']} °C, "
            f"viento máx {meteo['wind_max']} km/h, humedad mín {meteo['hum_min']}%."
        )
    else:
        lines.append(f"Clima (FALLA): {meteo['error']}")

    if firms["ok"]:
        if firms["cercanos"]:
            f0 = firms["cercanos"][0]
            lines.append(
                f"Foco de calor no confirmado a {f0['dist_km']} km "
                f"({f0['date']} {f0['time_utc'][:2]}:{f0['time_utc'][2:]} UTC). "
                f"Total ≤{RADIUS_KM:g} km: {len(firms['cercanos'])}."
            )
        else:
            lines.append(f"Focos de calor (NASA FIRMS): 0 detecciones a ≤{RADIUS_KM:g} km (últ. 24 h).")
    else:
        lines.append(f"Focos de calor (FALLA): {firms['error']}")

    lines.append("")
    lines.append("Prevención: evite quemas y herramientas que generen chispas.")
    lines.append("Fuentes: CONAF Botón Rojo, NASA FIRMS (VIIRS_NOAA20_NRT), Open-Meteo (CC BY 4.0).")
    lines.append("Emergencias: 130 (CONAF) y 132 (Bomberos).")
    lines.append("No reemplaza las alertas de SENAPRED.")

    msg = "\n".join(lines)
    print(msg)

    telegram_sent = False
    telegram_error = None
    try:
        send_telegram(msg)
        telegram_sent = True
        print("\n[OK] Mensaje enviado por Telegram.")
    except Exception as e:
        telegram_error = _sanitize_error(e)
        print(f"\n[FALLA] Telegram: {telegram_error}")

    try:
        archive_run_to_databricks(today_str, now_utc, br, firms, meteo, telegram_sent, telegram_error)
    except Exception as e:
        print(f"[FALLA] Subida a Databricks: {_sanitize_error(e)}")


if __name__ == "__main__":
    main()