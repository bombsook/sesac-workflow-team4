import json
from dataclasses import asdict
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_upstage import ChatUpstage
from pydantic import BaseModel, Field

from integrations.weather import CurrentWeather


class SearchSentence(BaseModel):
    sentence: str = Field(min_length=1)


class SearchSentenceError(Exception):
    pass


def create_search_sentence(queries: list[str], weather: CurrentWeather) -> str:
    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "search_sentence.md"
    try:
        system_prompt = prompt_path.read_text(encoding="utf-8")
        data = {"queries": queries, "current_weather": {**asdict(weather), "description": weather.description}}
        model = ChatUpstage(model="solar-pro4", temperature=0, timeout=20, max_retries=0)
        generator = model.with_structured_output(SearchSentence)
        result = generator.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=json.dumps(data, ensure_ascii=False)),
        ])
        if not isinstance(result, SearchSentence) or not result.sentence.strip():
            raise ValueError("검색 문장 형식이 올바르지 않습니다.")
        return result.sentence.strip()
    except Exception as exc:
        raise SearchSentenceError("검색 문장을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.") from exc
