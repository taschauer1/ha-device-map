"""Device map: how every device is connected - WLAN access point or switch port (UniFi), Bluetooth receiver, or
Homematic central - with signal quality, room and whether it is online.

Reads only what Home Assistant already has (see collect.py) and refreshes once a minute. Provides
sensor.geraetelandkarte (the whole map as attributes, for the dashboard card) and sensors for devices with a weak
signal, devices not seen, and Bluetooth devices heard best by a receiver in another room.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .collect import collect
from .const import DOMAIN, UPDATE_SECONDS
from .model import DeviceMap

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]

type DeviceMapConfigEntry = ConfigEntry[DataUpdateCoordinator[DeviceMap]]


async def async_setup_entry(hass: HomeAssistant, entry: DeviceMapConfigEntry) -> bool:
    memory: dict = {}  # last receivers and RSSI per Bluetooth device, see collect()

    async def update() -> DeviceMap:
        return collect(hass, memory)

    coordinator: DataUpdateCoordinator[DeviceMap] = DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry, name=DOMAIN,
        update_method=update, update_interval=timedelta(seconds=UPDATE_SECONDS),
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DeviceMapConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
