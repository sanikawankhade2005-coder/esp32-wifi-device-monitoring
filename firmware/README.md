# ESP32 Sniffer Firmware

This firmware is based on the ETS-PoliTO ESP32 Sniffer project and uses the legacy ESP-IDF build system. The upstream documentation specifies testing with ESP-WROOM-32 and ESP-IDF v3.2.

It is designed to capture Wi-Fi probe-request management frames and periodically transfer collected information to a server using MQTT. Captured fields described by the upstream project include device MAC, requested SSID, timestamp, RSSI, sequence number and HT capabilities.

## Build and flash

Follow the official ESP-IDF v3.2 setup instructions and the original project documentation before building. Connect the ESP32 over serial, configure project settings with `make menuconfig`, then use:

```bash
make all
make flash
make monitor
```

Configure the device ID, Wi-Fi credentials, MQTT broker details and channel through the firmware configuration menu. Do not commit real credentials.

## Authorization

Only capture traffic on networks and devices where you have permission. Probe-request metadata and device identifiers may be personal data; handle them accordingly.

## Upstream

Original project: https://github.com/ETS-PoliTO/esp32-sniffer
See the repository-level `UPSTREAM_NOTICES.md` and retained license files for attribution and redistribution requirements.
