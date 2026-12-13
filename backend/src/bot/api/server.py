"""Titik masuk server FastAPI lokal yang terikat ke 127.0.0.1."""

from __future__ import annotations

import uvicorn


def main() -> None:
    """Menjalankan server API lokal pada 127.0.0.1:8000."""
    uvicorn.run("bot.api.app:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    main()
