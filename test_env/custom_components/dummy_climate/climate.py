import logging
from typing import Any, List
import voluptuous as vol

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
    HVACAction,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    CONF_NAME,
    CONF_UNIQUE_ID,
    PRECISION_TENTHS,
    STATE_UNKNOWN,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

_LOGGER = logging.getLogger(__name__)

PLATFORM_SCHEMA = cv.PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_NAME): cv.string,
        vol.Optional(CONF_UNIQUE_ID): cv.string,
        vol.Optional("hvac_modes", default=["off", "heat", "cool"]): vol.All(
            cv.ensure_list, [cv.string]
        ),
        vol.Optional("fan_modes", default=[]): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("min_temp", default=10.0): vol.Coerce(float),
        vol.Optional("max_temp", default=35.0): vol.Coerce(float),
        vol.Optional("target_sensor"): cv.entity_id,
    }
)


async def async_setup_platform(
    hass: HomeAssistant, config: dict, async_add_entities, discovery_info=None
):
    """Set up the dummy climate platform."""
    async_add_entities([DummyClimate(hass, config)])


class DummyClimate(ClimateEntity):
    """Dummy Climate Entity for testing."""

    def __init__(self, hass: HomeAssistant, config: dict) -> None:
        """Initialize the dummy climate."""
        self.hass = hass
        self._name = config.get(CONF_NAME)
        self._unique_id = config.get(CONF_UNIQUE_ID)
        self._min_temp = config.get("min_temp")
        self._max_temp = config.get("max_temp")
        self._target_sensor = config.get("target_sensor")

        # Map hvac_modes list of strings to HVACMode enum
        raw_hvac_modes = config.get("hvac_modes")
        self._hvac_modes = [
            HVACMode(m) for m in raw_hvac_modes if m in [e.value for e in HVACMode]
        ]

        self._fan_modes = config.get("fan_modes")

        # State variables
        self._hvac_mode = HVACMode.OFF
        self._target_temperature = 21.0
        self._fan_mode = self._fan_modes[0] if self._fan_modes else None

    @property
    def name(self) -> str:
        return self._name

    @property
    def unique_id(self) -> str | None:
        return self._unique_id

    @property
    def temperature_unit(self) -> str:
        return self.hass.config.units.temperature_unit

    @property
    def precision(self) -> float:
        return PRECISION_TENTHS

    @property
    def min_temp(self) -> float:
        return self._min_temp

    @property
    def max_temp(self) -> float:
        return self._max_temp

    @property
    def hvac_mode(self) -> HVACMode:
        return self._hvac_mode

    @property
    def hvac_modes(self) -> List[HVACMode]:
        return self._hvac_modes

    @property
    def hvac_action(self) -> HVACAction:
        if self._hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if self._target_sensor:
            state = self.hass.states.get(self._target_sensor)
            if state and state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                try:
                    current_temp = float(state.state)
                    if (
                        self._hvac_mode == HVACMode.HEAT
                        and current_temp < self._target_temperature
                    ):
                        return HVACAction.HEATING
                    if (
                        self._hvac_mode == HVACMode.COOL
                        and current_temp > self._target_temperature
                    ):
                        return HVACAction.COOLING
                except ValueError:
                    pass
        return HVACAction.IDLE

    @property
    def current_temperature(self) -> float | None:
        if self._target_sensor:
            state = self.hass.states.get(self._target_sensor)
            if state and state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                try:
                    return float(state.state)
                except ValueError:
                    pass
        return None

    @property
    def target_temperature(self) -> float | None:
        return self._target_temperature

    @property
    def fan_mode(self) -> str | None:
        return self._fan_mode

    @property
    def fan_modes(self) -> List[str] | None:
        return self._fan_modes if self._fan_modes else None

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = ClimateEntityFeature.TARGET_TEMPERATURE
        if self._fan_modes:
            features |= ClimateEntityFeature.FAN_MODE
        features |= ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        return features

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target hvac mode."""
        if hvac_mode in self._hvac_modes:
            self._hvac_mode = hvac_mode
            self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        if ATTR_TEMPERATURE in kwargs:
            self._target_temperature = kwargs[ATTR_TEMPERATURE]
            self.async_write_ha_state()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new target fan mode."""
        if self._fan_modes and fan_mode in self._fan_modes:
            self._fan_mode = fan_mode
            self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        """Turn the entity on."""
        if HVACMode.HEAT in self._hvac_modes:
            await self.async_set_hvac_mode(HVACMode.HEAT)
        elif self._hvac_modes:
            non_off = [m for m in self._hvac_modes if m != HVACMode.OFF]
            if non_off:
                await self.async_set_hvac_mode(non_off[0])

    async def async_turn_off(self) -> None:
        """Turn the entity off."""
        await self.async_set_hvac_mode(HVACMode.OFF)
