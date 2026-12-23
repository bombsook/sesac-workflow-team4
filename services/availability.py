"""순헌관 도보 경로와 수집한 영업시간을 방문 시각에 대조한다."""
import re
from datetime import date, datetime, timedelta, timezone

from integrations.restaurants import RestaurantMatch
from services.walk_map import catalog_id, walk_routes

KST = timezone(timedelta(hours=9))
DAYS = "월화수목금토일"
MEALS = {"아침": 8, "점심": 12, "저녁": 18}
UNKNOWN = "영업 확인 필요"
CLOCK = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)|\b(24):00")


def visit_time(queries: list[str], now: datetime | None = None) -> datetime:
    """질문에 명시한 날짜와 시간을 한국 시각으로 합친다."""
    now = (now or datetime.now(KST)).astimezone(KST)
    day, hour, minute = now.date(), now.hour, now.minute
    for text in queries:
        stamp = re.search(
            r"(?<!\d)(?:(\d{4})[년./-]\s*)?(\d{1,2})[월./-]\s*(\d{1,2})일?(?!\d|만|인|명|원|시|분|점(?!심))",
            text,
        )
        weekday = re.search(r"(다음\s*주|이번\s*주)?\s*([월화수목금토일])요일", text)
        if stamp:
            year, month, number = stamp.groups()
            day = date(int(year or now.year), int(month), int(number))
        elif relative := re.search("오늘|내일|모레", text):
            day = now.date() + timedelta(days=["오늘", "내일", "모레"].index(relative[0]))
        elif weekday:
            offset = DAYS.index(weekday[2]) - now.weekday()
            day = now.date() + timedelta(days=offset % 7 if not weekday[1] else
                                         offset + (7 if weekday[1].startswith("다음") else 0))
        clock = re.search(r"(?<!\d)(\d{1,2})(?:\s*시(?!간)\s*(?:(\d{1,2})분|반)?|:(\d{2}))", text)
        if clock:
            hour = int(clock[1])
            minute = int(clock[2] or clock[3] or (30 if "반" in clock[0] else 0))
            period = re.findall("오후|저녁|밤|오전|새벽|점심|아침", text[:clock.start()])
            if 1 <= hour <= 12 and period:
                pm = period[-1] in {"오후", "저녁", "밤", "점심"}
                hour = hour % 12 + (12 if pm else 0)
        elif "정오" in text or "자정" in text:
            hour, minute = (12 if "정오" in text else 0), 0
        elif meal := re.search("아침|점심|저녁", text):
            hour, minute = MEALS[meal[0]], 0
        elif "지금" in text:
            hour, minute = now.hour, now.minute
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def _schedule(rows: list[dict], day: date) -> dict | None:
    """예외일과 요일, 매일 순으로 중복과 충돌을 확인한다."""
    special = [r for r in rows if r.get("예외일") == day.strftime("%m/%d")
               and str(r.get("조회일", ""))[:4] == str(day.year)]
    regular = [r for r in rows if not r.get("예외일")]
    selected = special or [r for r in regular if r.get("요일또는구분") == DAYS[day.weekday()]] or [
        r for r in regular if r.get("요일또는구분") == "매일"]
    fields = ("휴무", "시작", "종료", "익일종료", "휴식시간", "주문마감")
    if not selected or any(r.get(k) != selected[0].get(k) for r in selected for k in fields):
        return None
    return selected[0]


def _minutes(value: str) -> list[int]:
    """표기된 시각을 자정 기준 분으로 바꾼다."""
    return [int(h or next_day) * 60 + int(m or 0) for h, m, next_day in CLOCK.findall(value)]


def _orders(text: str, takeout: bool) -> str:
    """매장과 포장 마감이 함께 표기되면 해당 주문 방식만 고른다."""
    parts = re.split(r"[,;/\n]|(?<=\d)\s+(?=매장|홀|포장|배달)", text)
    target, other = ("포장|배달", "매장|홀") if takeout else ("매장|홀", "포장|배달")
    return " ".join(p for p in parts if not re.search(other, p) or re.search(target, p))


