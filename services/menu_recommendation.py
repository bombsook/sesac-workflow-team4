"""타임리가 선택한 메뉴를 저장된 식당 근거와 대조한다."""
import json
import logging
import re
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from integrations.timely_chat import timely_chat
from pydantic import BaseModel, Field

from services.search_terms import allowed_menu, dish_key
from integrations.restaurants import RestaurantMatch, menu_prices

LOGGER = logging.getLogger(__name__)
PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "menu_recommendation.md"
WARM = re.compile(r"따뜻|뜨끈|뜨거|따끈")
WARM_DISH = re.compile(r"국밥|갈비탕|설렁탕|곰탕|감자탕|해장국|순댓국|순대국|육개장|삼계탕|닭한마리|매운탕|어묵탕|[가-힣]+탕|[가-힣]+국|찌개|전골|마라탕|우동|쌀국수|칼국수|수제비|라멘|짬뽕|온면")
COLD_DISH = re.compile(r"냉면|냉우동|냉쌀국수|냉국|냉모밀|냉소바|냉라멘|냉짬뽕|냉칼국수|냉콩국수|콩국수|모밀|소바|비빔|물회|냉채|차가|아이스|덮밥|볶음밥")


class Choice(BaseModel):
    restaurant_id: str
    evidence_index: int = Field(ge=0)
    menu_id: str | None = None
    menu: str = Field(default="", max_length=120)
    reason: str = Field(min_length=2, max_length=220)


class MenuChoices(BaseModel):
    choices: list[Choice] = Field(max_length=6)


class MenuRecommendationError(Exception):
    """메뉴 판단을 실행할 수 없을 때 알린다."""


def wants_warm_broth(queries: list[str]) -> bool:
    """사용자가 따뜻한 국물이라는 명시 조건을 줬는지 확인한다."""
    request = " ".join(queries)
    return bool(WARM.search(request) and "국물" in request)


def wants_general_broth(queries: list[str]) -> bool:
    """국물 요리 종류를 지정하지 않은 따뜻한 국물 요청인지 판단한다."""
    return wants_warm_broth(queries) and not WARM_DISH.search(" ".join(queries))


def _broth_family(menu: str) -> str:
    """국물 메뉴를 계열로 묶어 비슷한 후보가 반복되는 것을 막는다."""
    for family, pattern in (
        ("국밥", r"국밥|순대국|순댓국|해장국"),
        ("쌀국수", r"쌀국수"),
        ("한식 탕·국", r"탕|곰탕|설렁탕|삼계탕|육개장|국$"),
        ("찌개·전골", r"찌개|전골"),
        ("국물 면", r"우동|칼국수|라멘|짬뽕|온면|수제비"),
    ):
        if re.search(pattern, menu):
            return family
    return menu


def _diverse_broth(matches: list[RestaurantMatch]) -> list[RestaurantMatch]:
    """국밥이 있으면 먼저 표시하고 같은 계열은 한 번만 추천한다."""
    by_family: dict[str, RestaurantMatch] = {}
    for match in matches:
        family = _broth_family(match.get("recommended_menu", ""))
        by_family.setdefault(family, match)
    preferred = ("국밥", "한식 탕·국", "찌개·전골")
    priority = [by_family[family] for family in preferred if family in by_family]
    return (priority + [match for family, match in by_family.items() if family not in preferred])[:4]


