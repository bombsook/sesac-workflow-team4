import base64
import os
from functools import lru_cache
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from services.response import make_response
from services.restaurant_menu import show_menu
from services.walk_map import _map_html, catalog_id, walk_routes

SEARCH_SUGGESTIONS = ("따뜻한 국물", "1인 1만 원 이하", "조용한 카페")
MEAL_BACKGROUNDS = {
    "아침": "meal_morning.png",
    "점심": "meal_lunch.png",
    "저녁": "meal_evening.png",
}


st.set_page_config(layout="wide")

env_path = Path(__file__).resolve().parent / ".env"
if env_path.is_file():
    load_dotenv(env_path)
try:
    for name in ("TIMELY_API_KEY", "TIMELY_BASE_URL", "UPSTAGE_API_KEY", "WEATHER_LATITUDE", "WEATHER_LONGITUDE", "SOONHUN_SUPABASE_DB_URL", "PRICE_CONFIDENCE_THRESHOLD", "SOONHUN_VERIFY_V2"):
        if not os.environ.get(name) and name in st.secrets:
            os.environ[name] = str(st.secrets[name])
except FileNotFoundError:
    pass

if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_queries" not in st.session_state:
    st.session_state.pending_queries = []
if "search_count" not in st.session_state:
    st.session_state.search_count = 0


@lru_cache(maxsize=3)
def meal_background(meal_time: str) -> str:
    """식사 시간대에 맞는 배경 이미지를 화면에 쓸 형식으로 읽는다."""
    path = Path(__file__).resolve().parent / "assets" / MEAL_BACKGROUNDS[meal_time]
    return base64.b64encode(path.read_bytes()).decode("ascii")


