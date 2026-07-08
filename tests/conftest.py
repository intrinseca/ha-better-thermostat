"""Fixtures for Better Thermostat (Virtual) tests."""

from contextlib import asynccontextmanager
from unittest.mock import patch
import pytest

from homeassistant.components.climate import HVACMode, HVACAction
from homeassistant.core import HomeAssistant


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations for all tests."""
    yield


@pytest.fixture
def mock_subsidiary_responses():
    """Fixture to intercept and simulate responses from mock subsidiary climate units."""

    @asynccontextmanager
    async def _mock(hass: HomeAssistant, v_thermostat: str):
        import homeassistant.core

        original_async_call = homeassistant.core.ServiceRegistry.async_call

        async def mock_async_call(
            domain,
            service,
            service_data,
            blocking=False,
            context=None,
            limit=None,
            target=None,
        ):
            entity_ids = service_data.get("entity_id")
            if isinstance(entity_ids, str):
                entity_ids = [entity_ids]

            # Check if this call targets the virtual thermostat itself
            targets_virtual = False
            for ent_id in entity_ids or []:
                if ent_id == v_thermostat:
                    targets_virtual = True
                    break

            if (
                targets_virtual
                or domain != "climate"
                or service not in ("set_hvac_mode", "set_temperature", "set_fan_mode")
            ):
                return await original_async_call(
                    hass.services,
                    domain,
                    service,
                    service_data,
                    blocking,
                    context,
                    limit,
                    target,
                )

            for ent_id in entity_ids or []:
                state = hass.states.get(ent_id)
                if state:
                    new_state = state.state
                    new_attrs = dict(state.attributes)
                    if service == "set_hvac_mode":
                        new_state = service_data["hvac_mode"]
                        if new_state == HVACMode.HEAT:
                            new_attrs["hvac_action"] = HVACAction.HEATING
                        elif new_state == HVACMode.COOL:
                            new_attrs["hvac_action"] = HVACAction.COOLING
                        else:
                            new_attrs["hvac_action"] = HVACAction.OFF
                    elif service == "set_temperature":
                        new_attrs["temperature"] = service_data["temperature"]
                    elif service == "set_fan_mode":
                        new_attrs["fan_mode"] = service_data["fan_mode"]
                    hass.states.async_set(ent_id, new_state, new_attrs)
                    hass.bus.async_fire("state_changed", {"entity_id": ent_id})
            return

        with patch(
            "homeassistant.core.ServiceRegistry.async_call", side_effect=mock_async_call
        ):
            yield

    return _mock
