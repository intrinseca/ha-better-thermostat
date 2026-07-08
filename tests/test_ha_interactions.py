"""Tests for Better Thermostat (Virtual) Home Assistant core registry and state interactions."""

from unittest.mock import patch

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    HVACMode,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.better_thermostat.const import (
    DOMAIN,
    CONF_COOLING_THERMOSTATS,
    CONF_WINDOWS,
    CONF_HYSTERESIS,
    CONF_AREA,
)


async def test_restore_state_and_defaults(
    hass: HomeAssistant, mock_subsidiary_responses
) -> None:
    """Test restore state capability and fallbacks if no state is restored."""
    # Test with restored state
    entry_restored = MockConfigEntry(
        domain=DOMAIN,
        title="Restored Thermostat",
        data={
            "name": "Restored Thermostat",
            CONF_HYSTERESIS: 0.5,
            CONF_COOLING_THERMOSTATS: ["climate.mock_cooler"],
            CONF_WINDOWS: ["binary_sensor.mock_window"],
        },
        entry_id="restored_entry_id",
    )
    entry_restored.add_to_hass(hass)

    hass.states.async_set(
        "climate.mock_cooler",
        "off",
        {
            "hvac_modes": ["off", "cool"],
            "fan_modes": ["low", "high"],
        },
    )
    hass.states.async_set(
        "binary_sensor.mock_window",
        "on",
        {"device_class": "window"},
    )

    restored_state = State(
        "climate.restored_thermostat",
        HVACMode.HEAT_COOL,
        {
            "temperature": 22.5,
            "target_temp_low": 18.5,
            "target_temp_high": 24.5,
            "fan_mode": "high",
            "window_blocked": True,
        },
    )

    with patch(
        "homeassistant.helpers.restore_state.RestoreEntity.async_get_last_state",
        return_value=restored_state,
    ):
        assert await hass.config_entries.async_setup(entry_restored.entry_id)
        await hass.async_block_till_done()

    v_thermostat = "climate.restored_thermostat"
    state = hass.states.get(v_thermostat)
    assert state is not None
    assert state.state == HVACMode.HEAT_COOL
    assert state.attributes.get("temperature") is None
    assert state.attributes.get("target_temp_low") == 18.5
    assert state.attributes.get("target_temp_high") == 24.5
    assert state.attributes.get("fan_mode") == "high"
    assert state.attributes.get("window_blocked") is True

    # Test with no restored state (fallback defaults)
    entry_default = MockConfigEntry(
        domain=DOMAIN,
        title="Default Thermostat",
        data={"name": "Default Thermostat", CONF_HYSTERESIS: 0.5},
        entry_id="default_entry_id",
    )
    entry_default.add_to_hass(hass)

    with patch(
        "homeassistant.helpers.restore_state.RestoreEntity.async_get_last_state",
        return_value=None,
    ):
        assert await hass.config_entries.async_setup(entry_default.entry_id)
        await hass.async_block_till_done()

    v_thermostat_default = "climate.default_thermostat"
    state_default = hass.states.get(v_thermostat_default)
    assert state_default is not None
    assert state_default.state == HVACMode.OFF
    assert state_default.attributes.get("temperature") == 21.0
    assert state_default.attributes.get("window_blocked") is False

    # Switch to HEAT_COOL to verify range defaults are set
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {ATTR_ENTITY_ID: v_thermostat_default, ATTR_HVAC_MODE: HVACMode.HEAT_COOL},
        blocking=True,
    )
    await hass.async_block_till_done()

    state_default = hass.states.get(v_thermostat_default)
    assert state_default.state == HVACMode.HEAT_COOL
    assert state_default.attributes.get("target_temp_low") == 19.0
    assert state_default.attributes.get("target_temp_high") == 23.0


