# WLED Energy Gauge

A Home Assistant integration that turns a **WLED** LED strip into a gauge of your home's energy balance:

- **Red**: you are importing from the grid. **Green**: you are exporting. The bar reaches 100 % at your contracted power.
- **Blue** (optional): battery %. If you set a battery sensor, the strip is split in two and both bars grow from the centre: grid upwards, battery downwards.
- All LEDs stay lit in a dim **background colour** so you can see the scale.
- Optional **schedule** to turn the strip off at night.

You don't need to configure anything in WLED: the integration creates the segments and sets the effect, colours and strip direction. It also turns off WLED's colour gamma correction and applies its own, so the background colour is the exact LED level (0 = off, 1 = dimmest). And it saves a boot preset (slot 250), so after a power cut the strip shows only the background instead of WLED's default colour until Home Assistant reconnects. It doesn't create any entities either, so it adds nothing to your Home Assistant history.

## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=bernatalbet&repository=wled-energy-gauge&category=integration)

1. Click the button above. Home Assistant opens *Settings → Marketplace* and offers to add this repository as a **custom repository** (you may be asked to connect your GitHub account first).
2. Install "WLED Energy Gauge" and **restart Home Assistant**.
3. If the WLED is on the same network, it shows up as **Discovered** in *Settings → Devices & services*. If it doesn't, click *Add integration* → "WLED Energy Gauge" and enter its hostname (e.g. `energy-gauge.local`) or IP.
4. Pick the grid power sensor, your contracted power and, if you have one, the battery sensor.

To change anything later, open the integration and click **Configure**.

New versions show up in *Settings → Updates*, like any other update.

<details>
<summary>Home Assistant older than 2026.11 (HACS)</summary>

1. In HACS: ⋮ menu → **Custom repositories** → paste `https://github.com/bernatalbet/wled-energy-gauge`, type **Integration**.
2. Search for "WLED Energy Gauge", download it and **restart Home Assistant**.
3. Continue with step 3 above.

</details>

## Preparing the WLED

Don't use Home Assistant's built-in **WLED** integration on the same strip: both would send commands to it and fight over what it shows. Home Assistant's WLED integration still discovers the strip on its own, so in *Settings → Devices & services* click **Ignore** on its "Discovered" card. The WLED Energy Gauge card is the one to set up.

The only thing you need to set is the number of LEDs in *Config → LED Preferences*. WLED's current limiter is enabled by default at about 850 mA, which is fine for a USB charger.

No static IP is needed: if your router gives the WLED a new IP, Home Assistant finds it again via mDNS and updates the address.

## Sensors

| Your setup | What to choose |
|---|---|
| One signed grid sensor (positive = importing) | Just the grid power sensor |
| One signed grid sensor with the opposite sign | The grid power sensor + **Invert sign** |
| Two positive sensors (import and export) | Import as the grid power sensor + export as the **Export sensor** |

The two-sensor option is for meters that know the direction but report import and export as separate positive values, as many P1/DSMR smart meters do.

A single current clamp that doesn't measure direction isn't supported. Current alone can't tell importing from exporting, so the strip would always show importing. Use a meter that also measures the voltage, such as your inverter's smart meter or a Shelly EM.

Sensors in W or kW are both accepted.

## Updates

The strip is updated only when what it shows changes. **Minimum time between updates** (under *Appearance*, 5 s by default) limits how often that happens: a change is sent at once, and any changes during that time are sent together when it ends, using the latest values.

WLED confirms every update. If one fails, the integration retries it after 5, 10 and 20 seconds, then every 30 seconds. It also re-sends the full state every 5 minutes, in case the WLED restarted or was changed from its app.
