<picture>
  <source media="(prefers-color-scheme: dark)" srcset="custom_components/aris/brand/dark_logo.png">
  <img alt="Aris" src="custom_components/aris/brand/logo.png" height="72">
</picture>

# Aris for Home Assistant

<!-- ha-marketplace:exclude-start -->

[![Checks](https://github.com/ArisHydronics/aris-home-assistant/actions/workflows/checks.yml/badge.svg)](https://github.com/ArisHydronics/aris-home-assistant/actions/workflows/checks.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Home Assistant 2026.12+](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-18bcf2)](https://www.home-assistant.io)

<!-- ha-marketplace:exclude-end -->

See and control an [Aris](https://ariscomfort.com) heating, cooling and hot water system in Home Assistant. Everything stays on your local network.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/dashboard-dark.png">
  <img alt="A Home Assistant dashboard with the thermostat of a room, the hot water, the mode of the house and the readings of the heat pump" src="docs/dashboard-light.png">
</picture>

> [!NOTE]
> **Coming soon.** You can read and try the code, but not install it yet. It is not in the Home Assistant Marketplace, and it needs an Aris system release with the local API at `/api/v1`, which is not out yet. The steps below are for when both are.

## What you can do with it

- Turn down the bedrooms when everybody has left, and warm them before bedtime.
- Switch the house from heating to cooling with the seasons.
- Boost the hot water when guests arrive.
- Follow what your heat pump uses in the Energy dashboard.
- Get a message when Aris reports a fault.

## What you need

- An Aris system with a release that has `/api/v1`. If yours is older, Home Assistant says it needs an update.
- Home Assistant 2026.12 or later, on the same network.

## Set it up

1. Open your Aris system in a web browser, usually at `http://aris.local`.
2. Go to **Settings** > **Works with Aris** > **API tokens** and create a token. Choose **Control**, or **Read only** if Home Assistant should not change anything. Copy it right away: it is shown only once.
3. In Home Assistant, go to **Settings** > **Marketplace** and install **Aris**.

   <!-- ha-marketplace:exclude-start -->

   [![Open your Home Assistant and show Aris in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ArisHydronics&repository=aris-home-assistant&category=integration)

   <!-- ha-marketplace:exclude-end -->

4. Go to **Settings** > **Devices & services**, choose **Add integration** and search for **Aris**. If you restarted Home Assistant after the install, your system may already be listed there as discovered.
5. Enter the token, and choose the room each device is in.

| Field | What to enter |
|---|---|
| Host | The hostname or IP address of your system, such as `aris.local`. Not needed if the system was discovered |
| Port | 80, unless somebody changed it. Not needed if the system was discovered |
| API token | The token from step 2 |

To change the address or the token later, open the menu of the Aris entry and choose **Reconfigure**. If you delete the token in Aris, Home Assistant asks for a new one within about an hour.

## What you get

Your system, each room and each piece of equipment is a device. New ones appear by themselves. One that is removed from Aris goes away within about an hour.

| Device | What it has |
|---|---|
| The system | The mode of the house, and whether there are faults |
| Room | A thermostat, temperature, humidity, CO₂, and whether its sensor is reporting |
| Hot water tank | A water heater, temperatures, how full of heat it is, when a boost ends, and whether it is heating or sanitizing |
| Heat pump | What it is doing, water and outdoor temperatures, flow, compressor speed, power, efficiency and lifetime energy |
| Room unit | What it is doing, fan speed and temperatures |
| Buffer tank | Temperatures and how full it is |
| Pump station | Whether it is reporting |

You only see readings your equipment measures. A few detailed temperatures start disabled. You can enable them on the page of the device.

### Rooms and the mode of the house

Heating and cooling are for the whole house. So the **Mode** of the system sets the direction, and a room can only be **off** or do what the house does. In **Heat and cool**, a room has a low and a high temperature. This way, nobody switches the whole house from the card of one room.

A room cannot be turned on while the house is off. Change the mode of the house first.

### Hot water

The temperature you set is the normal one. **Heating to** shows what the tank is heated to right now, which is different during a boost, a vacation or sanitizing. **Boost** heats the water more for as long as Aris boosts by default, and **Normal** ends a boost or a vacation.

### Energy dashboard

If your heat pump measures its energy, add **Electricity used** under **Settings** > **Dashboards** > **Energy** as an individual device.

## Example

Turn a bedroom off when the last person leaves:

```yaml
automation:
  - alias: "Bedroom off when nobody is home"
    triggers:
      - trigger: numeric_state
        entity_id: zone.home
        below: 1
    actions:
      - action: climate.turn_off
        target:
          entity_id: climate.bedroom
```

Get a message about a fault:

```yaml
automation:
  - alias: "Aris has a fault"
    triggers:
      - trigger: state
        entity_id: binary_sensor.aris_faults
        to: "on"
    actions:
      - action: notify.send_message
        target:
          entity_id: notify.my_phone
        data:
          message: >
            {{ state_attr('binary_sensor.aris_faults', 'faults')
               | map(attribute='message') | select | join(', ')
               or 'Open Aris to see what is wrong.' }}
```

Your entity IDs depend on the names in your house.

## How it stays up to date

Aris sends changes as they happen, at most once a second for each device. Nothing is polled. If the connection drops, everything becomes unavailable and Home Assistant tries again after a few seconds, then up to once a minute. Once an hour it connects again on purpose, to notice what was removed.

## Known limitations

- You can start a vacation for the hot water only in Aris, because it needs the time to be ready by. Home Assistant shows the vacation and can end it.
- A boost always has the default length of your system.
- The connection is not encrypted. Use it on a network you trust.

## If something does not work

| What you see | What to do |
|---|---|
| "This Aris system needs an update" | The release of your system does not have the API yet. Try again after its next update |
| "Failed to connect" | Open `http://aris.local` in a browser on the same network. If that fails too, use the IP address of the system |
| "Your Aris system does not accept this API token" | Create a new token and copy all of it |
| "The API token can only read" | Create a token with **Control**, then choose **Reconfigure** |
| A room shows a temperature, and its connectivity is **Disconnected** | No sensor in the room is reporting, so the temperature is an estimate. You can still control the room |
| A setpoint jumps back or changes | Aris keeps a distance between heating and cooling, and has limits. The card shows what it really uses |

To report a problem, open the menu of the Aris entry, choose **Download diagnostics**, and attach the file to [an issue](https://github.com/ArisHydronics/aris-home-assistant/issues). The token, the address, and the name and ID of your system are left out. The names of rooms and equipment are not.

## Remove it

1. Go to **Settings** > **Devices & services** > **Aris**, open the menu of the entry and choose **Delete**.
2. Delete the token in Aris under **Settings** > **Works with Aris** > **API tokens**.
3. Remove **Aris** from the Marketplace and restart Home Assistant.

<!-- ha-marketplace:exclude-start -->

## Contributing

Bug reports, fixes and ideas are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up and test a change. You do not need an Aris system for it.

To use Aris from your own Python program, see [`aioaris`](library/README.md), the client library in this repository. Please report a vulnerability [in private](SECURITY.md).

<!-- ha-marketplace:exclude-end -->

## License

[Apache-2.0](LICENSE). The "Aris" name and logo are trademarks of Aris Hydronics, Inc. and are not covered by it. See [NOTICE](NOTICE).