def within_budget(matches: list[RestaurantMatch], limit_won: int, takeout: bool, comparison: str = "at_most") -> list[RestaurantMatch]:
    """가격 조건에 맞는 메뉴와 매장별 비중을 계산한다."""
    eligible: dict[str, list[dict]] = {}
    counts: dict[str, int] = {}
    for key, name, price, kind, url, date in menu_prices(ids=[item["restaurant_id"] for item in matches]):
        expected_kind = "포장·배달" if takeout else "일반"
        # 기존 자료는 지점 ID가 일치하는 매장 메뉴판 출처가 있을 때만 일반 메뉴로 취급한다.
        verified_dine_in = kind == "기존자료" and not takeout and re.fullmatch(
            rf"https://(?:pcmap|m)\.place\.naver\.com/restaurant/{re.escape(key.removeprefix('naver-'))}/menu/list/?",
            url,
        )
        if kind != expected_kind and not verified_dine_in:
            continue
        amount = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)"
        amounts = re.fullmatch(rf"({amount})(?:\s*원?\s*[~～–-]\s*({amount}))?\s*원", price.strip())
        if not amounts:
            continue
        lower = int(amounts[1].replace(",", ""))
        upper = int((amounts[2] or amounts[1]).replace(",", ""))
        if upper < lower:
            continue
        counts[key] = counts.get(key, 0) + 1
        if (comparison == "at_most" and upper > limit_won) or (comparison == "at_least" and lower < limit_won):
            continue
        eligible.setdefault(key, []).append({
            "content": f"메뉴 {name} {price}", "source_url": url, "source_kind": "price",
            "menu_name": name, "price_label": price,
        })
    return [{**match, "evidence": eligible[match["restaurant_id"]],
             "price_ratio": len(eligible[match["restaurant_id"]]) / counts[match["restaurant_id"]]}
            for match in matches if match["restaurant_id"] in eligible]


def rank_candidates(queries: list[str], matches: list[RestaurantMatch], limit: int = 12) -> list[RestaurantMatch]:
    """가격 조건 비중과 음식 일치도를 반영해 후보 순위를 정한다."""
    general = wants_general_broth(queries)
    terms = set(re.findall(r"[가-힣A-Za-z]{2,}", " ".join(queries)))
    terms = {re.sub(r"(?:으로|이랑|하고|을|를|이|가|은|는|에|도)$", "", term) for term in terms}
    terms -= {"메뉴", "추천", "식당", "맛집", "도보", "순헌관", "근처", "국물", "음식", "주변",
              "아침", "점심", "저녁", "오늘", "내일", "지금", "혼밥"}

    def priority(match: RestaurantMatch) -> int:
        """상호나 후기의 우연한 단어 일치보다 음식 관련 필드를 신뢰한다."""
        lines = [line for source in match.get("evidence", []) for line in source["content"].splitlines()
                 if line.startswith(("메뉴 ", "업종 "))]
        score = 0
        for line in lines:
            if any(len(term) >= 2 and dish_key(term) in dish_key(line[3:]) for term in terms):
                score = max(score, 6)
            if general:
                for dish in re.findall(r"[가-힣]+", line[3:]):
                    if COLD_DISH.search(dish) or not WARM_DISH.search(dish):
                        continue
                    family = _broth_family(dish)
                    if family == "국밥" and line.startswith("업종 "):
                        score = max(score, 5)
                    elif family in ("한식 탕·국", "찌개·전골", "국밥"):
                        score = max(score, 3)
                    else:
                        score = max(score, 2)
        return score

    return sorted(matches, key=lambda match: (match.get("price_ratio", 0), priority(match)), reverse=True)[:limit]


