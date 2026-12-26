from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from sportsneurd.api.common import UnhandledErrorMiddleware

ORIGIN = "http://localhost:3000"


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware, allow_origins=[ORIGIN], allow_methods=["GET"]
    )

    @app.get("/boom")
    def boom() -> dict[str, str]:
        raise KeyError("home_team_score")

    return app


def test_unhandled_error_returns_json_with_cors_headers() -> None:
    client = TestClient(_app(), raise_server_exceptions=False)

    response = client.get("/boom", headers={"Origin": ORIGIN})

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.json()["code"] == "internal_error"
    assert "home_team_score" in response.json()["message"]