has_results = bool(st.session_state.messages)
st.html("""
        <style>
        .stApp, [data-testid="stAppViewContainer"] {
            background: #f1f2f4;
            color: #20242c;
        }
        [data-testid="stHeader"] { background: #f1f2f4; }
        [data-testid="stMainBlockContainer"] {
            max-width: none;
            padding-left: 1.5rem;
            padding-right: 1.5rem;
            padding-top: 2.5rem;
            padding-bottom: 1rem;
        }
        .st-key-map_panel, .st-key-search_form {
            background: #ffffff;
            border: 1px solid #e2e5ea;
            border-radius: 14px;
            box-shadow: 0 2px 8px rgba(30, 39, 54, 0.04);
        }
        .st-key-search_form {
            position: fixed;
            left: 50%;
            bottom: max(1rem, env(safe-area-inset-bottom));
            z-index: 1000;
            width: min(720px, calc(100vw - 2rem));
            transform: translateX(-50%);
            box-shadow: 0 10px 32px rgba(30, 39, 54, 0.22);
        }
        .st-key-map_panel { padding: 1.15rem; }
        .st-key-map_panel h3, .st-key-results_content h3 {
            color: #20242c;
            font-size: 1.1rem;
            font-weight: 700;
            letter-spacing: -0.025em;
        }
        .st-key-map_panel iframe { border-radius: 9px; }
        .st-key-map_panel [data-testid="stCaptionContainer"] p,
        .st-key-results_content [data-testid="stCaptionContainer"] p {
            color: #4e5d70;
            font-size: 0.76rem;
        }
        .st-key-search_form [data-testid="stForm"] {
            border: 0;
            padding: 0.85rem 0.9rem 0.3rem;
            background: transparent;
        }
        .st-key-search_form label p { color: #303743; font-weight: 650; }
        .st-key-search_form [data-baseweb="input"] {
            background: #f7f8fa;
            border: 1px solid #dde2e8;
            border-radius: 8px;
        }
        .st-key-search_form input { color: #222934; background: #f7f8fa; }
        .st-key-search_form input::placeholder { color: #8b94a1; }
        .st-key-search_form [data-testid="InputInstructions"] { display: none; }
        .st-key-search_form button[kind="primaryFormSubmit"] {
            background: #2864d8;
            border: 1px solid #2864d8;
            border-radius: 8px;
            color: white;
            font-weight: 600;
        }
        .st-key-search_form button[kind="primaryFormSubmit"]:hover { background: #1e52b7; }
        .st-key-menu_suggestions {
            padding: 0 0.9rem 0.8rem;
        }
        .st-key-menu_suggestions [data-testid="stCaptionContainer"] p {
            color: #78818e;
            font-size: 0.8rem;
        }
        .st-key-menu_suggestions button {
            background: #f4f7fc;
            border: 1px solid #dfe7f5;
            border-radius: 8px;
            color: #315b9f;
            font-size: 0.85rem;
        }
        .st-key-menu_suggestions button:hover {
            background: #eaf1fc;
            border-color: #9bb7e6;
            color: #214b90;
        }
        [class*="st-key-restaurant_card_"] {
            background: #ffffff;
            border: 1px solid #e0e4e9;
            border-radius: 10px;
            box-shadow: 0 1px 3px rgba(30, 39, 54, 0.04);
        }
        [class*="st-key-restaurant_card_"].route-highlight {
            outline: 3px solid #2864d8;
            outline-offset: 2px;
            box-shadow: 0 4px 18px rgba(40, 100, 216, 0.25);
        }
        [class*="st-key-restaurant_card_"] p { color: #333b46; }
        [class*="st-key-restaurant_card_"] strong { color: #1d2531; }
        [class*="st-key-restaurant_card_"] a { color: #3167cf; }
        [class*="st-key-restaurant_card_"] [data-testid="stTable"] th,
        [class*="st-key-restaurant_card_"] [data-testid="stTable"] td {
            background: #ffffff;
            color: #20242c;
            border-color: #e2e5ea;
        }
        [class*="st-key-restaurant_card_"] button,
        [class*="st-key-restaurant_card_"] a[kind="secondary"],
        [class*="st-key-restaurant_card_"] [data-testid="stExpander"] {
            color: #333b46;
            background: #f8f9fb;
            border: 1px solid #e2e5ea;
            border-radius: 8px;
        }
        .st-key-results_content [data-testid="stText"] { color: #414a57; }
        .st-key-results_content {
            background: #ffffff;
            border: 1px solid #e2e5ea;
            border-radius: 14px;
            padding: 1rem 1.25rem 10rem;
            overscroll-behavior-y: contain;
        }
        @media (min-width: 768px) {
            .st-key-map_panel [data-testid="stElementContainer"]:has(> iframe) {
                height: clamp(300px, calc(100vh - 175px), 1200px) !important;
                flex-basis: clamp(300px, calc(100vh - 175px), 1200px) !important;
            }
            .st-key-map_panel iframe { height: 100% !important; }
            body:has(.st-key-map_panel) .st-key-search_panel [data-testid="stLayoutWrapper"]:has(> .st-key-results_content) {
                height: clamp(260px, calc(100vh - 65px), 1200px) !important;
                flex-basis: clamp(260px, calc(100vh - 65px), 1200px) !important;
            }
            body:has(.st-key-map_panel) .st-key-results_content { height: 100% !important; }
        }
        @media (max-width: 767px) {
            [data-testid="stHorizontalBlock"]:has(.st-key-map_panel):has(.st-key-search_panel) {
                flex-direction: column-reverse;
            }
            .st-key-search_form [data-testid="stHorizontalBlock"] {
                flex-wrap: nowrap;
            }
            .st-key-search_form [data-testid="stColumn"] {
                min-width: 0 !important;
            }
            .st-key-menu_suggestions button {
                padding: 0.3rem 0.25rem;
                font-size: 0.72rem;
            }
            .st-key-menu_suggestions button p {
                white-space: normal;
                word-break: keep-all;
                line-height: 1.2;
            }
        }
        @keyframes map_enter {
            from { opacity: 0; transform: translateX(-28px); }
            to { opacity: 1; transform: translateX(0); }
        }
        @keyframes results_enter {
            from { opacity: 0; transform: translateX(28px); }
            to { opacity: 1; transform: translateX(0); }
        }
        .st-key-map_panel { animation: map_enter 0.55s ease-out; }
        .st-key-results_content { animation: results_enter 0.55s ease-out; }
        @media (prefers-reduced-motion: reduce) {
            .st-key-map_panel, .st-key-results_content { animation: none; }
        }
        </style>
    """)
