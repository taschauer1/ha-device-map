"""Reads what Home Assistant already knows about how devices are connected, for model.build().

- UniFi: the hub of the UniFi Network integration (entry.runtime_data.api) with its network devices, active clients
  and all known clients. This is not a public interface of that integration; if its shape changes, the UniFi part is
  left out and a warning is logged once.
- Bluetooth: the receivers (adapter of the host and proxies) and which of them hears each Home Assistant device with a
  Bluetooth address, through the public bluetooth API.
- Homematic: the "RSSI Gerät"/"RSSI device" sensors of Homematic(IP) Local (disabled by default).
- Names and rooms: the device registry, matched by MAC (connection "mac") or Bluetooth address.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .model import (
    ASLEEP,
    OFF_ON_PURPOSE,
    SWITCHED_OFF,
    Client,
    DeviceMap,
    HaDevice,
    Heard,
    HomematicReading,
    NetDevice,
    Receiver,
    build,
    norm_mac,
)

_LOGGER = logging.getLogger(__name__)

UNIFI = "unifi"
HOMEMATIC = "homematicip_local"
RSSI_NAMES = {"RSSI Gerät", "RSSI device", "RSSI Device"}
LABEL_OFF = "bewusst_aus"  # label id: off on purpose (on the device or one of its entities)

_warned: set[str] = set()


def _warn_once(key: str, message: str, *args: Any) -> None:
    if key not in _warned:
        _warned.add(key)
        _LOGGER.warning(message, *args)


def _ha_device(device: dr.DeviceEntry, areas: ar.AreaRegistry, resting: dict[str, str] | None = None) -> HaDevice:
    area = areas.async_get_area(device.area_id) if device.area_id else None
    return HaDevice(device.id, device.name_by_user or device.name or device.id, area.name if area else None,
                    (resting or {}).get(device.id))


def _all_devices(devices: dr.DeviceRegistry) -> list[dr.DeviceEntry]:
    """All device entries. Iterating the registry's devices gives the entries since Home Assistant 2026.12 (the
    mapping access is deprecated); before, it gave the ids."""
    items = list(devices.devices)
    if items and isinstance(items[0], str):
        return [devices.async_get(i) for i in items if devices.async_get(i) is not None]
    return items


def _entry_ids(device: dr.DeviceEntry) -> set[str]:
    """Config entries of a device: one since Home Assistant 2026.12 (config_entry_id), a set before."""
    if hasattr(device, "config_entry_id"):
        return {device.config_entry_id} if device.config_entry_id else set()
    return set(device.config_entries)


@callback
def _resting(hass: HomeAssistant, devices: list[dr.DeviceEntry], entities: er.EntityRegistry) -> dict[str, str]:
    """Devices that are allowed to be away: label "Bewusst aus"; a media player that is off (TV in standby); battery
    powered (they connect now and then)."""
    rank = {OFF_ON_PURPOSE: 3, SWITCHED_OFF: 2, ASLEEP: 1}
    result: dict[str, str] = {}

    def mark(device_id: str, why: str) -> None:
        if rank[why] > rank.get(result.get(device_id, ""), 0):
            result[device_id] = why

    for e in entities.entities.values():
        if not e.device_id or e.disabled_by is not None:
            continue
        if LABEL_OFF in e.labels:
            mark(e.device_id, OFF_ON_PURPOSE)
        elif e.domain == "media_player" and (state := hass.states.get(e.entity_id)) and state.state in ("off", "standby"):
            mark(e.device_id, SWITCHED_OFF)
        elif (e.device_class or e.original_device_class) == "battery":
            mark(e.device_id, ASLEEP)
    for d in devices:
        if LABEL_OFF in d.labels:
            mark(d.id, OFF_ON_PURPOSE)
    return result


def _epoch(value: Any) -> datetime | None:
    try:
        return dt_util.utc_from_timestamp(float(value)) if value else None
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


@callback
def _unifi(hass: HomeAssistant) -> tuple[list[NetDevice], list[Client]] | None:
    entries = hass.config_entries.async_loaded_entries(UNIFI)
    if not entries:
        return None
    net: list[NetDevice] = []
    clients: dict[str, Client] = {}
    try:
        for entry in entries:
            api = entry.runtime_data.api
            for device in api.devices.values():
                raw = device.raw
                uplink = raw.get("uplink") or {}
                net.append(NetDevice(
                    mac=norm_mac(raw["mac"]), name=raw.get("name") or raw.get("model") or raw["mac"],
                    model=raw.get("model"), kind=str(raw.get("type") or ""),
                    uplink_mac=norm_mac(uplink.get("uplink_mac")) or None,
                    uplink_port=_int(uplink.get("uplink_remote_port")), online=raw.get("state") == 1,
                ))
            active = {norm_mac(c.raw["mac"]) for c in api.clients.values()}
            for c in api.clients.values():
                raw = c.raw
                wired = bool(raw.get("is_wired"))
                clients[norm_mac(raw["mac"])] = Client(
                    mac=norm_mac(raw["mac"]), name=raw.get("name") or raw.get("hostname") or raw["mac"], wired=wired,
                    ap_mac=norm_mac(raw.get("ap_mac")) or None, sw_mac=norm_mac(raw.get("sw_mac")) or None,
                    sw_port=_int(raw.get("sw_port")), radio=raw.get("radio"), channel=_int(raw.get("channel")),
                    signal=_int(raw.get("signal")), satisfaction=_int(raw.get("satisfaction")),
                    network=raw.get("network") or raw.get("last_connection_network_name"),
                    guest=bool(raw.get("is_guest")), last_seen=_epoch(raw.get("last_seen")), active=True,
                )
            for c in api.clients_all.values():
                raw = c.raw
                mac = norm_mac(raw["mac"])
                if mac in active or mac in clients:
                    continue
                wired = bool(raw.get("is_wired"))
                last = norm_mac(raw.get("last_uplink_mac")) or None
                clients[mac] = Client(
                    mac=mac, name=raw.get("name") or raw.get("hostname") or raw["mac"], wired=wired,
                    ap_mac=None if wired else last, sw_mac=last if wired else None, sw_port=None,
                    radio=raw.get("last_radio"), channel=None, signal=None, satisfaction=None,
                    network=raw.get("last_connection_network_name"), guest=bool(raw.get("is_guest")),
                    last_seen=_epoch(raw.get("last_seen")), active=False,
                )
    except (AttributeError, KeyError, TypeError) as err:
        _warn_once("unifi", "Reading the UniFi data failed, the UniFi part of the map is left out: %r", err)
        return None
    return net, list(clients.values())


def _receiver_name(name: str) -> str:
    return re.sub(r"\s*\([0-9A-Fa-f:]{17}\)$", "", name).strip() or name


@callback
def _bluetooth(
    hass: HomeAssistant, devices: list[dr.DeviceEntry], entities: er.EntityRegistry, areas: ar.AreaRegistry,
    resting: dict[str, str], memory: dict[str, list[Heard]],
) -> tuple[list[Receiver], list[Heard], dict[str, HaDevice], dict[str, datetime]] | None:
    if "bluetooth" not in hass.config.components:
        return None
    from homeassistant.components import bluetooth  # noqa: PLC0415

    by_name = {(d.name_by_user or d.name or ""): d for d in devices}
    by_bt: dict[str, dr.DeviceEntry] = {}
    for d in devices:
        for kind, value in d.connections:
            if kind == dr.CONNECTION_BLUETOOTH:
                by_bt[norm_mac(value)] = d
    receivers: list[Receiver] = []
    sources: set[str] = set()
    for scanner in bluetooth.async_current_scanners(hass):
        name = _receiver_name(scanner.name)
        device = by_bt.get(norm_mac(scanner.source)) or by_name.get(name)
        if name.startswith("hci"):  # the adapter of the Home Assistant host
            name = f"Home Assistant ({name})"
        area = areas.async_get_area(device.area_id) if device and device.area_id else None
        receivers.append(Receiver(scanner.source, name, area.name if area else None))
        sources.add(norm_mac(scanner.source))

    # devices with a Bluetooth address and no network address (those are on the network map), not the receivers
    tracked: dict[str, HaDevice] = {}
    device_of: dict[str, str] = {}
    for address, device in by_bt.items():
        if address in sources or any(kind == dr.CONNECTION_NETWORK_MAC for kind, _ in device.connections):
            continue
        if device.disabled_by is not None:
            continue
        tracked[address] = _ha_device(device, areas, resting)
        device_of[address] = device.id
    # Present as Home Assistant sees it: many sensors advertise only every few minutes or on a change, so the last
    # advertisement (with receiver and RSSI) comes from the manager's history; other receivers that heard it recently
    # are added from the scanners.
    # A sleeping sensor drops out of the history but its entities keep reporting: the last report of any of its
    # entities counts as seen, the receivers and RSSI of its last advertisement come from memory.
    last_report: dict[str, datetime] = {}
    for e in entities.entities.values():
        if e.device_id and (state := hass.states.get(e.entity_id)) and state.state != STATE_UNAVAILABLE:
            if (at := state.last_reported) and (e.device_id not in last_report or at > last_report[e.device_id]):
                last_report[e.device_id] = at
    now = dt_util.utcnow()
    heard: list[Heard] = []
    seen_at: dict[str, datetime] = {}
    for address in tracked:
        upper = address.upper()
        if bluetooth.async_address_present(hass, upper, connectable=False):
            fresh: list[Heard] = []
            sources: set[str] = set()
            info = bluetooth.async_last_service_info(hass, upper, connectable=False)
            if info is not None:
                fresh.append(Heard(address, info.source, int(info.rssi)))
                sources.add(info.source)
            for found in bluetooth.async_scanner_devices_by_address(hass, upper, connectable=False):
                if found.scanner.source not in sources:
                    fresh.append(Heard(address, found.scanner.source, int(found.advertisement.rssi)))
                    sources.add(found.scanner.source)
            if fresh:
                memory[address] = fresh
            heard.extend(fresh)
            seen_at[address] = now
        else:
            heard.extend(memory.get(address, []))
            if at := last_report.get(device_of[address]):
                seen_at[address] = at
    return receivers, heard, tracked, seen_at


@callback
def _homematic(
    hass: HomeAssistant, entities: er.EntityRegistry, devices: dr.DeviceRegistry, areas: ar.AreaRegistry,
    resting: dict[str, str],
) -> tuple[list[HomematicReading], str | None] | None:
    entries = hass.config_entries.async_entries(HOMEMATIC)
    if not entries:
        return None
    readings: list[HomematicReading] = []
    for entry in entities.entities.values():
        if entry.platform != HOMEMATIC or entry.disabled_by is not None or not entry.device_id:
            continue
        if entry.original_name not in RSSI_NAMES and not entry.entity_id.endswith("_rssi_device"):
            continue
        device = devices.async_get(entry.device_id)
        if device is None:
            continue
        state = hass.states.get(entry.entity_id)
        value = None
        if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            try:
                value = float(state.state)
            except ValueError:
                value = None
        readings.append(HomematicReading(_ha_device(device, areas, resting), value))
    if not readings:
        return None
    return readings, entries[0].title


@callback
def collect(hass: HomeAssistant, memory: dict[str, list[Heard]] | None = None) -> DeviceMap:
    """The map now. memory keeps the last receivers and RSSI of each Bluetooth device between calls."""
    registry = dr.async_get(hass)
    devices = _all_devices(registry)
    entities = er.async_get(hass)
    areas = ar.async_get(hass)
    unifi_entries = {e.entry_id for e in hass.config_entries.async_entries(UNIFI)}
    resting = _resting(hass, devices, entities)
    by_mac: dict[str, HaDevice] = {}
    infra_areas: dict[str, str] = {}  # rooms of the UniFi network devices (their HA devices belong to UniFi)
    for d in devices:
        if d.disabled_by is not None:
            continue
        macs = [norm_mac(v) for k, v in d.connections if k == dr.CONNECTION_NETWORK_MAC]
        area = areas.async_get_area(d.area_id) if d.area_id else None
        for mac in macs:
            if area:
                infra_areas[mac] = area.name
        # a device that only exists for a UniFi tracker is not a device of its own
        if not (_entry_ids(d) - unifi_entries):
            continue
        for mac in macs:
            by_mac[mac] = _ha_device(d, areas, resting)

    unifi = _unifi(hass)
    bt = _bluetooth(hass, devices, entities, areas, resting, memory if memory is not None else {})
    hm = _homematic(hass, entities, registry, areas, resting)
    return build(
        net_devices=unifi[0] if unifi else None,
        clients=unifi[1] if unifi else None,
        receivers=bt[0] if bt else None,
        heard=bt[1] if bt else None,
        bluetooth_devices=bt[2] if bt else {},
        bluetooth_seen=bt[3] if bt else None,
        homematic=hm[0] if hm else None,
        homematic_central=hm[1] if hm else None,
        by_mac=by_mac,
        infra_areas=infra_areas,
        now=dt_util.utcnow(),
    )
