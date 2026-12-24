"""상호와 음식 표현을 검색용으로 정리한다."""
import re
from difflib import get_close_matches

from integrations.restaurants import RestaurantMatch, directory

BRANCH = re.compile(r"(?:숙명여대|숙대입구역|숙대입구|숙대|서울역|효창공원|효창|남영|용산|청파)(?:정문점|직영점|본점|점)?$|(?:직영점|본점)$")
GENERIC = {"스시", "갈비", "카츠", "우동", "한정식", "소국밥", "제육", "식당", "카페", "커피", "국밥", "김밥", "치킨", "분식", "한식", "초밥", "맛집", "정식", "숙대", "냉면", "피자", "버거", "마라탕", "떡볶이", "쌀국수"}
EXCLUDE = re.compile(r"^(?:은|는|을|를)?(?:말고|제외|빼고|빼줘|싫어)")
SYNONYMS = {"돈카츠": "돈가스", "돈까스": "돈가스", "제육볶음": "제육", "순댓국": "순대국", "아아": "아이스아메리카노"}
BRANDS = {"스타벅스": ["스벅", "starbucks"], "투썸플레이스": ["투썸", "twosome"],
          "메가mgc커피": ["메가커피", "메가"], "맘스터치": ["momstouch"], "이디야커피": ["이디야", "ediya"],
          "본솔커피": ["bonsol"], "로스터리카페505": ["카페505", "505"]}


def compact(text: str) -> str:
    """공백과 대소문자 차이를 제거한다."""
    return re.sub(r"\s+", "", text).casefold()


def dish_key(text: str) -> str:
    """메뉴 비교용 동의어를 통일한다."""
    value = compact(text)
    for variant, standard in SYNONYMS.items():
        value = value.replace(variant, standard)
    return value


def resolve_stores(query: str) -> tuple[list[str], list[str], bool, str]:
    """상호 지정과 제외, 단순 조회 여부 및 오타 후보를 구분한다."""
    text = compact(query).strip("?!.,")
    names = {}
    labels = {}
    for key, name, aliases in directory():
        full = compact(name)
        stem = BRANCH.sub("", full)
        labels[key] = name
        registered = aliases if isinstance(aliases, list) else []
        for alias in [full, stem, *registered, *BRANDS.get(stem, [])]:
            value = compact(alias)
            if value and value not in GENERIC:
                names.setdefault(value, set()).add(key)
    remaining = text
    included, excluded = [], []
    for name in sorted(names, key=len, reverse=True):
        if name.isdecimal() and re.search(r"\d" + name + "|" + name + r"\d", text):
            continue
        if name not in remaining or (len(name) == 1 and name != text):
            continue
        if len(name) == 2 and name != text and name not in {"본솔", "스벅", "투썸"}:
            if not re.search(r"(?:^|\s)" + re.escape(name) + r"(?=\s|에서|말고|제외|메뉴|가격|$)", query):
                continue
        before, _, after = remaining.partition(name)
        skip = EXCLUDE.match(after)
        (excluded if skip else included).extend(sorted(names[name]))
        remaining = before + (after[skip.end():] if skip else after)
    if included and not excluded and len(remaining) == 1 and remaining not in "은는요에서의도점집" and get_close_matches(text, names, n=1, cutoff=0.73):
        return [], [], False, labels[included[0]]
    if included or excluded:
        direct = not excluded and remaining in {"", "은", "는", "요", "메뉴", "메뉴판", "가격", "메뉴가격", "영업시간", "정보", "알려줘", "보여줘"}
        return list(dict.fromkeys(included)), excluded, direct, ""
    if len(text) >= 2 and text not in GENERIC and not re.search(r"추천|맛집|점심|저녁|국밥|정식|볶음|라떼|커피|돈가스", text):
        partial = [key for key, name in labels.items() if compact(name).startswith(text)]
        if partial:
            return partial, [], True, ""
        near = get_close_matches(text, names, n=1, cutoff=0.72)
        if near and len(text) >= 3:
            return [], [], False, labels[sorted(names[near[0]])[0]]
    return [], [], False, ""


def allowed_type(query: str, match: RestaurantMatch) -> bool:
    """이용 유형이 명확히 어긋나는 후보를 제외한다."""
    usage = next((line for line in match["content"].splitlines() if line.startswith("이용 유형")), "")
    if not usage or "미확인" in usage:
        return True
    if re.search("카페(?:는)?(?:말고|제외|빼고)", compact(query)):
        return "카페" not in usage
    if re.search("카페|아메리카노|라떼|커피", query):
        return "카페" in usage
    if re.search("식사|밥집|한끼|혼밥|점심|저녁|국밥|제육", compact(query)):
        return "식사" in usage
    return True


def allowed_menu(query: str, menu: str) -> bool:
    """명시적으로 제외한 음식과 메뉴명의 충돌을 검사한다."""
    text = compact(query)
    dish = dish_key(menu)
    if re.search("안매|맵지않|매운거말고|매운음식제외|매운거빼", text) and re.search("매운|불닭|마라|얼큰|청양|매콤|핫칠리", dish):
        return False
    if re.search("고기(?:는|를)?(?:제외|빼|말고|없이)|채식|비건", text) and re.search("고기|돈가스|제육|돼지|소고기|닭|치킨|갈비|삼겹|육회|베이컨|국밥|스테이크", dish):
        return False
    for word in re.findall(r"([가-힣A-Za-z]+?)(?:은|는|을|를)?\s*(?:제외|빼고|말고|없이)", query):
        if dish_key(word) in dish:
            return False
    return True
