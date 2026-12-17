"""Owner-confirmed X40 status evidence; never authorize guessed writes."""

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


def test_x40_profile_is_exact_and_readonly():
    model = EVIDENCE["model"]
    profile = p.profile_for_model(model)
    assert profile.key == "skywave_x40"
    assert p.profile_for_model("  SKYWAVE x40  ") is profile
    assert p.profile_for_model("Skywave F40") is not profile
    assert p.profile_for_model("Skywave X40 Pro") is p.GENERIC_COMMON_PROFILE
    assert not profile.verified
    assert not profile.wire_features
    assert not profile.verified_features
    assert not p.writable_features_for_model(model, list(c.Feature))
    assert not p.can_turn_on(model, list(c.Feature))
    assert not p.source_options_for_model(model)
    assert not profile.power_off_disconnect_fallback
    assert {f.value for f in profile.confirmed_read_features} == set(EVIDENCE["readable_features"])


def test_x40_status_values_never_become_source_writes():
    model = EVIDENCE["model"]
    observed = {int(raw): c.Source(source) for raw, source in EVIDENCE["observed_sources"].items()}
    for raw in range(256):
        assert p.decode_source_value(model, raw, info=True) is observed.get(raw)
        assert p.decode_source_value(model, raw, info=False) is observed.get(raw)
    for source in c.Source:
        assert p.source_value_for_model(model, source) is None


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
        assert set(observed) == {c.Feature.VOLUME, c.Feature.SOURCE, c.Feature.SOUND_MODE}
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