def _status(row: dict, current: int, takeout: bool, include_closed: bool = False) -> str | None:
    """한 영업일의 회차별 마감과 임박 안내를 계산한다."""
    if str(row.get("휴무")).strip() in {"1", "True", "휴무", "Y"}:
        return "휴무" if include_closed else None
    starts, ends = [_minutes(str(row.get(k) or "")) for k in ("시작", "종료")]
    if len(starts) != 1 or len(ends) != 1:
        return UNKNOWN
    start = starts[0]
    overnight = str(row.get("익일종료")) == "1"
    end = ends[0] + (1440 if overnight and ends[0] < 1440 else 0)
    if not start < end <= start + 1440:
        return UNKNOWN
    if not start <= current < end:
        return ("영업 시작 전" if current < start else "영업 종료") if include_closed else None

    def times(text: str) -> list[int]:
        """자정 이후 시각을 영업 시작일 기준으로 맞춘다."""
        return [v + 1440 if overnight and v < start else v for v in _minutes(text)]

    break_text = str(row.get("휴식시간") or "")
    order_text = _orders(str(row.get("주문마감") or ""), takeout)
    breaks = times(break_text)
    orders = times(order_text)
    uncertain = any(re.search(r"전화|문의|확인|미정|변동|재료\s*소진|유\s*[ㆍ·/]\s*무", text)
                    for text in (break_text, order_text))
    if break_text.strip() and not breaks and not re.search(r"없이|없습니다|없음", break_text):
        uncertain = True
    events = [(end, "영업 종료")]
    lower, upper = start, end
    if len(breaks) % 2:
        return UNKNOWN
    for left, right in zip(breaks[::2], breaks[1::2]):
        if not start <= left < right <= end:
            return UNKNOWN
        if left <= current < right:
            return "브레이크타임" if include_closed else None
        if right <= current:
            lower = max(lower, right)
        else:
            upper = min(upper, left)
            events.append((left, "휴식 시작"))
    for cutoff in orders:
        if lower <= cutoff <= upper:
            if current >= cutoff:
                return "주문 마감" if include_closed else None
            events.append((cutoff, "주문 마감"))
    alerts = [f"{kind} {v // 60 % 24:02}:{v % 60:02}까지 {v-current}분"
              for v, kind in sorted(events) if 0 < v - current <= 30]
    if uncertain:
        alerts.insert(0, UNKNOWN)
    return " · ".join(alerts) or "영업시간 내"


def visit_label(match: RestaurantMatch, visit: datetime, takeout: bool, include_closed: bool = False) -> str | None:
    """전날 심야 영업과 당일 시간표를 확인하고 제외 대상에는 값을 반환하지 않는다."""
    rows = [r for r in (match.get("hours") or []) if isinstance(r, dict)]
    today = _schedule(rows, visit.date())
    previous = _schedule(rows, visit.date() - timedelta(days=1))
    current = visit.hour * 60 + visit.minute
    status = _status(today, current, takeout, include_closed) if today else UNKNOWN
    if previous and str(previous.get("익일종료")) == "1":
        ends = _minutes(str(previous.get("종료") or ""))
        if len(ends) == 1 and current < ends[0] < 1440:
            status = _status(previous, current + 1440, takeout, include_closed)
    if status is None:
        return None
    if match.get("hours_note", "").strip() and status != UNKNOWN:
        status = UNKNOWN + (" · " + status if "까지" in status else "")
    return f"{visit:%Y-%m-%d %H:%M} 방문 기준 · {status}"


def available_matches(matches: list[RestaurantMatch], visit: datetime, takeout: bool) -> list[RestaurantMatch]:
    """도보 15분 이내이며 방문 시각에 제외되지 않은 매장을 남긴다."""
    routes = walk_routes()
    result = []
    for match in matches:
        route = routes.get(catalog_id(match["restaurant_id"], match["name"]))
        minutes = route.get("minutes") if route else None
        if type(minutes) not in (int, float) or not 0 <= minutes <= 15:
            continue
        if label := visit_label(match, visit, takeout):
            result.append({**match, "visit_label": label})
    return result
