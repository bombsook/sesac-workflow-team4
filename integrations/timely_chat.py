"""타임리라우터 채팅 모델 설정."""

import os

from langchain_openai import ChatOpenAI

TIMELY_MODEL = "gpt-6.1-sol"
TIMELY_BASE_URL = "https://api.timelyrouter.ai/v1"


def timely_chat(*, timeout: int, max_retries: int) -> ChatOpenAI:
    """앱에서 공통으로 사용할 타임리 채팅 클라이언트를 만든다."""
    return ChatOpenAI(
        model=TIMELY_MODEL,
        api_key=os.environ["TIMELY_API_KEY"],
        base_url=os.getenv("TIMELY_BASE_URL") or TIMELY_BASE_URL,
        timeout=timeout,
        max_retries=max_retries,
    )