if has_results:
    meal_time = st.session_state.messages[-1].get("meal_time")
    if meal_time in MEAL_BACKGROUNDS:
        background = meal_background(meal_time)
        st.html(f"""
            <style>
            .stApp {{ background: linear-gradient(rgba(0, 0, 0, 0.38), rgba(0, 0, 0, 0.38)),
                url("data:image/png;base64,{background}") center / cover fixed no-repeat; }}
            [data-testid="stAppViewContainer"] {{ background: transparent; }}
            [data-testid="stHeader"] {{ background: transparent; }}
            </style>
        """)
st.html("""
    <script>
    (() => {
        if (window.sesacRouteHandler) window.removeEventListener('message', window.sesacRouteHandler);
        window.sesacRouteHandler = (event) => {
            const map = document.querySelector('.st-key-map_panel iframe');
            const rank = event.data?.rank;
            if (!map || event.source !== map.contentWindow || event.data?.type !== 'sesac:select-route'
                    || !Number.isInteger(rank) || rank < 1 || rank > 3) return;
            const panel = document.querySelector('.st-key-results_content');
            const cards = panel?.querySelectorAll('[class*="st-key-restaurant_card_"]');
            const card = cards?.[rank - 1];
            if (!card) return;
            cards.forEach(item => item.classList.remove('route-highlight'));
            card.classList.add('route-highlight');
            clearTimeout(window.sesacRouteHighlightTimer);
            window.sesacRouteHighlightTimer = setTimeout(() => card.classList.remove('route-highlight'), 4000);
            const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
            const panelRect = panel.getBoundingClientRect();
            panel.scrollTo({top: panel.scrollTop + card.getBoundingClientRect().top - panelRect.top - 16, behavior});
            if (panelRect.bottom <= 0 || panelRect.top >= window.innerHeight) {
                panel.scrollIntoView({behavior, block: 'center'});
            }
        };
        window.addEventListener('message', window.sesacRouteHandler);
    })();
    </script>
""", unsafe_allow_javascript=True)
map_column, search_column = st.columns([0.9, 1.1], gap="medium")
with map_column:
    map_panel = st.container(key="map_panel")

with search_column:
    search_panel = st.container(key="search_panel")


def select_suggestion(suggestion: str) -> None:
    """선택한 추천 키워드로 새 검색을 시작한다."""
    st.session_state.quick_query = suggestion
    st.session_state.search_query = ""
    st.session_state.pending_queries = []


with search_panel:
    results_region = st.container(key="results_region")
    with st.container(key="search_form"):
        with st.form(f"restaurant_search_{st.session_state.search_count}", clear_on_submit=True):
            input_column, button_column = st.columns([4, 1.2], gap="small", vertical_alignment="bottom")
            with input_column:
                query = st.text_input("오늘, 뭐 먹고 어디 갈까요?", key="search_query", placeholder="오늘, 뭐 먹고 어디 갈까요?", autocomplete="off", label_visibility="collapsed")
            with button_column:
                submitted = st.form_submit_button("검색", type="primary", width="stretch")
        with st.container(key="menu_suggestions"):
            menu_columns = st.columns(len(SEARCH_SUGGESTIONS), gap="small")
            for column, suggestion in zip(menu_columns, SEARCH_SUGGESTIONS):
                with column:
                    st.button(suggestion, key=f"suggestion_{suggestion}", on_click=select_suggestion, args=(suggestion,), width="stretch")

if not has_results and st.session_state.search_count == 0:
    st.html("""
        <script>
        (() => {
            const focusSearch = () => {
                const input = document.querySelector('.st-key-search_form input');
                if (!input) return false;
                input.focus({preventScroll: true});
                return true;
            };
            if (!focusSearch()) {
                const observer = new MutationObserver(() => {
                    if (focusSearch()) observer.disconnect();
                });
                observer.observe(document.body, {childList: true, subtree: true});
                setTimeout(() => observer.disconnect(), 5000);
            }
        })();
        </script>
    """, unsafe_allow_javascript=True)


