"""Cliente mínimo para la API JSON de WLED."""

from __future__ import annotations

from typing import Any

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=5)


class WledClient:
    """Habla con un WLED por HTTP (API JSON)."""

    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        self._session = session
        self._base = f"http://{host}"

    async def _get(self, path: str) -> Any:
        async with self._session.get(self._base + path, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def async_info(self) -> dict[str, Any]:
        return await self._get("/json/info")

    async def async_effects(self) -> list[str]:
        return await self._get("/json/eff")

    async def async_palettes(self) -> list[str]:
        return await self._get("/json/pal")

    async def async_set_state(self, payload: dict[str, Any]) -> None:
        async with self._session.post(
            self._base + "/json/state", json=payload, timeout=TIMEOUT
        ) as resp:
            resp.raise_for_status()
