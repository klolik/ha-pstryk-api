"""Entity for Pstryk API"""

from dataclasses import dataclass
from functools import partial
from datetime import datetime, timedelta
import logging
import dateutil.tz
import requests

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.const import (
    CONF_NAME,
    CONF_TOKEN,
)
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DEFAULT_URL, METRICS, PRICING


_LOGGER = logging.getLogger(__name__)


class PstrykPricingDataUpdateCoordinator(DataUpdateCoordinator):
    """Pstryk Pricing API polling coordinator"""
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        _LOGGER.debug("initializing coordinator: %s", entry)
        super().__init__(
            hass,
            _LOGGER,
            name=entry.title,
            #TODO# pricing never really changes, it's announced once a day, but want to get data ASAP when it does
            update_interval=timedelta(seconds=7200)
        )
        self.entry = entry
        self.url = DEFAULT_URL
        self.name = entry.data[CONF_NAME]
        self.token = entry.data[CONF_TOKEN]
        self.data = None
        self._raw_data = None

    @staticmethod
    def parse_data(data, now):
        """Parse out API data into internal structure"""
        today_local = now.replace(hour=0, minute=0, second=0).astimezone(dateutil.tz.tzlocal())
        tomorrow_local = today_local + timedelta(days=1)

        #TODO# Calculate live to avoid caching issues
        data["_today"] = {}
        data["_tomorrow"] = {}

        for frame in data["frames"]:
            frame.update(frame[METRICS][PRICING])
            start = datetime.fromisoformat(frame["start"]).astimezone(dateutil.tz.tzlocal())
            if start.day == today_local.day:
                data["_today"][start.hour] = frame["full_price"]
            if start.day == tomorrow_local.day:
                # filter out unknown prices for tomorrow
                if frame["is_cheap"] is not None and frame["is_expensive"] is not None:
                    data["_tomorrow"][start.hour] = frame["full_price"]

        data["_today_min"] = min(data["_today"].values())
        data["_today_max"] = max(data["_today"].values())

        tomorrow_prices = data["_tomorrow"].values()
        data["_tomorrow_available"] = len(tomorrow_prices) > 0
        data["_tomorrow_min"] = min(tomorrow_prices) if tomorrow_prices else None
        data["_tomorrow_max"] = max(tomorrow_prices) if tomorrow_prices else None

        return data


    async def _async_update_data(self):
        try:
            #TODO# call the update more often to pick on the next-day pricing early,
            #TODO# but add logic to skip unnecessary API calls (retry around noon)
            _LOGGER.debug("calling %s", self.url)
            headers = {"Authorization": self.token, "Accept": "application/json"}
            now = datetime.now()
            today = now.replace(hour=0, minute=0, second=0).astimezone(dateutil.tz.tzutc())
            params = {
                "metrics": "pricing",
                "resolution": "hour",
                "window_start": today.isoformat(),
                "window_end": (today + timedelta(days=2)).isoformat(),
            }
            response = await self.hass.async_add_executor_job(
                partial(requests.get, f"{self.url}/integrations/meter-data/unified-metrics", params=params, headers=headers)
            )
            response.raise_for_status()
            self._raw_data = response.json()
            _LOGGER.debug("response: %s", response.text)
            self.data = self.parse_data(self._raw_data, now)
            #TODO# self.last_successful = True
            #TODO# self.last_success = now()

            return self.data
        except requests.exceptions.RequestException as ex:
            #raise UpdateFailed(f"Error communicating with API: {ex}") from ex
            #TODO# self.last_successful = False
            #TODO# self.last_error = now()
            # Retain previous data across API (500) failures for as much as possible
            LOGGER.info(f"Error communicating with API: {ex}")
            return self.data


@dataclass
class PstrykApiData:
    """HA entry class to hold structured data"""
    coordinator: PstrykPricingDataUpdateCoordinator
    device: DeviceInfo
