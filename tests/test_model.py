from datetime import UTC, datetime, timedelta

from device_map.model import (
    ASLEEP,
    OFF_ON_PURPOSE,
    BLUETOOTH,
    FAIR,
    GOOD,
    WEAK,
    Client,
    HaDevice,
    Heard,
    HomematicReading,
    NetDevice,
    Receiver,
    build,
    quality,
)

NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)
GW, SW, AP = "aa:00:00:00:00:61", "aa:00:00:00:00:59", "aa:00:00:00:00:60"

NET = [
    NetDevice(GW, "Cloud Gateway Ultra", "UDRULT", "udm", None, None, True),
    NetDevice(SW, "USW-Lite-8-PoE", "USL8LPB", "usw", GW, 8, True),
    NetDevice(AP, "U7 Lite", "UAPA693", "uap", SW, 1, True),
]


def client(mac, name, *, wired=False, signal=-55, active=True, seen=NOW, guest=False, radio="ng"):
    return Client(
        mac=mac, name=name, wired=wired, ap_mac=None if wired else AP, sw_mac=SW if wired else None,
        sw_port=4 if wired else None, radio=None if wired else radio, channel=None if wired else 6,
        signal=None if wired else signal, satisfaction=None if wired else 99, network="IoT", guest=guest,
        last_seen=seen, active=active,
    )


def empty(**kw):
    base = dict(net_devices=None, clients=None, receivers=None, heard=None, bluetooth_devices={}, homematic=None,
                homematic_central=None, by_mac={}, now=NOW)
    base.update(kw)
    return build(**base)


def test_quality_thresholds():
    assert quality("wlan", -60) == GOOD
    assert quality("wlan", -70) == FAIR
    assert quality("wlan", -80) == WEAK
    assert quality(BLUETOOTH, -85) == FAIR
    assert quality("lan", -10) is None


def test_unifi_tree_and_clients():
    ha = HaDevice("d1", "Präsenzmelder Schlafzimmer", "Schlafzimmer")
    clients = [
        client("bb:00:00:00:00:01", "FP2", signal=-49),
        client("bb:00:00:00:00:02", "Drucker", wired=True),
        client("bb:00:00:00:00:03", "Handy Gast", signal=-78, guest=True, radio="na"),
        client("bb:00:00:00:00:04", "Alt", active=False, seen=NOW - timedelta(days=3)),  # unknown and gone
        client("bb:00:00:00:00:05", "Steckdose", active=False, seen=NOW - timedelta(days=2)),  # known in HA, gone
    ]
    m = empty(net_devices=NET, clients=clients, by_mac={
        "bb:00:00:00:00:01": ha, "bb:00:00:00:00:05": HaDevice("d5", "Steckdose Loggia", "Loggia")})
    nodes = {n.id: n for n in m.nodes}
    assert nodes[SW].parent == GW and nodes[AP].parent == SW and nodes[AP].kind == "ap"
    # connected now: FP2 and guest on the AP, the printer on the switch; the offline socket stays below its last AP
    assert nodes[AP].count == 2 and nodes[SW].count == 1
    names = [i.name for i in m.items]
    assert "Alt" not in names
    fp2 = next(i for i in m.items if i.device_id == "d1")
    assert fp2.name == "Präsenzmelder Schlafzimmer" and fp2.quality == GOOD and fp2.band == "2,4 GHz"
    guest = next(i for i in m.items if i.guest)
    assert guest.quality == WEAK and guest.band == "5 GHz" and guest.device_id is None
    socket = next(i for i in m.items if i.device_id == "d5")
    assert socket.offline and socket.signal is None and socket.node == AP
    printer = next(i for i in m.items if i.name == "Drucker")
    assert printer.kind == "lan" and printer.port == 4 and printer.node == SW
    # offline and weak first
    assert m.items[0].offline and m.items[1].quality == WEAK


