import math
import os
from dataclasses import dataclass


class SettingsError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    latitude: float
    longitude: float
    concept_threshold: float
    party_threshold: float


def _number(name: str, default: str, minimum: float, maximum: float, *, exclusive_min: bool = False) -> float:
    try:
        value = float(os.environ.get(name, default))
    except ValueError as exc:
        raise SettingsError(f"{name}은 숫자여야 합니다.") from exc
    if not math.isfinite(value) or not minimum <= value <= maximum or (exclusive_min and value == minimum):
        raise SettingsError(f"{name}의 허용 범위는 {'초과 ' if exclusive_min else ''}{minimum}부터 {maximum}까지입니다.")
    return value


def get_settings() -> Settings:
    return Settings(
        latitude=_number("WEATHER_LATITUDE", "37.5665", -90, 90),
        longitude=_number("WEATHER_LONGITUDE", "126.9780", -180, 180),
        concept_threshold=_number("CONCEPT_THRESHOLD", "0.7", 0, 1, exclusive_min=True),
        party_threshold=_number("PARTY_THRESHOLD", "0.7", 0, 1, exclusive_min=True),
    )
