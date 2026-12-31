"""Themo integration for Home Assistant.

This module provides support for Themo devices within Home Assistant.
"""

from datetime import datetime, timedelta
import logging

import httpx
from pythemo.client import ThemoClient

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import (
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.httpx_client import create_async_httpx_client
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .energy import (
    ENERGY_UPDATE_INTERVAL,
    async_get_daily_energy,
    async_import_energy,
)
from .extra import DeviceExtra, async_update_devices

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(minutes=2)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Set up the Themo component."""
    username = config_entry.data[CONF_USERNAME]
    password = config_entry.data[CONF_PASSWORD]

    # Own client: pythemo adds its token to the client's headers, so the shared
    # client would send it to every other integration's hosts too
    themo_client = ThemoClient(
        username,
        password,
        client=create_async_httpx_client(hass),
    )
    await themo_client.authenticate()
    devices = await themo_client.get_all_devices()
    extras = {device.id: DeviceExtra() for device in devices}

    async def async_update_data() -> list:
        """Fetch every device's state and schedules (two calls per environment)."""
        try:
            try:
                await async_update_devices(themo_client, devices, extras)
            except httpx.HTTPStatusError as err:
                if err.response.status_code != 401:
                    raise
                await themo_client.authenticate()
                await async_update_devices(themo_client, devices, extras)
        except httpx.TimeoutException:
            # Keep the previous values, as before; the next poll will retry
            _LOGGER.warning("Timeout while updating Themo devices")
        except httpx.HTTPError as err:
            raise UpdateFailed(f"Failed to update Themo devices: {err}") from err
        return devices

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name="themo_device_update",
        update_method=async_update_data,
        update_interval=SCAN_INTERVAL,
    )

    async def async_update_energy(_now: datetime | None = None) -> None:
        """Import new hourly energy data, logging in again if the token expired."""
        try:
            try:
                await async_import_energy(
                    hass, config_entry, themo_client, devices, extras
                )
            except httpx.HTTPStatusError as err:
                if err.response.status_code != 401:
                    raise
                await themo_client.authenticate()
                await async_import_energy(
                    hass, config_entry, themo_client, devices, extras
                )
        except httpx.HTTPError as err:
            _LOGGER.warning("Failed to import Themo energy data: %s", err)
        # Also without new data, so today starts from 0 after midnight
        hass.data[DOMAIN]["daily_energy"] = await async_get_daily_energy(hass, devices)
        coordinator.async_update_listeners()

    # Fetch initial data so we have data when entities subscribe
    await coordinator.async_refresh()
    hass.data[DOMAIN] = {
        "devices": devices,
        "coordinator": coordinator,
        "daily_energy": {},
        "extras": extras,
    }
    await hass.config_entries.async_forward_entry_setups(
        config_entry, [Platform.LIGHT, Platform.CLIMATE, Platform.SENSOR]
    )
    config_entry.async_on_unload(
        async_track_time_interval(hass, async_update_energy, ENERGY_UPDATE_INTERVAL)
    )
    config_entry.async_on_unload(
        async_track_time_change(hass, async_update_energy, hour=0, minute=0, second=5)
    )
    config_entry.async_create_background_task(
        hass, async_update_energy(), "themo_energy_import"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, [Platform.LIGHT, Platform.CLIMATE, Platform.SENSOR]
    )
    if unload_ok:
        hass.data[DOMAIN] = {}
    return unload_ok
