"""Tests for Better Thermostat (Virtual) configuration flows."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.better_thermostat.const import (
    DOMAIN,
    CONF_HEATING_THERMOSTATS,
    CONF_HYSTERESIS,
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


async def test_options_flow(hass: HomeAssistant) -> None:
    """Test options flow of Better Thermostat."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Living Room Thermostat",
        data={"name": "Living Room Thermostat", CONF_HYSTERESIS: 0.5},
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_HYSTERESIS: 0.8,
            CONF_HEATING_THERMOSTATS: ["climate.some_heater"],
        },
    )
    assert result["type"] == "create_entry"
    assert result["data"][CONF_HYSTERESIS] == 0.8
    assert result["data"][CONF_HEATING_THERMOSTATS] == ["climate.some_heater"]
