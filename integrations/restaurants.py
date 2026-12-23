"""순헌관 주변 식당의 후기와 메뉴를 벡터 검색한다."""
import json
import os
from typing import NotRequired, TypedDict

from langchain_upstage import UpstageEmbeddings

MODEL_NAME = "solar-embedding-2"
VECTOR_SIZE = 1024


class MenuEvidence(TypedDict):
    menu_name: NotRequired[str]
    price_label: NotRequired[str]
    content: str
    source_url: str
    source_kind: str


class RestaurantMatch(TypedDict):
    restaurant_id: str
    name: str
    content: str
    source_url: str
    hours: NotRequired[list[dict]]
    hours_note: NotRequired[str]
    hours_url: NotRequired[str]
    visit_label: NotRequired[str]
    evidence: NotRequired[list[MenuEvidence]]
    price_label: NotRequired[str]
    recommended_menu: NotRequired[str]
    recommendation_reason: NotRequired[str]
    menu_source_kind: NotRequired[str]
    price_ratio: NotRequired[float]


class RestaurantSearchError(Exception):
    """식당 검색 데이터나 모델을 사용할 수 없는 상태."""


def _remote_matches(dsn: str, vector: list[float], limit: int) -> list[RestaurantMatch]:
    """공동 Supabase의 pgvector가 계산한 상위 식당을 가져온다."""
    import psycopg

    sql = """
        WITH ranked AS MATERIALIZED (
            SELECT chunk_id, restaurant_id, restaurant_name, source_kind,
                   content, source_url, metadata,
                   embedding OPERATOR(extensions.<=>) %s::extensions.vector AS distance
            FROM public.soonhun_chunks_v2
            WHERE embedding_model = %s
        ), profiles AS (
            SELECT * FROM ranked WHERE source_kind = 'profile'
            ORDER BY distance, restaurant_id LIMIT %s
        ), evidence AS (
            SELECT r.*, row_number() OVER (
                PARTITION BY r.restaurant_id, r.source_kind
                ORDER BY r.distance, r.chunk_id
            ) AS rn
            FROM ranked r JOIN profiles p USING (restaurant_id)
        ), grouped AS (
            SELECT restaurant_id, jsonb_agg(jsonb_build_object(
                'source_kind', source_kind, 'source_url', source_url,
                'menu_id', chunk_id, 'menu_name', metadata->>'메뉴',
                'content', CASE WHEN source_kind = 'menu'
                    THEN concat_ws(' ', '메뉴', metadata->>'메뉴', nullif(metadata->>'가격표시',''))
                    ELSE content END
            ) ORDER BY source_kind, rn) AS evidence
            FROM evidence
            WHERE source_kind = 'menu' OR rn <= CASE source_kind WHEN 'review' THEN 2 ELSE 1 END
            GROUP BY restaurant_id
        )
        SELECT p.restaurant_id, p.restaurant_name, p.content, p.source_url,
               g.evidence, p.metadata->'hours', p.metadata #>> '{store,영업판정주의}',
               p.metadata #>> '{store,영업출처}'
        FROM profiles p JOIN grouped g USING (restaurant_id)
        ORDER BY p.distance, p.restaurant_id;
    """
    with psycopg.connect(dsn, connect_timeout=8, options="-c statement_timeout=8000") as conn:
        rows = conn.execute(sql, (json.dumps(vector), MODEL_NAME, limit)).fetchall()
    if os.getenv("SOONHUN_VERIFY_V2") == "1":
        profiles = sum(item["source_kind"] == "profile" for row in rows for item in row[4])
        print("public.soonhun_chunks_v2", len({row[0] for row in rows}), profiles, flush=True)
    return [
        {
            "restaurant_id": key, "name": name, "content": content,
            "source_url": url, "evidence": evidence, "hours": hours or [],
            "hours_note": note or "", "hours_url": hours_url or "",
        }
        for key, name, content, url, evidence, hours, note, hours_url in rows
    ]


def search_restaurants(sentence: str, limit: int = 3) -> list[RestaurantMatch]:
    """공동 V2 DB에서만 식당을 검색한다."""
    dsn = os.getenv("SOONHUN_SUPABASE_DB_URL", "").strip()
    if not dsn:
        raise RestaurantSearchError("식당 DB 연결 설정이 없습니다. 관리자에게 문의해 주세요.")
    try:
        vector = UpstageEmbeddings(model=MODEL_NAME, max_retries=1).embed_query(sentence)
        if len(vector) != VECTOR_SIZE:
            raise ValueError("임베딩 차원 불일치")
        return _remote_matches(dsn, vector, limit)
    except Exception as exc:
        raise RestaurantSearchError("식당 검색에 실패했어요. 잠시 후 다시 시도해 주세요.") from exc


def menu_prices(restaurant_id: str | None = None) -> list[tuple]:
    """V2 메뉴 근거에서 매장별 메뉴와 가격, 출처를 가져온다."""
    import psycopg

    dsn = os.getenv("SOONHUN_SUPABASE_DB_URL", "").strip()
    if not dsn:
        raise RestaurantSearchError("식당 DB 연결 설정이 없습니다.")
    sql = """
        SELECT DISTINCT restaurant_id, metadata->>'메뉴' AS menu_name,
               COALESCE(NULLIF(trim(metadata->>'가격표시'), ''), '가격 미확인') AS price_label,
               metadata->>'자료구분' AS menu_type, source_url, metadata->>'수집일' AS collected_on
        FROM public.soonhun_chunks_v2
        WHERE source_kind = 'menu' AND NULLIF(trim(metadata->>'메뉴'), '') IS NOT NULL
    """
    if restaurant_id:
        sql += " AND restaurant_id = %s"
    try:
        with psycopg.connect(dsn, connect_timeout=8, options="-c statement_timeout=8000") as conn:
            return conn.execute(sql + " ORDER BY restaurant_id, menu_name, price_label",
                                (restaurant_id,) if restaurant_id else (),
                                ).fetchall()
    except psycopg.Error as exc:
        raise RestaurantSearchError("가격표를 조회하지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
