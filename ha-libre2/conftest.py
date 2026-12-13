"""Pytest configuration for the Libre 2 integration tests."""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading of the custom_components/libre2 integration in tests."""
    yield


@pytest.fixture(autouse=True)
async def auto_enable_bluetooth(enable_bluetooth):
    """Set up a mocked Home Assistant Bluetooth stack for every test.

    Our integration declares ``bluetooth_adapters`` as a dependency, so HA will
    try to set up the Bluetooth stack whenever a config entry is created. This
    fixture provides the mocked stack PHACC ships so no real adapter is touched.
    """
    yield
