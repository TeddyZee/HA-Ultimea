"""Explicit actions for the D80's captured Style corners and neutral center."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UltimeaRuntimeData
from .const import CONF_EARC_TV, Feature
from .earc import MUTE, STEP, bridge_call, bridge_features
from .profiles import SKYWAVE_X40_MODEL
from .device import UltimeaError
from .entity import UltimeaEntity
from .eq_style import STYLE_PRESETS
from .profiles import can_write_feature


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: UltimeaRuntimeData = entry.runtime_data
    tv = getattr(entry, "options", {}).get(CONF_EARC_TV)
    if tv and runtime.device.identity.model == SKYWAVE_X40_MODEL:
        async_add_entities([UltimeaEarcButton(runtime.device, tv, service)
                            for service in ("volume_up", "volume_down", "volume_mute")])
    if can_write_feature(
        runtime.device.identity.model,
        Feature.STYLE,
        runtime.device.capabilities.features,
    ):
        async_add_entities(
            [UltimeaStyleButton(runtime.device, name) for name in STYLE_PRESETS]
        )


class UltimeaStyleButton(UltimeaEntity, ButtonEntity):
    """Stateless preset application; never claim a selection survived reconnect."""

    _attr_icon = "mdi:equalizer"

    def __init__(self, device, preset: str) -> None:
        super().__init__(device)
        self._preset = preset
        self._attr_unique_id = f"{device.identity.serial or device.address}_style_{preset}"
        self._attr_translation_key = "style_reset" if preset == "flat" else f"style_{preset}"
        if preset == "flat":
            self._attr_icon = "mdi:restore"

    @property
    def available(self) -> bool:
        return super().available and self.device.state.power is not False

    async def async_press(self) -> None:
        try:
            if self._preset == "flat":
                await self.device.async_reset_style()
            else:
                await self.device.async_set_style_preset(self._preset)
        except UltimeaError as err:
            raise HomeAssistantError(str(err)) from err


class UltimeaEarcButton(UltimeaEntity, ButtonEntity):
    """Actual TV/CEC-backed controls, available only with active eARC."""

    def __init__(self, device, tv: str, service: str) -> None:
        super().__init__(device)
        self._tv = tv
        self._service = service
        self._attr_translation_key = f"earc_{service}"
        self._attr_unique_id = f"{device.identity.serial or device.address}_earc_{service}"
        self._attr_icon = {"volume_up": "mdi:volume-plus", "volume_down": "mdi:volume-minus",
                           "volume_mute": "mdi:volume-mute"}[service]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        from homeassistant.helpers.event import async_track_state_change_event
        from homeassistant.core import callback

        @callback
        def _tv_changed(_event) -> None:
            self.async_write_ha_state()

        self.async_on_remove(async_track_state_change_event(self.hass, [self._tv], _tv_changed))

    @property
    def available(self) -> bool:
        flag = MUTE if self._service == "volume_mute" else STEP
        return bool(bridge_features(self.device, self._tv) & flag) and (
            self._service != "volume_mute" or self.device.state.muted is not None
        )

    async def async_press(self) -> None:
        if not self.available:
            raise HomeAssistantError("ULTIMEA eARC control not available")
        mute = not self.device.state.muted if self._service == "volume_mute" else None
        await bridge_call(self.device, self._tv, self._service, mute)
