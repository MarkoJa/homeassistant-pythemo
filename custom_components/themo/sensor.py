"""Module containing the sensor entities for the Themo integration."""

from datetime import datetime
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .extra import LOCK_STATES
from .helpers import ThemoAvailabilityMixin, ThemoExtraMixin, async_setup_device

_LOGGER = logging.getLogger(__name__)

POWER_SENSOR_DESCRIPTION = SensorEntityDescription(
    key="power",
    name="Power",
    native_unit_of_measurement=UnitOfPower.KILO_WATT,
    state_class=SensorStateClass.MEASUREMENT,
    device_class=SensorDeviceClass.POWER,
)

ENERGY_TODAY_SENSOR_DESCRIPTION = SensorEntityDescription(
    key="energy_today",
    name="Energy today",
    native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    device_class=SensorDeviceClass.ENERGY,
    suggested_display_precision=2,
)

TEMPERATURE_SENSOR_DESCRIPTION = SensorEntityDescription(
    key="temperature",
    name="Temperature",
    native_unit_of_measurement="°C",
    state_class=SensorStateClass.MEASUREMENT,
    device_class=SensorDeviceClass.TEMPERATURE,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Themo sensor platform from a config entry."""
    await async_setup_device(
        hass,
        entry,
        async_add_entities,
        [
            ThemoPowerSensor,
            ThemoEnergyTodaySensor,
            ThemoFloorTemperatureSensor,
            ThemoRoomTemperatureSensor,
            ThemoTargetTemperatureSensor,
            ThemoHeaterPowerSensor,
            ThemoChildLockSensor,
            ThemoLastUpdateSensor,
        ],
    )


class ThemoPowerSensor(ThemoAvailabilityMixin, CoordinatorEntity, SensorEntity):
    """Representation of a Themo Power Sensor."""

    entity_description: SensorEntityDescription = POWER_SENSOR_DESCRIPTION

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the power sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} {POWER_SENSOR_DESCRIPTION.name}"
        self._attr_unique_id = f"{device.device_id}_{POWER_SENSOR_DESCRIPTION.key}"
        self._attr_device_info = device_info

    @property
    def state(self) -> float:
        """Return the state of the sensor."""
        return self._device.power * self._device.max_power * 1e3


class ThemoEnergyTodaySensor(CoordinatorEntity, SensorEntity):
    """Today's energy from the imported hourly statistics.

    Hours appear once the Themo cloud has reported them, so the value lags
    behind by about an hour. Yesterday's total is the last_period attribute,
    like a utility meter's.
    """

    entity_description: SensorEntityDescription = ENERGY_TODAY_SENSOR_DESCRIPTION

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the energy sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} {ENERGY_TODAY_SENSOR_DESCRIPTION.name}"
        self._attr_unique_id = (
            f"{device.device_id}_{ENERGY_TODAY_SENSOR_DESCRIPTION.key}"
        )
        self._attr_device_info = device_info

    @property
    def _daily(self) -> tuple[float, float] | None:
        return self.hass.data[DOMAIN].get("daily_energy", {}).get(self._device.id)

    @property
    def native_value(self) -> float | None:
        """Return today's energy."""
        return daily[0] if (daily := self._daily) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return yesterday's energy."""
        return {"last_period": daily[1]} if (daily := self._daily) else None


class ThemoFloorTemperatureSensor(
    ThemoAvailabilityMixin, CoordinatorEntity, SensorEntity
):
    """Representation of a Themo Floor Temperature Sensor."""

    entity_description: SensorEntityDescription = TEMPERATURE_SENSOR_DESCRIPTION

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the floor temperature sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} floor temperature"
        self._attr_unique_id = (
            f"{device.device_id}_floor_{TEMPERATURE_SENSOR_DESCRIPTION.key}"
        )
        self._attr_device_info = device_info

    @property
    def state(self) -> float:
        """Return the state of the sensor."""
        return self._device.floor_temperature


