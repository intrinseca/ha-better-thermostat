"""Config flow for Better Thermostat (Virtual) integration."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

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


class BetterThermostatConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Better Thermostat (Virtual)."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            name = user_input.get("name")
            return self.async_create_entry(title=name, data=user_input)

        data_schema = vol.Schema(
            {
                vol.Required("name"): str,
                vol.Optional(CONF_AREA): selector.AreaSelector(),
                vol.Optional(CONF_TEMP_SENSOR): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="sensor", device_class="temperature"
                    )
                ),
                vol.Optional(CONF_HEATING_THERMOSTATS): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="climate", multiple=True)
                ),
                vol.Optional(CONF_COOLING_THERMOSTATS): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="climate", multiple=True)
                ),
                vol.Optional(CONF_HEAT_COOL_THERMOSTATS): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="climate", multiple=True)
                ),
                vol.Optional(CONF_WINDOWS): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
                ),
                vol.Optional(CONF_HYSTERESIS, default=DEFAULT_HYSTERESIS): vol.Coerce(
                    float
                ),
            }
        )

        return self.async_show_form(
            step_id="user", data_schema=data_schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return BetterThermostatOptionsFlowHandler(config_entry)


class BetterThermostatOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for Better Thermostat (Virtual)."""

    def __init__(self, config_entry):
        """Initialize options flow."""

    async def async_step_init(self, user_input=None):
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self.config_entry.data, **self.config_entry.options}

        schema_dict = {}

        if current.get(CONF_AREA):
            schema_dict[vol.Optional(CONF_AREA, default=current[CONF_AREA])] = (
                selector.AreaSelector()
            )
        else:
            schema_dict[vol.Optional(CONF_AREA)] = selector.AreaSelector()

        if current.get(CONF_TEMP_SENSOR):
            schema_dict[
                vol.Optional(CONF_TEMP_SENSOR, default=current[CONF_TEMP_SENSOR])
            ] = selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="temperature"
                )
            )
        else:
            schema_dict[vol.Optional(CONF_TEMP_SENSOR)] = selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="temperature"
                )
            )

        schema_dict[
            vol.Optional(
                CONF_HEATING_THERMOSTATS,
                default=current.get(CONF_HEATING_THERMOSTATS, []),
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="climate", multiple=True)
        )

        schema_dict[
            vol.Optional(
                CONF_COOLING_THERMOSTATS,
                default=current.get(CONF_COOLING_THERMOSTATS, []),
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="climate", multiple=True)
        )

        schema_dict[
            vol.Optional(
                CONF_HEAT_COOL_THERMOSTATS,
                default=current.get(CONF_HEAT_COOL_THERMOSTATS, []),
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="climate", multiple=True)
        )

        schema_dict[
            vol.Optional(
                CONF_WINDOWS,
                default=current.get(CONF_WINDOWS, []),
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
        )

        schema_dict[
            vol.Optional(
                CONF_HYSTERESIS,
                default=current.get(CONF_HYSTERESIS, DEFAULT_HYSTERESIS),
            )
        ] = vol.Coerce(float)

        data_schema = vol.Schema(schema_dict)

        return self.async_show_form(step_id="init", data_schema=data_schema)
