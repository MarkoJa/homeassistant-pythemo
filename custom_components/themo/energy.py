"""Import hourly Themo energy data into Home Assistant long-term statistics.

The Themo cloud reports each device's energy use per hour. The data is
imported as external statistics (``themo:energy_<device id>``), which can be
added to the Energy dashboard as individual devices.

The cloud stamps a finished hour's energy with the END of the hour, while Home
Assistant statistics use the start. (The planned targets in the same response
are stamped with the start, see ``extra.py``.)
"""

from datetime import datetime, timedelta
import logging

from pythemo.client import ThemoClient
from pythemo.models import Device
from pythemo.utils import request

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .const import DOMAIN
from .extra import DeviceExtra

_LOGGER = logging.getLogger(__name__)

ENERGY_UPDATE_INTERVAL = timedelta(minutes=30)

# The API only accepts a start time within the past 14 days
MAX_HISTORY = timedelta(days=13)

# A finished hour without a value is retried for this long, then counted as 0 kWh
MISSING_VALUE_GRACE = timedelta(hours=6)

MEASUREMENT_DATA = "Measurement data"
ENERGY_SERIES = "Power"  # Energy per hour in MWh, despite the name

HOUR = timedelta(hours=1)

# Config entry data: ids of the devices whose statistics use hour starts.
# Versions before 0.5.3-energy stored each hour one hour late.
CONF_HOUR_START_DEVICES = "energy_hour_start_devices"

# Without "to" the API stops at the end of the current UTC day, which would
# leave the current local hour without a target for a while after midnight UTC
PLAN_AHEAD = timedelta(hours=24)


def energy_statistic_id(device: Device) -> str:
    """Return the statistic id for a device's energy."""
    return f"{DOMAIN}:energy_{device.id}"


async def _async_get_hourly_data(
    client: ThemoClient, device: Device, start: datetime, end: datetime
) -> list[dict]:
    """Fetch a device's hourly data blocks (measurements, prices, targets)."""
    return await request(
        client._client,  # noqa: SLF001
        "get",
        f"api/environments/{device.environment_id}/devices/{device.id}/data",
        params={
            "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
    )


def _hourly_energy(blocks: list[dict]) -> list[tuple[datetime, float | None]]:
    """Return (hour start, kWh) pairs from hourly data blocks.

    The time stamps of the energy series are hour ends. The cloud sometimes
    repeats a time stamp: the first point is the finished hour, the others are
    early copies of the next hour, which comes again with its own time stamp.
    """
    for block in blocks:
        names = [series["Name"] for series in block.get("TimeSeriesDefinitions", [])]
        if block.get("Name") != MEASUREMENT_DATA or ENERGY_SERIES not in names:
            continue
        index = names.index(ENERGY_SERIES)
        hours = []
        previous = None
        for point in block["TimeSeries"]:
            if point["Time"] == previous:
                continue
            previous = point["Time"]
            values = point["Values"]
            mwh = values[index] if len(values) > index else None
            hours.append(
                (
                    dt_util.utc_from_timestamp(point["Time"] / 1000) - HOUR,
                    None if mwh is None else mwh * 1000,
                )
            )
        return hours
    return []


def _add_statistics(
    hass: HomeAssistant, device: Device, statistics: list[StatisticData]
) -> None:
    """Add or overwrite hours in a device's energy statistics."""
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"Themo {device.name}",
            source=DOMAIN,
            statistic_id=energy_statistic_id(device),
            unit_class=EnergyConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ),
        statistics,
    )


def _shifted_statistics(
    rows: list[tuple[datetime, float, float]],
) -> list[StatisticData]:
    """Move (start, state, sum) rows one hour back.

    Rows can be overwritten but not removed, so an old row that no other row
    moves onto (the last one, or one before a gap) becomes an empty hour.
    """
    starts = {start for start, _, _ in rows}
    statistics = []
    for start, state, total in rows:
        statistics.append(StatisticData(start=start - HOUR, state=state, sum=total))
        if start + HOUR not in starts:
            statistics.append(StatisticData(start=start, state=0.0, sum=total))
    return statistics


