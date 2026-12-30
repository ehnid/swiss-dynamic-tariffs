from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_API_KEY,
    CONF_METERING_CODE,
    CONF_PROVIDER,
    CONF_TARIFF,
    DOMAIN,
    PROVIDER_INNOSTROM,
)
from .exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderDataError,
)
from .providers.registry import (
    TARIFF_OPTIONS,
    TariffOption,
    create_provider,
    get_tariff_option,
)


_FEATURED_TARIFFS = ("bkw", "ckw", "groupe_e")


def _tariff_choices() -> list[str]:
    """Pin featured tariffs, then sort by utility and product separately."""
    remaining = sorted(
        (key for key in TARIFF_OPTIONS if key not in _FEATURED_TARIFFS),
        key=lambda key: TARIFF_OPTIONS[key].title.casefold().split(" – ", 1),
    )
    return [*_FEATURED_TARIFFS, *remaining]


class _TariffSelector(SelectSelector):
    """Keep display-only rows out of Home Assistant's validated tariff values."""

    def serialize(self) -> dict[str, Any]:
        """Add disabled headings only to the frontend representation."""
        config = super().serialize()["selector"]["select"]
        options = [
            {"value": key, "label": TARIFF_OPTIONS[key].title}
            for key in _tariff_choices()
        ]
        split = len(_FEATURED_TARIFFS)
        rows = [
            {"value": "featured", "label": "Most used tariffs", "disabled": True},
            *options[:split],
            {"value": "divider", "label": "─────────────────", "disabled": True},
            {"value": "other", "label": "Other tariffs", "disabled": True},
            *options[split:],
        ]
        return {"selector": {"select": {**config, "options": rows}}}


class SwissDynamicTariffsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow."""

    _option: TariffOption
    _reauth: ConfigEntry | None = None

    async def async_step_user(
        self,
        user_input: dict | None = None,
    ) -> ConfigFlowResult:
        """Handle the initial setup."""

        if user_input is not None:
            selection = user_input[CONF_PROVIDER]
            option = get_tariff_option(selection)
            if option.provider == PROVIDER_INNOSTROM:
                self._option = option
                return await self.async_step_credentials()

            await self.async_set_unique_id(f"{DOMAIN}_{option.key}")

            self._abort_if_unique_id_configured()

            return self.async_create_entry(
                title=option.title,
                data={
                    CONF_PROVIDER: option.provider,
                    CONF_TARIFF: option.tariff_name,
                },
            )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PROVIDER): _TariffSelector(
                        SelectSelectorConfig(
                            options=_tariff_choices(),
                            mode=SelectSelectorMode.DROPDOWN,
                            translation_key="tariff",
                        )
                    ),
                }
            ),
        )

    async def async_step_reauth(self, entry_data: dict) -> ConfigFlowResult:
        """Refresh a token without moving the existing sensors to another meter."""
        self._reauth = self._get_reauth_entry()
        self._option = get_tariff_option(entry_data[CONF_TARIFF])
        return await self.async_step_credentials()

    async def async_step_credentials(
        self, user_input: dict | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        option = self._option
        if user_input is not None:
            meter = (self._reauth.data if self._reauth else user_input)[
                CONF_METERING_CODE
            ].strip()
            token = user_input[CONF_API_KEY].strip()
            if (
                not meter
                or not token
                or not token.isprintable()
                or not token.isascii()
                or " " in token
            ):
                errors["base"] = "invalid_auth"
            else:
                await self.async_set_unique_id(f"{DOMAIN}_{option.provider}_{meter}")
                if not self._reauth:
                    self._abort_if_unique_id_configured()
                provider = create_provider(
                    option.provider,
                    async_get_clientsession(self.hass),
                    option.tariff_name,
                    metering_code=meter,
                    token=token,
                )
                try:
                    await provider.async_get_tariffs()
                except ProviderAuthenticationError:
                    errors["base"] = "invalid_auth"
                except ProviderConnectionError:
                    errors["base"] = "cannot_connect"
                except ProviderDataError:
                    errors["base"] = "invalid_data"
                else:
                    if self._reauth:
                        return self.async_update_reload_and_abort(
                            self._reauth, data_updates={CONF_API_KEY: token}
                        )
                    return self.async_create_entry(
                        title=option.title,
                        data={
                            CONF_PROVIDER: option.provider,
                            CONF_TARIFF: option.tariff_name,
                            CONF_METERING_CODE: meter,
                            CONF_API_KEY: token,
                        },
                    )
        fields = {}
        if not self._reauth:
            fields[vol.Required(CONF_METERING_CODE)] = str
        fields[vol.Required(CONF_API_KEY)] = TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={"tariff": option.title},
        )
