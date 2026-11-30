"""Gauge logic: reads the HA sensors and sends the state to the WLED."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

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
    FALLBACK_FX_PERCENT,
    FALLBACK_PAL_COLOR1,
)
from .wled_client import WledClient

_LOGGER = logging.getLogger(__name__)

# Safety net: how often the full state is re-sent even if nothing changed, in
# case the WLED rebooted or someone changed it from its app.
RESEND_INTERVAL = timedelta(minutes=5)

# Seconds to wait after each consecutive failed send (the last one repeats).
RETRY_DELAYS = (5, 10, 20, 30)

_POWER_FACTORS = {"W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}

# WLED's colour gamma correction is a single global setting, and its global
# brightness scales every colour. Both make dim colours unpredictable (low
# values are rounded to off), so we turn WLED's colour gamma off, send WLED
# brightness 255 and do the colour maths here instead:
#  - bar colours get our own gamma and the configured brightness;
#  - the background is sent as-is, so 0 = off and 1..255 is the exact LED level.
GAMMA = 2.2

# WLED preset applied at power-on, so the strip shows only the background
# (instead of WLED's default yellowish colour) until Home Assistant connects.
BOOT_PRESET = 250
BOOT_PRESET_NAME = "WLED Energy Gauge boot"


class WLEDEnergyGaugeController:
    """Works out what the strip should show and sends it to the WLED."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: WledClient
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._client = client
        self._cfg: dict[str, Any] = {**DEFAULTS, **entry.options}
        self._led_count: int | None = None
        self._fx = FALLBACK_FX_PERCENT
        self._pal = FALLBACK_PAL_COLOR1
        self._last_payload: dict[str, Any] | None = None
        self._last_grid_w: float | None = None
        self._grid_color = self._cfg[CONF_IMPORT_COLOR]
        self._last_battery: int | None = None
        self._available = True
        self._lock = asyncio.Lock()
        self._stopped = False
        self._failures = 0
        self._cancel_hold: CALLBACK_TYPE | None = None
        self._cancel_retry: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []

    # --- lifecycle -----------------------------------------------------

    async def async_start(self) -> None:
        tracked = [
            e
            for e in (
                self._cfg.get(CONF_GRID_SENSOR),
                self._cfg.get(CONF_EXPORT_SENSOR),
                self._cfg.get(CONF_BATTERY_SENSOR),
            )
            if e
        ]
        self._unsubs.append(
            async_track_state_change_event(self.hass, tracked, self._handle_change)
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._handle_forced, RESEND_INTERVAL)
        )
        if self._cfg[CONF_SCHEDULE]:
            for key in (CONF_ON_TIME, CONF_OFF_TIME):
                at = dt_util.parse_time(self._cfg[key])
                if at is None:
                    continue
                self._unsubs.append(
                    async_track_time_change(
                        self.hass, self._handle_forced, at.hour, at.minute, at.second
                    )
                )
        await self.async_update(force=True)

    async def async_stop(self) -> None:
        self._stopped = True
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._clear_hold()
        self._clear_retry()

    @callback
    def _handle_change(self, _event: Event[EventStateChangedData]) -> None:
        if not self._is_waiting:
            self._request_update(force=False)

    @callback
    def _handle_forced(self, _now: datetime) -> None:
        self._request_update(force=True)

    @callback
    def _handle_hold_end(self, _now: datetime) -> None:
        self._cancel_hold = None
        self._request_update(force=False)

    @callback
    def _handle_retry(self, _now: datetime) -> None:
        self._cancel_retry = None
        self._request_update(force=True)

    # --- sending -------------------------------------------------------
    #
    # A change is sent at once, and that send starts a hold (the configured
    # minimum time between updates). Changes during the hold are not queued:
    # when it ends, the latest values are sent if they differ from the last
    # ones sent. WLED confirms every message (HTTP), so a failed one is retried
    # with the values of that moment. Schedule changes, retries and the
    # periodic resend ignore the hold.

    @property
    def _is_waiting(self) -> bool:
        """Whether the end of a hold or a retry will send the latest values."""
        return self._cancel_hold is not None or self._cancel_retry is not None

    def _clear_hold(self) -> None:
        if self._cancel_hold:
            self._cancel_hold()
            self._cancel_hold = None

    def _clear_retry(self) -> None:
        if self._cancel_retry:
            self._cancel_retry()
            self._cancel_retry = None

    def _start_hold(self) -> None:
        self._clear_hold()
        self._cancel_hold = async_call_later(
            self.hass, self._cfg[CONF_MIN_INTERVAL], self._handle_hold_end
        )

    def _start_retry(self) -> None:
        self._clear_retry()
        delay = RETRY_DELAYS[min(self._failures, len(RETRY_DELAYS) - 1)]
        self._failures += 1
        self._cancel_retry = async_call_later(self.hass, delay, self._handle_retry)

    @callback
    def _request_update(self, force: bool) -> None:
        # Home Assistant cancels the entry's background tasks when unloading it
        self._entry.async_create_background_task(
            self.hass, self.async_update(force), "wled_energy_gauge update"
        )

    async def async_update(self, force: bool) -> None:
        async with self._lock:
            # A hold or a retry may have started while waiting for the lock
            if self._stopped or (not force and self._is_waiting):
                return
            try:
                if self._led_count is None:
                    await self._async_load_device()
                payload = self._build_payload()
                if not force and payload == self._last_payload:
                    return
                await self._client.async_set_state(payload)
            except (aiohttp.ClientError, TimeoutError, ValueError, KeyError) as err:
                self._last_payload = None
                self._led_count = None  # re-read the WLED on reconnect
                if self._available:
                    _LOGGER.warning("Cannot reach the WLED: %s", err)
                    self._available = False
                if not self._stopped:
                    self._clear_hold()
                    self._start_retry()
                return

            if not self._available:
                _LOGGER.info("WLED is reachable again")
                self._available = True
            self._last_payload = payload
            self._failures = 0
            self._clear_retry()
            if not self._stopped:
                self._start_hold()

    async def _async_load_device(self) -> None:
        info = await self._client.async_info()
        led_count = int(info["leds"]["count"])
        cfg = await self._client.async_config()
        await self._async_disable_color_gamma(cfg)
        try:
            await self._async_ensure_boot_preset(cfg, led_count)
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError) as err:
            _LOGGER.warning("Could not set up the WLED boot preset: %s", err)
        self._led_count = led_count
        try:
            effects = await self._client.async_effects()
            if "Percent" in effects:
                self._fx = effects.index("Percent")
            palettes = await self._client.async_palettes()
            if "* Color 1" in palettes:
                self._pal = palettes.index("* Color 1")
        except (aiohttp.ClientError, TimeoutError, ValueError):
            pass

    async def _async_disable_color_gamma(self, cfg: dict[str, Any]) -> None:
        """Turn off WLED's colour gamma (a value of 1.0 means off).

        Only written when needed: saving the WLED config writes to its flash.
        """
        gamma = cfg.get("light", {}).get("gc", {}).get("col", 1.0)
        if float(gamma) > 1.0:
            _LOGGER.info("Turning off WLED colour gamma correction (was %s)", gamma)
            await self._client.async_set_config({"light": {"gc": {"col": 1.0}}})

    async def _async_ensure_boot_preset(
        self, cfg: dict[str, Any], led_count: int
    ) -> None:
        """Make WLED boot showing only the background colour.

        Saves a preset with the whole strip in the background colour and sets
        it as the boot preset. Both are only written when they change, since
        each write goes to the WLED's flash.
        """
        background = [int(c) for c in self._cfg[CONF_BACKGROUND]]
        is_on = any(background)

        presets = await self._client.async_presets()
        current = presets.get(str(BOOT_PRESET))
        if current and current.get("n") != BOOT_PRESET_NAME:
            _LOGGER.warning(
                "WLED preset %s is in use (%s); not setting a boot preset",
                BOOT_PRESET,
                current.get("n"),
            )
            return

        seg = (current or {}).get("seg") or [{}]
        up_to_date = (
            current is not None
            and current.get("on") == is_on
            and seg[0].get("stop") == led_count
            and seg[0].get("col", [[]])[0][:3] == background
        )
        if not up_to_date:
            _LOGGER.info("Saving WLED boot preset (background %s)", background)
            # The state sent with "psave" is applied and then stored as the preset
            await self._client.async_set_state(
                {
                    "on": is_on,
                    "bri": 255,
                    "seg": [
                        {
                            "id": 0,
                            "start": 0,
                            "stop": led_count,
                            "fx": 0,
                            "col": [background, [0, 0, 0], [0, 0, 0]],
                        },
                        {"id": 1, "stop": 0},
                        {"id": 2, "stop": 0},
                    ],
                    "psave": BOOT_PRESET,
                    "n": BOOT_PRESET_NAME,
                    "ib": True,
                    "sb": True,
                }
            )
            # WLED stores the preset in its main loop: give it time before the
            # gauge state is sent, or that would be saved instead
            await asyncio.sleep(2)

        if cfg.get("def", {}).get("ps") != BOOT_PRESET:
            _LOGGER.info("Setting WLED boot preset to %s", BOOT_PRESET)
            await self._client.async_set_config({"def": {"ps": BOOT_PRESET}})

    # --- computation ---------------------------------------------------

    def _power_w(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            return None
        unit = state.attributes.get("unit_of_measurement", "W")
        return value * _POWER_FACTORS.get(unit, 1.0)

    def _read_grid_w(self) -> float | None:
        grid = self._power_w(self._cfg.get(CONF_GRID_SENSOR))
        if grid is None:
            return None
        if self._cfg.get(CONF_EXPORT_SENSOR):
            export = self._power_w(self._cfg[CONF_EXPORT_SENSOR])
            if export is None:
                return None
            grid -= export
        return -grid if self._cfg[CONF_INVERT] else grid

    def _read_battery(self) -> int | None:
        entity_id = self._cfg.get(CONF_BATTERY_SENSOR)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        try:
            value = float(state.state) if state else None
        except (TypeError, ValueError):
            value = None
        if value is not None:
            self._last_battery = max(0, min(100, round(value)))
        return self._last_battery if self._last_battery is not None else 0

    def _is_active(self) -> bool:
        if not self._cfg[CONF_SCHEDULE]:
            return True
        now = dt_util.now().strftime("%H:%M:%S")
        on_t, off_t = self._cfg[CONF_ON_TIME], self._cfg[CONF_OFF_TIME]
        if on_t < off_t:
            return on_t <= now < off_t
        return now >= on_t or now < off_t

    def _segment(
        self, seg_id: int, start: int, stop: int, rev: bool, color, pct: int
    ) -> dict[str, Any]:
        return {
            "id": seg_id,
            "start": start,
            "stop": stop,
            "rev": rev,
            "on": True,
            "bri": 255,
            "fx": self._fx,
            "pal": self._pal,
            "ix": pct,
            "col": [
                self._bar_color(color),
                [int(c) for c in self._cfg[CONF_BACKGROUND]],
                [0, 0, 0],
            ],
        }

    def _bar_color(self, color) -> list[int]:
        """Apply gamma and the configured brightness to a bar colour.

        A channel that is on never drops to 0, so dim brightness keeps the hue.
        """
        scale = int(self._cfg[CONF_BRIGHTNESS]) / 255
        out = []
        for c in color:
            c = int(c)
            if c <= 0:
                out.append(0)
                continue
            out.append(max(1, round(255 * (c / 255) ** GAMMA * scale)))
        return out

    def _build_payload(self) -> dict[str, Any]:
        if not self._is_active():
            return {"on": False}

        cfg = self._cfg
        n = self._led_count or 0

        grid_w = self._read_grid_w()
        if grid_w is not None:
            self._last_grid_w = grid_w
        grid_w = self._last_grid_w or 0.0

        magnitude = abs(grid_w)
        if magnitude <= cfg[CONF_DEADBAND]:
            grid_pct = 0
        else:
            grid_pct = min(100, round(magnitude / cfg[CONF_CONTRACTED] * 100))
        if grid_pct > 0:
            self._grid_color = cfg[
                CONF_IMPORT_COLOR if grid_w > 0 else CONF_EXPORT_COLOR
            ]
        # An empty bar keeps its last colour: the colour can't be seen, so a sign
        # change around zero isn't worth sending
        grid_color = self._grid_color

        top = cfg[CONF_LED0_TOP]
        battery_pct = self._read_battery()

        if battery_pct is None:
            # Whole strip for the grid, growing from the bottom
            segs = [
                self._segment(0, 0, n, top, grid_color, grid_pct),
                {"id": 1, "stop": 0},
            ]
        else:
            half = n // 2
            bat_color = cfg[CONF_BATTERY_COLOR]
            if not top:
                # LED 0 at the bottom: battery on the lower half (growing down from
                # the centre), grid on the upper half (growing up from the centre)
                segs = [
                    self._segment(0, 0, half, True, bat_color, battery_pct),
                    self._segment(1, half, n, False, grid_color, grid_pct),
                ]
            else:
                # LED 0 at the top: the upper half is the grid
                segs = [
                    self._segment(0, 0, half, True, grid_color, grid_pct),
                    self._segment(1, half, n, False, bat_color, battery_pct),
                ]
            segs.append({"id": 2, "stop": 0})

        # Brightness is already applied to the bar colours (see _bar_color)
        return {"on": True, "bri": 255, "seg": segs}
