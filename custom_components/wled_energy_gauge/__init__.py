"""WLED Energy Gauge: muestra el balance con la red y la batería en una tira WLED."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .controller import WLEDEnergyGaugeController
from .wled_client import WledClient

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type WLEDEnergyGaugeConfigEntry = ConfigEntry[WLEDEnergyGaugeController]


async def async_setup_entry(hass: HomeAssistant, entry: WLEDEnergyGaugeConfigEntry) -> bool:
    client = WledClient(async_get_clientsession(hass), entry.data[CONF_HOST])
    controller = WLEDEnergyGaugeController(hass, entry, client)
    await controller.async_start()
    entry.runtime_data = controller
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: WLEDEnergyGaugeConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: WLEDEnergyGaugeConfigEntry) -> bool:
    await entry.runtime_data.async_stop()
    return True
