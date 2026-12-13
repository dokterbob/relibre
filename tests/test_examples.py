"""Run the YAML in examples/ in Home Assistant, one simulated minute at a time.

All glucose curves are made up.
"""

from __future__ import annotations

import math
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from homeassistant.core import CoreState, HomeAssistant, State
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
    mock_restore_cache_with_extra_data,
)

from libre2_ble import Libre2Packet

from .test_init import ble, feed, setup  # noqa: F401 - fixtures

EXAMPLES = Path(__file__).parent.parent / "examples"
SOURCE = "sensor.example_glucose"
STATUS = "sensor.pet_glucose_status"
LOW = "low"
HEADING = "heading_low"
MGDL = {"unit_of_measurement": "mg/dL"}
# The tracker runs at second 0 and the alerts at second 30; the steps fall in between.
START = datetime(2026, 1, 15, 8, 59, 45, tzinfo=dt_util.UTC)


class Pet:
    """Drives the package: one call to minute() is one reading and one minute."""

    def __init__(self, hass: HomeAssistant, freezer, tmp_path: Path) -> None:
        self.hass = hass
        self.freezer = freezer
        self.config_dir = tmp_path
        self.settings: dict = {}
        self.attributes = MGDL
        self.source = SOURCE
        self.alerts: list = []

    async def load(self, source: str | None = SOURCE) -> None:
        # Only the last step is replaced: everything up to the notification is real.
        self.alerts = async_mock_service(self.hass, "persistent_notification", "create")
        hass = self.hass
        hass.config.config_dir = str(self.config_dir)
        shutil.copytree(
            EXAMPLES / "blueprints", self.config_dir / "blueprints", dirs_exist_ok=True
        )
        config = load_yaml(EXAMPLES / "packages" / "pet_glucose.yaml")
        config["template"][0]["variables"]["settings"].update(self.settings)
        for domain in config:
            assert await async_setup_component(hass, domain, config), domain
        await hass.async_block_till_done()
        assert len(hass.states.async_entity_ids("automation")) == 5
        if source:
            await self.set_source(source)

    async def set_source(self, entity_id: str) -> None:
        self.source = entity_id
        await self.hass.services.async_call(
            "input_text",
            "set_value",
            {"entity_id": "input_text.pet_glucose_source", "value": entity_id},
            blocking=True,
        )

    async def minute(self, value: float | str | None = None) -> None:
        """Set a reading (None: the source does not report), then let a minute pass."""
        if value is not None:
            self.hass.states.async_set(self.source, str(value), self.attributes)
        for _ in range(2):
            self.freezer.tick(30)
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.hass.async_block_till_done()

    async def minutes(self, count: int, value: float | str | None = None) -> None:
        for _ in range(count):
            await self.minute(value)

    async def ramp(self, start: float, end: float, count: int) -> None:
        for i in range(1, count + 1):
            await self.minute(round(start + (end - start) * i / count, 1))

    async def run(self, script: str) -> None:
        await self.hass.services.async_call("script", script, blocking=True)
        await self.hass.async_block_till_done()

    async def acknowledge(self, name: str) -> None:
        await self.hass.services.async_call(
            "input_button",
            "press",
            {"entity_id": f"input_button.pet_ack_{name}"},
            blocking=True,
        )
        await self.hass.async_block_till_done()

    @property
    def status(self) -> str:
        return self.hass.states.get(STATUS).state

    def attr(self, name: str):
        return self.hass.states.get(STATUS).attributes.get(name)

    def on(self, name: str) -> bool:
        state = self.hass.states.get(f"binary_sensor.pet_glucose_{name}").state
        assert state in ("on", "off")
        return state == "on"

    def count(self, text: str) -> int:
        """Number of notifications with this text in the title."""
        return sum(text in c.data["title"].lower() for c in self.alerts)


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The time patterns in the examples run until Home Assistant stops."""
    return True


@pytest.fixture
async def pet(hass: HomeAssistant, freezer, tmp_path) -> Pet:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(START)
    return Pet(hass, freezer, tmp_path)


# --- heading low -----------------------------------------------------------------


async def test_slow_fall_alerts_while_reading_is_still_fine(pet: Pet) -> None:
    """110 mg/dL in 75 minutes, then flat for 15: the last 15 minutes look harmless."""
    await pet.load()
    rng = random.Random(1)
    for _ in range(50):
        await pet.minute(215 + rng.gauss(0, 4))
    assert pet.status == "ok"
    assert pet.count("heading low") == 0
    for i in range(75):
        await pet.minute(215 - 110 * (i + 1) / 75 + rng.gauss(0, 4))
    for _ in range(15):
        await pet.minute(105 + rng.gauss(0, 4))
    assert pet.on(HEADING)
    assert pet.status == "heading low"
    assert pet.attr("glucose") > 90
    assert pet.count("heading low") >= 1
    assert "mmol/L" in pet.alerts[0].data["message"]


@pytest.mark.parametrize(
    "curve",
    [
        pytest.param(lambda i: 100, id="flat"),
        pytest.param(lambda i: 260 - i, id="falling, far from low"),
        pytest.param(lambda i: 110 + 12 * math.sin(i / 6), id="waves"),
        pytest.param(lambda i: 90 + i, id="rising"),
    ],
)
async def test_no_low_alert_on_harmless_noisy_curves(pet: Pet, curve) -> None:
    await pet.load()
    rng = random.Random(2)
    for i in range(100):
        await pet.minute(curve(i) + rng.gauss(0, 4))
    assert pet.status == "ok"
    assert pet.count("") == 0


async def test_gap_in_the_data_does_not_end_the_alert(pet: Pet) -> None:
    await pet.load()
    await pet.ramp(200, 110, 75)
    assert pet.on(HEADING)
    for value in ["unavailable"] * 30 + [100] * 3:
        await pet.minute(value)
        assert pet.on(HEADING)


async def test_low_reading_alerts_without_any_history(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(2, 65)
    assert pet.status == "low"
    assert pet.count("low") == 1


async def test_mmol_settings_and_source(pet: Pet) -> None:
    pet.settings = {
        "unit": "mmol/L", "low_level": 3.9, "recovered_level": 5.0,
        "food_min_rise": 0.5, "drop_after_recovery": 1.4, "drop_only_below": 8.3,
    }
    pet.attributes = {"unit_of_measurement": "mmol/L"}
    await pet.load()
    await pet.minutes(50, 5.6)
    assert pet.status == "ok"
    assert pet.attr("glucose") == 100.8
    await pet.minutes(2, 3.8)
    assert pet.status == "low"


# --- not recovering --------------------------------------------------------------


async def test_not_recovering_after_food(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(5, 60)
    await pet.run("pet_log_food")
    await pet.minutes(13, 61)
    assert not pet.on("not_recovering")
    await pet.minutes(3, 61)
    assert pet.on("not_recovering")
    assert pet.count("no recovery") == 1


async def test_recovering_after_food_is_quiet(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(5, 60)
    await pet.run("pet_log_food")
    await pet.ramp(60, 110, 40)
    await pet.minutes(60, 110)
    assert pet.count("no recovery") == 0


async def test_food_without_a_low_is_quiet(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(10, 120)
    await pet.run("pet_log_food")
    await pet.minutes(40, 120)
    assert pet.count("") == 0


async def test_no_readings_after_food_is_not_a_recovery(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(5, 60)
    await pet.run("pet_log_food")
    await pet.minute(60)
    await pet.minutes(17, "unavailable")
    assert pet.on("not_recovering")
    assert pet.on(LOW)  # keeps its last answer instead of going quiet
    assert pet.count("no recovery") >= 1


async def test_rise_that_was_not_followed_to_the_end_is_not_a_recovery(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(5, 60)
    await pet.run("pet_log_food")
    await pet.ramp(60, 75, 9)
    assert pet.attr("rise_since_food") >= 9
    await pet.minutes(8, "unavailable")
    assert pet.on("not_recovering")


# --- dropping again --------------------------------------------------------------


async def _low_then_recovered(pet: Pet) -> None:
    await pet.load()
    await pet.run("pet_log_insulin")
    await pet.ramp(90, 60, 10)
    await pet.ramp(60, 140, 40)
    assert pet.attr("recovered_at")
    assert not pet.on("dropping_again")


async def test_dropping_again(pet: Pet) -> None:
    await _low_then_recovered(pet)
    await pet.ramp(140, 105, 25)
    assert pet.on("dropping_again")
    assert pet.count("dropping again") >= 1


async def test_steady_after_recovery_is_quiet(pet: Pet) -> None:
    await _low_then_recovered(pet)
    rng = random.Random(3)
    for _ in range(90):
        await pet.minute(135 + rng.gauss(0, 4))
    assert pet.count("dropping again") == 0


@pytest.mark.parametrize(
    ("hours_ago", "expected"),
    [(None, True), (2, True), (14, False), (30, True)],
    ids=["never logged", "active", "worn off", "log not kept up"],
)
async def test_insulin_log(pet: Pet, hours_ago, expected) -> None:
    """Only a recent enough entry can rule insulin out."""
    await pet.load()
    if hours_ago is not None:
        await pet.hass.services.async_call(
            "input_datetime",
            "set_datetime",
            {
                "entity_id": "input_datetime.pet_last_insulin",
                "timestamp": dt_util.utcnow().timestamp() - hours_ago * 3600 + 1,
            },
            blocking=True,
        )
    await pet.ramp(90, 60, 10)
    await pet.ramp(60, 140, 40)
    await pet.ramp(140, 105, 25)
    assert pet.on("dropping_again") is expected


async def test_unset_insulin_helper_is_not_a_log_entry(pet: Pet, freezer) -> None:
    """Home Assistant sets a new date helper to midnight, here 15 hours ago."""
    freezer.move_to(START + timedelta(hours=6))
    await pet.load()
    assert pet.hass.states.get("input_datetime.pet_last_insulin").state.endswith("00:00:00")
    await pet.minute(120)
    assert pet.attr("insulin_may_be_active") is True


async def test_dropping_again_without_readings(pet: Pet) -> None:
    await _low_then_recovered(pet)
    await pet.ramp(140, 105, 25)
    await pet.minutes(16, "unavailable")
    assert pet.on("dropping_again")
    assert pet.on("no_data")


# --- no data ---------------------------------------------------------------------


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
async def test_no_data(pet: Pet, state) -> None:
    """None: the entity silently stops reporting, but still shows its last value."""
    await pet.load()
    await pet.minutes(50, 120)
    assert pet.status == "ok"
    await pet.minutes(8, state)
    assert pet.status == "waiting for a reading"
    assert pet.count("") == 0  # a short dropout is not worth an alert
    await pet.minutes(10, state)
    assert pet.status == "no data"
    assert pet.count("no glucose data") == 1


async def test_steady_value_is_not_missing_data(pet: Pet) -> None:
    """Writing the same value again is a new reading, though not a state change."""
    await pet.load()
    await pet.minutes(50, 120)
    assert pet.status == "ok"
    assert pet.count("") == 0


@pytest.mark.parametrize(
    ("source", "attributes", "reason"),
    [
        (None, MGDL, "not set or does not exist"),
        ("sensor.removed_glucose", MGDL, "not set or does not exist"),
        (SOURCE, {"unit_of_measurement": "mg/dL/min"}, "not in mg/dL or mmol/L"),
    ],
)
async def test_bad_source_alerts(pet: Pet, source, attributes, reason) -> None:
    await pet.load(source)
    pet.source, pet.attributes = SOURCE, attributes
    await pet.minutes(2, 120)
    assert pet.status == "no data"
    assert reason in pet.alerts[0].data["message"]


@pytest.mark.parametrize(
    "settings",
    [{"low_level": 3.9}, {"unit": "mmol/L"}, {"unit": "mgdl"}],
)
async def test_bad_settings_alert(pet: Pet, settings) -> None:
    """Thresholds in the wrong unit would never trigger, so they must be reported."""
    pet.settings = settings
    await pet.load()
    await pet.minutes(3, 120)
    assert pet.on("no_data")
    assert pet.count("no glucose data") == 1


async def test_new_sensor_does_not_look_like_a_trend(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(40, 200)
    await pet.set_source("sensor.example_2_glucose")
    await pet.minutes(50, 120)
    assert pet.attr("rate") == 0
    assert pet.count("") == 0


# --- repeating, acknowledging, restarting ----------------------------------------


async def test_repeats_until_acknowledged_then_comes_back(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(21, 60)
    assert 4 <= pet.count("low") <= 5
    await pet.acknowledge("low")
    pet.alerts.clear()
    await pet.minutes(13, 60)
    assert pet.count("low") == 0
    await pet.minutes(5, 60)
    assert pet.count("low") >= 1


async def test_acknowledge_from_phone_only_silences_that_alert(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(2, 60)
    ack_action = pet.alerts[0].data["notification_id"].upper()
    pet.hass.bus.async_fire("mobile_app_notification_action", {"action": ack_action})
    await pet.hass.async_block_till_done()
    pet.alerts.clear()
    await pet.minutes(13, "unavailable")
    assert pet.count("low") == 0
    await pet.minutes(6, "unavailable")
    assert pet.count("no glucose data") == 1


async def test_acknowledging_does_not_cover_the_next_low(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(3, 60)
    await pet.acknowledge("low")
    await pet.minutes(10, 120)
    assert not pet.on(LOW)
    pet.alerts.clear()
    await pet.minutes(6, 60)
    assert pet.count("low") >= 1


async def test_acknowledging_heading_low_does_not_silence_the_low(pet: Pet) -> None:
    await pet.load()
    await pet.ramp(200, 110, 75)
    assert pet.on(HEADING)
    await pet.acknowledge("heading_low")
    pet.alerts.clear()
    await pet.ramp(110, 75, 5)
    assert pet.count("") == 0
    await pet.minute(65)
    assert pet.on(LOW) and not pet.on(HEADING)
    assert pet.count("glucose low") == 1


async def test_flapping_does_not_multiply_alerts(pet: Pet) -> None:
    await pet.load()
    for i in range(30):
        await pet.minute(68 if i % 2 else 85)
    assert 1 <= pet.count("low") <= 7


async def test_restart_keeps_history_and_alerts_again(pet: Pet) -> None:
    """Saved state in, no readings yet: the projection and the alert must survive."""
    hass = pet.hass
    now = dt_util.utcnow().timestamp()
    samples = [[int(now) - 60 * i, 105 + 1.2 * i] for i in range(59, 2, -1)]
    attributes = {
        "low": False, "heading_low": True, "not_recovering": False, "dropping_again": False,
        "no_data": False, "low_since": None, "last_low": None, "recovered_at": None,
        "peak": None, "source": SOURCE, "samples": samples, "updated": int(now) - 180,
    }
    hass.set_state(CoreState.starting)
    stored = {"native_value": "heading low", "native_unit_of_measurement": None}
    mock_restore_cache_with_extra_data(
        hass,
        [
            (State(STATUS, "heading low", attributes), stored),
            (State("input_text.pet_glucose_source", SOURCE), {}),
            (
                State(
                    "input_button.pet_ack_heading_low",
                    (START - timedelta(minutes=5)).isoformat(),
                ),
                {},
            ),
            (
                State(
                    "automation.pet_glucose_alert_heading_low",
                    "off",
                    {"last_triggered": (START - timedelta(minutes=6)).isoformat()},
                ),
                {},
            ),
        ],
    )
    await pet.load(source=None)
    hass.set_state(CoreState.running)
    hass.bus.async_fire("homeassistant_start")
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()
    await pet.minutes(2, "unavailable")
    assert len(pet.attr("samples")) > 50
    assert pet.on(HEADING)
    assert pet.count("low") == 1


async def test_broken_problem_sensor_alerts(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(3, 120)
    pet.hass.states.async_set("binary_sensor.pet_glucose_dropping_again", "unavailable")
    await pet.minutes(4, 120)
    assert pet.count("dropping again") == 1
    assert "cannot be evaluated" in pet.alerts[0].data["message"]


async def test_missing_tracker_never_looks_fine(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(3, 120)
    pet.hass.states.async_set(STATUS, "unavailable")
    await pet.hass.async_block_till_done()
    for name in (LOW, HEADING, "not_recovering", "dropping_again", "no_data"):
        state = pet.hass.states.get(f"binary_sensor.pet_glucose_{name}").state
        assert state == "unavailable"


async def test_tracker_that_stops_updating_alerts(pet: Pet) -> None:
    await pet.load()
    await pet.minutes(3, 120)
    state = pet.hass.states.get(STATUS)
    stale = {**state.attributes, "updated": state.attributes["updated"] - 1000}
    pet.hass.states.async_set(STATUS, "ok", stale)
    await pet.hass.async_block_till_done()
    assert pet.on("no_data")


# --- together with the integration -----------------------------------------------


async def test_with_the_real_entities(hass, setup, pet: Pet) -> None:  # noqa: F811
    """The entity named in the README, fed by encrypted packets through the integration."""
    device = setup.runtime_data
    glucose = f"sensor.{device.sensor.serial.lower()}_glucose"
    assert hass.states.get(glucose)
    await pet.load(glucose)
    for _ in range(3):
        feed(device)
        await pet.minute()
    assert isinstance(device.latest_packet, Libre2Packet)
    assert pet.attr("glucose") == device.latest_packet.current.value_mgdl
    assert not pet.on("no_data")
    await pet.minutes(3)
    assert hass.states.get(glucose).state == "unavailable"
    await pet.minutes(14)
    assert pet.on("no_data")
