# Quectel EC25 Cellular Modem for Home Assistant

Native SMS `notify` entities + modem sensors for a Quectel EC25-AF (or
similar AT-command modem) on a serial port. The point: **out-of-band
critical alerts** that still go out when your LAN or internet connection
is down, because the modem talks straight to the carrier.

## What you get

One **Cellular Modem** device with:

- `notify.cellular_modem_sms_<last4>` — one notify entity per configured
  recipient; title + message, long messages split into multiple SMS
- `sensor.cellular_modem_signal_strength` (dBm) and `..._signal` (%)
- `sensor.cellular_modem_carrier`
- `sensor.cellular_modem_unread_messages`
- `sensor.cellular_modem_registration`, `..._stored_messages` (diagnostic)
- `binary_sensor.cellular_modem_registered_on_network`, `..._sim_ready`
- Services: `quectel_ec25.send_sms` (any number), `.mark_read`,
  `.delete_all_messages`
- Event `quectel_ec25_sms_received` (`index`) when an SMS arrives

## How it works

A single background thread owns the serial port. Polls, SMS sends, and
unsolicited `+CMTI` incoming-SMS indications are serialized through a job
queue so AT exchanges never interleave. If the modem is unplugged or
wedged, the daemon reopens the port with backoff and entities report
unavailable until it answers — setup never fails just because the modem
isn't there yet.

AT commands used: `AT+CSQ` (signal), `AT+COPS?` (carrier),
`AT+CEREG?`/`AT+CREG?` (registration), `AT+CPIN?` (SIM),
`AT+CPMS?` (storage), `AT+CMGF=1` + `AT+CMGS` (send, text mode),
`AT+CNMI=2,1,0,0,0` (incoming indications).

Unread count: listing `AT+CMGL="REC UNREAD"` marks messages read as a
side effect, so it runs once at startup to seed the count; after that
`+CMTI` indications increment it and `mark_read` resets it.

Messages are sanitized to the GSM alphabet (accents transliterated,
emoji → `?`) rather than failing an alert. No UCS2/PDU mode.

## Hardware notes

- EC25-AF is the North America variant. You need a SIM with an SMS-capable
  plan (a cheap IoT/M2M or prepaid SIM is fine; no data plan required for
  SMS), an LTE antenna, and decent power — USB modems brown out on weak
  ports during transmit.
- On Linux the EC25 enumerates as several `ttyUSB` ports: typically
  `ttyUSB0` diagnostics, `ttyUSB1` GPS, **`ttyUSB2` AT commands**,
  `ttyUSB3` PPP. Prefer a stable `/dev/serial/by-id/...` path in the
  config flow so reboots don't renumber you.
- The HA user needs serial access (usually the `dialout` group).
- **ModemManager will fight you for the port.** Either uninstall/disable
  it, or mark the device ignored
  (`ID_MM_DEVICE_IGNORE=1` udev rule). A port that "sometimes works" is
  usually ModemManager probing it.
- Some carriers require IMS/VoLTE provisioning before SMS works on LTE
  modules (`AT+QCFG="ims",1` on Quectel). If sends fail with
  `+CMS ERROR: 350` or similar while registration looks fine, that's the
  first thing to check with the carrier/SIM.

## Install

HACS custom repository, or copy `custom_components/quectel_ec25` into
your HA config. Then Settings → Devices & Services → Add Integration →
**Quectel EC25 Cellular Modem**: serial port, baud rate (115200),
comma-separated recipient numbers, poll interval. Uncheck "test
connection" to add it before the hardware arrives.

Example automation:

```yaml
automation:
  - alias: Leak alert over SMS
    trigger:
      - platform: state
        entity_id: binary_sensor.basement_leak
        to: "on"
    action:
      - action: notify.send_message
        target:
          entity_id: notify.cellular_modem_sms_1234
        data:
          title: "CRITICAL"
          message: "Water leak detected in the basement"
```

Pair it with a "internet down" trigger (e.g. a ping binary sensor) if you
only want SMS when the normal notify path is dead, or just always send
the critical ones by SMS too. That redundancy is the whole point.

## Status

Scaffolded 2026-12-27. Protocol parsing and the daemon are unit-tested
against a scripted fake serial port (`tests/`); **not yet tested against
real EC25 hardware**. Roadmap: read incoming SMS bodies (sender/text in
the event), delivery reports (`AT+CNMI` ds), GPS from `ttyUSB1`,
signal history attributes (RSRP/RSRQ via `AT+QENG="servingcell"`).
