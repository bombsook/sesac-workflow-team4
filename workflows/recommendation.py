from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import monotonic
from datetime import datetime, timedelta, timezone
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from classifiers.query import ClassificationError, classify_preferences, classify_query
from config.settings import SettingsError, get_settings
from integrations.restaurants import RestaurantMatch, RestaurantSearchError, find_restaurants_by_name, search_restaurants
from integrations.weather import CurrentWeather, WeatherError, get_weather
from services.menu_recommendation import MenuRecommendationError, recommend_menus, rank_candidates, within_budget
from services.availability import DAYS, available_matches, leaves_now, visit_label, visit_time
from services.search_terms import allowed_type, resolve_stores
from services.walk_map import walk_routes, catalog_id
from integrations.restaurants import directory
from services.search_sentence import SearchSentenceError, create_search_sentence

CLASSIFIERS = ThreadPoolExecutor(max_workers=8)
KOREA_TIME = timezone(timedelta(hours=9))


class WorkflowState(TypedDict, total=False):
    store_ids: list[str]
    excluded_ids: list[str]
    suggestion: str
    budget: int
    price_comparison: str
    takeout: bool
    is_solo: bool
    meal_time: str
    queries: list[str]
    response: str
    route: str
    nodes: list[str]
    tools: list[str]
    passed: bool
    weather: CurrentWeather | None
    search_sentence: str
    restaurants: list[RestaurantMatch]
    candidates: list[RestaurantMatch]


def resolve_meal_time(choice: str, now: datetime | None = None) -> str:
    """명시된 시간대를 우선하고 없으면 한국 시간으로 식사 때를 정한다."""
    if choice in ("아침", "점심", "저녁"):
        return choice
    if choice != "그외":
        raise ValueError("알 수 없는 식사 시간대입니다.")
    hour = (now.astimezone(KOREA_TIME) if now is not None else datetime.now(KOREA_TIME)).hour
    if 5 <= hour < 11:
        return "아침"
    if 11 <= hour < 17:
        return "점심"
    return "저녁"


@lru_cache(maxsize=16)
def cached_weather(latitude: float, longitude: float, interval: int) -> CurrentWeather:
    """같은 좌표의 날씨를 10분 단위로 재사용한다."""
    return get_weather(latitude, longitude)