async def test_explicit_entities_and_fallback_discovery(hass: HomeAssistant) -> None:
    """Test setup with explicit lists and naming-based fallback discovery."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Bedroom Thermostat",
        data={
            "name": "Bedroom Thermostat",
            CONF_AREA: "bedroom",
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    # Register Area, Device, and Entities in registries for auto-discovery
    area_reg = ar.async_get(hass)
    area = area_reg.async_get_or_create("bedroom")

    device_reg = dr.async_get(hass)
    device = device_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("mock", "bedroom_device")},
    )
    device_reg.async_update_device(device.id, area_id=area.id)

    entity_reg = er.async_get(hass)

    # Fallback Discovery: No device classes set on registries, but names contain identifiers.
    # Temperature sensor entity: ID contains "temp"
    entity_reg.async_get_or_create(
        domain="sensor",
        platform="mock",
        unique_id="bedroom_temp_sensor_id",
        device_id=device.id,
        suggested_object_id="bedroom_temp",
    )
    # Heating climate: ID contains "climate" with "heat" mode
    entity_reg.async_get_or_create(
        domain="climate",
        platform="mock",
        unique_id="bedroom_heater_id",
        device_id=device.id,
        suggested_object_id="bedroom_heater",
    )
    # Window binary sensor: ID contains "door"
    entity_reg.async_get_or_create(
        domain="binary_sensor",
        platform="mock",
        unique_id="bedroom_door_sensor_id",
        device_id=device.id,
        suggested_object_id="bedroom_door",
    )

    # Set states (WITHOUT device class temperature/window)
    hass.states.async_set("sensor.bedroom_temp", "19.0", {})
    hass.states.async_set(
        "climate.bedroom_heater",
        "off",
        {
            "hvac_modes": ["off", "heat"],
            "temperature": 19.0,
            "current_temperature": 19.0,
        },
    )
    hass.states.async_set("binary_sensor.bedroom_door", "off", {})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    v_thermostat = "climate.bedroom_thermostat"
    state = hass.states.get(v_thermostat)
    assert state is not None

    # Check fallback name-matching worked
    assert state.attributes.get("temp_sensor") == "sensor.bedroom_temp"
    assert "climate.bedroom_heater" in state.attributes.get("heating_thermostats")
    assert "binary_sensor.bedroom_door" in state.attributes.get("windows")


async def test_auto_discovery_dual_device_partitioning(hass: HomeAssistant) -> None:
    """Test that a dual-mode device (A/C) in the same area as a dedicated heater is classified as cooling only."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Partitioning Thermostat",
        data={
            "name": "Partitioning Thermostat",
            CONF_AREA: "living_room",
            CONF_HYSTERESIS: 0.5,
        },
    )
    entry.add_to_hass(hass)

    area_reg = ar.async_get(hass)
    area = area_reg.async_get_or_create("living_room")

    device_reg = dr.async_get(hass)
    device = device_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("mock", "living_room_device")},
    )
    device_reg.async_update_device(device.id, area_id=area.id)

    entity_reg = er.async_get(hass)

    # Temperature sensor
    entity_reg.async_get_or_create(
        domain="sensor",
        platform="mock",
        unique_id="living_room_temp_id",
        device_id=device.id,
        suggested_object_id="living_room_temp",
    )
    # Dedicated heater (supports heat only)
    entity_reg.async_get_or_create(
        domain="climate",
        platform="mock",
        unique_id="living_room_heater_id",
        device_id=device.id,
        suggested_object_id="living_room_heater",
    )
    # Dual-mode A/C (supports heat and cool)
    entity_reg.async_get_or_create(
        domain="climate",
        platform="mock",
        unique_id="living_room_ac_id",
        device_id=device.id,
        suggested_object_id="living_room_ac",
    )

    hass.states.async_set(
        "sensor.living_room_temp",
        "20.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        "climate.living_room_heater",
        "off",
        {
            "hvac_modes": ["off", "heat"],
            "temperature": 20.0,
            "current_temperature": 20.0,
        },
    )
    hass.states.async_set(
        "climate.living_room_ac",
        "off",
        {
            "hvac_modes": ["off", "heat", "cool"],
            "temperature": 20.0,
            "current_temperature": 20.0,
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    v_thermostat = "climate.partitioning_thermostat"
    state = hass.states.get(v_thermostat)
    assert state is not None

    # Heater should be resolved in heating, AC in cooling (since we have a dedicated heater)
    heating_list = state.attributes.get("heating_thermostats")
    cooling_list = state.attributes.get("cooling_thermostats")
    heat_cool_list = state.attributes.get("heat_cool_thermostats")

    assert "climate.living_room_heater" in heating_list
    assert "climate.living_room_ac" in cooling_list
    assert "climate.living_room_ac" not in heat_cool_list
    assert len(heat_cool_list) == 0
