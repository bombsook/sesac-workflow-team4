"""순헌관 주변 식당의 후기와 메뉴를 벡터 검색한다."""
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import TypedDict

MODEL_NAME = "hotchpotch/bekko-embedding-v1-a25m"
LOCAL_DATA = Path(__file__).resolve().parents[1] / "data" / "restaurant_vectors.json"


class RestaurantMatch(TypedDict):
    restaurant_id: str
    name: str
    content: str
    source_url: str


class RestaurantSearchError(Exception):
    """식당 검색 데이터나 모델을 사용할 수 없는 상태."""


@lru_cache(maxsize=1)
def _model():
    """문서에 사용한 임베딩 모델을 세션 간 재사용한다."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_NAME, device="cpu")


@lru_cache(maxsize=1)
def _local_data() -> list[dict]:
    """로컬 테스트에 쓸 기존 벡터와 근거 문서를 읽는다."""
    data = json.loads(LOCAL_DATA.read_text(encoding="utf-8"))
    if data["model"] != MODEL_NAME:
        raise ValueError("임베딩 모델이 다릅니다.")
    return data["rows"]


def _local_matches(vector: list[float], limit: int) -> list[RestaurantMatch]:
    """코사인 유사도 순으로 같은 식당을 한 번만 반환한다."""
    import numpy as np

    rows = _local_data()
    matrix = np.asarray([row["embedding"] for row in rows], dtype=np.float32)
    scores = (matrix @ vector) / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(vector))
    matches: dict[str, RestaurantMatch] = {}
    for index in np.argsort(-scores):
        row = rows[index]
        key = row["restaurant_id"]
        if key not in matches:
            matches[key] = {"restaurant_id": key, "name": row["restaurant_name"],
                            "content": row["content"], "source_url": row["source_url"]}
        if len(matches) == limit:
            break
    return list(matches.values())


def _remote_matches(dsn: str, vector: list[float], limit: int) -> list[RestaurantMatch]:
    """공동 Supabase의 pgvector가 계산한 상위 식당을 가져온다."""
    import psycopg

    sql = """
        WITH ranked AS (
            SELECT restaurant_id, restaurant_name, content, source_url,
                   embedding OPERATOR(extensions.<=>) %s::extensions.vector AS distance
            FROM public.soonhun_restaurant_chunks_132
            WHERE embedding_model = %s
        ), best AS (
            SELECT DISTINCT ON (restaurant_id) *
            FROM ranked ORDER BY restaurant_id, distance, source_url
        )
        SELECT restaurant_id, restaurant_name, content, source_url
        FROM best ORDER BY distance, restaurant_id LIMIT %s
    """
    with psycopg.connect(dsn, connect_timeout=8, options="-c statement_timeout=8000") as conn:
        rows = conn.execute(sql, (json.dumps(vector), MODEL_NAME, limit)).fetchall()
    return [{"restaurant_id": key, "name": name, "content": content, "source_url": url}
            for key, name, content, url in rows]


def search_restaurants(sentence: str, limit: int = 3) -> list[RestaurantMatch]:
    """검색 문장을 벡터로 변환해 관련 식당과 출처를 반환한다."""
    try:
        vector = _model().encode(sentence, normalize_embeddings=True).tolist()
        dsn = os.getenv("SOONHUN_SUPABASE_DB_URL")
        if dsn:
            return _remote_matches(dsn, vector, limit)
        return _local_matches(vector, limit)
    except Exception as exc:
        raise RestaurantSearchError("식당 검색을 실행하지 못했습니다. 임베딩 모델과 DB 연결 설정을 확인해 주세요.") from exc

