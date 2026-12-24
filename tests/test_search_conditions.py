"""외부 API 호출 없이 매장 검색과 방문 조건을 검증한다."""
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from services.availability import KST, available_matches, leaves_now, visit_time
from services.search_terms import allowed_menu, dish_key, resolve_stores


class SearchConditionsTest(TestCase):
    def test_names(self) -> None:
        """정식 상호와 별칭을 구분하고 오타는 확인을 요청한다."""
        stores = [("a", "청파소국밥", []), ("b", "스타벅스 숙명여대정문점", [])]
        with patch("services.search_terms.directory", return_value=stores):
            for query in ("스벅", "Starbucks", "스타 벅스"):
                self.assertEqual(resolve_stores(query), (["b"], [], True, ""))
            self.assertEqual(resolve_stores("청파소굳밥")[3], "청파소국밥")
            self.assertEqual(resolve_stores("청파소국밥 내일 점심 제육")[:3], (["a"], [], False))
            self.assertEqual(resolve_stores("스벅 말고")[1], ["b"])
            self.assertFalse(resolve_stores("국밥")[0])

    def test_menu(self) -> None:
        """동의어와 제외 조건을 확인한다."""
        self.assertEqual(dish_key("제육 볶음"), dish_key("제육"))
        self.assertEqual(dish_key("돈 카츠"), dish_key("돈까스"))
        self.assertFalse(allowed_menu("안 매운 국밥", "얼큰소국밥"))
        self.assertFalse(allowed_menu("고기 빼고", "직화제육볶음"))

    def test_visit(self) -> None:
        """자정 전후와 시각이 포함된 요청을 확인한다."""
        now = datetime(2026, 12, 24, 23, 40, tzinfo=KST)
        for query, expected in [("30분 뒤", "25 00:10"), ("내일 오전 열한 시 반", "25 11:30"),
                                ("12월 25일 12시", "25 12:00"), ("지금 저녁", "24 23:40")]:
            self.assertEqual(visit_time([query], now).strftime("%d %H:%M"), expected)
        self.assertTrue(leaves_now(["1.5만원 이하"]))
        self.assertFalse(leaves_now(["내일 점심"]))

    def test_arrival(self) -> None:
        """도착 후 식사 시간과 포장 주문 마감 경계를 확인한다."""
        match = dict(restaurant_id="a", name="식당", hours=[
            dict(요일또는구분="매일", 시작="09:00", 종료="21:00", 휴식시간="14:30-15:30", 주문마감="14:20 20:50")
        ])
        with patch("services.availability.walk_routes", return_value={"a": {"minutes": 7}}):
            for minute, takeout, expected in [(3, False, True), (4, False, False), (12, True, True), (13, True, False)]:
                start = datetime(2026, 12, 24, 14, minute, tzinfo=KST)
                result = available_matches([match], start, takeout, add_walk=True)
                self.assertEqual(bool(result), expected)
                if result:
                    self.assertIn("도착 예상", result[0]["visit_label"])
