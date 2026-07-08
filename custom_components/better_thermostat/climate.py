"""Climate platform for Better Thermostat (Virtual)."""

import logging
import asyncio
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
    HVACAction,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_TEMPERATURE,
    PRECISION_TENTHS,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DOMAIN,
    CONF_HEATING_THERMOSTATS,
    CONF_COOLING_THERMOSTATS,
    CONF_HEAT_COOL_THERMOSTATS,
    CONF_TEMP_SENSOR,
    CONF_WINDOWS,
    CONF_HYSTERESIS,
    CONF_AREA,
    DEFAULT_HYSTERESIS,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> None:
    """Set up the Better Thermostat (Virtual) climate platform."""
    config = {**entry.data, **entry.options}
    name = entry.title
    unique_id = entry.entry_id

    entity = BetterThermostatEntity(hass, unique_id, name, config)
    async_add_entities([entity])


class BetterThermostatEntity(ClimateEntity, RestoreEntity):
    """Representation of a Better Thermostat (Virtual) entity."""

    def __init__(
        self, hass: HomeAssistant, unique_id: str, name: str, config: dict[str, Any]
    ) -> None:
        """Initialize the virtual thermostat."""
        self.hass = hass
        self._name = name
        self._unique_id = unique_id
        self._config = config
        self._hysteresis = config.get(CONF_HYSTERESIS, DEFAULT_HYSTERESIS)
        self._area_id = config.get(CONF_AREA)

        # Configured overrides
        self._config_temp_sensor = config.get(CONF_TEMP_SENSOR)
        self._config_heating_thermostats = config.get(CONF_HEATING_THERMOSTATS, [])
        self._config_cooling_thermostats = config.get(CONF_COOLING_THERMOSTATS, [])
        self._config_heat_cool_thermostats = config.get(CONF_HEAT_COOL_THERMOSTATS, [])
        self._config_windows = config.get(CONF_WINDOWS, [])

        # Internal state
        self._hvac_mode = HVACMode.OFF
        self._hvac_action = HVACAction.OFF
        self._target_temp = 21.0
        self._target_temp_low = 19.0
        self._target_temp_high = 23.0
        self._fan_mode = None
        self._window_blocked = False

        self._listeners = []
        self._tracked_entities = set()
        self._lock = asyncio.Lock()
        self._logger = logging.getLogger(f"{__name__}.{unique_id}")

    @property
    def name(self) -> str:
        """Return the name of the thermostat."""
        return self._name

    @property
    def unique_id(self) -> str:
        """Return the unique ID of the thermostat."""
        return self._unique_id

    @property
    def device_info(self) -> dr.DeviceInfo:
        """Return device registry information for this entity."""
        return dr.DeviceInfo(
            identifiers={(DOMAIN, self._unique_id)},
            name=self._name,
            manufacturer="Better Thermostat",
            model="Virtual Thermostat",
            entry_type=dr.DeviceEntryType.SERVICE,
        )

    @property
    def temperature_unit(self) -> str:
        """Return the unit of measurement."""
        return self.hass.config.units.temperature_unit

    @property
    def precision(self) -> float:
        """Return the precision of the temperature."""
        return PRECISION_TENTHS

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        return self._hvac_mode

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return supported HVAC modes."""
        return [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL, HVACMode.HEAT_COOL]

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return current HVAC action."""
        if self._hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if self._window_blocked:
            return HVACAction.OFF

        temp_sensor, heating, cooling, heat_cool, windows = self._resolve_entities()

        is_heating = False
        is_cooling = False

        for ent_id in heating + cooling + heat_cool:
            state = self.hass.states.get(ent_id)
            if state:
                action = state.attributes.get("hvac_action")
                if action == HVACAction.HEATING:
                    is_heating = True
                elif action == HVACAction.COOLING:
                    is_cooling = True
                elif state.state == HVACMode.HEAT:
                    is_heating = True
                elif state.state == HVACMode.COOL:
                    is_cooling = True

        if is_heating:
            return HVACAction.HEATING
        if is_cooling:
            return HVACAction.COOLING
        return HVACAction.IDLE

    @property
    def current_temperature(self) -> float | None:
        """Return the current room temperature."""
        temp_sensor, _, _, _, _ = self._resolve_entities()
        if not temp_sensor:
            return None
        state = self.hass.states.get(temp_sensor)
        if state and state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            try:
                return float(state.state)
            except ValueError:
                pass
        return None

    @property
    def target_temperature(self) -> float | None:
        """Return target temperature."""
        return self._target_temp

    @property
    def target_temperature_low(self) -> float | None:
        """Return target temperature low."""
        return self._target_temp_low

    @property
    def target_temperature_high(self) -> float | None:
        """Return target temperature high."""
        return self._target_temp_high

    @property
    def fan_mode(self) -> str | None:
        """Return the fan mode."""
        return self._fan_mode

    @property
    def fan_modes(self) -> list[str] | None:
        """Return the list of available fan modes."""
        _, _, cooling, heat_cool, _ = self._resolve_entities()
        modes = set()
        for ent_id in cooling + heat_cool:
            state = self.hass.states.get(ent_id)
            if state:
                ent_modes = state.attributes.get("fan_modes")
                if ent_modes:
                    modes.update(ent_modes)
        return list(modes) if modes else None

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Return the list of supported features."""
        features = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF

        if self._hvac_mode == HVACMode.HEAT_COOL:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        else:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE

        _, _, cooling, heat_cool, _ = self._resolve_entities()
        for ent_id in cooling + heat_cool:
            state = self.hass.states.get(ent_id)
            if state and state.attributes.get("fan_modes"):
                features |= ClimateEntityFeature.FAN_MODE
                break

        return features

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return entity specific state attributes."""
        temp_sensor, heating, cooling, heat_cool, windows = self._resolve_entities()
        return {
            "window_blocked": self._window_blocked,
            "temp_sensor": temp_sensor,
            "heating_thermostats": heating,
            "cooling_thermostats": cooling,
            "heat_cool_thermostats": heat_cool,
            "windows": windows,
        }

    def _resolve_entities(
        self,
    ) -> tuple[str | None, list[str], list[str], list[str], list[str]]:
        """Resolve config and area references to actual entity IDs dynamically."""
        temp_sensor = self._config_temp_sensor
        heating = list(self._config_heating_thermostats or [])
        cooling = list(self._config_cooling_thermostats or [])
        heat_cool = list(self._config_heat_cool_thermostats or [])
        windows = list(self._config_windows or [])

        if self._area_id:
            device_reg = dr.async_get(self.hass)
            entity_reg = er.async_get(self.hass)

            # Get devices assigned to this area
            devices = {
                dev.id
                for dev in device_reg.devices.values()
                if dev.area_id == self._area_id
            }

            # Find all entities associated with the area or area devices
            area_entities = []
            for entity in entity_reg.entities.values():
                if entity.area_id == self._area_id:
                    area_entities.append(entity)
                elif entity.device_id in devices and not entity.area_id:
                    area_entities.append(entity)

            # Resolve temperature sensor if not explicitly specified
            if not temp_sensor:
                for ent in area_entities:
                    if ent.domain == "sensor":
                        state = self.hass.states.get(ent.entity_id)
                        if state:
                            device_class = state.attributes.get("device_class")
                            unit = state.attributes.get("unit_of_measurement")
                            if (
                                device_class == "temperature"
                                or unit in ("°C", "°F")
                                or "temperature" in ent.entity_id
                                or "temp" in ent.entity_id
                            ):
                                temp_sensor = ent.entity_id
                                break

            # Resolve climate entities if not explicitly specified
            discover_heating = len(heating) == 0
            discover_cooling = len(cooling) == 0
            discover_heat_cool = len(heat_cool) == 0

            if discover_heating or discover_cooling or discover_heat_cool:
                # First, collect all climate entities in the area and their support flags
                area_climates = []
                for ent in area_entities:
                    if ent.domain == "climate" and ent.entity_id != self.entity_id:
                        state = self.hass.states.get(ent.entity_id)
                        if state:
                            hvac_modes = state.attributes.get("hvac_modes", [])
                            area_climates.append(
                                {
                                    "entity_id": ent.entity_id,
                                    "has_heat": "heat" in hvac_modes,
                                    "has_cool": "cool" in hvac_modes,
                                }
                            )

                # Check if there is a dedicated heater or cooler configured or in the area
                has_dedicated_heater = len(heating) > 0 or any(
                    c["has_heat"] and not c["has_cool"] for c in area_climates
                )
                has_dedicated_cooler = len(cooling) > 0 or any(
                    c["has_cool"] and not c["has_heat"] for c in area_climates
                )

                for c in area_climates:
                    ent_id = c["entity_id"]
                    # Skip if already explicitly configured or resolved
                    if ent_id in heating or ent_id in cooling or ent_id in heat_cool:
                        continue

                    if c["has_heat"] and c["has_cool"]:
                        if has_dedicated_heater and discover_cooling:
                            # We have a dedicated heater, so this dual device is treated as cooling only
                            if ent_id not in cooling:
                                cooling.append(ent_id)
                        elif has_dedicated_cooler and discover_heating:
                            # We have a dedicated cooler, so this dual device is treated as heating only
                            if ent_id not in heating:
                                heating.append(ent_id)
                        elif discover_heat_cool:
                            if ent_id not in heat_cool:
                                heat_cool.append(ent_id)
                    elif c["has_heat"] and discover_heating:
                        if ent_id not in heating:
                            heating.append(ent_id)
                    elif c["has_cool"] and discover_cooling:
                        if ent_id not in cooling:
                            cooling.append(ent_id)

            # Resolve windows if not explicitly specified
            if len(windows) == 0:
                for ent in area_entities:
                    if ent.domain == "binary_sensor":
                        state = self.hass.states.get(ent.entity_id)
                        if state:
                            device_class = state.attributes.get("device_class")
                            if (
                                device_class in ("window", "door", "opening")
                                or "window" in ent.entity_id
                                or "door" in ent.entity_id
                            ):
                                if ent.entity_id not in windows:
                                    windows.append(ent.entity_id)

        return temp_sensor, heating, cooling, heat_cool, windows

    async def async_added_to_hass(self) -> None:
        """Run when entity is about to be added to Home Assistant."""
        await super().async_added_to_hass()

        # Restore state from previous run
        last_state = await self.async_get_last_state()
        if last_state:
            self._hvac_mode = last_state.state
            self._target_temp = last_state.attributes.get("temperature")
            self._target_temp_low = last_state.attributes.get("target_temp_low")
            self._target_temp_high = last_state.attributes.get("target_temp_high")
            self._fan_mode = last_state.attributes.get("fan_mode")
            self._window_blocked = last_state.attributes.get("window_blocked", False)

        # Apply fallback defaults if not restored
        if not self._hvac_mode or self._hvac_mode == STATE_UNKNOWN:
            self._hvac_mode = HVACMode.OFF
        if self._target_temp is None:
            self._target_temp = 21.0
        if self._target_temp_low is None:
            self._target_temp_low = 19.0
        if self._target_temp_high is None:
            self._target_temp_high = 23.0

        # Setup entity state listeners
        self._async_setup_listeners()

        # Execute initial run of control loop
        self.hass.async_create_task(self.async_control_loop())

    def _async_setup_listeners(self) -> None:
        """Set up listeners to track changes on related entities."""
        if self._listeners:
            for unsub in self._listeners:
                unsub()
            self._listeners = []

        temp_sensor, heating, cooling, heat_cool, windows = self._resolve_entities()

        entities_to_track = []
        if temp_sensor:
            entities_to_track.append(temp_sensor)
        entities_to_track.extend(heating)
        entities_to_track.extend(cooling)
        entities_to_track.extend(heat_cool)
        entities_to_track.extend(windows)

        @callback
        def async_state_changed_listener(event):
            """Handle state updates from tracked entities."""
            self.hass.async_create_task(self.async_control_loop())

        if entities_to_track:
            unsub = async_track_state_change_event(
                self.hass, entities_to_track, async_state_changed_listener
            )
            self._listeners.append(unsub)
            self._tracked_entities = set(entities_to_track)

    async def async_will_remove_from_hass(self) -> None:
        """Clean up when entity is removed."""
        if self._listeners:
            for unsub in self._listeners:
                unsub()
            self._listeners = []

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new HVAC mode."""
        self._logger.debug(
            "async_set_hvac_mode called: %s (current: %s)", hvac_mode, self._hvac_mode
        )
        self._hvac_mode = hvac_mode
        self.async_write_ha_state()
        await self.async_control_loop()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperatures."""
        self._logger.debug("async_set_temperature called: %s", kwargs)
        if ATTR_TEMPERATURE in kwargs:
            self._target_temp = kwargs[ATTR_TEMPERATURE]
        if "target_temp_low" in kwargs:
            self._target_temp_low = kwargs["target_temp_low"]
        if "target_temp_high" in kwargs:
            self._target_temp_high = kwargs["target_temp_high"]

        self.async_write_ha_state()
        await self.async_control_loop()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new fan mode."""
        self._logger.debug("async_set_fan_mode called: %s", fan_mode)
        self._fan_mode = fan_mode
        self.async_write_ha_state()
        await self.async_control_loop()

    async def async_turn_on(self) -> None:
        """Turn on the climate device."""
        await self.async_set_hvac_mode(HVACMode.HEAT_COOL)

    async def async_turn_off(self) -> None:
        """Turn off the climate device."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_control_loop(self) -> None:
        """Recalculate hvac action and calibrate subsidiary thermostats."""
        async with self._lock:
            temp_sensor, heating, cooling, heat_cool, windows = self._resolve_entities()
            self._logger.debug(
                "async_control_loop resolved entities: temp_sensor=%s, heating=%s, cooling=%s, heat_cool=%s, windows=%s",
                temp_sensor,
                heating,
                cooling,
                heat_cool,
                windows,
            )

            # Dynamically rebuild listeners if target entities changed
            current_tracked = {temp_sensor} if temp_sensor else set()
            current_tracked.update(heating)
            current_tracked.update(cooling)
            current_tracked.update(heat_cool)
            current_tracked.update(windows)

            if current_tracked != self._tracked_entities:
                self._logger.debug(
                    "Tracked entities changed. Rebuilding state listeners."
                )
                self._async_setup_listeners()

            # Retrieve current room temperature
            room_temp = None
            if temp_sensor:
                state = self.hass.states.get(temp_sensor)
                if state and state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                    try:
                        room_temp = float(state.state)
                    except ValueError:
                        pass

            # Detect window/door opening
            window_open = False
            for win in windows:
                state = self.hass.states.get(win)
                if state and state.state == "on":
                    window_open = True
                    break

            self._logger.debug(
                "Evaluated states: room_temp=%s, window_open=%s, window_blocked=%s, hvac_mode=%s, hvac_action=%s",
                room_temp,
                window_open,
                self._window_blocked,
                self._hvac_mode,
                self._hvac_action,
            )

            # Handle open window blocking
            if window_open:
                self._logger.info(
                    "Window is open. Blocking virtual thermostat and turning off subsidiary units."
                )
                self._window_blocked = True
                self._hvac_action = HVACAction.OFF
                await self._async_set_all_subsidiary_modes(
                    heating + cooling + heat_cool, HVACMode.OFF
                )
                self.async_write_ha_state()
                return

            self._window_blocked = False

            # Handle explicit off state
            if self._hvac_mode == HVACMode.OFF:
                self._logger.debug(
                    "HVAC mode is OFF. Turning off all subsidiary units."
                )
                self._hvac_action = HVACAction.OFF
                await self._async_set_all_subsidiary_modes(
                    heating + cooling + heat_cool, HVACMode.OFF
                )
                self.async_write_ha_state()
                return

            # Hysteresis action decision
            target_action = HVACAction.IDLE

            if self._hvac_mode == HVACMode.HEAT:
                if room_temp is not None:
                    if room_temp < self._target_temp - self._hysteresis:
                        target_action = HVACAction.HEATING
                    elif room_temp >= self._target_temp:
                        target_action = HVACAction.IDLE
                    else:
                        target_action = (
                            HVACAction.HEATING
                            if self._hvac_action == HVACAction.HEATING
                            else HVACAction.IDLE
                        )

            elif self._hvac_mode == HVACMode.COOL:
                if room_temp is not None:
                    if room_temp > self._target_temp + self._hysteresis:
                        target_action = HVACAction.COOLING
                    elif room_temp <= self._target_temp:
                        target_action = HVACAction.IDLE
                    else:
                        target_action = (
                            HVACAction.COOLING
                            if self._hvac_action == HVACAction.COOLING
                            else HVACAction.IDLE
                        )

            elif self._hvac_mode == HVACMode.HEAT_COOL:
                if room_temp is not None:
                    if room_temp < self._target_temp_low - self._hysteresis:
                        target_action = HVACAction.HEATING
                    elif room_temp > self._target_temp_high + self._hysteresis:
                        target_action = HVACAction.COOLING
                    else:
                        midpoint = (
                            self._target_temp_low + self._target_temp_high
                        ) / 2.0
                        if (
                            self._hvac_action == HVACAction.HEATING
                            and room_temp >= midpoint
                        ):
                            target_action = HVACAction.IDLE
                        elif (
                            self._hvac_action == HVACAction.COOLING
                            and room_temp <= midpoint
                        ):
                            target_action = HVACAction.IDLE
                        else:
                            target_action = self._hvac_action

            self._logger.debug(
                "Hysteresis decision: target_action=%s (previous hvac_action=%s)",
                target_action,
                self._hvac_action,
            )
            self._hvac_action = target_action

            # Apply actions to subsidiary thermostats
            if target_action == HVACAction.HEATING:
                await self._async_set_all_subsidiary_modes(cooling, HVACMode.OFF)
                await self._async_set_all_subsidiary_modes(
                    heating + heat_cool, HVACMode.HEAT
                )

                target_heat_temp = (
                    self._target_temp_low
                    if self._hvac_mode == HVACMode.HEAT_COOL
                    else self._target_temp
                )
                await self._async_apply_calibration(
                    heating + heat_cool, target_heat_temp, room_temp
                )

            elif target_action == HVACAction.COOLING:
                await self._async_set_all_subsidiary_modes(heating, HVACMode.OFF)
                await self._async_set_all_subsidiary_modes(
                    cooling + heat_cool, HVACMode.COOL
                )

                target_cool_temp = (
                    self._target_temp_high
                    if self._hvac_mode == HVACMode.HEAT_COOL
                    else self._target_temp
                )
                await self._async_apply_calibration(
                    cooling + heat_cool, target_cool_temp, room_temp
                )
                await self._async_apply_fan_mode(cooling + heat_cool)

            else:
                await self._async_set_all_subsidiary_modes(
                    heating + cooling + heat_cool, HVACMode.OFF
                )

            self.async_write_ha_state()

    async def _async_set_all_subsidiary_modes(
        self, entity_ids: list[str], target_mode: HVACMode
    ) -> None:
        """Change HVAC mode on multiple subsidiary climate units."""
        self._logger.debug(
            "_async_set_all_subsidiary_modes: entities=%s, target_mode=%s",
            entity_ids,
            target_mode,
        )
        for ent_id in entity_ids:
            state = self.hass.states.get(ent_id)
            if not state:
                self._logger.warning(
                    "Subsidiary entity %s not found in state machine", ent_id
                )
                continue
            if state.state != target_mode:
                self._logger.info(
                    "Setting HVAC mode of %s to %s (was %s)",
                    ent_id,
                    target_mode,
                    state.state,
                )
                await self.hass.services.async_call(
                    "climate",
                    "set_hvac_mode",
                    {"entity_id": ent_id, "hvac_mode": target_mode},
                    blocking=False,
                )

    async def _async_apply_calibration(
        self, entity_ids: list[str], target_temp: float, room_temp: float | None
    ) -> None:
        """Calibrate subsidiary targets to match external temperature sensor."""
        self._logger.debug(
            "_async_apply_calibration: entities=%s, target_temp=%s, room_temp=%s",
            entity_ids,
            target_temp,
            room_temp,
        )
        if room_temp is None:
            self._logger.debug(
                "No room temperature available for calibration. Using default target."
            )
            for ent_id in entity_ids:
                await self._async_set_subsidiary_temp(ent_id, target_temp)
            return

        for ent_id in entity_ids:
            state = self.hass.states.get(ent_id)
            if not state:
                continue

            sub_current_temp = state.attributes.get("current_temperature")
            sub_target_temp = state.attributes.get("temperature")
            min_temp = state.attributes.get("min_temp", 7.0)
            max_temp = state.attributes.get("max_temp", 35.0)

            if sub_current_temp is not None:
                try:
                    new_target = float(sub_current_temp) + (
                        float(target_temp) - float(room_temp)
                    )
                    new_target = max(min_temp, min(new_target, max_temp))
                    new_target = round(new_target, 1)

                    if (
                        sub_target_temp is None
                        or abs(float(sub_target_temp) - new_target) >= 0.1
                    ):
                        await self._async_set_subsidiary_temp(ent_id, new_target)
                except ValueError:
                    await self._async_set_subsidiary_temp(ent_id, target_temp)
            else:
                if (
                    sub_target_temp is None
                    or abs(float(sub_target_temp) - float(target_temp)) >= 0.1
                ):
                    await self._async_set_subsidiary_temp(ent_id, target_temp)

    async def _async_set_subsidiary_temp(self, entity_id: str, temp: float) -> None:
        """Call set_temperature service on subsidiary climate entity."""
        self._logger.info("Setting target temperature of %s to %.1f", entity_id, temp)
        await self.hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": entity_id, ATTR_TEMPERATURE: temp},
            blocking=False,
        )

    async def _async_apply_fan_mode(self, entity_ids: list[str]) -> None:
        """Apply the selected fan mode to subsidiary cooling units."""
        if not self._fan_mode:
            return

        for ent_id in entity_ids:
            state = self.hass.states.get(ent_id)
            if not state:
                continue

            supported_fan_modes = state.attributes.get("fan_modes", [])
            current_fan_mode = state.attributes.get("fan_mode")

            if (
                self._fan_mode in supported_fan_modes
                and current_fan_mode != self._fan_mode
            ):
                self._logger.info(
                    "Propagating fan mode %s to %s (was %s)",
                    self._fan_mode,
                    ent_id,
                    current_fan_mode,
                )
                await self.hass.services.async_call(
                    "climate",
                    "set_fan_mode",
                    {"entity_id": ent_id, "fan_mode": self._fan_mode},
                    blocking=False,
                )
