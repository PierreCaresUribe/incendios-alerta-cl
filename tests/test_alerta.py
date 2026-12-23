import sys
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