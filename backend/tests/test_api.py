"""Integration test FastAPI REST endpoints dan WebSocket /ws/live."""

from pathlib import Path

from fastapi.testclient import TestClient

from bot.api.app import create_app
from bot.config import AppSettings


def test_api_status_config_backtest_kill_switch_and_ws(tmp_path: Path) -> None:
    """Memastikan seluruh endpoint utama API dan WebSocket berfungsi end-to-end."""
    settings = AppSettings(
        db_path=tmp_path / "api_test.db",
        data_dir=tmp_path / "data",
    )
    app = create_app(settings=settings)

    with TestClient(app) as client:
        # 1. Health & Status awal
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_status = client.get("/api/status")
        assert r_status.status_code == 200
        assert r_status.json()["status"] == "STOPPED"

        # 2. Get & Put Config (persisted ke SQLite)
        r_cfg = client.get("/api/config")
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        cfg["ema_length"] = 21
        cfg["ce_atr_multiplier"] = 6.5
        r_put = client.put("/api/config", json=cfg)
        assert r_put.status_code == 200
        assert r_put.json()["applied_immediately"] is True
        assert client.get("/api/config").json()["ema_length"] == 21

        # 3. Backtest Run (synthetic 30 hari, compare 3 modes) + Export CSV
        r_bt = client.post(
            "/api/backtest/run",
            json={
                "symbol": "BTCUSDT",
                "use_synthetic": True,
                "days": 30,
                "exit_mode": "trailing_pure",
                "compare_modes": True,
            },
        )
        assert r_bt.status_code == 200
        bt_data = r_bt.json()
        assert bt_data["symbol"] == "BTCUSDT"
        assert len(bt_data["comparison"]) == 3
        assert len(bt_data["chart_data"]["candles"]) > 0
        assert bt_data["metrics"]["total_trades"] > 0

        r_csv = client.get("/api/backtest/export.csv")
        assert r_csv.status_code == 200
        assert "r_multiple" in r_csv.text

        # 4. Kill Switch
        r_ks = client.post("/api/bot/kill-switch", json={"reason": "Test API Kill Switch"})
        assert r_ks.status_code == 200
        assert r_ks.json()["status"] == "STOPPED"

        # 5. WebSocket /ws/live initial snapshot
        with client.websocket_connect("/ws/live") as ws:
            msg = ws.receive_json()
            assert msg["event"] == "snapshot"
            assert msg["status"] == "STOPPED"
