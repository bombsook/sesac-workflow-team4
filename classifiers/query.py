import os
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_upstage import ChatUpstage
from pydantic import BaseModel, Field, StrictBool


class QueryClassification(BaseModel):
    party_size: int = Field(ge=0)
    budget_won: int = Field(ge=0)
    total_budget: StrictBool
    takeout: StrictBool
    has_concept: StrictBool
    has_party_details: StrictBool
    concept_score: float = Field(ge=0, le=1)
    party_score: float = Field(ge=0, le=1)


class ClassificationError(Exception):
    pass


def classify_query(query: str) -> QueryClassification:
    if not os.environ.get("UPSTAGE_API_KEY"):
        raise ClassificationError("UPSTAGE_API_KEY를 설정해 주세요.")

    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "query_classification.md"
    try:
        system_prompt = prompt_path.read_text(encoding="utf-8")
        model = ChatUpstage(model="solar-pro4", temperature=0, timeout=20, max_retries=0)
        classifier = model.with_structured_output(QueryClassification)
        result = classifier.invoke([SystemMessage(content=system_prompt), HumanMessage(content=query)])
        if not isinstance(result, QueryClassification):
            raise ValueError("분류 결과의 형식이 올바르지 않습니다.")
        return result
    except Exception as exc:
        raise ClassificationError("Solar 분류에 실패했습니다. 잠시 후 다시 시도해 주세요.") from exc
