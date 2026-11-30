"""Config flow for WLED Energy Gauge."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import (
    CONF_BACKGROUND,
    CONF_BATTERY_COLOR,
    CONF_BATTERY_SENSOR,
    CONF_BRIGHTNESS,
    CONF_CONTRACTED,
    CONF_DEADBAND,
    CONF_EXPORT_COLOR,
    CONF_EXPORT_SENSOR,
    CONF_GRID_SENSOR,
    CONF_IMPORT_COLOR,
    CONF_INVERT,
    CONF_LED0_TOP,
    CONF_MIN_INTERVAL,
    CONF_OFF_TIME,
    CONF_ON_TIME,
    CONF_SCHEDULE,
    DEFAULTS,
    DOMAIN,
)
from .wled_client import WledClient

POWER_SENSOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="power")
)
BATTERY_SENSOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="battery")
)
COLOR = selector.ColorRGBSelector()
BOOL = selector.BooleanSelector()
TIME = selector.TimeSelector()


def _watts(min_v: int, max_v: int, step: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=min_v,
            max=max_v,
            step=step,
            unit_of_measurement="W",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _optional_entity(key: str, values: dict[str, Any]) -> vol.Optional:
    """Optional field that keeps the current value without making it mandatory."""
    return vol.Optional(key, description={"suggested_value": values.get(key)})


def _settings_schema(values: dict[str, Any]) -> vol.Schema:
    v = {**DEFAULTS, **values}
    return vol.Schema(
        {
            vol.Required("grid"): section(
                vol.Schema(
                    {
                        vol.Required(
                            CONF_GRID_SENSOR, default=v.get(CONF_GRID_SENSOR, vol.UNDEFINED)
                        ): POWER_SENSOR,
                        _optional_entity(CONF_EXPORT_SENSOR, v): POWER_SENSOR,
                        vol.Required(CONF_INVERT, default=v[CONF_INVERT]): BOOL,
                        vol.Required(
                            CONF_CONTRACTED, default=v[CONF_CONTRACTED]
                        ): _watts(500, 30000, 100),
                        vol.Required(CONF_DEADBAND, default=v[CONF_DEADBAND]): _watts(
                            0, 1000, 10
                        ),
                        vol.Required(
                            CONF_IMPORT_COLOR, default=v[CONF_IMPORT_COLOR]
                        ): COLOR,
                        vol.Required(
                            CONF_EXPORT_COLOR, default=v[CONF_EXPORT_COLOR]
                        ): COLOR,
                    }
                ),
                {"collapsed": False},
            ),
            vol.Required("battery"): section(
                vol.Schema(
                    {
                        _optional_entity(CONF_BATTERY_SENSOR, v): BATTERY_SENSOR,
                        vol.Required(
                            CONF_BATTERY_COLOR, default=v[CONF_BATTERY_COLOR]
                        ): COLOR,
                    }
                ),
                {"collapsed": not v.get(CONF_BATTERY_SENSOR)},
            ),
            vol.Required("display"): section(
                vol.Schema(
                    {
                        vol.Required(
                            CONF_BRIGHTNESS, default=v[CONF_BRIGHTNESS]
                        ): selector.NumberSelector(
                            selector.NumberSelectorConfig(min=1, max=255, step=1)
                        ),
                        vol.Required(CONF_BACKGROUND, default=v[CONF_BACKGROUND]): COLOR,
                        vol.Required(CONF_LED0_TOP, default=v[CONF_LED0_TOP]): BOOL,
                        vol.Required(
                            CONF_MIN_INTERVAL, default=v[CONF_MIN_INTERVAL]
                        ): selector.NumberSelector(
                            selector.NumberSelectorConfig(
                                min=1,
                                max=60,
                                step=1,
                                unit_of_measurement="s",
                                mode=selector.NumberSelectorMode.SLIDER,
                            )
                        ),
                    }
                ),
                {"collapsed": True},
            ),
            vol.Required("schedule"): section(
                vol.Schema(
                    {
                        vol.Required(CONF_SCHEDULE, default=v[CONF_SCHEDULE]): BOOL,
                        vol.Required(CONF_OFF_TIME, default=v[CONF_OFF_TIME]): TIME,
                        vol.Required(CONF_ON_TIME, default=v[CONF_ON_TIME]): TIME,
                    }
                ),
                {"collapsed": not v[CONF_SCHEDULE]},
            ),
        }
    )


def _flatten(user_input: dict[str, Any]) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for value in user_input.values():
        if isinstance(value, dict):
            flat.update(value)
    for key in (CONF_CONTRACTED, CONF_DEADBAND, CONF_BRIGHTNESS):
        if key in flat:
            flat[key] = int(flat[key])
    return flat


class WLEDEnergyGaugeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the gauge: find the WLED and pick the sensors."""

    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._name: str = "WLED"

    async def _async_probe(self, host: str) -> dict[str, Any]:
        client = WledClient(async_get_clientsession(self.hass), host)
        return await client.async_info()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                info = await self._async_probe(host)
            except (aiohttp.ClientError, TimeoutError, ValueError):
                errors["base"] = "cannot_connect"
            else:
                # A manual setup takes priority over a pending discovery of the
                # same WLED (HA dismisses the discovery once this one finishes).
                await self.async_set_unique_id(
                    format_mac(info["mac"]), raise_on_progress=False
                )
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                self._host = host
                self._name = info.get("name") or "WLED"
                return await self.async_step_settings()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        host = discovery_info.host
        if discovery_info.port and discovery_info.port != 80:
            host = f"{host}:{discovery_info.port}"
        try:
            info = await self._async_probe(host)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return self.async_abort(reason="cannot_connect")

        await self.async_set_unique_id(format_mac(info["mac"]))
        # If the WLED gets a new IP, it is updated here: no static IP needed
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._host = host
        self._name = info.get("name") or "WLED"
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_settings()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={"name": self._name},
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=self._name,
                data={CONF_HOST: self._host},
                options=_flatten(user_input),
            )
        return self.async_show_form(step_id="settings", data_schema=_settings_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return WLEDEnergyGaugeOptionsFlow()


class WLEDEnergyGaugeOptionsFlow(OptionsFlow):
    """Change the settings later ("Configure" on the integration)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=_flatten(user_input))
        return self.async_show_form(
            step_id="init",
            data_schema=_settings_schema(dict(self.config_entry.options)),
        )
