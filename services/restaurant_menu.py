"""V2에 저장된 매장별 메뉴와 가격을 표시한다."""
import re

import streamlit as st

from integrations.restaurants import RestaurantSearchError, menu_prices

PLACE_ID = re.compile(r"naver-(\d+)")


def menu_url(restaurant_id: str) -> str | None:
    """확인된 플레이스 ID로 해당 매장의 메뉴판 주소를 만든다."""
    match = PLACE_ID.fullmatch(restaurant_id)
    if match is None:
        return None
    return f"https://pcmap.place.naver.com/restaurant/{match[1]}/menu/list"


def show_menu(restaurant_id: str, key: str) -> None:
    """메뉴 보기 영역을 열 때만 가격과 원본 출처를 화면에 표시한다."""
    panel = st.expander("메뉴·가격 보기", key=key, on_change="rerun")
    if not panel.open:
        return
    with panel:
        try:
            saved = menu_prices(restaurant_id)
        except RestaurantSearchError:
            st.warning("메뉴 DB를 조회하지 못했어요. 잠시 후 다시 시도해 주세요.")
        else:
            if saved:
                st.dataframe(
                    [{"메뉴": name, "가격": price, "구분": kind} for _, name, price, kind, _, _ in saved],
                    hide_index=True, width="stretch",
                )
                dates = sorted({date for *_, date in saved if date and date != "미확인"})
                stamp = f"수집일 {', '.join(dates)}" if dates else "수집일 미확인"
                st.caption(f"{stamp} · 총 {len(saved)}개 · 현재 판매 메뉴 및 가격과 다를 수 있어요.")
                sources = list(dict.fromkeys(row[4] for row in saved if row[4].startswith("https://")))
                for index, url in enumerate(sources, 1):
                    label = "원본 출처 보기" if len(sources) == 1 else f"원본 출처 {index} 보기"
                    st.link_button(label, url, key=f"{key}-source-{index}")
                if sources:
                    return
            else:
                st.info("저장된 메뉴 정보가 없어요.")
        if url := menu_url(restaurant_id):
            st.link_button("네이버 플레이스 메뉴판 보기", url, key=f"{key}-source")
