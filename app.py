import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from services.response import make_response


st.title("상황에 맞는 식당 찾기")
st.write("현재 상황, 인원수, 날씨, 가고 싶은 곳을 자유롭게 입력해 주세요.")
st.caption("음식 콘셉트와 인원 정보를 확인한 뒤 설정된 위치의 날씨를 알려 드립니다.")

env_path = Path(__file__).resolve().parent / ".env"
if env_path.is_file():
    load_dotenv(env_path)
try:
    for name in ("UPSTAGE_API_KEY", "WEATHER_LATITUDE", "WEATHER_LONGITUDE", "CONCEPT_THRESHOLD", "PARTY_THRESHOLD"):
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
            nodes = " → ".join(message.get("nodes", [])) or "없음"
            tools = ", ".join(message.get("tools", [])) or "없음"
            st.caption(f"지난 노드: {nodes} | 호출한 도구: {tools}")


for message in st.session_state.messages:
    show_message(message)

query = st.chat_input("예: 비 오는 날 강남에서 3명이 저녁을 먹고 싶어요.")
if query and query.strip():
    user_message = {"role": "user", "content": query}
    queries = st.session_state.pending_queries + [query]
    result = make_response(queries)
    st.session_state.pending_queries = [] if result["passed"] else queries
    assistant_message = {"role": "assistant", "content": result["response"], "nodes": result["nodes"], "tools": result["tools"]}
    for message in (user_message, assistant_message):
        st.session_state.messages.append(message)
        show_message(message)
