"""Contract, setup and credential renewal for InnoStrom."""

from __future__ import annotations

from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.swiss_dynamic_tariffs.const import DOMAIN, INNOSTROM_API_URL
from custom_components.swiss_dynamic_tariffs.exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderDataError,
)
from custom_components.swiss_dynamic_tariffs.providers.innostrom import (
    InnoStromProvider,
    PRODUCTS,
)
from custom_components.swiss_dynamic_tariffs.providers.registry import (
    create_provider,
    get_tariff_option,
)

CREDENTIALS = {"metering_code": "CH123", "api_key": "example"}
WORK = {"unit": "CHF_kWh", "component": "work"}
SLOT = {
    "start_timestamp": "2027-01-01T01:00:00Z",
    "end_timestamp": "2027-01-01T01:15:00Z",
    "electricity": [{**WORK, "value": 0.11}],
    "grid": [
        {"component": "power", "unit": "CHF_kW_m", "value": 99},
        {**WORK, "value": 0.04},
    ],
    "dso": [{**WORK, "value": 0.08}],
    "integrated": [{**WORK, "value": 0.19}],
    "feed_in": [{**WORK, "value": -0.01}],
}
RESPONSE = {
    "status": "ok",
    "publication_timestamp": "2026-12-31T16:00:00Z",
    "prices": [SLOT],
}


def session_for(status: int, data: object) -> Mock:
    session = Mock()
    response = Mock(status=status, json=AsyncMock(return_value=data))
    session.get.return_value.__aenter__ = AsyncMock(return_value=response)
    session.get.return_value.__aexit__ = AsyncMock(return_value=None)
    return session


@pytest.mark.parametrize("key", PRODUCTS)
async def test_innostrom_contract(key: str) -> None:
    session = session_for(200, RESPONSE)
    option = get_tariff_option(key)
    provider = create_provider(
        option.provider,
        session,
        option.tariff_name,
        metering_code="CH123",
        token="example",
    )
    (period,) = await provider.async_get_tariffs()
    args, kwargs = session.get.call_args
    assert args == (INNOSTROM_API_URL,)
    assert kwargs["headers"] == {"Authorization": "Bearer example"}
    assert kwargs["allow_redirects"] is False
    assert kwargs["params"]["metering_code"] == "CH123"
    assert kwargs["params"]["tariff_type"] == "all"
    assert "tariff_name" not in kwargs["params"]
    assert period.grid_usage == 0.04
    assert period.grid == 0.08
    assert period.electricity == 0.11
    assert period.integrated == 0.19
    assert period.feed_in == -0.01
    assert period.seconds == 900
    assert provider.published_at.isoformat() == "2026-12-31T16:00:00+00:00"


@pytest.mark.parametrize(
    ("status", "data", "error"),
    [
        (401, {}, ProviderAuthenticationError),
        (403, {}, ProviderAuthenticationError),
        (500, {}, ProviderConnectionError),
        (200, {"status": "error"}, ProviderDataError),
        (
            200,
            {**RESPONSE, "prices": [{**SLOT, "grid": [{"component": "unknown"}]}]},
            ProviderDataError,
        ),
        (
            200,
            {
                **RESPONSE,
                "prices": [
                    {**SLOT, "grid": [{**WORK, "unit": "EUR_kWh", "value": 10}]}
                ],
            },
            ProviderDataError,
        ),
    ],
)
async def test_failures(status: int, data: object, error: type[Exception]) -> None:
    provider = InnoStromProvider(session_for(status, data), "ega", "CH123", "example")
    with pytest.raises(error):
        await provider.async_get_tariffs()


async def test_credentials_and_reauth(hass: HomeAssistant) -> None:
    flow = hass.config_entries.flow
    start = await flow.async_init(
        DOMAIN,
        context={"source": "user"},
        data={"provider": "ega", "create_dashboard": False},
    )
    assert start["step_id"] == "credentials"
    with patch.object(
        InnoStromProvider, "async_get_tariffs", side_effect=ProviderAuthenticationError
    ):
        retry = await flow.async_configure(start["flow_id"], CREDENTIALS)
    assert retry["errors"] == {"base": "invalid_auth"}
    with patch.object(InnoStromProvider, "async_get_tariffs", return_value=[]):
        result = await flow.async_configure(start["flow_id"], CREDENTIALS)
        await hass.async_block_till_done()
        entry = result["result"]
        assert entry.data["tariff"] == "ega"
        assert entry.data["create_dashboard"] is False
        assert entry.data["api_key"] == "example"
        coordinator = hass.data[DOMAIN][entry.entry_id]
        with (
            patch.object(
                coordinator.provider,
                "async_get_tariffs",
                side_effect=ProviderAuthenticationError,
            ),
            pytest.raises(ConfigEntryAuthFailed),
        ):
            await coordinator._async_update_data()
        step = await flow.async_init(
            DOMAIN,
            context={"source": "reauth", "entry_id": entry.entry_id},
            data=entry.data,
        )
        assert step["step_id"] == "credentials"
        done = await flow.async_configure(step["flow_id"], {"api_key": "replacement"})
        await hass.async_block_till_done()
        assert done["reason"] == "reauth_successful"
        assert entry.data["api_key"] == "replacement"
        assert entry.data["create_dashboard"] is False
        assert entry.data["metering_code"] == "CH123"
