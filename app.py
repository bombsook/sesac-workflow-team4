import streamlit as st

from services.response import make_response


st.title("상황에 맞는 식당 찾기")
st.write("현재 상황, 인원수, 날씨, 가고 싶은 곳을 자유롭게 입력해 주세요.")
st.caption("입력 내용을 그대로 보여 주고 서울의 현재 날씨를 알려 드립니다.")

if "messages" not in st.session_state:
    st.session_state.messages = []


def show_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        st.text(message["content"])
        if message["role"] == "assistant":
            st.caption("지난 노드: 없음 | 호출한 도구: 서울 날씨 조회")


for message in st.session_state.messages:
    show_message(message)

query = st.chat_input("예: 비 오는 날 강남에서 3명이 저녁을 먹고 싶어요.")
if query and query.strip():
    user_message = {"role": "user", "content": query}
    assistant_message = {"role": "assistant", "content": make_response(query)}
    for message in (user_message, assistant_message):
        st.session_state.messages.append(message)
        show_message(message)
