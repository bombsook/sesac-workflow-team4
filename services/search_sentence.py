import json
from dataclasses import asdict
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from integrations.timely_chat import timely_chat
from pydantic import BaseModel, Field

from integrations.weather import CurrentWeather


class SearchSentence(BaseModel):
    sentence: str = Field(min_length=1)


class SearchSentenceError(Exception):
    pass


def create_search_sentence(queries: list[str], weather: CurrentWeather, is_solo: bool, meal_time: str) -> str:
    """사용자 요청과 날씨, 식사 조건으로 검색 문장을 만든다."""
    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "search_sentence.md"
    try:
        system_prompt = prompt_path.read_text(encoding="utf-8")
        data = {"queries": queries, "is_solo": is_solo, "meal_time": meal_time,
                "current_weather": {**asdict(weather), "description": weather.description}}
        model = timely_chat(timeout=20, max_retries=0)
        generator = model.with_structured_output(SearchSentence, method="function_calling")
        result = generator.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=json.dumps(data, ensure_ascii=False)),
        ])
        if not isinstance(result, SearchSentence) or not result.sentence.strip():
            raise ValueError("검색 문장 형식이 올바르지 않습니다.")
        sentence = f"{meal_time} 식사: {result.sentence.strip()}"
        if is_solo and "혼밥" not in sentence:
            sentence += " 혼밥"
        return sentence
    except Exception as exc:
        raise SearchSentenceError("검색 문장을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.") from exc