def verify_choices(
    queries: list[str], candidates: list[RestaurantMatch], choices: list[Choice],
) -> list[RestaurantMatch]:
    """식당과 근거 번호, 메뉴명 및 따뜻한 국물 조건을 코드로 검증한다."""
    by_id = {candidate["restaurant_id"]: candidate for candidate in candidates}
    accepted: dict[str, RestaurantMatch] = {}
    warm = wants_warm_broth(queries)
    for choice in choices:
        restaurant = by_id.get(choice.restaurant_id)
        if restaurant is None or choice.restaurant_id in accepted:
            continue
        evidence = restaurant.get("evidence", [])
        if choice.evidence_index >= len(evidence):
            continue
        source = evidence[choice.evidence_index]
        if source["source_kind"] == "visitor" and "본문언급어_긍정여부미판정" in source["content"]:
            continue
        if choice.menu_id:
            source = next((s for s in evidence if s.get("menu_id") == choice.menu_id), None)
            if source is None:
                continue
        menu = source.get("menu_name") or choice.menu.strip()
        if source["source_kind"] == "price" and menu != source["menu_name"]:
            continue
        occurrences = list(re.finditer(r"(?<![가-힣A-Za-z0-9])" + r"\s*".join(re.escape(c) for c in re.sub(r"\s+", "", menu)), source["content"]))
        if len(menu) < 2 or not occurrences or not allowed_menu(" ".join(queries), menu):
            continue
        if warm:
            if not WARM_DISH.search(menu) or COLD_DISH.search(menu):
                continue
            if all(re.search(r"(?:냉|차가운|시원한|아이스)\s*$",
                             source["content"][max(0, hit.start() - 9):hit.start()])
                   for hit in occurrences):
                continue
        reason = choice.reason
        if source["source_kind"] == "price" and warm:
            reason = "따뜻한 국물 요리로, 요청한 가격 조건에 맞아요."
        accepted[choice.restaurant_id] = {
            **restaurant,
            "content": source["content"],
            "source_url": source["source_url"],
            "recommended_menu": menu,
            "price_label": source.get("price_label", ""),
            "recommendation_reason": reason,
            "menu_source_kind": source["source_kind"],
        }
    matches = list(accepted.values())
    if any("price_ratio" in match for match in matches):
        order = {candidate["restaurant_id"]: index for index, candidate in enumerate(candidates)}
        return sorted(matches, key=lambda match: order[match["restaurant_id"]])[:4]
    return _diverse_broth(matches) if wants_general_broth(queries) else matches[:4]


def recommend_menus(queries: list[str], candidates: list[RestaurantMatch]) -> list[RestaurantMatch]:
    """타임리에 후보 근거를 한 번에 전달해 추천 목록을 받는다."""
    query = " ".join(queries)
    terms = [dish_key(term) for term in query.split() if len(term) > 1]

    def relevant(item: RestaurantMatch) -> list[tuple[int, dict]]:
        """원본 근거 번호를 유지하며 메뉴 일치 항목과 벡터 상위 근거를 보낸다."""
        sources = list(enumerate(item.get("evidence", [])))
        selected = []
        count = 0
        for index, source in sources:
            name = source.get("menu_name") or ""
            if name and source["source_kind"] in {"menu", "price"}:
                if not allowed_menu(query, name):
                    continue
                if count >= 6 and not any(term in dish_key(name) or dish_key(name) in term for term in terms):
                    continue
                count += 1
            selected.append((index, source))
        return selected

    evidence = [
        {"restaurant_id": item["restaurant_id"], "name": item["name"],
         "evidence": [{"content": source["content"], "source_kind": source["source_kind"], "evidence_index": i,
                       "menu_id": source.get("menu_id"), "menu_name": source.get("menu_name")}
                      for i, source in relevant(item)
                      if not (source["source_kind"] == "visitor" and "본문언급어_긍정여부미판정" in source["content"])]}
        for item in candidates if item.get("evidence")
    ]
    if not evidence:
        return []
    try:
        prompt = PROMPT.read_text(encoding="utf-8-sig")
        model = timely_chat(timeout=25, max_retries=0)
        result = model.with_structured_output(MenuChoices, method="function_calling").invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=json.dumps({"queries": queries, "general_warm_broth": wants_general_broth(queries), "restaurants": evidence}, ensure_ascii=False)),
        ])
        if not isinstance(result, MenuChoices):
            raise ValueError("구조화 응답을 확인할 수 없습니다.")
    except Exception as exc:
        LOGGER.warning("타임리 메뉴 판단 실패 (%s)", type(exc).__name__)
        raise MenuRecommendationError("메뉴 조건을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
    return verify_choices(queries, candidates, result.choices)
