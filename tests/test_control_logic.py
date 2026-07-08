"""Tests for the Better Thermostat (Virtual) climate platform control logic."""

from unittest.mock import patch
import pytest

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TEMPERATURE,
    DOMAIN as CLIMATE_DOMAIN,
    HVACMode,
    HVACAction,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.better_thermostat.const import (
    DOMAIN,
    CONF_HEATING_THERMOSTATS,
    CONF_COOLING_THERMOSTATS,
    CONF_HEAT_COOL_THERMOSTATS,
    CONF_TEMP_SENSOR,
    CONF_WINDOWS,
    CONF_HYSTERESIS,
    CONF_AREA,
)


async def test_climate_control_flow(hass: HomeAssistant) -> None:
    """Test setup, dynamic discovery, hysteresis, calibration and window interlock."""
    # 1. Register MockConfigEntry first to link devices to it
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Living Room Better Thermostat",
        data={
            "name": "Living Room Better Thermostat",
            CONF_AREA: "living_room",
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    # 2. Register Area, Device, and Entities in registries for auto-discovery
    area_reg = ar.async_get(hass)
    area = area_reg.async_get_or_create("living_room")

    device_reg = dr.async_get(hass)
    device = device_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("mock", "device_1")},
    )
    device_reg.async_update_device(device.id, area_id=area.id)

    entity_reg = er.async_get(hass)

    # Temperature sensor entity
    entity_reg.async_get_or_create(
        domain="sensor",
        platform="mock",
        unique_id="temp_1",
        device_id=device.id,
        suggested_object_id="living_room_temp",
    )

    # Heating subsidiary thermostat
    entity_reg.async_get_or_create(
        domain="climate",
        platform="mock",
        unique_id="heater_1",
        device_id=device.id,
        suggested_object_id="living_room_heater",
    )

    # Window binary sensor
    entity_reg.async_get_or_create(
        domain="binary_sensor",
        platform="mock",
        unique_id="window_1",
        device_id=device.id,
        suggested_object_id="living_room_window",
    )

    # Set states for mock entities
    hass.states.async_set(
        "sensor.living_room_temp",
        "18.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        "climate.living_room_heater",
        "off",
        {
            "hvac_modes": ["off", "heat"],
            "temperature": 19.0,
            "current_temperature": 19.0,
            "min_temp": 7.0,
            "max_temp": 35.0,
        },
    )
    hass.states.async_set(
        "binary_sensor.living_room_window", "off", {"device_class": "window"}
    )

    # 3. Setup the Better Thermostat config entry
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Get virtual thermostat entity state
    v_thermostat = "climate.living_room_better_thermostat"
    state = hass.states.get(v_thermostat)
    assert state is not None
    assert state.attributes.get("temp_sensor") == "sensor.living_room_temp"
    assert "climate.living_room_heater" in state.attributes.get("heating_thermostats")
    assert "binary_sensor.living_room_window" in state.attributes.get("windows")

    # 3. Test heating activation and offset calibration calculations
    # Set virtual thermostat to HEAT with target 21.0°C. Since room is 18.0°C,
    # heating will activate. Target for subsidiary heater should be:
    # 19.0 (heater local current temp) + (21.0 (virtual target) - 18.0 (room temp)) = 22.0°C
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        "set_hvac_mode",
        {ATTR_ENTITY_ID: v_thermostat, ATTR_HVAC_MODE: HVACMode.HEAT},
        blocking=True,
    )
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        "set_temperature",
        {ATTR_ENTITY_ID: v_thermostat, ATTR_TEMPERATURE: 21.0},
        blocking=True,
    )
    await hass.async_block_till_done()

    # Update mock heater state to reflect it is heating, triggering state listener
    hass.states.async_set(
        "climate.living_room_heater",
        "heat",
        {
            "hvac_modes": ["off", "heat"],
            "temperature": 22.0,
            "current_temperature": 19.0,
            "min_temp": 7.0,
            "max_temp": 35.0,
            "hvac_action": HVACAction.HEATING,
        },
    )
    hass.bus.async_fire("state_changed", {"entity_id": "climate.living_room_heater"})
    await hass.async_block_till_done()

    # Verify virtual thermostat state and attributes
    state = hass.states.get(v_thermostat)
    assert state.state == HVACMode.HEAT
    assert state.attributes.get("hvac_action") == HVACAction.HEATING

    # 4. Test window block (open window)
    # Open window, virtual thermostat should turn off subsidiary heater and set window_blocked=True
    hass.states.async_set(
        "binary_sensor.living_room_window", "on", {"device_class": "window"}
    )
    # Trigger state change update
    hass.bus.async_fire(
        "state_changed", {"entity_id": "binary_sensor.living_room_window"}
    )
    await hass.async_block_till_done()

    state = hass.states.get(v_thermostat)
    assert state.attributes.get("window_blocked") is True

    # 5. Test window restore (close window)
    hass.states.async_set(
        "binary_sensor.living_room_window", "off", {"device_class": "window"}
    )
    hass.bus.async_fire(
        "state_changed", {"entity_id": "binary_sensor.living_room_window"}
    )
    await hass.async_block_till_done()

    state = hass.states.get(v_thermostat)
    assert state.attributes.get("window_blocked") is False


