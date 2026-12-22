from integrations.weather import WeatherError, get_seoul_weather


def make_response(query: str) -> str:
    try:
        weather = get_seoul_weather()
    except WeatherError:
        return f"답변입니다 : {query}\n\n서울 날씨 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요."

    return (
        f"답변입니다 : {query}\n\n"
        f"서울 현재 날씨 [도구] (기준 시각: {weather.time}, 한국 시간)\n"
        f"날씨: {weather.description} | 기온: {weather.temperature}°C\n"
        f"습도: {weather.humidity}% | 풍속: {weather.wind_speed} km/h\n"
        "출처: Open-Meteo"
    )