class ThemoRoomTemperatureSensor(
    ThemoAvailabilityMixin, CoordinatorEntity, SensorEntity
):
    """Representation of a Themo Room Temperature Sensor."""

    entity_description: SensorEntityDescription = TEMPERATURE_SENSOR_DESCRIPTION

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the room temperature sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} room temperature"
        self._attr_unique_id = (
            f"{device.device_id}_room_{TEMPERATURE_SENSOR_DESCRIPTION.key}"
        )
        self._attr_device_info = device_info

    @property
    def state(self) -> float:
        """Return the state of the sensor."""
        return self._device.room_temperature


class ThemoTargetTemperatureSensor(
    ThemoAvailabilityMixin, CoordinatorEntity, SensorEntity
):
    """The temperature the thermostat currently heats to.

    On a schedule (mode SLS) it's the cloud's planned target for the current
    hour (MinTemperature of the hourly data, refreshed with the energy import
    every 30 minutes), in manual mode the manual temperature, and when off
    unknown. The climate entity only shows a target in manual mode.
    """

    entity_description: SensorEntityDescription = TEMPERATURE_SENSOR_DESCRIPTION

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the target temperature sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} target temperature"
        self._attr_unique_id = (
            f"{device.device_id}_target_{TEMPERATURE_SENSOR_DESCRIPTION.key}"
        )
        self._attr_device_info = device_info

    @property
    def native_value(self) -> float | None:
        """Return the current target temperature."""
        if self._device.mode == "Manual":
            return self._device.manual_temperature
        if self._device.mode == "SLS" and (extra := self._extra):
            return extra.target_temperature
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the target's source, the schedule and the next change."""
        extra = self._extra
        on_schedule = self._device.mode == "SLS"
        change = extra.next_change if extra and on_schedule else None
        return {
            "source": {"Manual": "manual", "SLS": "schedule"}.get(
                self._device.mode, "off"
            ),
            "schedule": self._device.active_schedule,
            "max_temperature": extra.max_temperature if extra else None,
            "next_change": (
                dt_util.as_local(change[0]).isoformat() if change else None
            ),
            "next_temperature": change[1] if change else None,
        }


class ThemoHeaterPowerSensor(ThemoAvailabilityMixin, CoordinatorEntity, SensorEntity):
    """The heater power configured in the Themo app.

    The cloud's energy figures are relay on-time multiplied by this value, so
    a wrong setting makes them wrong too.
    """

    entity_description = SensorEntityDescription(
        key="heater_power",
        name="Heater power",
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        device_class=SensorDeviceClass.POWER,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=3,
    )

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the heater power sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} heater power"
        self._attr_unique_id = f"{device.device_id}_heater_power"
        self._attr_device_info = device_info

    @property
    def native_value(self) -> float | None:
        """Return the configured power in kW (the API gives MW)."""
        mp = self._device.max_power
        return None if mp is None else round(mp * 1e3, 3)


class ThemoChildLockSensor(ThemoAvailabilityMixin, CoordinatorEntity, SensorEntity):
    """The thermostat's child lock state."""

    entity_description = SensorEntityDescription(
        key="child_lock",
        name="Child lock",
        device_class=SensorDeviceClass.ENUM,
        options=list(LOCK_STATES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the child lock sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} child lock"
        self._attr_unique_id = f"{device.device_id}_child_lock"
        self._attr_device_info = device_info

    @property
    def native_value(self) -> str | None:
        """Return off, on, hard_lock or timer_boost."""
        extra = self._extra
        return LOCK_STATES.get(extra.lock) if extra else None


class ThemoLastUpdateSensor(ThemoExtraMixin, CoordinatorEntity, SensorEntity):
    """When the thermostat last sent data to the cloud.

    Stays available while the device is disconnected, to show since when.
    """

    entity_description = SensorEntityDescription(
        key="last_update",
        name="Last update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    def __init__(
        self, device: Any, coordinator: DataUpdateCoordinator, device_info: DeviceInfo
    ) -> None:
        """Initialize the last update sensor."""
        super().__init__(coordinator)
        self._device = device
        self._attr_name = f"{device.name} last update"
        self._attr_unique_id = f"{device.device_id}_last_update"
        self._attr_device_info = device_info

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the latest data point."""
        extra = self._extra
        return extra.last_seen if extra else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the cloud's connection state."""
        extra = self._extra
        return {"connected": extra.connected if extra else None}
