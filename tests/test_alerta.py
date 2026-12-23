import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import alerta


def test_haversine_km_mismo_punto():
    assert alerta.haversine_km(-35.595, -71.735, -35.595, -71.735) == 0.0


def test_haversine_km_distancia_aproximada():
    # San Javier a Talca (~25-35 km en línea recta)
    dist = alerta.haversine_km(-35.595, -71.735, -35.426, -71.655)
    assert 15 < dist < 30


def test_fetch_firms_detecta_columnas_faltantes():
    mock_resp = MagicMock()
    mock_resp.text = "latitude,longitude\n-35.595,-71.735\n"
    mock_resp.raise_for_status.return_value = None

    with patch.object(alerta.requests, "get", return_value=mock_resp):
        res = alerta.fetch_firms()

    assert res["ok"] is False
    assert "Columnas faltantes" in res["error"]


def test_fetch_firms_filtra_ultimas_24h():
    header = ",".join(alerta.FIRMS_EXPECTED_COLS)
    # 1 fila dentro de las últimas 24 h (2026-12-22 20:00 UTC)
    reciente = "-35.595,-71.735,330,0.4,0.4,2026-12-22,2000,N20,VIIRS,n,2.0NRT,290,10,D"
    # 1 fila fuera de las últimas 24 h (2026-12-22 05:00 UTC)
    antigua = "-35.595,-71.735,330,0.4,0.4,2026-12-22,0500,N20,VIIRS,n,2.0NRT,290,10,D"

    mock_resp = MagicMock()
    mock_resp.text = f"{header}\n{reciente}\n{antigua}\n"
    mock_resp.raise_for_status.return_value = None

    ahora = datetime(2026, 12, 23, 10, 30, tzinfo=timezone.utc)
    with patch.object(alerta.requests, "get", return_value=mock_resp):
        res = alerta.fetch_firms(now_utc=ahora)

    assert res["ok"] is True
    assert len(res["cercanos"]) == 1
    assert res["cercanos"][0]["time_utc"] == "2000"


def test_sanitize_error_oculta_claves():
    with patch.object(alerta, "FIRMS_KEY", "clave_secreta_123"):
        err = RuntimeError("Error consultando https://firms.example/clave_secreta_123/csv")
        texto = alerta._sanitize_error(err)

    assert "clave_secreta_123" not in texto
    assert "***" in texto