async def _async_shift_history(
    hass: HomeAssistant, entry: ConfigEntry, device: Device
) -> StatisticData | None:
    """Move the hours stored by versions before 0.5.3-energy, once per device.

    Return the new last hour if anything was moved: the recorder writes it in
    the background, so it can't be read back right away.
    """
    done = entry.data.get(CONF_HOUR_START_DEVICES, [])
    if device.id in done:
        return None
    statistic_id = energy_statistic_id(device)
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {statistic_id},
        "hour",
        None,
        {"state", "sum"},
    )
    rows = [
        (
            dt_util.utc_from_timestamp(row["start"]),
            row.get("state") or 0.0,
            row.get("sum") or 0.0,
        )
        for row in result.get(statistic_id, [])
    ]
    moved = _shifted_statistics(rows)
    if moved:
        _LOGGER.info("Moving %s hours of energy for %s", len(rows), device.name)
        _add_statistics(hass, device, moved)
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_HOUR_START_DEVICES: [*done, device.id]},
    )
    return moved[-1] if moved else None


async def _async_last_hour(hass: HomeAssistant, device: Device) -> StatisticData | None:
    """Return the last stored hour of a device."""
    statistic_id = energy_statistic_id(device)
    result = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, statistic_id, True, {"state", "sum"}
    )
    if not result:
        return None
    row = result[statistic_id][0]
    return StatisticData(
        start=dt_util.utc_from_timestamp(row["start"]),
        state=row["state"] or 0.0,
        sum=row["sum"] or 0.0,
    )


async def async_import_energy(
    hass: HomeAssistant,
    entry: ConfigEntry,
    client: ThemoClient,
    devices: list[Device],
    extras: dict[str, DeviceExtra],
) -> None:
    """Import finished hours that are not yet in the statistics.

    The last stored hour is read again, in case the cloud has updated it. The
    same call also refreshes each device's planned hourly targets, so it is
    made for every device even when no new hour has finished.
    """
    now = dt_util.utcnow()
    this_hour = now.replace(minute=0, second=0, microsecond=0)
    oldest = this_hour - MAX_HISTORY
    for device in devices:
        last = await _async_shift_history(hass, entry, device)
        if last is None:
            last = await _async_last_hour(hass, device)
        last_start = None
        last_kwh = 0.0
        total = 0.0
        start = oldest
        if last:
            last_start = last["start"]
            total = last["sum"]
            if last_start >= oldest:
                start = last_start
                last_kwh = last["state"]
                total -= last_kwh
        blocks = await _async_get_hourly_data(
            client, device, min(start, this_hour), this_hour + PLAN_AHEAD
        )
        extras[device.id].update_plan(blocks)

        statistics = []
        for hour, kwh in _hourly_energy(blocks):
            if hour < start:
                continue
            if hour + HOUR > now:
                break
            if kwh is None:
                if hour == last_start:
                    kwh = last_kwh
                elif hour + MISSING_VALUE_GRACE > now:
                    break
                else:
                    kwh = 0.0
            total += kwh
            if hour == last_start and kwh == last_kwh:
                continue
            statistics.append(StatisticData(start=hour, state=kwh, sum=total))

        if not statistics:
            continue
        _LOGGER.debug(
            "Importing %s hours of energy for %s", len(statistics), device.name
        )
        _add_statistics(hass, device, statistics)


async def async_get_daily_energy(
    hass: HomeAssistant, devices: list[Device]
) -> dict[str, tuple[float, float]]:
    """Return (today, yesterday) kWh per device id from the imported statistics.

    Days are local days. Today only covers the hours imported so far.
    """
    today_start = dt_util.start_of_local_day()
    yesterday_start = dt_util.start_of_local_day(
        dt_util.now().date() - timedelta(days=1)
    )
    statistic_ids = {energy_statistic_id(device): device.id for device in devices}
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        yesterday_start,
        None,
        set(statistic_ids),
        "hour",
        None,
        {"change"},
    )
    daily = {device.id: (0.0, 0.0) for device in devices}
    for statistic_id, device_id in statistic_ids.items():
        today = yesterday = 0.0
        for row in rows.get(statistic_id, []):
            change = row.get("change") or 0.0
            if row["start"] >= today_start.timestamp():
                today += change
            else:
                yesterday += change
        daily[device_id] = (round(today, 3), round(yesterday, 3))
    return daily
