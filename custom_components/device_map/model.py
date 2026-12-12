"""Builds the device map from plain readings. No Home Assistant imports, tested in tests/test_model.py.

Input are the network devices and clients of UniFi, what each Bluetooth receiver hears, and the radio signal of
Homematic devices, plus the Home Assistant devices (by MAC or Bluetooth address) for names and rooms. Output is a list
of nodes (gateway, switches, access points, Bluetooth receivers, the Homematic central) and a list of items, each
hanging below one node.

Signal quality: WLAN by the signal in dBm (UniFi), Bluetooth by the RSSI of the strongest receiver, Homematic by the
RSSI the device reports. The thresholds are in QUALITY.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

GOOD = "gut"
FAIR = "mittel"
WEAK = "schwach"

WLAN = "wlan"
LAN = "lan"
BLUETOOTH = "bluetooth"
HOMEMATIC = "homematic"

# (good from, fair from) in dBm; below fair is weak
QUALITY = {WLAN: (-67, -75), BLUETOOTH: (-80, -90), HOMEMATIC: (-80, -90)}

BANDS = {"ng": "2,4 GHz", "na": "5 GHz", "6e": "6 GHz"}
NODE_TYPES = {"udm": "gateway", "ugw": "gateway", "uxg": "gateway", "usw": "switch", "uap": "ap"}

OFFLINE_AFTER = timedelta(minutes=15)
# Bluetooth sensors that sleep (BTHome, Shelly BLU) send every few minutes or on a change; Home Assistant's Bluetooth
# history forgets them after 15 minutes, their entities stay available. Away = nothing from them for this long.
BLUETOOTH_AWAY_AFTER = timedelta(hours=2)


def quality(kind: str, dbm: float | None) -> str | None:
    if dbm is None or kind not in QUALITY:
        return None
    good, fair = QUALITY[kind]
    return GOOD if dbm >= good else FAIR if dbm >= fair else WEAK


def norm_mac(mac: str | None) -> str:
    return (mac or "").replace("-", ":").lower()


# why a device that is not connected is no problem
ASLEEP = "schlaeft"  # battery powered: connects only now and then
OFF_ON_PURPOSE = "bewusst_aus"  # label "Bewusst aus", e.g. a lamp behind a switch
SWITCHED_OFF = "ausgeschaltet"  # its media player is off, e.g. a TV in standby


@dataclass(frozen=True)
class HaDevice:
    device_id: str
    name: str
    area: str | None
    resting: str | None = None  # ASLEEP, OFF_ON_PURPOSE, SWITCHED_OFF or None


@dataclass(frozen=True)
class NetDevice:
    """UniFi gateway, switch or access point."""

    mac: str
    name: str
    model: str | None
    kind: str  # udm, usw, uap ...
    uplink_mac: str | None
    uplink_port: int | None
    online: bool


@dataclass(frozen=True)
class Client:
    """UniFi client (active or only known)."""

    mac: str
    name: str
    wired: bool
    ap_mac: str | None
    sw_mac: str | None
    sw_port: int | None
    radio: str | None
    channel: int | None
    signal: int | None
    satisfaction: int | None
    network: str | None
    guest: bool
    last_seen: datetime | None
    active: bool


@dataclass(frozen=True)
class Receiver:
    """Bluetooth receiver: the Home Assistant host's adapter or a proxy."""

    source: str
    name: str
    area: str | None


@dataclass(frozen=True)
class Heard:
    address: str
    source: str
    rssi: int


@dataclass(frozen=True)
class HomematicReading:
    device: HaDevice
    rssi: float | None  # None: unavailable


@dataclass
class Node:
    id: str
    kind: str  # gateway, switch, ap, bluetooth, homematic
    name: str
    area: str | None = None
    parent: str | None = None
    port: int | None = None
    model: str | None = None
    online: bool = True
    count: int = 0  # items connected now

    def as_dict(self) -> dict:
        return {
            "id": self.id, "art": self.kind, "name": self.name, "raum": self.area, "ueber": self.parent,
            "port": self.port, "modell": self.model, "online": self.online, "geraete": self.count,
        }


@dataclass
class Item:
    name: str
    kind: str  # wlan, lan, bluetooth, homematic
    node: str | None
    device_id: str | None = None
    area: str | None = None
    signal: float | None = None
    quality: str | None = None
    band: str | None = None
    channel: int | None = None
    port: int | None = None
    satisfaction: int | None = None
    network: str | None = None
    guest: bool = False
    offline: bool = False
    last_seen: datetime | None = None
    other_room: bool = False  # Bluetooth: a receiver in the device's room hears it, but another one better
    heard_by: list[dict] = field(default_factory=list)
    resting: str | None = None  # offline on purpose or asleep: not a problem

    @property
    def problem(self) -> bool:
        if self.offline:
            return self.device_id is not None and self.resting is None
        return self.quality == WEAK or self.other_room

    def as_dict(self) -> dict:
        return {
            "name": self.name, "art": self.kind, "ueber": self.node, "device_id": self.device_id, "raum": self.area,
            "signal": self.signal, "qualitaet": self.quality, "band": self.band, "kanal": self.channel,
            "port": self.port, "zufriedenheit": self.satisfaction, "netz": self.network, "gast": self.guest,
            "offline": self.offline, "zuletzt": self.last_seen.isoformat() if self.last_seen else None,
            "anderer_raum": self.other_room, "empfaenger": self.heard_by, "in_ha": self.device_id is not None,
            "ruht": self.resting if self.offline else None, "problem": self.problem,
        }


