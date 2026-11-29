"""Device data that pythemo doesn't keep, and environment-wide polling.

Polling: one call returns every device of an environment with its state and
another every schedule, so a poll is two calls per environment instead of two
per device (pythemo's ``Device.update_state``).

Schedules: a device can have a heating (``MinTemperature``) and an upper-limit
(``MaxTemperature``) schedule active at the same time. pythemo keeps the last
active schedule whatever its parameter and offers every schedule as a preset.
Here presets are the heating schedules only, and the active preset is the
device's ``ActiveScheduleId``.

Plan: the hourly data endpoint, already called for the energy import, also
returns the cloud's ``MinTemperature`` (the heating target) and
``MaxTemperature`` per hour, including the coming hours. That's the current
target while the device follows its schedule. Past hours are recomputed from
the current schedule, so they are not a history of what the target was.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from pythemo.client import ThemoClient
from pythemo.models import Device
from pythemo.utils import request

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

MIN_TEMPERATURE = "MinTemperature"
MAX_TEMPERATURE = "MaxTemperature"
ADDITIONAL_DATA = "Additional data"

LOCK_STATES = {0: "off", 1: "on", 2: "hard_lock", 3: "timer_boost"}


@dataclass
class DeviceExtra:
    """State of one device beyond what pythemo keeps."""

    connected: bool | None = None
    last_seen: datetime | None = None
    lock: int | None = None
    # hour start (UTC) -> (MinTemperature, MaxTemperature)
    plan: dict[datetime, tuple[float | None, float | None]] = field(
        default_factory=dict
    )

    def _planned(self, when: datetime) -> tuple[float | None, float | None]:
        hour = dt_util.as_utc(when).replace(minute=0, second=0, microsecond=0)
        return self.plan.get(hour, (None, None))

    @property
    def target_temperature(self) -> float | None:
        """Return the planned heating target for the current hour."""
        return self._planned(dt_util.utcnow())[0]

    @property
    def max_temperature(self) -> float | None:
        """Return the planned upper temperature for the current hour."""
        return self._planned(dt_util.utcnow())[1]

    @property
    def next_change(self) -> tuple[datetime, float] | None:
        """Return (hour start, target) of the next planned target change."""
        now = dt_util.utcnow()
        current = self.target_temperature
        if current is None:
            return None
        for hour in sorted(h for h in self.plan if h > now):
            target = self.plan[hour][0]
            if target is not None and target != current:
                return hour, target
        return None

    def update_plan(self, blocks: list[dict[str, Any]]) -> None:
        """Store the hourly targets from an hourly data response."""
        for block in blocks:
            if block.get("Name") != ADDITIONAL_DATA:
                continue
            names = [s["Name"] for s in block.get("TimeSeriesDefinitions", [])]
            for point in block.get("TimeSeries", []):
                values = dict(zip(names, point.get("Values", [])))
                hour = dt_util.utc_from_timestamp(point["Time"] / 1000)
                self.plan[hour] = (
                    values.get(MIN_TEMPERATURE),
                    values.get(MAX_TEMPERATURE),
                )
        # Keep the current hour and later
        oldest = dt_util.utcnow() - timedelta(hours=1)
        for hour in [h for h in self.plan if h < oldest]:
            del self.plan[hour]


async def async_update_devices(
    client: ThemoClient, devices: list[Device], extras: dict[str, DeviceExtra]
) -> None:
    """Update every device's state and schedules, two calls per environment."""
    environments: dict[str, list[Device]] = {}
    for device in devices:
        environments.setdefault(device.environment_id, []).append(device)

    for environment_id, env_devices in environments.items():
        base = f"api/environments/{environment_id}"
        data = await request(
            client._client,  # noqa: SLF001
            "get",
            f"{base}/devices",
            params={"state": True},
        )
        schedules = await request(
            client._client,  # noqa: SLF001
            "get",
            f"{base}/schedules",
        )
        by_id = {str(item["Id"]): item for item in data}
        schedules_by_device: dict[str, list[dict[str, Any]]] = {}
        for schedule in schedules:
            schedules_by_device.setdefault(str(schedule.get("DeviceId")), []).append(
                schedule
            )

        for device in env_devices:
            extra = extras[device.id]
            item = by_id.get(device.id)
            if item is None:
                _LOGGER.warning("Device %s missing from the device list", device.name)
                extra.connected = False
                continue
            device.update_attributes(item)
            state = item.get("State") or {}
            extra.connected = state.get("CS")
            extra.last_seen = (
                dt_util.parse_datetime(state["Time"]) if state.get("Time") else None
            )
            extra.lock = state.get("Lock")

            # Older API responses may lack Parameter; treat those as heating
            heating = [
                s
                for s in schedules_by_device.get(device.id, [])
                if s.get("Parameter", MIN_TEMPERATURE) == MIN_TEMPERATURE
            ]
            device.available_schedules = [s["Name"] for s in heating]
            active_id = item.get("ActiveScheduleId")
            active = next((s for s in heating if s["Id"] == active_id), None)
            if active is None:
                active = next((s for s in heating if s.get("Active")), None)
            device.active_schedule = active["Name"] if active else None
