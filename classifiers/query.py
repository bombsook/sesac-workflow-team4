import os
from pathlib import Path
from typing import Literal

from langchain_core.decisions import Choice, ChoiceAnswer, Noul, NoulAnswer
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_typesafe import TypeSafeClassifier
from integrations.timely_chat import TIMELY_BASE_URL, timely_chat
from pydantic import BaseModel, Field, StrictBool


class QueryClassification(BaseModel):
    party_size: int = Field(ge=0)
    budget_won: int = Field(ge=0)
    total_budget: StrictBool
    takeout: StrictBool
    price_requested: StrictBool
    price_confidence: float = Field(ge=0, le=1)
    price_comparison: Literal["at_most", "at_least"]


SOLO_THRESHOLD = 0.5
MEAL_TIME_CHOICES = ("아침", "점심", "저녁", "그외")


class ClassificationError(Exception):
    """검색 조건을 판별하지 못한 경우를 나타낸다."""
    pass


def classify_query(query: str) -> QueryClassification:
    """질문에서 예산과 인원 등 검색에 필요한 값을 추출한다."""
    if not os.environ.get("TIMELY_API_KEY"):
        raise ClassificationError("TIMELY_API_KEY를 설정해 주세요.")

    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "query_classification.md"
    try:
        system_prompt = prompt_path.read_text(encoding="utf-8")
        model = timely_chat(timeout=20, max_retries=0)
        classifier = model.with_structured_output(QueryClassification, method="function_calling")
        result = classifier.invoke([SystemMessage(content=system_prompt), HumanMessage(content=query)])
        if not isinstance(result, QueryClassification):
            raise ValueError("분류 결과의 형식이 올바르지 않습니다.")
        return result
    except Exception as exc:
        raise ClassificationError("타임리 분류에 실패했습니다. 잠시 후 다시 시도해 주세요.") from exc


def classify_preferences(query: str) -> tuple[bool, str]:
    """Jev로 혼밥 여부와 명시된 식사 시간대를 판별한다."""
    if not os.environ.get("TIMELY_API_KEY"):
        raise ClassificationError("TIMELY_API_KEY를 설정해 주세요.")

    prompt_dir = Path(__file__).resolve().parent.parent / "prompts"
    try:
        solo_instructions = (prompt_dir / "solo_dining.md").read_text(encoding="utf-8").strip()
        time_instructions = (prompt_dir / "meal_time_classification.md").read_text(encoding="utf-8").strip()
        base_url = (os.getenv("TIMELY_BASE_URL") or TIMELY_BASE_URL).rstrip("/").removesuffix("/v1")
        classifier = TypeSafeClassifier(model="jev", api_key=os.environ["TIMELY_API_KEY"], base_url=base_url, timeout=20)
        response = classifier.invoke({"state": query, "questions": {
            "solo_dining": Noul(instructions=solo_instructions),
            "meal_time": Choice(instructions=time_instructions, criteria=dict.fromkeys(MEAL_TIME_CHOICES)),
        }})
        answer = response.nouls["solo_dining"]
        time_answer = response.choices["meal_time"]
        if not isinstance(answer, NoulAnswer):
            raise ValueError("혼밥 판별 결과의 형식이 올바르지 않습니다.")
        if not isinstance(time_answer, ChoiceAnswer) or time_answer.choice not in MEAL_TIME_CHOICES:
            raise ValueError("식사 시간대 판별 결과의 형식이 올바르지 않습니다.")
        return answer.noul >= SOLO_THRESHOLD, time_answer.choice
    except Exception as exc:
        raise ClassificationError("혼밥 여부와 식사 시간대를 판별하지 못했습니다. 잠시 후 다시 시도해 주세요.") from exc