@dataclass
class DeviceMap:
    nodes: list[Node]
    items: list[Item]
    sources: dict[str, bool]  # unifi, bluetooth, homematic: data available


def build(
    *,
    net_devices: list[NetDevice] | None,
    clients: list[Client] | None,
    receivers: list[Receiver] | None,
    heard: list[Heard] | None,
    bluetooth_devices: dict[str, HaDevice],
    homematic: list[HomematicReading] | None,
    homematic_central: str | None,
    by_mac: dict[str, HaDevice],
    now: datetime,
    infra_areas: dict[str, str] | None = None,
    bluetooth_seen: dict[str, datetime] | None = None,
) -> DeviceMap:
    nodes: list[Node] = []
    items: list[Item] = []

    # UniFi --------------------------------------------------------------------------------------------------------
    if net_devices is not None:
        macs = {d.mac for d in net_devices}
        for d in net_devices:
            parent = d.uplink_mac if d.uplink_mac in macs else None
            ha = by_mac.get(d.mac)
            nodes.append(Node(
                id=d.mac, kind=NODE_TYPES.get(d.kind, "switch"), name=d.name,
                area=(ha.area if ha else None) or (infra_areas or {}).get(d.mac),
                parent=parent, port=d.uplink_port, model=d.model, online=d.online,
            ))
        node_ids = {n.id for n in nodes}
        # a device known by two addresses (e.g. a printer once on WLAN, now on the cable): the connected one counts
        connected = {by_mac[c.mac].device_id for c in clients or [] if c.active and c.mac in by_mac}
        for c in clients or []:
            if c.mac in macs:
                continue
            ha = by_mac.get(c.mac)
            if not c.active and ha is None:
                continue  # an unknown device that is gone: not on the map
            if not c.active and ha.device_id in connected:
                continue
            seen_long_ago = c.last_seen is not None and now - c.last_seen > OFFLINE_AFTER
            offline = not c.active or seen_long_ago
            node = c.sw_mac if c.wired else c.ap_mac
            item = Item(
                name=ha.name if ha else c.name, kind=LAN if c.wired else WLAN,
                node=node if node in node_ids else None, device_id=ha.device_id if ha else None,
                area=ha.area if ha else None, network=c.network, guest=c.guest, offline=offline,
                last_seen=c.last_seen, resting=ha.resting if ha else None,
            )
            if c.wired:
                item.port = c.sw_port
            elif not offline:
                item.signal = c.signal
                item.quality = quality(WLAN, c.signal)
                item.band = BANDS.get(c.radio or "", c.radio)
                item.channel = c.channel
                item.satisfaction = c.satisfaction
            items.append(item)

    # Bluetooth ----------------------------------------------------------------------------------------------------
    if receivers is not None:
        for r in receivers:
            nodes.append(Node(id=f"bt:{r.source}", kind=BLUETOOTH, name=r.name, area=r.area))
        areas = {r.source: r.area for r in receivers}
        names = {r.source: r.name for r in receivers}
        by_address: dict[str, list[Heard]] = {}
        for h in heard or []:
            by_address.setdefault(norm_mac(h.address), []).append(h)
        for address, ha in bluetooth_devices.items():
            readings = sorted(by_address.get(norm_mac(address), []), key=lambda h: -h.rssi)
            # battery powered is normal for Bluetooth sensors and no reason to be away
            item = Item(name=ha.name, kind=BLUETOOTH, node=None, device_id=ha.device_id, area=ha.area,
                        resting=ha.resting if ha.resting != ASLEEP else None)
            seen = (bluetooth_seen or {}).get(norm_mac(address))
            item.last_seen = seen
            if seen is None or now - seen > BLUETOOTH_AWAY_AFTER:
                item.offline = True
            elif readings:
                best = readings[0]
                item.node = f"bt:{best.source}"
                item.signal = best.rssi
                item.quality = quality(BLUETOOTH, best.rssi)
                item.heard_by = [{"name": names.get(h.source, h.source), "rssi": h.rssi} for h in readings]
                own = [h for h in readings if ha.area and areas.get(h.source) == ha.area]
                item.other_room = bool(own) and areas.get(best.source) != ha.area
            items.append(item)

    # Homematic ----------------------------------------------------------------------------------------------------
    if homematic is not None:
        central = "homematic"
        nodes.append(Node(id=central, kind=HOMEMATIC, name=homematic_central or "Homematic"))
        for r in homematic:
            items.append(Item(
                name=r.device.name, kind=HOMEMATIC, node=central, device_id=r.device.device_id, area=r.device.area,
                signal=r.rssi, quality=quality(HOMEMATIC, r.rssi), offline=r.rssi is None,
                resting=r.device.resting if r.device.resting != ASLEEP else None,
            ))

    counts: dict[str, int] = {}
    for i in items:  # devices connected now
        if i.node and not i.offline:
            counts[i.node] = counts.get(i.node, 0) + 1
    for n in nodes:
        n.count = counts.get(n.id, 0)
    order = {GOOD: 2, FAIR: 1, WEAK: 0, None: 3}
    items.sort(key=lambda i: (not i.problem, not i.offline, order[i.quality], i.name.lower()))
    return DeviceMap(
        nodes=nodes, items=items,
        sources={"unifi": net_devices is not None, "bluetooth": receivers is not None, "homematic": homematic is not None},
    )
