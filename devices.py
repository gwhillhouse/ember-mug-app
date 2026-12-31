"""Resolve hardware independently of user-editable names and Bluetooth addresses."""
from ember_mug.consts import DeviceModel, EMBER_BLE_SIG, MugCharacteristic
from ember_mug.data import ModelInfo
from ember_mug.utils import get_model_info_from_advertiser_data, guess_model_from_name


def advertised_model(adv):
    raw = (getattr(adv, "manufacturer_data", None) or {}).get(EMBER_BLE_SIG)
    if not raw:
        return None
    try:
        info = get_model_info_from_advertiser_data(adv)
    except (AttributeError, IndexError, TypeError, ValueError, KeyError):
        return None
    if info.model in (None, DeviceModel.UNKNOWN_DEVICE):
        return None
    # Older decoders treat every generation >= 2 as Mug 2.
    if len(raw) >= 4 and raw[1] in (1, 2) and raw[2] > 2 and info.model.name.startswith("MUG_2_"):
        return None
    return info


def resolve_model(device, adv, config):
    info = advertised_model(adv)
    if info:
        return info, "advertisement"
    key = config.get("detected_model")
    if isinstance(key, str) and key in DeviceModel.__members__:
        return ModelInfo(DeviceModel[key]), "cached"
    guess = guess_model_from_name(device.name or "")
    if guess and guess != DeviceModel.UNKNOWN_DEVICE:
        return ModelInfo(guess), "name"
    return ModelInfo(DeviceModel.UNKNOWN_DEVICE), "unknown"


def check_capabilities(mug):
    """Limit optional reads to characteristics available on this connection."""
    info = mug.data.model_info
    # Copy the per-instance attribute set before narrowing it.
    attrs = set(info.device_attributes)
    try:
        services = mug._client.services
        if services.get_characteristic(str(MugCharacteristic.MUG_NAME.uuid)) is None:
            attrs.discard("name")
    except (AttributeError, KeyError, RuntimeError):
        pass
    if getattr(info.model, "name", "").startswith("MUG_3"):
        attrs.discard("name")
    if attrs != info.device_attributes:
        info.device_attributes = attrs
    return attrs
