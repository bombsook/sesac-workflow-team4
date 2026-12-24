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
    ("#00866a", "green", "8 5", 5),
]


class WalkRoute(TypedDict, total=False):
    id: str
    option: str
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


def catalog_id(restaurant_id: str, name: str, routes: dict[str, WalkRoute] | None = None) -> str:
    """로컬 매장명과 정확히 일치하는 경로 ID를 연결한다."""
    if routes is None:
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
.walk-time{position:absolute;left:31px;top:2px;white-space:nowrap;background:white;border:1px solid currentColor;
  border-radius:12px;padding:3px 7px;font:700 12px/16px system-ui,sans-serif;
  box-shadow:0 2px 6px #13284726;pointer-events:none}
#map .leaflet-control-attribution {font-size:11px;color:#49576b;background:rgba(255,255,255,.9);border-radius:5px 0 0;}
#map .leaflet-control-zoom {border:0;box-shadow:none;}
#map .leaflet-control-zoom a,#map .fit-all {
  display:grid;place-items:center;width:34px;height:34px;margin-bottom:6px;
  background:white;color:#244579;border:1px solid #dbe5f4;border-radius:50%;
  box-shadow:0 2px 8px #16315d29;cursor:pointer;padding:0;
}
#map .leaflet-control-zoom a:hover,#map .fit-all:hover {background:#e8f1ff;color:#1855bf}
#map .leaflet-control-zoom .leaflet-disabled {color:#9baac3}
.walk-pin.active-pin svg {transform:scale(1.2);transform-origin:50% 100%;filter:drop-shadow(0 2px 3px #10244a66)}
</style></head><body><div id="map" aria-label="순헌관 주변 도보 지도"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const data = __ROUTE_DATA__;
const latLng = p => [p[1], p[0]];
const map = L.map('map', {scrollWheelZoom: true, wheelPxPerZoomLevel: 180, zoomSnap: 0.5}).setView(latLng(data.start), 16);
map.attributionControl.setPrefix(false);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom:19, attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' + (data.routes.length ? ' · 도보 경로: 네이버 지도' : '')
}).addTo(map);
function selectRoute(rank) {
  window.parent.postMessage({type:'sesac:select-route',rank}, '*');
}
const timePins = [];
function pin(point,label,color,rank,minutes) {
  const icon = L.divIcon({className:'walk-pin',iconSize:[28,36],iconAnchor:[14,35],
    html:'<svg width="28" height="36" viewBox="0 0 28 36" aria-hidden="true"><path d="M14 35 C11 28 1 22 1 14 a13 13 0 1 1 26 0 c0 8-10 14-13 21Z" fill="'+color+'" stroke="white" stroke-width="2"/>' +(rank ? '<text x="14" y="19" text-anchor="middle" fill="white" font-size="14" font-weight="700">'+rank+'</text>' : '<circle cx="14" cy="14" r="4" fill="white"/>') +'</svg>'});
  const content = document.createElement('span');
  content.textContent = label;
  const marker = L.marker(latLng(point),{icon,alt:label}).addTo(map)
    .bindTooltip(content,{permanent:!rank,direction:rank?'top':'right',offset:rank?[0,-34]:[12,-23],className:'route-label'});
  if (!rank) return;
  if (data.routes.some(r => r.rank === rank && r.selected)) {
    marker.getElement().classList.add('active-pin');
    marker.setZIndexOffset(500);
  }
  marker.on('click', () => selectRoute(rank));
  const badge = document.createElement('span');
  badge.className = 'walk-time';
  badge.textContent = '도보 ' + minutes + '분';
  badge.style.color = color;
  marker.getElement().append(badge);
  marker.getElement().setAttribute('aria-label', label + ' · ' + badge.textContent);
  timePins.push(badge);
}
function placeTimes() {
  const occupied = [...document.querySelectorAll('.walk-pin,.leaflet-control,.route-label')]
    .map(el => el.getBoundingClientRect());
  for (const badge of timePins) {
    const pin = badge.parentElement.getBoundingClientRect();
    const w = badge.offsetWidth, h = badge.offsetHeight;
    const offsets = [[31,2],[-w-3,2],[14-w/2,-h-3],[14-w/2,38],[31,-h],[-w-3,-h],[31,29],[-w-3,29]];
    for (const [dx,dy] of offsets) {
      const x = pin.left + dx, y = pin.top + dy;
      if (x < 2 || y < 2 || x+w > innerWidth-2 || y+h > innerHeight-2) continue;
      if (occupied.some(r => x < r.right+2 && x+w+2 > r.left && y < r.bottom+2 && y+h+2 > r.top)) continue;
      badge.style.left = dx+'px';
      badge.style.top = dy+'px';
      break;
    }
    occupied.push(badge.getBoundingClientRect());
  }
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
for (const route of [...data.routes].sort((a,b) => a.selected - b.selected)) {
  const line = route.path.map(latLng);
  if (line.length >= 2) {
    L.polyline(line,{color:route.color,weight:route.selected ? 10 : route.width,dashArray:route.dash,opacity:route.selected || !data.routes.some(r => r.selected) ? 1 : .38,
      className:'rank-route-'+route.rank,interactive:false}).addTo(map);
  }
}
for (const route of [...data.routes].sort((a,b) => a.selected - b.selected)) {
  const line = route.path.map(latLng);
  if (line.length >= 2) {
    L.polyline(line,{color:route.color,weight:16,opacity:0.001,
      className:'route-hit-'+route.rank}).addTo(map).on('click', () => selectRoute(route.rank));
  }
}
pin(data.start,'출발 · 순헌관','#00866a',0);
for (const route of data.routes) {
  if(route.end) pin(route.end,route.rank+'번 · '+route.name,route.color,route.rank,route.minutes);
}
const selected = data.routes.find(r => r.selected);
function fitRoutes(all = false) {
  if (!all && selected && (selected.path.length || selected.end)) {
    const focus = [latLng(data.start), ...selected.path.map(latLng)];
    if (selected.end) focus.push(latLng(selected.end));
    map.fitBounds(focus, {padding:[45,54],maxZoom:18});
  } else if (bounds.length > 1) {
    map.fitBounds(bounds,{paddingTopLeft:[36,54],paddingBottomRight:[52,38],maxZoom:18});
  } else {
    map.setView(latLng(data.start), 16);
  }
}
const reset = L.control({position:'topright'});
reset.onAdd = () => {
  const button = L.DomUtil.create('button','fit-all');
  button.type = 'button';
  button.title = '전체보기';
  button.setAttribute('aria-label',button.title);
  button.innerHTML = '<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M7 3H3v4M13 3h4v4M3 13v4h4M17 13v4h-4"/></svg>';
  L.DomEvent.disableClickPropagation(button);
  button.onclick = () => fitRoutes(true);
  return button;
};
reset.addTo(map);
fitRoutes();
map.on('resize', () => fitRoutes());
map.on('moveend zoomend resize', placeTimes);
requestAnimationFrame(placeTimes);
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
            "minutes": route["minutes"],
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
    ranks = {key: index for index, key in enumerate(recommended_ids[:4], 1)}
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
