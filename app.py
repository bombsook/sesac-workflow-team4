import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from services.response import make_response
from services.restaurant_menu import show_menu
from services.walk_map import catalog_id, select_walk, show_walk_map, walk_routes


st.title("상황에 맞는 식당 찾기")
st.write("현재 상황, 인원수, 날씨, 가고 싶은 곳을 자유롭게 입력해 주세요.")
st.caption("음식 콘셉트와 인원 정보를 확인한 뒤 날씨를 확인하고 순헌관 주변의 메뉴와 후기에서 식당 후보를 찾습니다.")

env_path = Path(__file__).resolve().parent / ".env"
if env_path.is_file():
    load_dotenv(env_path)
try:
    for name in ("TIMELY_API_KEY", "TIMELY_BASE_URL", "UPSTAGE_API_KEY", "WEATHER_LATITUDE", "WEATHER_LONGITUDE", "CONCEPT_THRESHOLD", "PARTY_THRESHOLD", "SOONHUN_SUPABASE_DB_URL"):
        if not os.environ.get(name) and name in st.secrets:
            os.environ[name] = str(st.secrets[name])
except FileNotFoundError:
    pass

if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_queries" not in st.session_state:
    st.session_state.pending_queries = []


walk_map_container = st.container()


def show_message(message: dict, message_index: int) -> None:
    """채팅과 추천 매장의 메뉴를 표시한다."""
    with st.chat_message(message["role"]):
        st.text(message["content"])
        if message["role"] == "assistant":
            if message.get("restaurants"):
                st.markdown("**식당 검색 결과**")
                for rank, match in enumerate(message["restaurants"], 1):
                    menu = match.get("recommended_menu", "")
                    title = f"{rank}. {match['name']}" + (f" · {menu}" if menu else "")
                    if match.get("price_label"):
                        title += f" · {match['price_label']}"
                    st.markdown(f"**{title}**")
                    if reason := match.get("recommendation_reason"):
                        st.write(" ".join(reason.split()))
                    links = [url for url in match["source_url"].split(", ") if url.startswith("https://")]
                    if links:
                        st.caption(" · ".join(f"[출처 {i}]({url})" for i, url in enumerate(links, 1)))
                    restaurant_id = match["restaurant_id"]
                    detail_id = catalog_id(restaurant_id, match["name"])
                    show_menu(detail_id, key=f"menu-{message_index}-{restaurant_id}")
                    if detail_id in walk_routes():
                        st.button("지도에서 약도 보기", key=f"walk-{message_index}-{restaurant_id}",
                                  on_click=select_walk, args=(detail_id,))
                    else:
                        st.caption("이 매장의 저장된 도보 경로가 없어요.")
            nodes = " → ".join(message.get("nodes", [])) or "없음"
            tools = ", ".join(message.get("tools", [])) or "없음"
            st.caption(f"지난 노드: {nodes} | 호출한 도구: {tools}")


for message_index, message in enumerate(st.session_state.messages):
    show_message(message, message_index)

query = st.chat_input("예: 3명이 총 3만원으로 따뜻한 국물 먹고 싶어요.")
if query and query.strip():
    user_message = {"role": "user", "content": query}
    queries = st.session_state.pending_queries + [query]
    result = make_response(queries)
    st.session_state.pending_queries = [] if result["passed"] else queries
    assistant_message = {"role": "assistant", "content": result["response"], "nodes": result["nodes"], "tools": result["tools"], "restaurants": result.get("restaurants", [])}
    if assistant_message["restaurants"]:
        select_walk("")
    for message in (user_message, assistant_message):
        st.session_state.messages.append(message)
        show_message(message, len(st.session_state.messages) - 1)


latest_recommendations = next(
    (message["restaurants"] for message in reversed(st.session_state.messages)
     if message.get("restaurants")),
    [],
)
with walk_map_container:
    show_walk_map([catalog_id(match["restaurant_id"], match["name"]) for match in latest_recommendations])
