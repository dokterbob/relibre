"""Connection lifecycle, decrypt plumbing and stale-data tests.

Only the BLE layer is faked; config entries, reloads and timers are HA's own.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.libre2.const import DOMAIN
from libre2_ble import NOTIFY_CHAR_UUID, WRITE_CHAR_UUID, streaming_unlock_payload

from .common import ADDRESS, PATCH_INFO, UID, VALID_USER_INPUT, build_packet_chunks

ENTRY_DATA = {
    **VALID_USER_INPUT,
    "calibration": {"i1": 0, "i2": 300, "i3": 0, "i4": 4096, "i5": 0, "i6": 6000},
}


class FakeClient:
    def __init__(self, fail: str | None = None) -> None:
        self.fail = fail
        self.calls: list = []
        self.disconnected = False

    async def write_gatt_char(self, char, data, response=None):
        self.calls.append(("write", char, bytes(data), response))
        if self.fail == "write":
            raise OSError("write failed")

    async def start_notify(self, char, handler):
        self.calls.append(("notify", char))
        if self.fail == "notify":
            raise OSError("notify failed")

    async def stop_notify(self, char):
        pass

    async def disconnect(self):
        self.disconnected = True


@pytest.fixture
def ble():
    """Hand out a new FakeClient per connection; set ble.fail to break logins."""
    state = MagicMock(clients=[], fail=None)

    async def establish(**_kwargs):
        # Turn a runaway reconnect/reload loop into a failure, not a hang.
        if len(state.clients) >= 10:
            raise asyncio.CancelledError
        client = FakeClient(state.fail)
        state.clients.append(client)
        return client

    mod = "custom_components.libre2.device."
    with (
        patch(mod + "establish_connection", side_effect=establish),
        patch(mod + "bluetooth.async_ble_device_from_address") as state.find,
        patch(mod + "bluetooth.async_register_callback"),
        patch(mod + "asyncio.sleep", AsyncMock()) as state.sleep,
    ):
        yield state


@pytest.fixture
async def setup(hass: HomeAssistant, ble):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS, data=ENTRY_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    yield entry
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)


def feed(device, **kwargs) -> None:
    for chunk in build_packet_chunks(UID, **kwargs):
        device._notification_handler(MagicMock(), bytearray(chunk))


def glucose(hass: HomeAssistant) -> str:
    (state,) = (
        s for s in hass.states.async_all("sensor") if s.entity_id.endswith("_glucose")
    )
    return state.state


async def test_login_then_subscribe(hass, setup, ble) -> None:
    (client,) = ble.clients
    # First login uses count 1, with response, before subscribing (as DiaBLE).
    assert client.calls == [
        ("write", WRITE_CHAR_UUID, streaming_unlock_payload(UID, PATCH_INFO, 42, 1), True),
        ("notify", NOTIFY_CHAR_UUID),
    ]


async def test_persisting_count_does_not_reload(hass, setup, ble) -> None:
    """Regression (G3): persisting the count reloaded the entry after every login."""
    device = setup.runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    assert setup.data["unlock_count"] == 1
    assert len(ble.clients) == 1
    assert setup.runtime_data is device
    assert not setup.update_listeners


async def test_packet_updates_entities(hass, setup) -> None:
    assert glucose(hass) == "unavailable"
    feed(setup.runtime_data, raw_glucose=1500)
    assert setup.runtime_data.latest_packet.current.raw_glucose == 1500
    assert float(glucose(hass)) > 0


async def test_partial_packet_resyncs(hass, setup) -> None:
    device = setup.runtime_data
    device._notification_handler(MagicMock(), bytearray(20))
    feed(device, raw_glucose=1234)
    assert device.latest_packet.current.raw_glucose == 1234


async def test_silent_link_goes_unavailable_and_reconnects(hass, setup, ble) -> None:
    """Regression (G3): an old reading stayed visible if notifications stopped."""
    feed(setup.runtime_data)
    assert glucose(hass) != "unavailable"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=151))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert glucose(hass) == "unavailable"
    assert ble.clients[0].disconnected
    assert len(ble.clients) == 2


async def test_reconnect_uses_new_client_and_count(hass, setup, ble) -> None:
    device = setup.runtime_data
    feed(device)
    device._disconnected_callback(ble.clients[0])
    assert glucose(hass) == "unavailable"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(ble.clients) == 2
    assert setup.data["unlock_count"] == 2
    device._disconnected_callback(ble.clients[0])  # late event from the old client
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(ble.clients) == 2


@pytest.mark.parametrize("step", ["write", "notify"])
async def test_failed_login_releases_link(hass, setup, ble, step) -> None:
    """Regression (G3): a client that failed after connecting was leaked."""
    device = setup.runtime_data
    ble.fail = step

    async def recover(_delay):
        if len(ble.clients) >= 3:
            ble.fail = None

    ble.sleep.side_effect = recover
    device._disconnected_callback(ble.clients[0])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(ble.clients) == 4
    assert all(c.disconnected for c in ble.clients[1:3])
    assert not ble.clients[3].disconnected


async def test_backoff_grows_until_a_valid_packet(hass, setup, ble) -> None:
    device = setup.runtime_data
    for _ in range(3):  # sensor accepts the link, then drops it (login rejected)
        device._disconnected_callback(ble.clients[-1])
        await hass.async_block_till_done(wait_background_tasks=True)
    # asyncio.sleep is patched globally; ignore HA's own zero-length yields.
    delays = [c.args[0] for c in ble.sleep.await_args_list if c.args[0] >= 1]
    assert delays == [5, 10, 20]
    feed(device)
    assert device._backoff == 0


async def test_unload_disconnects(hass, setup, ble) -> None:
    assert await hass.config_entries.async_unload(setup.entry_id)
    assert ble.clients[0].disconnected


async def test_reconfigure_keeps_calibration_and_newer_count(hass, setup, ble) -> None:
    result = await setup.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {k: v for k, v in VALID_USER_INPUT.items() if k != "address"},
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert setup.data["calibration"] == ENTRY_DATA["calibration"]
    assert setup.data["unlock_count"] == 2  # was 1; not reset to the entered 0


async def test_secrets_not_logged(hass, setup, caplog) -> None:
    feed(setup.runtime_data)
    ours = "\n".join(r.getMessage() for r in caplog.records if "libre2" in r.name)
    for secret in (UID.hex(), PATCH_INFO.hex(), ADDRESS):
        assert secret.lower() not in ours.lower()