def show_message(message: dict, message_index: str) -> None:
    """추천 결과와 매장별 세부 정보를 함께 표시한다."""
    st.subheader("검색 결과")
    if message.get("meal_time") in MEAL_BACKGROUNDS:
        st.caption(f"{message['meal_time']} 식사 기준")
    hidden_prefixes = (
        "콘셉트:", "인원 명세:", "점수는 모델의 자체 추정치",
        "설정된 위치의 현재 날씨", "날씨:", "습도:", "출처: Open-Meteo", "검색 문장:",
    )
    response = "\n".join(
        line for line in message["content"].splitlines()
        if not line.strip().startswith(hidden_prefixes)
    ).strip()
    if response:
        st.text(response)
    if message.get("restaurants"):
        for rank, match in enumerate(message["restaurants"], 1):
            with st.container(border=True, key=f"restaurant_card_{message_index}_{rank}"):
                menu = match.get("recommended_menu", "")
                title = f"{rank}. {match['name']}" + (f" · {menu}" if menu else "")
                if match.get("price_label"):
                    title += f" · {match['price_label']}"
                st.markdown(f"**{title}**")
                if label := match.get("visit_label"):
                    display = st.warning if "확인 필요" in label or "까지" in label else st.caption
                    display(f"{label} [도구]")
                    url = match.get("hours_url", "")
                    source = f"[영업시간 출처]({url}) · " if url.startswith(("https://", "http://")) else ""
                    st.caption(source + "수집한 시간표 기준으로 실제 영업 여부와 다를 수 있어요.")
                if reason := match.get("recommendation_reason"):
                    st.write(" ".join(reason.split()))
                links = [url for url in match["source_url"].split(", ") if url.startswith("https://")]
                if links:
                    st.caption(" · ".join(f"[출처 {i}]({url})" for i, url in enumerate(links, 1)))
                restaurant_id = match["restaurant_id"]
                detail_id = catalog_id(restaurant_id, match["name"])
                show_menu(detail_id, key=f"menu-{message_index}-{restaurant_id}")
                if route := walk_routes().get(detail_id):
                    st.write(f"도보 {route['minutes']}분 · {route['meters']}m [도구]")
                    if route["minutes"] > 15:
                        st.caption("현재 확인한 추천 도보 경로는 15분을 넘어요.")
                    if not route.get("points"):
                        st.caption("경로선 좌표를 확인할 수 없어 원본 길찾기 링크를 제공해요.")
                    st.link_button("네이버 지도에서 경로 보기", route["url"], key=f"walk-{message_index}-{restaurant_id}")
                else:
                    st.caption("이 매장의 저장된 도보 경로가 없어요.")
    nodes = " → ".join(message.get("nodes", [])) or "없음"
    tools = ", ".join(message.get("tools", [])) or "없음"
    st.caption(f"지난 노드: {nodes} | 호출한 도구: {tools}")


@lru_cache(maxsize=1)
def loading_screen() -> str:
    """검색을 기다리는 동안 보여 줄 음식 사진 화면을 만든다."""
    image_dir = Path(__file__).resolve().parent / "assets"
    names = ("loading_soup.png", "loading_pho.png", "loading_bibimbap.png")
    images = [base64.b64encode((image_dir / name).read_bytes()).decode("ascii") for name in names]
    slides = "".join(f'<img src="data:image/png;base64,{image}" alt="">' for image in images)
    return f"""
        <style>
        .food-loading {{ position: fixed; inset: 0; z-index: 2000; display: grid;
            place-items: center; padding: 24px; background: rgba(255, 250, 242, 0.97);
            color: #3b2b24; text-align: center; }}
        .food-loading-card {{ width: min(500px, 100%); }}
        .food-loading-images {{ position: relative; width: 100%; aspect-ratio: 4 / 3;
            overflow: hidden; border-radius: 24px; background: #f3e6d6;
            box-shadow: 0 20px 55px rgba(92, 60, 36, 0.18); }}
        .food-loading-images img {{ position: absolute; inset: 0; width: 100%; height: 100%;
            object-fit: cover; opacity: 0; animation: food_fade 12s infinite; }}
        .food-loading-images img:nth-child(2) {{ animation-delay: 4s; }}
        .food-loading-images img:nth-child(3) {{ animation-delay: 8s; }}
        @keyframes food_fade {{ 0%, 28% {{ opacity: 1; }} 33%, 95% {{ opacity: 0; }} 100% {{ opacity: 1; }} }}
        .food-loading h2 {{ margin: 24px 0 8px; font-size: clamp(22px, 4vw, 30px); color: #3b2b24; }}
        .food-loading p {{ margin: 0; color: #745e50; font-size: 16px; }}
        @media (prefers-reduced-motion: reduce) {{
            .food-loading-images img {{ animation: none; }}
            .food-loading-images img:first-child {{ opacity: 1; }}
        }}
        </style>
        <div class="food-loading" role="status" aria-live="polite">
            <div class="food-loading-card">
                <div class="food-loading-images">{slides}</div>
                <h2>맛있는 한 끼를 찾고 있어요</h2>
                <p>잠시만 기다려 주세요. 딱 맞는 식당을 살펴볼게요.</p>
            </div>
        </div>
    """


