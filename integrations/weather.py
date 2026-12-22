from dataclasses import dataclass

import requests


WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_CODES = {
    0: "맑음", 1: "대체로 맑음", 2: "부분적으로 흐림", 3: "흐림",
    45: "안개", 48: "서리 안개", 51: "약한 이슬비", 53: "이슬비",
    55: "강한 이슬비", 56: "약한 어는 이슬비", 57: "강한 어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비", 66: "약한 어는 비", 67: "강한 어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
    80: "약한 소나기", 81: "소나기", 82: "강한 소나기", 85: "약한 눈 소나기",
    86: "강한 눈 소나기", 95: "뇌우", 96: "약한 우박을 동반한 뇌우",
    97: "강한 뇌우", 99: "강한 우박을 동반한 뇌우",
}


@dataclass(frozen=True)
class CurrentWeather:
    time: str
    temperature: float
    humidity: float
    wind_speed: float
    code: int

    @property
    def description(self) -> str:
        return WEATHER_CODES.get(self.code, f"알 수 없는 날씨 코드 {self.code}")


class WeatherError(Exception):
    pass


def get_weather(latitude: float, longitude: float) -> CurrentWeather:
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
        "timezone": "Asia/Seoul",
    }
    try:
        response = requests.get(WEATHER_URL, params=params, timeout=10)
        response.raise_for_status()
        current = response.json()["current"]
        values = (current["temperature_2m"], current["relative_humidity_2m"],
                  current["wind_speed_10m"], current["weather_code"])
        if not isinstance(current["time"], str) or any(
            isinstance(value, bool) or not isinstance(value, (int, float)) for value in values
        ) or not isinstance(values[3], int):
            raise ValueError("날씨 응답 형식이 올바르지 않습니다.")
        return CurrentWeather(current["time"], *values)
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        raise WeatherError("날씨 정보를 가져오지 못했습니다.") from exc
