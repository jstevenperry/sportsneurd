"""API tests for the ad-hoc predictions snapshot admin endpoint."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportsneurd.api.admin import create_snapshot_router


class StubSnapshot:
    def __init__(self, accept: bool) -> None:
        self.accept = accept
        self.sports: list[str] = []

    def start(self, sport: str) -> bool:
        self.sports.append(sport)
        return self.accept


def _client(snapshot: StubSnapshot) -> TestClient:
    app = FastAPI()
    app.include_router(create_snapshot_router(snapshot))
    return TestClient(app)


def test_post_starts_snapshot_and_returns_accepted() -> None:
    snapshot = StubSnapshot(accept=True)

    response = _client(snapshot).post("/admin/predictions/snapshot?sport=nfl")

    assert response.status_code == 202
    assert response.json() == {"state": "RUNNING"}
    assert snapshot.sports == ["nfl"]


def test_post_while_running_returns_conflict() -> None:
    response = _client(StubSnapshot(accept=False)).post(
        "/admin/predictions/snapshot?sport=nfl"
    )

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