latest_recommendations = next(
    (message["restaurants"] for message in reversed(st.session_state.messages)
     if message.get("restaurants")),
    [],
)
routes = walk_routes()
ranked_routes = []
for rank, match in enumerate(latest_recommendations[:3], 1):
    detail_id = catalog_id(match["restaurant_id"], match["name"])
    if detail_id in routes:
        ranked_routes.append((rank, routes[detail_id]))

with map_panel:
    st.subheader("순헌관 주변 지도")
    st.iframe(_map_html(ranked_routes), height=550, alt="순헌관 출발과 순위별 추천 도보 경로")
    if ranked_routes:
        st.caption("경로와 도보 정보는 네이버 지도 조회 결과를 사용합니다. [도구]")
    if len(ranked_routes) < len(latest_recommendations[:3]):
        st.caption("경로 자료가 있는 후보만 지도에 표시해요.")


with results_region:
    selected_query = st.session_state.pop("quick_query", "")
    search_query = selected_query or (query.strip() if submitted else "")
    if search_query:
        st.session_state.search_count += 1
        st.session_state.messages = []
        queries = st.session_state.pending_queries + [search_query]
        if has_results:
            with st.container(key="results_content", height=500, border=False, autoscroll=False):
                loading_placeholder = st.empty()
                loading_placeholder.html("""
                    <style>
                    .result-loading { min-height: 350px; display: grid; place-content: center;
                        justify-items: center; gap: 16px; color: #68717f; text-align: center; }
                    .result-loading-spinner { width: 36px; height: 36px; border: 3px solid #dce6f6;
                        border-top-color: #2864d8; border-radius: 50%; animation: result_spin 0.8s linear infinite; }
                    @keyframes result_spin { to { transform: rotate(360deg); } }
                    @media (prefers-reduced-motion: reduce) { .result-loading-spinner { animation: none; } }
                    </style>
                    <div class="result-loading" role="status" aria-live="polite">
                        <div class="result-loading-spinner" aria-hidden="true"></div>
                        <span>새로운 검색 결과를 찾고 있어요.</span>
                    </div>
                """)
                try:
                    result = make_response(queries)
                finally:
                    loading_placeholder.empty()
        else:
            loading_placeholder = st.empty()
            loading_placeholder.html(loading_screen())
            try:
                result = make_response(queries)
            finally:
                loading_placeholder.empty()
        st.session_state.pending_queries = [] if result["passed"] else queries
        assistant_message = {"role": "assistant", "content": result["response"], "nodes": result["nodes"], "tools": result["tools"], "restaurants": result.get("restaurants", []), "meal_time": result.get("meal_time")}
        st.session_state.messages = [assistant_message]
        st.rerun()

    with st.container(key="results_content", height=500, border=False, autoscroll=False):
        results_placeholder = st.empty()
        with results_placeholder.container():
            if not st.session_state.messages:
                st.subheader("검색 결과")
                st.caption("음식이나 카페를 검색하면 이곳에 결과가 표시돼요.")
            else:
                message = st.session_state.messages[-1]
                if message["role"] == "assistant":
                    show_message(message, str(st.session_state.search_count))
