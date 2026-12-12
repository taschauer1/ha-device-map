# Device map for Home Assistant

Custom integration that shows how every device in your home is connected: to which WLAN access point or switch port,
which Bluetooth receiver hears it best, or how well a Homematic device reaches its central - with signal quality,
room and whether it is online. It reads only what Home Assistant already has; it needs no credentials of its own.

## Sources

| Source | What | From |
|---|---|---|
| UniFi Network | Gateway, switches and access points with their uplinks; per client the access point, SSID band and channel, signal (dBm) and Wi-Fi experience, or switch and port; clients that are known but not connected | the hub of the UniFi Network integration |
| Bluetooth | The receivers (the host's adapter and proxies such as Shelly or ESPHome) and the RSSI with which each receiver hears each Home Assistant device that has a Bluetooth address | Home Assistant's Bluetooth API |
| Homematic | The RSSI each device reports | the "RSSI device" sensors of Homematic(IP) Local - disabled by default, enable them |

Devices are matched to Home Assistant devices by MAC address or Bluetooth address; names and rooms come from Home
Assistant. A device that only exists for a UniFi tracker counts as "not in Home Assistant". Each source is optional.

**Note:** the UniFi part reads the data of the UniFi Network integration from inside, which is not a public
interface of that integration. If a Home Assistant update changes it, the UniFi part is left out and a warning is
logged once; Bluetooth and Homematic keep working.

## Signal quality

| | good | fair | weak |
|---|---|---|---|
| WLAN (signal) | -67 dBm or better | down to -75 dBm | below |
| Bluetooth (strongest receiver) | -80 dBm or better | down to -90 dBm | below |
| Homematic (RSSI) | -80 dBm or better | down to -90 dBm | below |

A Bluetooth device is marked "heard best in another room" when a receiver in its own room hears it, but one elsewhere
hears it better - often a sign that the device or the receiver could stand better.

## Away is not always a problem

A device counts as "not reachable" when a WLAN/LAN client has not been seen for 15 minutes, or when a Bluetooth device
has sent nothing for 2 hours. Sleeping Bluetooth sensors (BTHome, Shelly BLU) advertise only every few minutes or on a
change; Home Assistant's Bluetooth history forgets them after 15 minutes while their entities stay available - so the
last report of any of their entities counts, and receiver and RSSI are kept from their last advertisement. These devices are shown as resting instead (`ruht`), not as a problem:

| `ruht` | When |
|---|---|
| `bewusst_aus` | The device or one of its entities has the label "Bewusst aus" (label id `bewusst_aus`) - e.g. a lamp behind a wall switch, a button that only sends when pressed |
| `ausgeschaltet` | One of its media players is off or in standby (a TV on the cable) |
| `schlaeft` | A battery powered WLAN or LAN device (smoke alarms, water sensors connect now and then) |

If a Home Assistant device has two network addresses (a printer once on WLAN, now on the cable), only the connected
one is shown.

## Entities

| Entity | Content |
|---|---|
| `sensor.geraetelandkarte` | Devices connected now. Attributes `knoten` (nodes: `id`, `art` gateway/switch/ap/bluetooth/homematic, `name`, `raum`, `ueber` parent, `port`, `modell`, `online`, `geraete`), `geraete` (devices: `name`, `art` wlan/lan/bluetooth/homematic, `ueber` node, `in_ha`, `device_id`, `raum`, `signal`, `qualitaet`, `band`, `kanal`, `port`, `zufriedenheit`, `netz`, `gast`, `offline`, `zuletzt`, `anderer_raum`, `empfaenger`, `ruht`, `problem`), `quellen`, `stand`. Not recorded. |
| `sensor.geraetelandkarte_schwaches_signal` | Connected devices with a weak signal; `namen`. |
| `sensor.geraetelandkarte_nicht_erreichbar` | Home Assistant devices that are not connected; `namen`. |
| `sensor.geraetelandkarte_anderer_raum` | Bluetooth devices heard best in another room; `namen`. |

The map is refreshed once a minute. Entity ids and attribute names are German and fixed, so automations do not depend
on the language of Home Assistant. Entity names are translated (English, German).

## Installation

Marketplace (formerly HACS): add `https://github.com/taschauer1/ha-device-map` as a custom repository of type
*Integration*, install *Device map*, restart Home Assistant. Manual: copy `custom_components/device_map` to
`/config/custom_components/` and restart.

Requires Home Assistant 2026.3 or later. Then *Settings > Devices & services > Add integration > Device map*.

## Development

```
uvx --python 3.14 --with homeassistant==2026.11.3 --with pytest==9.2.0 --with tzdata pytest -q tests
```

The map itself (`model.py`) has no Home Assistant imports and is tested on its own.
