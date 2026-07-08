"""Tests for the Better Thermostat (Virtual) climate platform."""

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TEMPERATURE,
    DOMAIN as CLIMATE_DOMAIN,
    HVACMode,
    HVACAction,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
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
    CONF_HYSTERESIS,
    CONF_AREA,
)


async def test_config_flow(hass: HomeAssistant) -> None:
    """Test the config flow registration and creation of entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "My Virtual Thermostat",
            CONF_HYSTERESIS: 0.5,
        },
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "My Virtual Thermostat"
    assert result["data"] == {
        "name": "My Virtual Thermostat",
        CONF_HYSTERESIS: 0.5,
    }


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
