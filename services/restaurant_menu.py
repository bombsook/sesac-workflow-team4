"""공개 플레이스 메뉴판에서 매장별 가격을 조회한다."""
import csv
import re
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import TypedDict

import streamlit as st
from integrations.restaurants import RestaurantSearchError, menu_prices
from playwright.sync_api import Error, sync_playwright

PLACE_ID = re.compile(r"naver-(\d+)")
KST = timezone(timedelta(hours=9))


class MenuLookupError(Exception):
    """공개 메뉴판을 조회하지 못한 경우."""


class MenuItem(TypedDict):
    name: str
    price: str


def menu_url(restaurant_id: str) -> str | None:
    """확인된 플레이스 ID로 해당 매장의 메뉴판 주소를 만든다."""
    match = PLACE_ID.fullmatch(restaurant_id)
    if match is None:
        return None
    return f"https://pcmap.place.naver.com/restaurant/{match[1]}/menu/list"


@st.cache_data(ttl=600, max_entries=132, show_spinner=False)
def lookup_menu(restaurant_id: str) -> tuple[list[MenuItem], str, str]:
    """브라우저에서 현재 공개된 가격을 읽어 최대 15개를 돌려준다."""
    url = menu_url(restaurant_id)
    if url is None:
        raise MenuLookupError("공개 메뉴판을 확인할 매장 ID가 없어요.")
    try:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel="chrome", headless=True)
            except Error:
                browser = playwright.chromium.launch(headless=True)
            with browser:
                page = browser.new_page()
                response = page.goto(url, wait_until="domcontentloaded", timeout=12000)
                if response is None or not response.ok:
                    raise MenuLookupError("메뉴판을 지금 조회할 수 없어요. 원본 링크에서 확인해 주세요.")
                rows = page.locator('li:has(.lZCdr), li:has(.lPzHi)')
                rows.first.wait_for(timeout=7000)
                menu_type = '포장·배달 메뉴판 가격' if page.locator('.lPzHi').count() else '공개 메뉴판 가격'
                items = rows.evaluate_all("""rows => rows.flatMap(row => {
                    const name = row.querySelector('.lZCdr, .lPzHi')?.textContent?.trim();
                    const price = row.querySelector('.N4UFh, .p2H02')?.textContent?.trim();
                    return name && price ? [{name, price}] : [];
                }).slice(0, 15)""")
    except Error as exc:
        raise MenuLookupError("메뉴판이 없거나 지금 조회할 수 없어요. 원본 링크에서 확인해 주세요.") from exc
    return items, datetime.now(KST).strftime("%Y-%m-%d %H:%M"), menu_type


@st.cache_data
def saved_menu_snapshot(restaurant_id: str) -> list[tuple]:
    """앱에 포함한 가격표에서 확인된 매장의 기록을 읽는다."""
    path = Path(__file__).resolve().parents[1] / "data" / "restaurant_menu_prices.csv"
    with path.open(encoding="utf-8-sig", newline="") as file:
        return [(row[0], *row[2:]) for row in csv.reader(file) if row and row[0] == restaurant_id]


def show_menu(restaurant_id: str, key: str) -> None:
    """메뉴 보기 영역을 열 때만 가격과 원본 출처를 화면에 표시한다."""
    panel = st.expander("메뉴·가격 보기", key=key, on_change="rerun")
    if not panel.open:
        return
    with panel:
        try:
            saved = menu_prices(restaurant_id)
        except RestaurantSearchError:
            saved = []
        if not saved:
            saved = saved_menu_snapshot(restaurant_id)
        if saved:
            st.dataframe([{"메뉴": name, "가격": price, "구분": kind} for _, name, price, kind, _, _ in saved],
                         hide_index=True, width="stretch")
            st.caption(f"{saved[0][5]} 수집 · 총 {len(saved)}개 · 현재 판매 가격과 다를 수 있어요.")
            st.link_button("네이버 플레이스 원본 메뉴판 보기", saved[0][4], key=f"{key}-source")
            return
        url = menu_url(restaurant_id)
        if url is None:
            st.caption("이 매장은 공개 메뉴판을 확인할 장소 ID가 없어요.")
            return
        try:
            with st.spinner("공개 메뉴판에서 메뉴와 가격을 확인하고 있어요."):
                items, checked_at, menu_type = lookup_menu(restaurant_id)
        except MenuLookupError as exc:
            st.info(str(exc))
        else:
            if items:
                st.table([{"메뉴": item["name"], "가격": item["price"]} for item in items])
                st.caption(f"{menu_type} · 확인 시각 {checked_at} 한국 시간. 매장 판매 여부와 가격은 달라질 수 있어요.")
            else:
                st.caption("공개 메뉴판에서 가격이 표시된 메뉴를 찾지 못했어요.")
        st.link_button("네이버 플레이스 원본 메뉴판 보기", url, key=f"{key}-source")