def classify(state: WorkflowState) -> dict:
    """혼밥 여부와 식사 시간대, 예산을 확인한다."""
    try:
        settings = get_settings()
        query = "\n".join(state["queries"])
        preferences = CLASSIFIERS.submit(classify_preferences, query)
        price = CLASSIFIERS.submit(classify_query, query)
        weather_task = CLASSIFIERS.submit(cached_weather, settings.latitude, settings.longitude, int(monotonic() // 600))
        is_solo, time_choice = preferences.result()
        result = price.result()
    except (ClassificationError, SettingsError) as exc:
        return {"route": "error", "response": f"조건을 판별하지 못했습니다: {exc}", "nodes": ["조건 판별"], "tools": [], "passed": False}

    try:
        weather = weather_task.result()
    except WeatherError:
        weather = None
    text = ""
    budget = result.budget_won if result.price_requested else 0
    if result.price_requested and (result.price_confidence < settings.price_confidence_threshold or not budget):
        return {"route": "error", "response": "가격 조건을 확실히 파악하지 못했어요. 인원과 1인당 예산 또는 총예산을 알려 주세요.",
                "nodes": ["조건 판별"], "tools": [], "passed": False}
    if budget and result.total_budget:
        party_size = result.party_size or (1 if is_solo else 0)
        if not party_size:
            return {"route": "error", "response": "총예산을 1인당 가격으로 계산하려면 인원수를 알려 주세요.",
                    "nodes": ["조건 판별"], "tools": [], "passed": False}
        else:
            budget = ((budget + party_size - 1) // party_size if result.price_comparison == "at_least"
                      else budget // party_size)
            if not budget:
                return {"route": "error", "response": "1인당 가격이 1원 미만이에요. 예산을 다시 알려 주세요.",
                        "nodes": ["조건 판별"], "tools": [], "passed": False}
    if budget:
        kind = "포장·배달" if result.takeout else "일반"
        direction = "이상" if result.price_comparison == "at_least" else "이하"
        text = f"1인당 {budget:,}원 {direction} · 1인 1메뉴 기준 · {kind} 메뉴판 기준 [도구]"
    return {
        "budget": budget, "price_comparison": result.price_comparison, "takeout": result.takeout, "is_solo": is_solo,
        "meal_time": resolve_meal_time(time_choice),
        "route": "weather", "response": text, "weather": weather,
        "nodes": ["조건 판별"], "tools": [], "passed": False,
    }


def weather_step(state: WorkflowState) -> dict:
    weather = state.get("weather")
    if weather:
        text = (
            f"\n\n설정된 위치의 현재 날씨 [도구] (기준 시각: {weather.time}, 한국 시간)\n"
            f"날씨: {weather.description} | 기온: {weather.temperature}°C\n"
            f"습도: {weather.humidity}% | 풍속: {weather.wind_speed} km/h\n출처: Open-Meteo"
        )
    else:
        return {"response": state["response"] + "\n날씨 정보 없이 검색했어요.",
                "nodes": state["nodes"] + ["날씨 조회"], "tools": ["날씨 조회"], "route": "sentence"}
    return {
        "response": state["response"] + text, "weather": weather, "route": "sentence",
        "nodes": state["nodes"] + ["날씨 조회"], "tools": ["날씨 조회"],
    }


def sentence_step(state: WorkflowState) -> dict:
    nodes = state["nodes"] + ["검색 문장 생성"]
    try:
        if state.get("weather"):
            sentence = create_search_sentence(state["queries"], state["weather"], state["is_solo"], state["meal_time"])
        else:
            sentence = " ".join(state["queries"])
    except SearchSentenceError as exc:
        return {"response": state["response"] + f"\n\n{exc}", "nodes": nodes}
    return {
        "response": state["response"] + f"\n\n검색 문장: {sentence} [도구]",
        "search_sentence": sentence,
        "nodes": nodes,
        "passed": True,
    }


def named_store_step(state: WorkflowState) -> dict:
    """직접 지정한 매장은 영업시간 외에도 현재 상태와 정보를 반환한다."""
    try:
        queries = state["queries"]
        query = " ".join(queries)
        ids, excluded, direct, suggestion = resolve_stores(query)
        if (ids or excluded) and not direct:
            return {"route": "classify", "store_ids": ids, "excluded_ids": excluded}
        matches = find_restaurants_by_name(query, menu_lookup=len(queries) == 1, store_ids=ids)
        if not matches and suggestion:
            return {"route": "direct", "suggestion": suggestion, "passed": True,
                    "response": "비슷한 매장명이 있어요. 찾으시는 곳이 맞나요?",
                    "nodes": ["매장명 조회"], "tools": ["식당 DB 조회"]}
        # 한정식은 일반 한식이나 단품 정식으로 대체하지 않는다.
        strict_course = len(queries) == 1 and "".join(queries[-1].split()) == "한정식"
        if not matches and strict_course:
            return {"restaurants": [], "passed": True, "route": "direct",
                    "response": "등록된 메뉴판에서 한정식을 확인하지 못했어요.",
                    "nodes": ["메뉴판 조회"], "tools": ["식당 DB 조회"]}
        if matches and matches[0].get("recommended_menu"):
            available = available_matches(matches, visit_time(queries), False, add_walk=True)
            response = ""
            if not available:
                response = "일치하는 메뉴가 있지만 현재 도보 15분 이내에 방문 가능한 매장이 없어요."
            return {"restaurants": available[:4], "passed": True, "response": response,
                    "nodes": ["메뉴판 조회", "도보 및 영업시간 확인"], "tools": ["식당 DB 조회"],
                    "route": "direct"}
        if not matches:
            return {"route": "classify"}
        now = datetime.now(KOREA_TIME)
        for match in matches:
            current = visit_label(match, now, False, include_closed=True)
            match["visit_label"] = "현재 " + str(current)
        return {"restaurants": matches, "passed": True, "response": "",
                "nodes": ["매장명 조회", "현재 영업상태 확인"], "tools": ["식당 DB 조회"],
                "route": "direct"}
    except RestaurantSearchError as exc:
        return {"passed": False, "response": str(exc), "nodes": ["매장명 조회"],
                "tools": ["식당 DB 조회"], "route": "error"}


def restaurant_step(state: WorkflowState) -> dict:
    """검색 문장으로 식당을 찾고 화면에 전달한다."""
    nodes = state["nodes"] + ["식당 검색"]
    tools = state["tools"] + ["벡터 DB 검색"]
    try:
        sentence = state["search_sentence"]
        try:
            visit = visit_time(state["queries"])
        except ValueError:
            return {"nodes": nodes, "tools": tools,
                    "response": state["response"] + "\n\n방문 날짜와 시각을 다시 확인해 주세요."}
        tools.append("도보 및 영업시간 확인")
        empty_reason = "도보 15분 내에 추천할 곳이 없어요. 방문 시각과 영업시간을 확인해 주세요."
        if not state.get("takeout"):
            empty_reason += " 매장 식사는 휴식이나 영업 종료까지 20분 이상 남아야 해요."

        def select(matches: list[RestaurantMatch]) -> list[RestaurantMatch]:
            """전체 메뉴명과 시간표로 먼저 거른 뒤 상위 후보만 상세 조회한다."""
            nonlocal empty_reason
            ids = state.get("store_ids", [])
            excluded = state.get("excluded_ids", [])
            matches = [m for m in matches if m["restaurant_id"] not in excluded
                       and (m["restaurant_id"] in ids if ids else allowed_type(" ".join(state["queries"]), m))]
            matches = available_matches(matches, visit, state.get("takeout", False),
                                        add_walk=leaves_now(state["queries"]))
            if matches and state.get("budget"):
                tools.append("메뉴 가격 조회")
                matches = within_budget(matches, state["budget"], state["takeout"], state["price_comparison"])
                empty_reason = "가격표에서 예산에 맞는 메뉴를 확인하지 못했어요."
            return rank_candidates(state["queries"], matches)

        routes = walk_routes()
        eligible_ids = [key for key, name, _ in directory()
                        if 0 <= routes.get(catalog_id(key, name, routes), {}).get("minutes", 999) <= 15]
        if state.get("store_ids"):
            eligible_ids = [key for key in eligible_ids if key in state["store_ids"]]
        # 전날 심야 영업과 도보 이동 중 날짜가 바뀌는 경우를 모두 포함한다.
        weekdays = [DAYS[(visit.weekday() + offset) % 7] for offset in (-1, 0, 1)]
        restaurants = search_restaurants(
            sentence, limit=10000, select=select, ids=eligible_ids, weekdays=weekdays + ["매일", "공휴일"]
        )
    except RestaurantSearchError as exc:
        return {"nodes": nodes, "tools": tools, "response": state["response"] + f"\n\n{exc}"}
    if not restaurants:
        return {"nodes": nodes, "tools": tools,
                "response": state["response"] + "\n\n" + empty_reason}
    return {"nodes": nodes, "tools": tools, "candidates": restaurants}


def menu_step(state: WorkflowState) -> dict:
    """모임 조건에 맞고 자료에서 확인된 메뉴만 추천한다."""
    nodes = state["nodes"] + ["메뉴 적합도 판단"]
    try:
        restaurants = recommend_menus(state["queries"], state["candidates"])
    except MenuRecommendationError as exc:
        return {"nodes": nodes, "response": state["response"] + f"\n\n{exc}"}
    if not restaurants:
        return {"nodes": nodes, "response": state["response"] + "\n\n보유한 메뉴 자료에서 요청 조건에 맞는 메뉴를 확인하지 못했어요."}
    return {"nodes": nodes, "restaurants": restaurants}


builder = StateGraph(WorkflowState)
builder.add_node("조건 판별", classify)
builder.add_node("날씨 조회", weather_step)
builder.add_node("검색 문장 생성", sentence_step)
builder.add_node("매장명 조회", named_store_step)
builder.add_edge(START, "매장명 조회")
builder.add_conditional_edges("매장명 조회",
    lambda state: "end" if state.get("route") in ("direct", "error") else "classify",
    {"end": END, "classify": "조건 판별"})
builder.add_conditional_edges("조건 판별", lambda state: state["route"], {"weather": "날씨 조회", "error": END})
builder.add_conditional_edges("날씨 조회", lambda state: state["route"], {"sentence": "검색 문장 생성", "error": END})
builder.add_node("식당 검색", restaurant_step)
builder.add_conditional_edges("검색 문장 생성", lambda state: "search" if state.get("search_sentence") else "end", {"search": "식당 검색", "end": END})
builder.add_node("메뉴 적합도 판단", menu_step)
builder.add_conditional_edges("식당 검색", lambda state: "judge" if state.get("candidates") else "end",
                              {"judge": "메뉴 적합도 판단", "end": END})
builder.add_edge("메뉴 적합도 판단", END)
graph = builder.compile()
