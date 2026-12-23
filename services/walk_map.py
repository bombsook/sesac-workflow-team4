"""순헌관 주변 지도에 선택한 식당의 도보 경로를 표시한다."""
import json
from pathlib import Path
from typing import TypedDict

import streamlit as st

MAP_KEY = "selected_walk_restaurant"
ROUTES_FILE = Path(__file__).resolve().parents[1] / "data" / "restaurant_walk_routes.json"
ORIGIN = [126.9647042, 37.5464918]
ROUTE_STYLES = [
    ("#1767e8", "blue", None, 8),
    ("#7438c2", "violet", "11 7", 5),
    ("#bb4b0a", "orange", "2 7", 4),
]


class WalkRoute(TypedDict, total=False):
    id: str
    name: str
    url: str
    minutes: int
    meters: int
    points: list[list[float]]
    pins: list[list[float]]


@st.cache_data
def walk_routes() -> dict[str, WalkRoute]:
    """검증된 순헌관 출발 도보 경로 자료를 읽는다."""
    return {row["id"]: row for row in json.loads(ROUTES_FILE.read_text(encoding="utf-8"))}


def catalog_id(restaurant_id: str, name: str) -> str:
    """로컬 매장명과 정확히 일치하는 경로 ID를 연결한다."""
    routes = walk_routes()
    if restaurant_id in routes or not restaurant_id.startswith("R"):
        return restaurant_id
    normalized = "".join(name.split()).casefold()
    matches = [key for key, route in routes.items()
               if "".join(route["name"].split()).casefold() == normalized]
    return matches[0] if len(matches) == 1 else restaurant_id


def select_walk(restaurant_id: str) -> None:
    """추천 카드에서 누른 매장을 공용 지도에 선택한다."""
    st.session_state[MAP_KEY] = restaurant_id



