"""Sensors.

- sensor.geraetelandkarte: devices connected now; attributes "knoten" (gateway, switches, access points, Bluetooth
  receivers, Homematic central) and "geraete" (every device with its node, signal, quality, room ...), "quellen"
  (which sources delivered data). For the dashboard card; not recorded.
- sensor.geraetelandkarte_schwaches_signal: connected devices with a weak signal.
- sensor.geraetelandkarte_nicht_erreichbar: Home Assistant devices that are not connected (not seen by UniFi, no
  Bluetooth receiver hears them, Homematic unavailable) - without battery powered WLAN devices, which connect only now
  and then, and devices with the label "Bewusst aus".
- sensor.geraetelandkarte_anderer_raum: Bluetooth devices a receiver in their own room hears, but one elsewhere better.

Entity ids and attribute names are German and fixed, so automations do not depend on the language of Home Assistant.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import DeviceMapConfigEntry
from .const import DOMAIN
from .model import WEAK, DeviceMap, Item


async def async_setup_entry(
    hass: HomeAssistant, entry: DeviceMapConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    async_add_entities([
        MapSensor(c, entry.entry_id),
        ListSensor(c, entry.entry_id, "weak", "sensor.geraetelandkarte_schwaches_signal", "mdi:wifi-strength-1-alert",
                   lambda i: not i.offline and i.quality == WEAK),
        ListSensor(c, entry.entry_id, "offline", "sensor.geraetelandkarte_nicht_erreichbar", "mdi:lan-disconnect",
                   lambda i: i.offline and i.problem),
        ListSensor(c, entry.entry_id, "other_room", "sensor.geraetelandkarte_anderer_raum", "mdi:home-switch-outline",
                   lambda i: not i.offline and i.other_room),
    ])


class _Base(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry_id: str, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)}, name="Gerätelandkarte", entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def map(self) -> DeviceMap:
        return self.coordinator.data


class MapSensor(_Base):
    _attr_icon = "mdi:lan"
    _attr_native_unit_of_measurement = "Geräte"
    _unrecorded_attributes = frozenset({"knoten", "geraete", "quellen", "stand"})

    def __init__(self, coordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "map")
        self.entity_id = "sensor.geraetelandkarte"

    @property
    def native_value(self) -> int:
        return sum(1 for i in self.map.items if not i.offline)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "knoten": [n.as_dict() for n in self.map.nodes],
            "geraete": [i.as_dict() for i in self.map.items],
            "quellen": self.map.sources,
            "stand": dt_util.now().isoformat(timespec="seconds"),
        }


class ListSensor(_Base):
    def __init__(self, coordinator, entry_id: str, key: str, entity_id: str, icon: str, test) -> None:
        super().__init__(coordinator, entry_id, key)
        self.entity_id = entity_id
        self._attr_icon = icon
        self._test = test

    def _items(self) -> list[Item]:
        return [i for i in self.map.items if self._test(i)]

    @property
    def native_value(self) -> int:
        return len(self._items())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"namen": [i.name for i in self._items()]}