def test_bluetooth_strongest_receiver_and_other_room():
    receivers = [Receiver("p1", "Schalter Flur", "Flur"), Receiver("p2", "Schalter Wohnzimmer", "Wohnzimmer"),
                 Receiver("pi", "Raspberry Pi", None)]
    sensors = {
        "AA:BB:CC:00:00:01": HaDevice("k1", "Klimasensor Wohnzimmer", "Wohnzimmer"),
        "AA:BB:CC:00:00:02": HaDevice("k2", "Klimasensor WC", "WC"),
        "AA:BB:CC:00:00:03": HaDevice("k3", "Taster Küche", "Küche"),
        "AA:BB:CC:00:00:04": HaDevice("k4", "Fenster Bad", "Bad"),
        "AA:BB:CC:00:00:05": HaDevice("k5", "Fenster Schlafzimmer", "Schlafzimmer"),
    }
    heard = [
        Heard("aa:bb:cc:00:00:01", "p1", -70), Heard("aa:bb:cc:00:00:01", "p2", -78),  # best in the hall
        Heard("aa:bb:cc:00:00:02", "p1", -92),
        Heard("aa:bb:cc:00:00:04", "pi", -66),  # remembered from its last advertisement
        Heard("aa:bb:cc:00:00:05", "pi", -60),
    ]
    seen = {"aa:bb:cc:00:00:01": NOW, "aa:bb:cc:00:00:02": NOW,
            "aa:bb:cc:00:00:04": NOW - timedelta(minutes=40),  # sleeps, its entities reported 40 minutes ago
            "aa:bb:cc:00:00:05": NOW - timedelta(hours=3)}  # nothing for three hours
    m = empty(receivers=receivers, heard=heard, bluetooth_devices=sensors, bluetooth_seen=seen)
    wz = next(i for i in m.items if i.device_id == "k1")
    assert wz.node == "bt:p1" and wz.signal == -70 and wz.other_room
    assert [h["name"] for h in wz.heard_by] == ["Schalter Flur", "Schalter Wohnzimmer"]
    wc = next(i for i in m.items if i.device_id == "k2")
    assert wc.quality == WEAK and not wc.other_room  # no receiver in the WC
    kueche = next(i for i in m.items if i.device_id == "k3")
    assert kueche.offline and kueche.node is None
    bad = next(i for i in m.items if i.device_id == "k4")
    assert not bad.offline and bad.node == "bt:pi" and bad.signal == -66
    sz = next(i for i in m.items if i.device_id == "k5")
    assert sz.offline and sz.last_seen == NOW - timedelta(hours=3)
    assert {n.id: n.count for n in m.nodes} == {"bt:p1": 2, "bt:p2": 0, "bt:pi": 1}


def test_homematic():
    m = empty(homematic=[
        HomematicReading(HaDevice("h1", "Thermostat Bad", "Bad"), -84.0),
        HomematicReading(HaDevice("h2", "Thermostat Flur", "Flur"), None),
    ], homematic_central="RaspberryMatic")
    assert m.nodes[0].name == "RaspberryMatic" and m.nodes[0].count == 1  # the unavailable one is not connected
    bad = next(i for i in m.items if i.device_id == "h1")
    assert bad.quality == FAIR
    assert next(i for i in m.items if i.device_id == "h2").offline


def test_missing_sources():
    m = empty()
    assert m.nodes == [] and m.items == []
    assert m.sources == {"unifi": False, "bluetooth": False, "homematic": False}


def test_resting_devices_are_no_problem():
    clients = [
        client("bb:00:00:00:00:11", "Rauchmelder", active=False, seen=NOW - timedelta(hours=8)),
        client("bb:00:00:00:00:12", "Lampe", active=False, seen=NOW - timedelta(days=2)),
        client("bb:00:00:00:00:13", "Steckdose", active=False, seen=NOW - timedelta(days=2)),
    ]
    m = empty(net_devices=NET, clients=clients, by_mac={
        "bb:00:00:00:00:11": HaDevice("r", "Rauchmelder Flur", "Flur", ASLEEP),
        "bb:00:00:00:00:12": HaDevice("l", "Deckenleuchte", "Flur", OFF_ON_PURPOSE),
        "bb:00:00:00:00:13": HaDevice("s", "Steckdose", "Flur")})
    by = {i.device_id: i for i in m.items}
    assert all(i.offline for i in m.items)
    assert not by["r"].problem and not by["l"].problem and by["s"].problem
    assert by["r"].as_dict()["ruht"] == ASLEEP and by["s"].as_dict()["ruht"] is None
    assert m.items[0].device_id == "s"  # problems first


def test_second_address_of_a_connected_device_is_dropped():
    printer = HaDevice("p", "Drucker", "Arbeitszimmer")
    clients = [client("bb:00:00:00:00:21", "Drucker LAN", wired=True),
               client("bb:00:00:00:00:22", "Drucker WLAN", active=False, seen=NOW - timedelta(days=40))]
    m = empty(net_devices=NET, clients=clients, by_mac={"bb:00:00:00:00:21": printer, "bb:00:00:00:00:22": printer})
    assert [(i.name, i.kind, i.offline) for i in m.items] == [("Drucker", "lan", False)]


def test_room_of_network_devices_from_their_own_ha_device():
    m = empty(net_devices=NET, clients=[], infra_areas={AP: "Flur"})
    assert {n.name: n.area for n in m.nodes}["U7 Lite"] == "Flur"
