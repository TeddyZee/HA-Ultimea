"""Optional, explicitly configured X40 eARC volume proxy (no BLE SET)."""
from __future__ import annotations

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.exceptions import HomeAssistantError

from .const import Source
from .profiles import SKYWAVE_X40_MODEL

STEP = MediaPlayerEntityFeature.VOLUME_STEP
MUTE = MediaPlayerEntityFeature.VOLUME_MUTE


def bridge_features(device, tv_entity: str | None) -> MediaPlayerEntityFeature:
    """Only enable when both devices report the confirmed eARC path."""
    if (
        not isinstance(tv_entity, str)
        or not tv_entity.startswith("media_player.")
        or device.identity.model != SKYWAVE_X40_MODEL
        or not device.available
        or device.state.power is not True
        or device.state.source is not Source.EARC
    ):
        return MediaPlayerEntityFeature(0)
    state = device.hass.states.get(tv_entity)
    if (
        state is None
        or state.state in ("off", "standby", "unknown", "unavailable")
        or state.attributes.get("sound_output") != "external_arc"
    ):
        return MediaPlayerEntityFeature(0)
    return MediaPlayerEntityFeature(int(state.attributes.get("supported_features", 0))) & (STEP | MUTE)


async def bridge_call(device, tv_entity: str | None, service: str, mute: bool | None = None) -> None:
    """Use only the tested relative volume/mute HA actions, never raw BLE."""
    if service not in ("volume_up", "volume_down", "volume_mute"):
        raise HomeAssistantError("Unsupported eARC bridge action")
    flag = MUTE if service == "volume_mute" else STEP
    if not bridge_features(device, tv_entity) & flag:
        raise HomeAssistantError("ULTIMEA eARC control requires the configured TV and active eARC output")
    data = {"entity_id": tv_entity}
    if service == "volume_mute":
        if not isinstance(mute, bool):
            raise HomeAssistantError("Mute must be a boolean")
        data["is_volume_muted"] = mute
    await device.hass.services.async_call("media_player", service, data, blocking=True)
