"""Administrative endpoints for application settings stored in the settings database."""

import os
from collections.abc import MutableMapping

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from sportsneurd.settings_store import (
    SettingInvalidError,
    SettingMissingError,
    SettingsStore,
    admin_setting_rows,
    update_admin_setting,
)


class SettingUpdate(BaseModel):
    value: str


def create_settings_router(
    store: SettingsStore,
    environ: MutableMapping[str, str] = os.environ,
) -> APIRouter:
    router = APIRouter(prefix="/admin", tags=["admin"])

    @router.get("/settings")
    def list_settings() -> dict[str, object]:
        return {"settings": admin_setting_rows(store, environ)}

    @router.put("/settings/{key}", response_model=None)
    def update_setting(
        key: str, body: SettingUpdate
    ) -> dict[str, object] | JSONResponse:
        try:
            update_admin_setting(key, body.value, store, environ)
        except (SettingInvalidError, SettingMissingError) as error:
            return JSONResponse(
                status_code=422,
                content={"code": "invalid_setting", "message": str(error)},
            )
        row = next(
            row for row in admin_setting_rows(store, environ) if row["key"] == key
        )
        return {"setting": row}

    return router
