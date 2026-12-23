from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from classifiers.query import ClassificationError, classify_query
from config.settings import SettingsError, get_settings
from integrations.restaurants import RestaurantMatch, RestaurantSearchError, search_restaurants
from integrations.weather import CurrentWeather, WeatherError, get_weather
from services.menu_recommendation import MenuRecommendationError, recommend_menus, rank_candidates, within_budget
from services.search_sentence import SearchSentenceError, create_search_sentence


class WorkflowState(TypedDict, total=False):
    budget: int
    takeout: bool
    queries: list[str]
    response: str
    route: str
    nodes: list[str]
    tools: list[str]
    passed: bool
    weather: CurrentWeather
    search_sentence: str
    restaurants: list[RestaurantMatch]
    candidates: list[RestaurantMatch]


def classify(state: WorkflowState) -> dict:
    try:
        settings = get_settings()
        result = classify_query("\n".join(state["queries"]))
    except (ClassificationError, SettingsError) as exc:
        return {"route": "error", "response": f"조건을 판별하지 못했습니다: {exc}", "nodes": ["조건 판별"], "tools": [], "passed": False}

    concept_ok = result.has_concept and result.concept_score >= settings.concept_threshold
    party_ok = result.has_party_details and result.party_score >= settings.party_threshold
    text = (
        f"콘셉트: {result.concept_score:.0%} (기준 {settings.concept_threshold:.0%}, {'통과' if concept_ok else '미통과'})\n"
        f"인원 명세: {result.party_score:.0%} (기준 {settings.party_threshold:.0%}, {'통과' if party_ok else '미통과'})\n"
        "점수는 Solar의 자체 추정치이며 검증된 확률이 아닙니다."
    )
    missing = []
    if not concept_ok:
        missing.append("원하는 음식이나 분위기")
    if not party_ok:
        missing.append("함께 갈 인원수")
    budget = result.budget_won
    if budget and result.total_budget:
        if not result.party_size:
            missing.append("총예산을 나눌 인원수")
        else:
            budget //= result.party_size
            if not budget:
                missing.append("1인당 1원 이상의 예산")
    if budget:
        kind = "포장·배달" if result.takeout else "일반"
        text += f"\n1인당 {budget:,}원 이하 · 1인 1메뉴 기준 · {kind} 메뉴판 기준 [도구]"
    return {
        "budget": budget, "takeout": result.takeout,
        "route": "ask" if missing else "weather",
        "response": text + ("\n\n" + ", ".join(missing) + "를 알려 주세요." if missing else ""),
        "nodes": ["조건 판별"], "tools": [], "passed": False,
    }


def ask_for_details(state: WorkflowState) -> dict:
    return {"nodes": state["nodes"] + ["추가 정보 요청"]}


def weather_step(state: WorkflowState) -> dict:
    settings = get_settings()
    try:
        weather = get_weather(settings.latitude, settings.longitude)
        text = (
            f"\n\n설정된 위치의 현재 날씨 [도구] (기준 시각: {weather.time}, 한국 시간)\n"
            f"날씨: {weather.description} | 기온: {weather.temperature}°C\n"
            f"습도: {weather.humidity}% | 풍속: {weather.wind_speed} km/h\n출처: Open-Meteo"
        )
    except WeatherError:
        return {
            "response": state["response"] + "\n\n날씨 정보를 가져오지 못했습니다. 다시 시도해 주세요.",
            "nodes": state["nodes"] + ["날씨 조회"], "tools": ["날씨 조회"], "route": "error",
        }
    return {
        "response": state["response"] + text, "weather": weather, "route": "sentence",
        "nodes": state["nodes"] + ["날씨 조회"], "tools": ["날씨 조회"],
    }


def sentence_step(state: WorkflowState) -> dict:
    nodes = state["nodes"] + ["검색 문장 생성"]
    try:
        sentence = create_search_sentence(state["queries"], state["weather"])
    except SearchSentenceError as exc:
        return {"response": state["response"] + f"\n\n{exc}", "nodes": nodes}
    return {
        "response": state["response"] + f"\n\n검색 문장: {sentence} [도구]",
        "search_sentence": sentence,
        "nodes": nodes,
        "passed": True,
    }


def restaurant_step(state: WorkflowState) -> dict:
    """검색 문장으로 식당을 찾고 화면에 전달한다."""
    nodes = state["nodes"] + ["식당 검색"]
    tools = state["tools"] + ["벡터 DB 검색"]
    try:
        sentence = state["search_sentence"]
        # 전체 132곳을 대조해 벡터 순위가 낮은 전문점도 후보에 포함한다.
        matches = search_restaurants(sentence, limit=132)
        if state.get("budget"):
            tools.append("메뉴 가격 조회")
            matches = within_budget(matches, state["budget"], state["takeout"])
            if not matches:
                return {"nodes": nodes, "tools": tools,
                        "response": state["response"] + "\n\n가격표에서 예산에 맞는 메뉴를 확인하지 못했어요."}
        restaurants = rank_candidates(state["queries"], matches)
    except RestaurantSearchError as exc:
        return {"nodes": nodes, "tools": tools, "response": state["response"] + f"\n\n{exc}"}
    if not restaurants:
        return {"nodes": nodes, "tools": tools,
                "response": state["response"] + "\n\n식당 자료에서 확인하지 못했습니다. 음식이나 분위기를 바꿔 검색해 주세요."}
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
builder.add_node("추가 정보 요청", ask_for_details)
builder.add_node("날씨 조회", weather_step)
builder.add_node("검색 문장 생성", sentence_step)
builder.add_edge(START, "조건 판별")
builder.add_conditional_edges("조건 판별", lambda state: state["route"], {"ask": "추가 정보 요청", "weather": "날씨 조회", "error": END})
builder.add_edge("추가 정보 요청", END)
builder.add_conditional_edges("날씨 조회", lambda state: state["route"], {"sentence": "검색 문장 생성", "error": END})
builder.add_node("식당 검색", restaurant_step)
builder.add_conditional_edges("검색 문장 생성", lambda state: "search" if state.get("search_sentence") else "end", {"search": "식당 검색", "end": END})
builder.add_node("메뉴 적합도 판단", menu_step)
builder.add_conditional_edges("식당 검색", lambda state: "judge" if state.get("candidates") else "end",
                              {"judge": "메뉴 적합도 판단", "end": END})
builder.add_edge("메뉴 적합도 판단", END)
graph = builder.compile()