MAP_TEMPLATE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>html,body,#map{height:100%;margin:0} .leaflet-container{background:#e9eef1}
.leaflet-tooltip.route-label{font:600 13px system-ui,sans-serif;padding:4px 8px;border-radius:6px;}
</style></head><body><div id="map" aria-label="순헌관 주변 도보 지도"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const data = __ROUTE_DATA__;
const latLng = p => [p[1], p[0]];
const map = L.map('map', {scrollWheelZoom: true, wheelPxPerZoomLevel: 180, zoomSnap: 0.5}).setView(latLng(data.start), 16);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom:19, attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
}).addTo(map);
function selectRoute(rank) {
  window.parent.postMessage({type:'sesac:select-route',rank}, '*');
}
function pin(point,label,color,rank) {
  const icon = L.divIcon({className:'walk-pin',iconSize:[28,36],iconAnchor:[14,35],
    html:'<svg width="28" height="36" viewBox="0 0 28 36" aria-hidden="true"><path d="M14 35 C11 28 1 22 1 14 a13 13 0 1 1 26 0 c0 8-10 14-13 21Z" fill="'+color+'" stroke="white" stroke-width="2"/>' +(rank ? '<text x="14" y="19" text-anchor="middle" fill="white" font-size="14" font-weight="700">'+rank+'</text>' : '<circle cx="14" cy="14" r="4" fill="white"/>') +'</svg>'});
  const content = document.createElement('span');
  content.textContent = label;
  const marker = L.marker(latLng(point),{icon,alt:label}).addTo(map)
    .bindTooltip(content,{permanent:!rank,direction:'right',offset:[12,-23],className:'route-label'});
  if (rank) marker.on('click', () => selectRoute(rank));
}
const bounds = [latLng(data.start)];
for (const route of data.routes) {
  const line = route.path.map(latLng);
  if (line.length >= 2) {
    L.polyline(line,{color:'#fff',weight:10,opacity:.9,interactive:false}).addTo(map);
    bounds.push(...line);
  }
  if(route.end) bounds.push(latLng(route.end));
}
for (const route of data.routes) {
  const line = route.path.map(latLng);
  if (line.length >= 2) {
    L.polyline(line,{color:route.color,weight:route.selected ? 10 : route.width,dashArray:route.dash,opacity:route.selected || !data.routes.some(r => r.selected) ? 1 : .38,
      className:'rank-route-'+route.rank,interactive:false}).addTo(map);
  }
}
for (const route of data.routes) {
  const line = route.path.map(latLng);
  if (line.length >= 2) {
    L.polyline(line,{color:route.color,weight:16,opacity:0.001,
      className:'route-hit-'+route.rank}).addTo(map).on('click', () => selectRoute(route.rank));
  }
}
pin(data.start,'출발 · 순헌관','#00866a',0);
for (const route of data.routes) {
  if(route.end) pin(route.end,route.rank+'번 · '+route.name,route.color,route.rank);
}
const selected = data.routes.find(r => r.selected);
if (selected && (selected.path.length || selected.end)) {
  const focus = [latLng(data.start), ...selected.path.map(latLng)];
  if (selected.end) focus.push(latLng(selected.end));
  map.fitBounds(L.latLngBounds(focus), {padding:[45,45],maxZoom:18});
} else if(bounds.length>1) {
  map.fitBounds(L.latLngBounds(bounds),{paddingTopLeft:[32,39],paddingBottomRight:[52,38],maxZoom:18});
}
</script></body></html>"""


def _map_html(ranked_routes: list[tuple[int, WalkRoute]], selected_id: str | None = None) -> str:
    """후보별 경로와 순번을 지도 한 장에 담는다."""
    map_routes = []
    for rank, route in ranked_routes:
        color, _, dash, width = ROUTE_STYLES[rank - 1]
        endpoints = route.get("pins", [])
        map_routes.append({
            "rank": rank,
            "selected": route["id"] == selected_id,
            "name": route["name"],
            "color": color,
            "dash": dash,
            "width": width,
            "path": route.get("points", []),
            "end": endpoints[1] if len(endpoints) == 2 else None,
        })
    payload = json.dumps({"start": ORIGIN, "routes": map_routes}, ensure_ascii=False).replace("<", "\\u003c")
    return MAP_TEMPLATE.replace("__ROUTE_DATA__", payload)


def show_walk_map(recommended_ids: list[str]) -> None:
    """추천 경로를 모두 표시하고 개별 매장 조회도 지원한다."""
    routes = walk_routes()
    ranks = {key: index for index, key in enumerate(recommended_ids[:3], 1)}
    st.subheader("순헌관 주변 지도")
    restaurant_id = st.selectbox(
        "약도를 볼 매장", ["", *routes],
        format_func=lambda key: routes[key]["name"] if key else (
            "추천 경로 모두 보기" if ranks else "매장을 선택해 주세요"
        ),
        key=MAP_KEY,
    )
    ranked_routes = (
        [(ranks.get(restaurant_id, 1), routes[restaurant_id])] if restaurant_id
        else [(rank, routes[key]) for key, rank in ranks.items() if key in routes]
    )
    st.iframe(
        _map_html(ranked_routes), height=340,
        alt="순헌관 출발과 순위별 추천 도보 경로" if ranked_routes else "숙명여대 순헌관 주변 지도와 출발 표시",
    )
    if not restaurant_id and len(ranked_routes) < len(ranks):
        st.caption("경로 자료가 있는 후보만 지도에 표시해요.")
    for rank, route in ranked_routes:
        _, text_color, _, _ = ROUTE_STYLES[rank - 1]
        st.markdown(f":{text_color}[**{rank}번**] · **{route['name']}** · 도보 {route['minutes']}분 · {route['meters']}m")
        if route["minutes"] > 15:
            st.caption("현재 확인한 추천 도보 경로는 15분을 넘어요.")
        if not route.get("points"):
            st.caption("경로선 좌표를 확인할 수 없어 원본 길찾기 링크를 제공해요.")
        st.link_button(f"{rank}번 네이버 지도에서 경로 보기", route["url"])
    if ranked_routes:
        st.caption("경로와 도보 정보는 네이버 지도 조회 결과를 사용합니다.")
