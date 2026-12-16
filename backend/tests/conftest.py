import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def client():
    settings = Settings(
        _env_file=None,
        demo_mode=True,
        auth_mode="basic",
        basic_auth_user="lab",
        basic_auth_password="secret",
        site_name="测试选型台",
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def auth_header(username: str = "lab", password: str = "secret") -> dict[str, str]:
    import base64

    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}
