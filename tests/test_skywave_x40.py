"""X40 remote evidence and strictly bounded experimental write tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_new_device_profiles import c, p
from test_style import code, device_with_peer


EVIDENCE = json.loads(
    (Path(__file__).parent / "fixtures/skywave_x40_v18_diagnostic.json").read_text()
)


REMOTE = json.loads((Path(__file__).parent / "fixtures/skywave_x40_v18_remote_cycle.json").read_text())

def test_x40_profile_is_exact_and_experimental():
    model = EVIDENCE["model"]
    profile = p.profile_for_model(model)
    assert profile.key == "skywave_x40"
    assert p.profile_for_model("  SKYWAVE x40  ") is profile
    assert p.profile_for_model("Skywave F40") is not profile
    assert p.profile_for_model("Skywave X40 Pro") is p.GENERIC_COMMON_PROFILE
    assert not profile.verified
    assert set(profile.wire_features) == {c.Feature.VOLUME, c.Feature.MUTE, c.Feature.SOURCE, c.Feature.SOUND_MODE, c.Feature.POWER}
    assert not profile.verified_features
    assert p.writable_features_for_model(model, list(c.Feature)) == set(profile.wire_features)
    assert p.can_turn_on(model, list(c.Feature))
    assert p.source_options_for_model(model) == ("eARC", "HDMI IN", "Optical", "Bluetooth", "USB")
    assert not profile.power_off_disconnect_fallback
    assert {f.value for f in profile.confirmed_read_features} == set(EVIDENCE["readable_features"])


def test_x40_only_observed_source_candidates():
    model = EVIDENCE["model"]
    observed = {int(raw): c.Source(source) for raw, source in REMOTE["observed_sources"].items()}
    for raw in range(256):
        assert p.decode_source_value(model, raw, info=True) is observed.get(raw)
        assert p.decode_source_value(model, raw, info=False) is observed.get(raw)
    for source in c.Source:
        assert p.source_value_for_model(model, source) == next((raw for raw, value in observed.items() if value is source), None)
    for raw, mode in REMOTE["observed_modes"].items():
        assert p.decode_sound_mode_value(model, int(raw)) is c.SoundMode(mode)
        assert p.sound_mode_value_for_model(model, c.SoundMode(mode)) == int(raw)
    assert p.sound_mode_value_for_model(model, c.SoundMode.SPORT) is None
    assert p.sound_mode_value_for_model("Skywave F40", c.SoundMode.STANDARD) is None


def test_x40_status_entities_and_unknown_source_readback(code):
    async def run():
        dev, peer = device_with_peer(code, model=EVIDENCE["model"])
        c = code.const
        dev.identity.protocol_version = EVIDENCE["protocol_version"]
        dev.restore_capabilities(features=[], raw_ability_flags=EVIDENCE["raw_ability_flags"])
        assert dev.identity.profile == "skywave_x40"
        # Synthetic INFO replies derived from the observed decoded state.
        peer.rx(1, c.INFO_VOLUME, bytes([EVIDENCE["raw_volume"]]))
        peer.rx(1, c.INFO_SOURCE, b"\x10")
        peer.rx(1, c.INFO_SOUND_MODE, bytes([EVIDENCE["raw_sound_mode"]]))
        peer.rx(1, c.INFO_MUTE, b"\x01")
        entry = SimpleNamespace(runtime_data=SimpleNamespace(device=dev))
        sensors, binary = [], []
        await code.sensor.async_setup_entry(None, entry, sensors.extend)
        await code.binary_sensor.async_setup_entry(None, entry, binary.extend)
        observed = {s._feature: s for s in sensors if hasattr(s, "_feature")}
        assert set(observed) == {
            c.Feature.VOLUME, c.Feature.SOURCE, c.Feature.SOUND_MODE,
            c.Feature.BRIGHTNESS, c.Feature.SCREEN_TIMEOUT, c.Feature.PROMPT_SOUND,
            c.Feature.AUTO_STANDBY,
        }
        dev.state.brightness = c.Brightness.MEDIUM
        dev.state.screen_timeout = c.ScreenTimeout.SECONDS_30
        dev.state.prompt_sound = c.PromptSound.MEDIUM
        dev.state.standby_minutes = 15
        assert observed[c.Feature.BRIGHTNESS].native_value == "medium"
        assert observed[c.Feature.SCREEN_TIMEOUT].native_value == "30_seconds"
        assert observed[c.Feature.PROMPT_SOUND].native_value == "medium"
        assert observed[c.Feature.AUTO_STANDBY].native_value == 15
        dev.state.brightness = None
        assert observed[c.Feature.BRIGHTNESS].native_value is None
        assert observed[c.Feature.VOLUME].native_value == EVIDENCE["raw_volume"]
        assert getattr(observed[c.Feature.VOLUME], "_attr_native_unit_of_measurement", None) is None
        assert observed[c.Feature.SOURCE].native_value == "eARC"
        assert observed[c.Feature.SOUND_MODE].native_value == "Movie"
        assert len(binary) == 1 and binary[0].is_on is False
        player = code.media_player.UltimeaMediaPlayer(dev, 100)
        assert not player.supported_features and player.source_list is None
        assert player.source == "eARC"
        peer.rx(2, c.CMD_SOURCE, b"\x02")
        assert observed[c.Feature.SOURCE].native_value == "Bluetooth"
        peer.rx(2, c.CMD_SOURCE, b"\xff")
        assert player.source is None and observed[c.Feature.SOURCE].native_value is None
        peer.rx(1, c.INFO_SOURCE, b"\x10")
        assert player.source == "eARC"
        peer.rx(1, c.INFO_SOURCE, b"\xff")
        assert player.source is None
        assert not peer.trace

    asyncio.run(run())


def test_x40_direct_setters_rejected_before_ble_io(code):
    async def run():
        dev, peer = device_with_peer(code, model=EVIDENCE["model"])
        c = code.const
        for method, argument in (
            (dev.async_set_volume, 11),
            (dev.async_set_mute, True),
            (dev.async_set_power, True),
            (dev.async_set_power, False),
            (dev.async_set_source, c.Source.EARC),
            (dev.async_set_sound_mode, c.SoundMode.MOVIE),
            (dev.async_set_brightness, c.Brightness.MEDIUM),
            (dev.async_set_screen_timeout, c.ScreenTimeout.SECONDS_30),
            (dev.async_set_prompt_sound, c.PromptSound.MEDIUM),
            (dev.async_set_standby_minutes, 15),
            (dev.async_set_xupmix, True),
            (dev.async_set_style_preset, "flat"),
        ):
            with pytest.raises(code.device.UltimeaCommandError):
                await method(argument)
        with pytest.raises(code.device.UltimeaCommandError):
            await dev.async_set_eq_band(0, 0)
        assert not peer.trace

    asyncio.run(run())



def test_x40_local_remote_capture_is_sanitized_and_read_only(code):
    from unittest.mock import patch
    dev, peer = device_with_peer(code, model=EVIDENCE["model"])
    c = code.const
    with patch.object(code.device._LOGGER, "debug") as log:
        peer.rx(c.GROUP_CONTROL, c.CMD_VOLUME, b"\x0a")
        log.assert_called_with("X40 local control push %02x:%02x payload=%s", 2, c.CMD_VOLUME, "0a")
        assert dev.state.raw_volume == 10
        log.reset_mock()
        peer.rx(c.GROUP_CAPABILITIES, 1, b"\x12\x34")
        peer.rx(c.GROUP_CONTROL, 0x0F, b"\x01")
        peer.rx(c.GROUP_CONTROL, c.CMD_VOLUME, b"\x01\x02")
        log.assert_not_called()
        assert not peer.trace

def test_x40_trial_requires_fresh_readback_and_never_retries(code):
    from unittest.mock import AsyncMock

    async def run():
        dev, peer = device_with_peer(code, model=EVIDENCE["model"])
        c = code.const
        dev.identity.firmware = "V18"
        dev.identity.protocol_version = 1
        assert dev.x40_trial_available
        dev.async_query = AsyncMock(side_effect=[b"\x0b", b"\x0a"])
        dev._async_request = AsyncMock()
        player = code.media_player.UltimeaMediaPlayer(dev, 100)
        flags = code.media_player.MediaPlayerEntityFeature
        assert player.supported_features == (flags.VOLUME_STEP | flags.VOLUME_MUTE | flags.SELECT_SOURCE | flags.SELECT_SOUND_MODE | flags.TURN_ON | flags.TURN_OFF)
        await dev.async_set_volume(10)
        dev._async_request.assert_awaited_once_with(2, c.CMD_VOLUME, b"\x0a", expected_data=b"\x0a", timeout=2.0)
        assert dev.async_query.await_count == 2

        for method, argument, current, expected, command in (
            (dev.async_set_mute, True, b"\x01", b"\x00", c.CMD_MUTE),
            (dev.async_set_source, c.Source.BLUETOOTH, b"\x10", b"\x02", c.CMD_SOURCE),
            (dev.async_set_sound_mode, c.SoundMode.MUSIC, b"\x01", b"\x02", c.CMD_SOUND_MODE),
            (dev.async_set_sound_mode, c.SoundMode.STANDARD, b"\x01", b"\x04", c.CMD_SOUND_MODE),
            (dev.async_set_source, c.Source.HDMI, b"\x10", b"\x05", c.CMD_SOURCE),
            (dev.async_set_source, c.Source.OPTICAL, b"\x10", b"\x01", c.CMD_SOURCE),
            (dev.async_set_source, c.Source.USB, b"\x10", b"\x04", c.CMD_SOURCE),
        ):
            dev.async_query.reset_mock()
            dev.async_query.side_effect = [current, expected]
            dev._async_request.reset_mock()
            await method(argument)
            dev._async_request.assert_awaited_once_with(2, command, expected, expected_data=expected, timeout=2.0)
            assert dev.async_query.await_count == 2

        dev.async_query.side_effect = [b"\x0b", b"\x0b"]
        dev._async_request.reset_mock()
        with pytest.raises(code.device.UltimeaCommandError):
            await dev.async_set_volume(10)
        assert dev._async_request.await_count == 1

        dev._async_request.reset_mock()
        dev.async_query.side_effect = [b"\x0b"]
        with pytest.raises(code.device.UltimeaCommandError):
            await dev.async_set_volume(9)
        for val in (101, 255):
            with pytest.raises(code.device.UltimeaCommandError):
                await dev.async_set_volume(val)
        dev._async_request.assert_not_awaited()
        # A step at raw 6 succeeds without relying on the cached volume.
        dev.async_query.side_effect = [b"\x06", b"\x07"]
        await dev.async_x40_adjust_volume(1)
        dev._async_request.assert_awaited_once_with(2, c.CMD_VOLUME, b"\x07", expected_data=b"\x07", timeout=2.0)
        dev._async_request.reset_mock()
        # Power uses its own live-connection guard, also in standby.
        dev.async_query.side_effect = [b"\x01", b"\x00"]
        await dev._async_x40_trial_write(c.Feature.POWER, c.CMD_POWER, b"\x00", 3.0)
        dev._async_request.assert_awaited_once_with(2, c.CMD_POWER, b"\x00", expected_data=b"\x00", timeout=3.0)
        dev._async_request.reset_mock()
        dev.state.power = False
        assert player.supported_features == (flags.TURN_ON | flags.TURN_OFF)
        dev.async_query.side_effect = [b"\x00", b"\x01"]
        await dev._async_x40_trial_write(c.Feature.POWER, c.CMD_POWER, b"\x01", 3.0)
        dev._async_request.assert_awaited_once_with(2, c.CMD_POWER, b"\x01", expected_data=b"\x01", timeout=3.0)
        dev._async_request.reset_mock()
        dev.identity.firmware = "V19"
        with pytest.raises(code.device.UltimeaCommandError):
            await dev.async_set_mute(True)
        dev._async_request.assert_not_awaited()
        assert player.supported_features == 0

    asyncio.run(run())
