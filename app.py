import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from services.response import make_response


st.title("상황에 맞는 식당 찾기")
st.write("현재 상황, 인원수, 날씨, 가고 싶은 곳을 자유롭게 입력해 주세요.")
st.caption("음식 콘셉트와 인원 정보를 확인한 뒤 날씨를 확인하고 순헌관 주변의 메뉴와 후기에서 식당 후보를 찾습니다.")

env_path = Path(__file__).resolve().parent / ".env"
if env_path.is_file():
    load_dotenv(env_path)
try:
    for name in ("UPSTAGE_API_KEY", "WEATHER_LATITUDE", "WEATHER_LONGITUDE", "CONCEPT_THRESHOLD", "PARTY_THRESHOLD", "SOONHUN_SUPABASE_DB_URL"):
        if not os.environ.get(name) and name in st.secrets:
            os.environ[name] = str(st.secrets[name])
except FileNotFoundError:
    pass

if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_queries" not in st.session_state:
    st.session_state.pending_queries = []


def show_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        st.text(message["content"])
        if message["role"] == "assistant":
            if message.get("restaurants"):
                st.markdown("**식당 검색 결과**")
                st.caption("메뉴와 후기에 기반해 찾은 후보입니다. 메뉴와 좌석은 방문 전에 확인해 주세요.")
                for match in message["restaurants"]:
                    st.markdown(f"**{match['name']}**")
                    st.text(match["content"])
                    for url in match["source_url"].split(", "):
                        if url.startswith("https://"):
                            st.markdown(f"[자료 출처]({url})")
            nodes = " → ".join(message.get("nodes", [])) or "없음"
            tools = ", ".join(message.get("tools", [])) or "없음"
            st.caption(f"지난 노드: {nodes} | 호출한 도구: {tools}")


for message in st.session_state.messages:
    show_message(message)

query = st.chat_input("예: 비 오는 날 3명이서 순헌관 근처에서 불고기를 먹고 싶어요.")
if query and query.strip():
    user_message = {"role": "user", "content": query}
    queries = st.session_state.pending_queries + [query]
    result = make_response(queries)
    st.session_state.pending_queries = [] if result["passed"] else queries
    assistant_message = {"role": "assistant", "content": result["response"], "nodes": result["nodes"], "tools": result["tools"], "restaurants": result.get("restaurants", [])}
    for message in (user_message, assistant_message):
        st.session_state.messages.append(message)
        show_message(message)