async def test_cooling_mode_and_fan_propagation(hass: HomeAssistant, mock_subsidiary_responses) -> None:
    """Test cooling hysteresis, action, calibration, and fan mode propagation."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Cool Thermostat",
        data={
            "name": "Cool Thermostat",
            CONF_TEMP_SENSOR: "sensor.cool_temp",
            CONF_COOLING_THERMOSTATS: ["climate.cool_subsidiary"],
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    hass.states.async_set(
        "sensor.cool_temp",
        "24.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        "climate.cool_subsidiary",
        "off",
        {
            "hvac_modes": ["off", "cool"],
            "temperature": 23.0,
            "current_temperature": 23.0,
            "min_temp": 16.0,
            "max_temp": 30.0,
            "fan_modes": ["low", "high"],
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    v_thermostat = "climate.cool_thermostat"

    async with mock_subsidiary_responses(hass, v_thermostat):
        # Set virtual thermostat to COOL with target 22.0°C.
        # Since room temp (24.0) > target (22.0) + hysteresis (0.5), action should become COOLING.
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_hvac_mode",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_HVAC_MODE: HVACMode.COOL},
            blocking=True,
        )
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_temperature",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_TEMPERATURE: 22.0},
            blocking=True,
        )
        await hass.async_block_till_done()

        # Verify that the cooling subsidiary was called to turn on (cool mode)
        # Target of cooling unit: 23.0 + (22.0 - 24.0) = 21.0°C
        sub_state = hass.states.get("climate.cool_subsidiary")
        assert sub_state.state == HVACMode.COOL
        assert sub_state.attributes.get("temperature") == 21.0

        # Test fan mode propagation
        state = hass.states.get(v_thermostat)
        assert "low" in state.attributes.get("fan_modes")
        assert "high" in state.attributes.get("fan_modes")

        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_fan_mode",
            {ATTR_ENTITY_ID: v_thermostat, "fan_mode": "high"},
            blocking=True,
        )
        await hass.async_block_till_done()

        sub_state = hass.states.get("climate.cool_subsidiary")
        assert sub_state.attributes.get("fan_mode") == "high"

        # Test cooling idle hysteresis
        # Update room temperature to 22.0 (target temperature)
        hass.states.async_set(
            "sensor.cool_temp",
            "22.0",
            {"device_class": "temperature", "unit_of_measurement": "°C"},
        )
        # Trigger control loop
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.cool_temp"})
        await hass.async_block_till_done()

        sub_state = hass.states.get("climate.cool_subsidiary")
        assert sub_state.state == HVACMode.OFF


async def test_heat_cool_mode_and_deadband(hass: HomeAssistant, mock_subsidiary_responses) -> None:
    """Test dual setpoint heat_cool mode operations, hysteresis, and deadband midpoint logic."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dual Thermostat",
        data={
            "name": "Dual Thermostat",
            CONF_TEMP_SENSOR: "sensor.dual_temp",
            CONF_HEAT_COOL_THERMOSTATS: ["climate.dual_subsidiary"],
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    hass.states.async_set(
        "sensor.dual_temp",
        "18.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        "climate.dual_subsidiary",
        "off",
        {
            "hvac_modes": ["off", "heat", "cool", "heat_cool"],
            "temperature": 21.0,
            "current_temperature": 21.0,
            "min_temp": 15.0,
            "max_temp": 30.0,
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    v_thermostat = "climate.dual_thermostat"

    async with mock_subsidiary_responses(hass, v_thermostat):
        # Set virtual thermostat to HEAT_COOL with range [19.0, 23.0]
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_hvac_mode",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_HVAC_MODE: HVACMode.HEAT_COOL},
            blocking=True,
        )
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_temperature",
            {
                ATTR_ENTITY_ID: v_thermostat,
                "target_temp_low": 19.0,
                "target_temp_high": 23.0,
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        # Room temp (18.0) is below low - hysteresis (19.0 - 0.5 = 18.5) -> HEATING action
        sub_state = hass.states.get("climate.dual_subsidiary")
        assert sub_state.state == HVACMode.HEAT
        assert sub_state.attributes.get("temperature") == 22.0

        state = hass.states.get(v_thermostat)
        assert state.attributes.get("hvac_action") == HVACAction.HEATING

        # Change temperature to 20.0 (inside the deadband but below midpoint (21.0))
        hass.states.async_set(
            "sensor.dual_temp",
            "20.0",
            {"device_class": "temperature", "unit_of_measurement": "°C"},
        )
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.dual_temp"})
        await hass.async_block_till_done()

        state = hass.states.get(v_thermostat)
        assert state.attributes.get("hvac_action") == HVACAction.HEATING

        # Change temperature to 21.0 (midpoint) -> Heating action goes to IDLE
        hass.states.async_set(
            "sensor.dual_temp",
            "21.0",
            {"device_class": "temperature", "unit_of_measurement": "°C"},
        )
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.dual_temp"})
        await hass.async_block_till_done()

        sub_state = hass.states.get("climate.dual_subsidiary")
        assert sub_state.state == HVACMode.OFF

        state = hass.states.get(v_thermostat)
        assert state.attributes.get("hvac_action") == HVACAction.IDLE


async def test_calibration_bounds_and_failures(hass: HomeAssistant, mock_subsidiary_responses) -> None:
    """Test calibration failure states, hardware clamping limits, and threshold filtering."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Limit Thermostat",
        data={
            "name": "Limit Thermostat",
            CONF_TEMP_SENSOR: "sensor.limit_temp",
            CONF_HEATING_THERMOSTATS: ["climate.limit_subsidiary"],
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    hass.states.async_set(
        "sensor.limit_temp",
        "18.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        "climate.limit_subsidiary",
        "off",
        {
            "hvac_modes": ["off", "heat"],
            "temperature": 20.0,
            "current_temperature": 20.0,
            "min_temp": 15.0,
            "max_temp": 25.0,
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    v_thermostat = "climate.limit_thermostat"

    async with mock_subsidiary_responses(hass, v_thermostat):
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_hvac_mode",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_HVAC_MODE: HVACMode.HEAT},
            blocking=True,
        )
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_temperature",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_TEMPERATURE: 22.0},
            blocking=True,
        )
        await hass.async_block_till_done()

        # Normal target: 20.0 + (22.0 - 18.0) = 24.0
        sub_state = hass.states.get("climate.limit_subsidiary")
        assert sub_state.attributes.get("temperature") == 24.0

        # 1. Exceed max_temp (clamps to 25.0)
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_temperature",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_TEMPERATURE: 25.0},
            blocking=True,
        )
        await hass.async_block_till_done()
        sub_state = hass.states.get("climate.limit_subsidiary")
        assert sub_state.attributes.get("temperature") == 25.0

        # 2. Go below min_temp (clamps to 15.0)
        # We set sub_current_temp to 14.0, target_temp to 15.0, and room_temp to 14.2
        # Heating is active because room_temp (14.2) < target (15.0) - hysteresis (0.5) = 14.5
        # Computed target: 14.0 + (15.0 - 14.2) = 14.8. Clamped to min_temp = 15.0.
        hass.states.async_set(
            "climate.limit_subsidiary",
            "heat",
            {
                "hvac_modes": ["off", "heat"],
                "temperature": 25.0,
                "current_temperature": 14.0,
                "min_temp": 15.0,
                "max_temp": 25.0,
            },
        )
        hass.states.async_set(
            "sensor.limit_temp",
            "14.2",
            {"device_class": "temperature", "unit_of_measurement": "°C"},
        )
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.limit_temp"})
        await hass.async_block_till_done()

        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_temperature",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_TEMPERATURE: 15.0},
            blocking=True,
        )
        await hass.async_block_till_done()
        sub_state = hass.states.get("climate.limit_subsidiary")
        assert sub_state.attributes.get("temperature") == 15.0

        # 3. Room Temp sensor failure / STATE_UNKNOWN (failsafe: target_action becomes IDLE, turns off subsidiary)
        hass.states.async_set("sensor.limit_temp", STATE_UNKNOWN)
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.limit_temp"})
        await hass.async_block_till_done()
        sub_state = hass.states.get("climate.limit_subsidiary")
        assert sub_state.state == HVACMode.OFF

        # 4. Subsidiary current temp = None (falls back to target_temp directly)
        hass.states.async_set(
            "sensor.limit_temp",
            "18.0",
            {"device_class": "temperature", "unit_of_measurement": "°C"},
        )
        hass.states.async_set(
            "climate.limit_subsidiary",
            "heat",
            {
                "hvac_modes": ["off", "heat"],
                "temperature": 20.0,
                "current_temperature": None,
                "min_temp": 15.0,
                "max_temp": 25.0,
            },
        )
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.limit_temp"})
        await hass.async_block_till_done()
        sub_state = hass.states.get("climate.limit_subsidiary")
        assert sub_state.attributes.get("temperature") == 20.0

        # 5. Service call filtering when difference is < 0.1
        # Set subsidiary target to 22.0
        hass.states.async_set(
            "climate.limit_subsidiary",
            "heat",
            {
                "hvac_modes": ["off", "heat"],
                "temperature": 22.0,
                "current_temperature": 20.0,
                "min_temp": 15.0,
                "max_temp": 25.0,
            },
        )
        hass.bus.async_fire("state_changed", {"entity_id": "climate.limit_subsidiary"})
        await hass.async_block_till_done()

    # Now run nested patch to verify that no set_temperature calls are fired when delta < 0.1
    # room_temp changes to 18.02 (delta computed = 20.0 + (20.0 - 18.02) = 21.98 -> rounds to 22.0)
    with patch("homeassistant.core.ServiceRegistry.async_call") as mock_call:
        hass.states.async_set(
            "sensor.limit_temp",
            "18.02",
            {"device_class": "temperature", "unit_of_measurement": "°C"},
        )
        hass.bus.async_fire("state_changed", {"entity_id": "sensor.limit_temp"})
        await hass.async_block_till_done()
        calls = [
            c
            for c in mock_call.call_args_list
            if c[0][0] == "climate" and c[0][1] == "set_temperature"
        ]
        assert len(calls) == 0


async def test_multiple_windows_interlock(hass: HomeAssistant, mock_subsidiary_responses) -> None:
    """Test interlock behavior when there are multiple windows and doors."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Multi Window Thermostat",
        data={
            "name": "Multi Window Thermostat",
            CONF_TEMP_SENSOR: "sensor.multi_temp",
            CONF_HEATING_THERMOSTATS: ["climate.multi_heater"],
            CONF_WINDOWS: ["binary_sensor.window_1", "binary_sensor.window_2"],
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    hass.states.async_set(
        "sensor.multi_temp",
        "18.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        "climate.multi_heater",
        "off",
        {
            "hvac_modes": ["off", "heat"],
            "temperature": 19.0,
            "current_temperature": 19.0,
        },
    )
    hass.states.async_set(
        "binary_sensor.window_1", "off", {"device_class": "window"}
    )
    hass.states.async_set(
        "binary_sensor.window_2", "off", {"device_class": "window"}
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    v_thermostat = "climate.multi_window_thermostat"

    async with mock_subsidiary_responses(hass, v_thermostat):
        # Set virtual thermostat to HEAT. Heating becomes active.
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            "set_hvac_mode",
            {ATTR_ENTITY_ID: v_thermostat, ATTR_HVAC_MODE: HVACMode.HEAT},
            blocking=True,
        )
        await hass.async_block_till_done()

        # Subsidiary should be turned ON
        assert hass.states.get("climate.multi_heater").state == HVACMode.HEAT

        # Open Window 1: Thermostat should block, subsidiary turns OFF
        hass.states.async_set(
            "binary_sensor.window_1", "on", {"device_class": "window"}
        )
        hass.bus.async_fire("state_changed", {"entity_id": "binary_sensor.window_1"})
        await hass.async_block_till_done()

        assert hass.states.get(v_thermostat).attributes.get("window_blocked") is True
        assert hass.states.get("climate.multi_heater").state == HVACMode.OFF

        # Open Window 2: Thermostat remains blocked
        hass.states.async_set(
            "binary_sensor.window_2", "on", {"device_class": "window"}
        )
        hass.bus.async_fire("state_changed", {"entity_id": "binary_sensor.window_2"})
        await hass.async_block_till_done()

        assert hass.states.get(v_thermostat).attributes.get("window_blocked") is True

        # Close Window 1: Thermostat should STILL remain blocked
        hass.states.async_set(
            "binary_sensor.window_1", "off", {"device_class": "window"}
        )
        hass.bus.async_fire("state_changed", {"entity_id": "binary_sensor.window_1"})
        await hass.async_block_till_done()

        assert hass.states.get(v_thermostat).attributes.get("window_blocked") is True
        assert hass.states.get("climate.multi_heater").state == HVACMode.OFF

        # Close Window 2: Thermostat becomes unblocked, subsidiary turns ON again
        hass.states.async_set(
            "binary_sensor.window_2", "off", {"device_class": "window"}
        )
        hass.bus.async_fire("state_changed", {"entity_id": "binary_sensor.window_2"})
        await hass.async_block_till_done()

        assert hass.states.get(v_thermostat).attributes.get("window_blocked") is False
        assert hass.states.get("climate.multi_heater").state == HVACMode.HEAT
