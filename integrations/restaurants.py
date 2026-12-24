"""순헌관 주변 식당의 후기와 메뉴를 벡터 검색한다."""
import json
import os
import re
from collections.abc import Callable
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


CandidateSelector = Callable[[list[RestaurantMatch]], list[RestaurantMatch]]


def _remote_matches(
    dsn: str, vector: list[float], limit: int, select: CandidateSelector | None = None,
) -> list[RestaurantMatch]:
    """벡터 순으로 가벼운 후보를 검토하고 통과한 매장의 근거만 조회한다."""
    import psycopg

    shortlist_sql = """
        WITH menus AS (
            SELECT restaurant_id, string_agg(metadata->>'메뉴', ', ') AS names
            FROM public.soonhun_chunks_v2 WHERE source_kind = 'menu' GROUP BY restaurant_id
        )
        SELECT p.restaurant_id, restaurant_name, substring(content from '업종 [^\n]+'),
               names, metadata #>> '{store,영업판정주의}',
               (SELECT jsonb_agg(jsonb_build_array(
                    h->>'요일또는구분', h->>'예외일', h->>'조회일', h->>'휴무', h->>'시작',
                    h->>'종료', h->>'익일종료', h->>'휴식시간', h->>'주문마감'))
                FROM jsonb_array_elements(metadata->'hours') h)
        FROM public.soonhun_chunks_v2 p LEFT JOIN menus USING (restaurant_id)
        WHERE source_kind='profile' AND embedding_model=%s
        ORDER BY embedding OPERATOR(extensions.<=>) %s::extensions.vector, p.restaurant_id LIMIT %s
    """
    sql = """
        WITH ranked AS MATERIALIZED (
            SELECT chunk_id, restaurant_id, restaurant_name, source_kind,
                   content, source_url, metadata,
                   embedding OPERATOR(extensions.<=>) %s::extensions.vector AS distance
            FROM public.soonhun_chunks_v2
            WHERE embedding_model = %s AND restaurant_id = ANY(%s)
        ), profiles AS (
            SELECT * FROM ranked WHERE source_kind = 'profile'
            ORDER BY distance, restaurant_id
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
        encoded = json.dumps(vector)
        fields = ("요일또는구분", "예외일", "조회일", "휴무", "시작", "종료", "익일종료", "휴식시간", "주문마감")
        candidates: list[RestaurantMatch] = []
        for key, name, category, menus, note, hours in conn.execute(shortlist_sql, (MODEL_NAME, encoded, limit)):
            candidates.append({
                "restaurant_id": key, "name": name, "content": "", "source_url": "",
                "hours": [dict(zip(fields, row)) for row in hours or []], "hours_note": note or "",
                "evidence": [{"source_kind": "profile", "source_url": "",
                              "content": f"{category or ''}\n메뉴 {menus or ''}"}],
            })
        chosen = select(candidates) if select else candidates
        if not chosen:
            return []
        ids = [item["restaurant_id"] for item in chosen]
        rows = conn.execute(sql, (encoded, MODEL_NAME, ids)).fetchall()
    if os.getenv("SOONHUN_VERIFY_V2") == "1":
        profiles = sum(item["source_kind"] == "profile" for row in rows for item in row[4])
        print("public.soonhun_chunks_v2", len({row[0] for row in rows}), profiles, flush=True)
    details = [
        {
            "restaurant_id": key, "name": name, "content": content,
            "source_url": url, "evidence": evidence, "hours": hours or [],
            "hours_note": note or "", "hours_url": hours_url or "",
        }
        for key, name, content, url, evidence, hours, note, hours_url in rows
    ]
    by_id = {item["restaurant_id"]: item for item in details}
    result = []
    for item in chosen:
        detail = by_id.get(item["restaurant_id"])
        if detail:
            if "price_ratio" in item:
                detail.update(evidence=item["evidence"], price_ratio=item["price_ratio"])
            if "visit_label" in item:
                detail["visit_label"] = item["visit_label"]
            result.append(detail)
    return result


def search_restaurants(
    sentence: str, limit: int = 3, select: CandidateSelector | None = None,
) -> list[RestaurantMatch]:
    """공동 V2 DB에서만 식당을 검색한다."""
    dsn = os.getenv("SOONHUN_SUPABASE_DB_URL", "").strip()
    if not dsn:
        raise RestaurantSearchError("식당 DB 연결 설정이 없습니다. 관리자에게 문의해 주세요.")
    try:
        vector = UpstageEmbeddings(model=MODEL_NAME, max_retries=0, request_timeout=10).embed_query(sentence)
        if len(vector) != VECTOR_SIZE:
            raise ValueError("임베딩 차원 불일치")
        return _remote_matches(dsn, vector, limit, select)
    except Exception as exc:
        raise RestaurantSearchError("식당 검색에 실패했어요. 잠시 후 다시 시도해 주세요.") from exc


def menu_prices(restaurant_id: str | None = None, *, ids: list[str] | None = None) -> list[tuple]:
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
    elif ids is not None:
        sql += " AND restaurant_id = ANY(%s)"
    try:
        with psycopg.connect(dsn, connect_timeout=8, options="-c statement_timeout=8000") as conn:
            return conn.execute(sql + " ORDER BY restaurant_id, menu_name, price_label",
                                (restaurant_id,) if restaurant_id else (ids,) if ids is not None else (),
                                ).fetchall()
    except psycopg.Error as exc:
        raise RestaurantSearchError("가격표를 조회하지 못했어요. 잠시 후 다시 시도해 주세요.") from exc


def find_restaurants_by_name(query: str, *, menu_lookup: bool = False) -> list[RestaurantMatch]:
    """V2에서 매장명을 우선 조회하고 단일 메뉴 요청은 메뉴판으로 검증한다."""
    import psycopg

    dsn = os.getenv("SOONHUN_SUPABASE_DB_URL", "").strip()
    if not dsn:
        raise RestaurantSearchError("식당 DB 연결 설정이 없습니다.")
    normalized = re.sub(r"\s+", "", query).casefold()
    sql = """
        WITH profiles AS (
            SELECT *, lower(regexp_replace(restaurant_name, '[[:space:]]+', '', 'g')) AS needle
            FROM public.soonhun_chunks_v2 WHERE source_kind='profile'
        )
        SELECT restaurant_id, restaurant_name, content, source_url, metadata->'hours',
               metadata #>> '{store,영업판정주의}', metadata #>> '{store,영업출처}'
        FROM profiles
        WHERE needle = %s
           OR EXISTS (
                SELECT 1
                FROM jsonb_array_elements_text(
                    CASE WHEN jsonb_typeof(metadata #> '{store,별칭}') = 'array'
                         THEN metadata #> '{store,별칭}' ELSE '[]'::jsonb END
                ) AS aliases(alias_name)
                WHERE lower(regexp_replace(alias_name, '[[:space:]]+', '', 'g')) = %s
           )
           OR (length(needle) >= 2 AND strpos(%s, needle) > 0
            AND split_part(%s, needle, 2) !~ '^(말고|제외|빼고)')
        ORDER BY length(needle) DESC, restaurant_id LIMIT 4
    """
    try:
        with psycopg.connect(dsn, connect_timeout=8, options="-c statement_timeout=8000") as conn:
            rows = conn.execute(sql, (normalized,) * 4).fetchall()
            if rows:
                return [{"restaurant_id": key, "name": name, "content": content, "source_url": url,
                         "hours": hours or [], "hours_note": note or "", "hours_url": source or url}
                        for key, name, content, url, hours, note, source in rows]
            if not menu_lookup or not re.fullmatch(r"[가-힣]{2,14}", normalized):
                return []
            # 단일 메뉴명은 판매 메뉴판에서 확인하고 복합 요청은 기존 추천 과정에 맡긴다.
            menu_sql = """
                WITH dishes AS (
                    SELECT restaurant_id, metadata->>'메뉴' AS dish, source_url,
                           regexp_replace(metadata->>'메뉴', '[[:space:]]+', '', 'g') AS compact
                    FROM public.soonhun_chunks_v2
                    WHERE source_kind='menu' AND metadata->>'자료구분' IS DISTINCT FROM '포장·배달'
                ), hits AS (
                    SELECT DISTINCT ON (restaurant_id) restaurant_id, dish, source_url, compact
                    FROM dishes WHERE compact=%s OR (strpos(compact,%s)>0 AND %s ~ '(볶음|국밥|찌개|정식|덮밥|칼국수|쌀국수|냉면|돈까스|돈카츠|삼겹살|제육)$')
                    ORDER BY restaurant_id, length(compact), dish
                )
                SELECT p.restaurant_id, p.restaurant_name, h.dish, h.source_url, p.metadata->'hours',
                       p.metadata #>> '{store,영업판정주의}', p.metadata #>> '{store,영업출처}'
                FROM hits h JOIN public.soonhun_chunks_v2 p USING (restaurant_id)
                WHERE p.source_kind='profile'
                ORDER BY length(h.compact), p.restaurant_id
            """
            return [{"restaurant_id": key, "name": name, "content": dish, "source_url": url,
                     "hours": hours or [], "hours_note": note or "", "hours_url": source or "",
                     "recommended_menu": dish, "recommendation_reason": f"메뉴판에서 {dish} 판매를 확인했어요."}
                    for key, name, dish, url, hours, note, source in conn.execute(menu_sql, (normalized,) * 3)]
    except psycopg.Error as exc:
        raise RestaurantSearchError("매장 정보를 조회하지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
