# `homeassistant-pythemo` - Themo Integration for Home Assistant

`homeassistant-pythemo` is an integration for Home Assistant that provides control and monitoring of your Themo devices via Home Assistant.

This is a fork of [JonneDatanen/homeassistant-pythemo](https://github.com/JonneDatanen/homeassistant-pythemo) that has diverged from it (energy statistics, scheduled target temperature, environment-wide polling, diagnostics). Releases use the `-energy` version suffix. Report issues for this fork [here](https://github.com/MarkoJa/homeassistant-pythemo/issues), not upstream.

## Installation

To install `homeassistant-pythemo`, use HACS (Home Assistant Community Store):

1. Open HACS in your Home Assistant instance.
2. Navigate to the "Integrations" tab.
3. Click on the three dots in the top right corner and select "Custom repositories".
4. In the "Repository" field, enter `https://github.com/MarkoJa/homeassistant-pythemo`.
5. In the "Category" dropdown, select "Integration".
6. Click "Add" to add the repository.
7. Now, search for "themo" in the "Integrations" tab and install it.

## Configuration

To set up the Themo integration, follow these steps:

1. Go to the Home Assistant UI.
2. Navigate to `Configuration` > `Devices & Services`.
3. Click on `Add Integration` and search for `Themo`.
4. Follow the on-screen instructions to enter your Themo account credentials.

## Features

1. **Climate Entity**: Adjust and monitor the temperature settings of your Themo thermostat.
2. **Light Entity**: Control the light on your Themo device.
3. **Power Entity**: Estimated power of the Themo device. The power is calculated as the device power status (1/0) multiplied by the configure maximum power of the device. Note that the power measurements can be very inaccurate due to really inaccurate power status.
4. **Floor Temperature Entity**: Monitor the floor temperature with the Themo device.
5. **Air Temperature Entity**: Monitor the air temperature with the Themo device.
6. **Energy statistics**: Hourly energy use reported by the Themo cloud is imported into Home Assistant's long-term statistics as `themo:energy_<device id>` (kWh), named "Themo <device name>". Add them to the Energy dashboard under *Individual devices*. The first run imports the past 13 days (the API only serves 14 days); after that new hours are imported every 30 minutes. An hour appears once it has ended and the cloud has reported it. The cloud stamps energy with the end of the hour; the statistics use the start, as Home Assistant expects. Versions before 0.5.3-energy stored every hour one hour late: the first run after the update moves the existing history back by an hour, once. The cloud sometimes repeats an hour; versions before 0.5.4-energy could then count energy twice. These are statistics, not entities, so they don't show up as sensors.
7. **Energy today Entity**: Today's energy (kWh, local day) summed from the imported hours, with yesterday's total in the `last_period` attribute. It lags behind by up to an hour or so, because an hour only counts once it has ended and the cloud has reported it.
8. **Target temperature Entity**: The temperature the thermostat currently heats to: on a schedule the cloud's planned target for the current hour (`MinTemperature` from the hourly data, refreshed with the energy import every 30 minutes), in manual mode the manual temperature, unknown when off. Attributes `source` (`schedule`/`manual`/`off`), `schedule`, `max_temperature` (the cloud's `MaxTemperature` for the hour), `next_change` and `next_temperature` (the next planned target change). The climate entity also has a `scheduled_temperature` attribute while following a schedule. The API recomputes past hours from the current schedule, so only current and future hours are used.
9. **Presets** are the device's heating (`MinTemperature`) schedules, and the active preset is the schedule the device reports as active (`ActiveScheduleId`). Upper-limit (`MaxTemperature`) schedules are not offered as presets.
10. **Diagnostic entities**: *Heater power* (the power configured in the Themo app, kW; the cloud's energy figures are on-time × this), *Child lock* (`off`/`on`/`hard_lock`/`timer_boost`) and *Last update* (when the thermostat last sent data; attribute `connected`).
11. **Availability**: a thermostat's entities become unavailable while the cloud reports it disconnected.

### API calls

Every 2 minutes two calls per Themo environment (all devices with their state, and all schedules), whatever the number of thermostats. Every 30 minutes one hourly-data call per device (energy import and planned targets).

## Known Issues

- **Note: This integration is currently tested on only one device, and there is no guarantee that it will work properly on other devices.**
- Power entity exhibits serious inaccuracies until the API starts serving correct values.

## Contributions

For issues, contributions, or feature requests related to this fork, please use [its issue tracker](https://github.com/MarkoJa/homeassistant-pythemo/issues). For cloud connection implementation details, check out the [pythemo](https://github.com/JonneDatanen/pythemo) package or [Themo API Documentation](https://connect.themo.io/swagger/index.html).

## License

This project is licensed under the MIT License. See the `LICENSE` file in the GitHub repository for more details.

## Additional Resources

- [Themo API Documentation](https://connect.themo.io/swagger/index.html)
- [pythemo](https://github.com/JonneDatanen/pythemo)