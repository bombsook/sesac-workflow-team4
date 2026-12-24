import base64
import os
from html import escape
from functools import lru_cache
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from services.response import make_response
from services.restaurant_menu import show_menu
from services.walk_map import MAP_KEY, ROUTE_STYLES, _map_html, catalog_id, select_walk, walk_routes

MEAL_BACKGROUNDS = {
    "아침": "meal_morning.png",
    "점심": "meal_lunch.png",
    "저녁": "meal_evening.png",
}


st.set_page_config(page_title="밥싹", layout="wide")
logo_path = Path(__file__).resolve().parent / "assets" / "bapssak-logo.webp"
logo = base64.b64encode(logo_path.read_bytes()).decode("ascii")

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
if "search_in_progress" not in st.session_state:
    st.session_state.search_in_progress = False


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
            padding-bottom: calc(9rem + env(safe-area-inset-bottom));
        }
        .st-key-map_panel, .st-key-search_form {
            background: #ffffff;
            border: 1px solid #e2e5ea;
            border-radius: 14px;
            box-shadow: 0 2px 8px rgba(30, 39, 54, 0.04);
        }
        .st-key-search_form {
            position: fixed;
            inset-inline: 0;
            bottom: max(1rem, env(safe-area-inset-bottom));
            margin-inline: auto;
            z-index: 1000;
            width: min(960px, calc(100vw - 2rem));
            background: #f5f8ff;
            border: 1.5px solid #2864d859;
            border-radius: 18px;
            box-shadow: 0 8px 26px #163b822b, 0 2px 6px #122c531a;
            transition: border-color .2s, box-shadow .2s;
        }
        .st-key-search_form:has(input:focus) {
            border-color: #5086ed;
            box-shadow: 0 0 0 4px #659aff30, 0 8px 32px #205cd04d;
        }
        .st-key-map_panel { padding: 1.15rem; }
        .map-heading { display:flex; align-items:center; justify-content:space-between; gap:10px; }
        .map-heading img { width:min(88px, 35%); height:auto; }
        .map-heading h3 { margin:0; padding:0; text-align:right; word-break:keep-all; }
        .st-key-map_panel h3, .st-key-results_content h3 {
            color: #20242c;
            font-size: 1.1rem;
            font-weight: 700;
            letter-spacing: -0.025em;
        }
        .st-key-map_panel iframe { border-radius: 14px; }
        .st-key-map_panel [data-testid="stCaptionContainer"] p,
        .st-key-results_content [data-testid="stCaptionContainer"] p {
            color: #4e5d70;
            font-size: 0.76rem;
        }
        .st-key-search_form [data-testid="stForm"] {
            border: 0;
            padding: 0.55rem 0.75rem 0.25rem;
            background: transparent;
        }
        .st-key-search_form label p { color: #303743; font-weight: 650; }
        .st-key-search_form [data-baseweb="input"] {
            background: white;
            border: 1px solid #cedbf2;
            border-radius: 999px;
            overflow: hidden;
            color: #4975c7;
        }
        .st-key-search_form [data-baseweb="input"]:focus-within { border-color:#5285e4; }
        .st-key-search_form [data-baseweb="base-input"],
        .st-key-search_form input { color: #222934; background: white; }
        .st-key-search_form input::placeholder { color: #8b94a1; }
        .st-key-search_form [data-testid="InputInstructions"] { display: none; }
        .st-key-search_form button[kind="primaryFormSubmit"] {
            background: linear-gradient(115deg, #316ee5, #194db8);
            border: 1px solid transparent;
            border-radius: 999px;
            color: white;
            font-weight: 600;
        }
        .st-key-search_form button[kind="primaryFormSubmit"]:enabled:hover { background: #1e52b7; }
        .st-key-search_form button[kind="primaryFormSubmit"].busy::before {
            content: "";
            display: inline-block;
            width: 1em;
            height: 1em;
            flex-shrink: 0;
            margin-right: 0.3em;
            border: 2px solid currentColor;
            border-right-color: transparent;
            border-radius: 50%;
            animation: search_spin 0.8s linear infinite;
        }
        .st-key-search_form button:disabled { background:#e7ecf4; color:#576477; border-color:transparent; }
        .st-key-search_form button[kind="primaryFormSubmit"].busy { background:#204fae; color:white; opacity:1; cursor:wait; }
        .st-key-search_form input::-webkit-search-cancel-button { appearance:auto; cursor:pointer; }
        .st-key-search_form button, .st-key-results_content button { transition:transform .12s, background .16s; }
        .st-key-search_form button:active, .st-key-results_content button:active { transform:scale(.96); }
        .store-heading .naver-route {
            position:relative; flex:none; width:30px; height:38px; margin-left:-5px; display:grid; place-items:center;
            background:transparent; border-radius:12px; text-decoration:none;
        }
        .naver-route:hover, .naver-route:focus { background:#edf6ff; }
        .naver-route::before {
            content:""; width:22px; height:22px;
            background:conic-gradient(from 0deg, #005aff, #00aaff 26%, #00e1ed 48%, #00c873 55%, #00ce46 67%, #00c8ec 68%, #005aff); border-radius:50% 50% 50% 0;
            transform:translateY(-2px) rotate(-45deg);
        }
        .naver-route b { position:absolute; top:9px; color:white; font:1000 13px/16px Arial,sans-serif; -webkit-text-stroke:0.7px white; }
        .naver-route::after {
            content:attr(aria-label); position:absolute; left:50%; transform:translateX(-50%); top:calc(100% + 6px); z-index:5;
            white-space:nowrap; background:#192c42; color:white; font:500 12px/1.5 sans-serif; letter-spacing:normal;
            padding:5px 9px; border-radius:7px; visibility:hidden; pointer-events:none;
        }
        .naver-route:hover::after, .naver-route:focus::after { visibility:visible; }
        .store-heading, .store-facts { display:flex; align-items:center; flex-wrap:wrap; gap:8px; }
        .store-heading { color:#14243c; font-size:1.1rem; font-weight:750; }
        .store-heading span { color:white; border-radius:50%; width:26px; flex:none; text-align:center; font-size:.9rem; line-height:26px; }
        .store-heading small { color:#526278; font-size:.95rem; font-weight:550; }
        .store-facts { color:#53647a; font-size:.86rem; gap:6px 14px; }
        .store-reason { margin-top:8px; color:#39465a; font-size:.96rem; line-height:1.55; }
        .results-heading { display:flex; align-items:center; justify-content:space-between; gap:6px; flex-wrap:wrap; }
        .results-heading h3 { margin:0; padding:0; }
        .results-heading small { margin-left:auto; font-size:clamp(9px, 1vw, 10px); color:#929dac; white-space:nowrap; }
        .store-notes { text-align:right; color:#a3acba; font-size:10px; line-height:1.35; margin:-5px 0 3px; word-break:keep-all; }
        .st-key-results_content .store-notes a { font-size:inherit; color:inherit; text-decoration:none; }
        .st-key-results_content .store-notes a:hover, .st-key-results_content .store-notes a:focus-visible { color:#285cbd; text-decoration:underline; }
        .hours { display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:99px;
                 font-size:.85rem; font-weight:650; background:#edf1f6; color:#475569; }
        .hours::before { content:""; width:7px; height:7px; border-radius:50%; background:currentColor; }
        .hours.open { background:#e2f7ee; color:#056344; }
        .hours.soon { background:#fff1d9; color:#934600; }
        .hours.closed { background:#ffebed; color:#a42939; }
        @keyframes card_in { from { opacity:0; transform:translateY(7px); } }
        @keyframes search_spin { to { transform: rotate(360deg); } }
        @media (prefers-reduced-motion: reduce) {
            .st-key-search_form button[kind="primaryFormSubmit"].busy::before,
            .food-loading .food-spinner { animation-duration: 1.2s; }
        }
        .search-guide strong { color:#496699; font-weight:600; }
        .search-guide {
            text-align:center;
            margin: 0;
            padding: 0 0.8rem 0.45rem;
            color: hsl(216, 12%, 60%);
            font-size: 0.85rem;
            line-height: 1.45;
            overflow-wrap: anywhere;
        }
        [class*="st-key-restaurant_card_"] {
            background: #ffffff;
            border: 1px solid #e0e4e9;
            border-radius: 10px;
            box-shadow: 0 1px 3px rgba(30, 39, 54, 0.04);
        }
        [class*="st-key-restaurant_card_"] {
            transition:box-shadow .18s, border-color .18s;
            animation:card_in .28s ease-out var(--delay,0s) backwards;
        }
        @media (prefers-reduced-motion: reduce) {
            [class*="st-key-restaurant_card_"] { animation:none; }
        }
        [class*="st-key-restaurant_card_"]:hover {
            border-color:var(--route-color); box-shadow:0 4px 16px #182f5014;
        }
        [class*="st-key-restaurant_card_"]:has([class*="st-key-focus-"]) { cursor:pointer; }
        [class*="st-key-focus-"] { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }
        [class*="st-key-restaurant_card_"]:has([class*="st-key-focus-"] button:focus-visible),
        [class*="st-key-restaurant_card_"].route-highlight,
        [class*="st-key-restaurant_card_"]:has(.selected-route) {
            outline: 2px solid var(--route-color);
            outline-offset: 1px;
            background: color-mix(in srgb, var(--route-color) 5%, white);
            box-shadow: 0 4px 14px color-mix(in srgb, var(--route-color) 14%, transparent);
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
            background: #eff5ff;
            border: 1px solid #e2e5ea;
            border-radius: 8px;
        }
        .st-key-results_content [data-testid="stText"] { color: #414a57; }
        .st-key-map_panel, .st-key-results_content {
            background: #f8faff;
            border: 1px solid #2864d833;
            border-radius: 18px;
            box-shadow: 0 6px 20px #142c5b24;
            transition: border-color .2s, box-shadow .2s;
            scrollbar-width: thin;
            scrollbar-color: #bcccea transparent;
        }
        .st-key-map_panel:hover, .st-key-results_content:hover {
            border-color: #2864d86b;
            box-shadow: 0 6px 22px #2352a833;
        }
        .map-heading, .results-heading {
            min-height: 52px;
            padding-bottom: 10px;
            border-bottom: 1px solid #dce6f6;
        }
        .map-heading h3::before {
            content:""; display:inline-block; width:14px; height:14px; margin-right:8px;
            background:radial-gradient(circle,white 24%,#346bce 28%);
            border-radius:50% 50% 50% 0; transform:rotate(-45deg);
        }
        .results-heading b {
            padding:3px 9px; border-radius:99px; background:#e3edff;
            color:#2154af; font-size:13px; white-space:nowrap;
        }
        .st-key-results_content {
            padding: 1.15rem;
            overscroll-behavior-y: contain;
        }
        @media (min-width: 768px) {
            [data-testid="stMainBlockContainer"] {
                --panel-height: clamp(350px, calc(100dvh - 12rem), 760px);
            }
            .st-key-map_panel, .st-key-results_content {
                box-sizing: border-box;
                height: var(--panel-height) !important;
                min-height: var(--panel-height) !important;
                max-height: var(--panel-height) !important;
                overflow: auto;
            }
            .st-key-map_panel [data-testid="stElementContainer"]:has(> iframe) {
                flex: 1 1 0 !important;
                min-height: 0;
                height: auto !important;
            }
            .st-key-map_panel iframe { height: 100% !important; }
        }
        @media (max-width: 767px), (max-height: 550px) {
            .st-key-search_form { position:static; margin-top:0.75rem; width:100%; }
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
meal_time = st.session_state.messages[-1].get("meal_time") if has_results else None
background = meal_background(meal_time if meal_time in MEAL_BACKGROUNDS else "점심")
st.html(f"""
    <style>
    .stApp {{ background:
        linear-gradient(rgba(0, 0, 0, 0.38), rgba(0, 0, 0, 0.38)),
        url("data:image/png;base64,{background}") center / cover fixed no-repeat; }}
    [data-testid="stAppViewContainer"] {{ background: transparent; }}
    [data-testid="stHeader"] {{ background: transparent; }}
    </style>
""")
st.html("""
    <script>
    (() => {
        const selectCard = card => {
            const focus = card.querySelector('[class*="st-key-focus-"] button');
            if (focus && !card.querySelector('.selected-route')) focus.click();
        };
        if (window.sesacCardHandler) document.removeEventListener('click', window.sesacCardHandler);
        window.sesacCardHandler = event => {
            const card = event.target.closest('[class*="st-key-restaurant_card_"]');
            if (!card || event.target.closest('a,button,input,summary,details,[role="button"],[data-testid="stExpander"],[data-testid="stDataFrame"]')) return;
            if (!window.getSelection()?.isCollapsed) return;
            selectCard(card);
        };
        document.addEventListener('click', window.sesacCardHandler);
        if (window.sesacRouteHandler) window.removeEventListener('message', window.sesacRouteHandler);
        window.sesacRouteHandler = (event) => {
            const map = document.querySelector('.st-key-map_panel iframe');
            const rank = event.data?.rank;
            if (!map || event.source !== map.contentWindow || event.data?.type !== 'sesac:select-route'
                    || !Number.isInteger(rank) || rank < 1 || rank > 4) return;
            const panel = document.querySelector('.st-key-results_content');
            const cards = panel?.querySelectorAll('[class*="st-key-restaurant_card_"]');
            const card = cards?.[rank - 1];
            if (!card) return;
            cards.forEach(item => item.classList.remove('route-highlight'));
            card.classList.add('route-highlight');
            selectCard(card);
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
map_column, search_column = st.columns(2, gap="medium")
with map_column:
    map_panel = st.container(key="map_panel")

with search_column:
    search_panel = st.container(key="search_panel")


def start_search(retry_query: str = "") -> None:
    """입력이 있으면 검색 중 상태를 먼저 표시한다."""
    query = retry_query or st.session_state.get("search_query", "").strip()
    if query and not st.session_state.search_in_progress:
        if retry_query:
            st.session_state.search_query = retry_query
        st.session_state.active_search_query = query
        st.session_state.search_in_progress = True


if "completed_query" in st.session_state:
    st.session_state.search_query = st.session_state.pop("completed_query")

with search_panel:
    results_region = st.container(key="results_region")
    with st.container(key="search_form", gap=None):
        with st.form("restaurant_search", clear_on_submit=False):
            input_column, button_column = st.columns([5, 1.2], gap="small", vertical_alignment="bottom")
            with input_column:
                st.text_input("오늘, 뭐 먹고 어디 갈까요?", key="search_query", icon=":material/search:", placeholder="오늘 저녁, 친구들과 따뜻한 국물 어때요?", autocomplete="off", label_visibility="collapsed", disabled=st.session_state.search_in_progress)
            with button_column:
                st.form_submit_button("검색 중…" if st.session_state.search_in_progress else "검색", type="primary", width="stretch", on_click=start_search, disabled=st.session_state.search_in_progress)
        st.html(f'<p class="search-guide" data-round="{st.session_state.search_count}"><strong>점심이나 저녁</strong>, 원하는 메뉴와 분위기를 자유롭게 알려주세요. 혼자라면 <strong>‘혼밥’</strong>을 입력해 주세요. 인원 생략 시 2인 이상을 기준으로 추천해 드려요.</p>')

st.html("""
<script>
(() => {
    window.searchControls?.disconnect();

    const sync = () => {
        const form = document.querySelector('.st-key-search_form');
        const input = form?.querySelector('input');
        const button = form?.querySelector('button[kind="primaryFormSubmit"]');
        if (!input || !button) return;
        if (input.type !== 'search') input.type = 'search';
        const round = form.querySelector('.search-guide')?.dataset.round;
        if (button.dataset.pending !== round) delete button.dataset.pending;
        const busy = input.disabled || !!button.dataset.pending;
        input.readOnly = busy;
        button.classList.toggle('busy', busy);
        const locked = busy || !input.value.trim();
        if (button.disabled !== locked) button.disabled = locked;
        input.oninput = () => {
            if (!input.disabled) delete button.dataset.pending;
            sync();
        };
        input.onkeydown = e => {
            if (e.key === 'Enter' && locked && !e.isComposing) e.preventDefault();
        };
        button.onclick = () => {
            button.dataset.pending = round;
            queueMicrotask(sync);
        };
        if (input.disabled || document.querySelector('.food-spinner')) delete button.dataset.pending;
    };
    window.searchControls = new MutationObserver(sync);
    window.searchControls.observe(document.body, {subtree:true, childList:true, attributes:true, attributeFilter:['disabled']});
    sync();
})();
</script>
""", unsafe_allow_javascript=True)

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


def show_results_heading(restaurants: list[dict]) -> None:
    """검색 결과 수와 공통 영업시간 안내를 제목에 표시한다."""
    count = f"<b>{len(restaurants)}곳</b>" if restaurants else ""
    note = ""
    if any(item.get("visit_label") for item in restaurants):
        note = "<small>수집한 시간표 기준으로 실제 영업 여부와 다를 수 있어요.</small>"
    st.html(f'<div class="results-heading"><h3>검색 결과</h3>{count}{note}</div>')


def show_message(message: dict, message_index: str) -> None:
    """추천 결과와 매장별 세부 정보를 함께 표시한다."""
    show_results_heading(message.get("restaurants", []))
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
    if suggestion := message.get("suggestion"):
        st.button(f"‘{suggestion}’ 검색하기", on_click=start_search, args=(suggestion,))
    if message.get("retry"):
        st.button("다시 시도", on_click=start_search, args=(message["retry"],))
    elif message.get("empty"):
        st.caption("방문 시간이나 메뉴를 바꿔 보세요. 예를 들어 ‘내일 점심에 둘이 국밥’처럼 검색할 수 있어요.")
    if message.get("restaurants"):
        for rank, match in enumerate(message["restaurants"], 1):
            with st.container(border=True, key=f"restaurant_card_{message_index}_{rank}"):
                menu = match.get("recommended_menu", "")
                restaurant_id = match["restaurant_id"]
                detail_id = catalog_id(restaurant_id, match["name"])
                route = walk_routes().get(detail_id)
                color, _, _, _ = ROUTE_STYLES[rank - 1]
                st.html(f"<style>.st-key-restaurant_card_{message_index}_{rank} {{--route-color:{color};--delay:{(rank-1)*65}ms}}</style>")
                if route and st.session_state.get(MAP_KEY) == detail_id:
                    st.html('<span hidden class="selected-route"></span>')
                heading = f'<span style="background:{color}">{rank}</span> {escape(match["name"])}'
                reason = " ".join(match.get("recommendation_reason", "").split())
                summary = f'<div class="store-reason">{escape(reason)}</div>' if reason else ""
                route_link = ""
                if route:
                    route_link = (
                        f'<a class="naver-route" href="{escape(route["url"])}" target="_blank" '
                        'rel="noopener noreferrer" aria-label="네이버 지도에서 경로 보기">'
                        '<b aria-hidden="true">N</b></a>'
                    )
                facts = []
                sources = []
                if route:
                    alternative = " · 대체 경로" if route.get("option", "reco") != "reco" else ""
                    facts.append(f"<span>도보 {route['minutes']}분 · {route['meters']}m{alternative}</span>")
                label = match.get("visit_label")
                if label:
                    tone = "open"
                    if "확인 필요" in label:
                        tone = "unknown"
                    elif "까지" in label:
                        tone = "soon"
                    elif "영업시간 내" not in label:
                        tone = "closed"
                    visit, _, status = label.rpartition(" 방문 기준 · ")
                    facts.append(f'<span class="hours {tone}">{escape(status)}</span>')
                    if visit:
                        facts.append(f"<span>{escape(visit)} 기준</span>")
                    url = match.get("hours_url", "")
                    if url.startswith(("https://", "http://")):
                        sources.append((url, "영업시간 출처"))
                links = [url for url in match["source_url"].split(", ") if url.startswith("https://")]
                sources.extend((url, f"출처 {i}") for i, url in enumerate(links, 1))
                notes = []
                notes.extend(
                    f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{name}</a>'
                    for url, name in sources
                )
                note_html = f'<div class="store-notes">{" · ".join(notes)}</div>' if notes else ""
                menu_html = f'<small>· {escape(menu)}</small>' if menu else ""
                st.html(f'{note_html}<div class="store-heading">{heading}{route_link}{menu_html}</div>{summary}')
                if facts:
                    st.html(f'<div class="store-facts">{"".join(facts)}</div>')
                show_menu(detail_id, key=f"menu-{message_index}-{restaurant_id}")
                if route:
                    # 카드 클릭과 키보드 선택을 같은 Streamlit 콜백에 연결한다.
                    st.button(f"{match['name']} 경로 선택", key=f"focus-{message_index}-{restaurant_id}",
                              on_click=select_walk, args=(detail_id,))
                    if route["minutes"] > 15:
                        st.caption("현재 확인한 추천 도보 경로는 15분을 넘어요.")
                    if not route.get("points"):
                        st.caption("경로선 좌표를 확인할 수 없어 원본 길찾기 링크를 제공해요.")
                else:
                    st.caption("이 매장의 저장된 도보 경로가 없어요.")
    nodes = " → ".join(message.get("nodes", [])) or "없음"
    tools = ", ".join(message.get("tools", [])) or "없음"
    st.caption(f"지난 노드: {nodes} | 호출한 도구: {tools}")


@lru_cache(maxsize=1)
@lru_cache(maxsize=1)
def loading_screen() -> str:
    """검색을 기다리는 동안 보여 줄 음식 사진 화면을 만든다."""
    image_dir = Path(__file__).resolve().parent / "assets"
    names = ("loading_soup.png", "loading_pho.png", "loading_bibimbap.png")
    images = [base64.b64encode((image_dir / name).read_bytes()).decode("ascii") for name in names]
    slides = "".join(f'<img src="data:image/png;base64,{image}" alt="">' for image in images)
    return f"""
        <style>
        .st-key-results_content:has(.food-loading) {{ padding: 0; }}
        .food-loading {{ min-height: calc(var(--panel-height, 420px) - 2px);
            box-sizing: border-box; display: grid; border-radius: 13px;
            place-items: center; padding: clamp(12px, 2vw, 24px); background: #fff8ef;
            color: #3b2b24; text-align: center; }}
        .food-loading-card {{ width: min(340px, 100%, max(145px, calc((var(--panel-height, 500px) - 13rem) * 1.77))); }}
        .food-loading-images {{ position: relative; width: 100%; aspect-ratio: 16 / 9;
            overflow: hidden; border-radius: 24px; background: #f3e6d6;
            box-shadow: 0 20px 55px rgba(92, 60, 36, 0.18); }}
        .food-loading-images img {{ position: absolute; inset: 0; width: 100%; height: 100%;
            object-fit: contain; opacity: 0; animation: food_fade 12s infinite; }}
        .food-loading-images img:nth-child(2) {{ animation-delay: 4s; }}
        .food-loading-images img:nth-child(3) {{ animation-delay: 8s; }}
        @keyframes food_fade {{ 0%, 28% {{ opacity: 1; }} 33%, 95% {{ opacity: 0; }} 100% {{ opacity: 1; }} }}
        .food-spinner {{ width:24px; height:24px; margin:16px auto 0; border-radius:50%;
            border:3px solid #c9dbff; border-top-color:#205bd1; animation:search_spin .8s linear infinite; }}
        .food-loading h2 {{ margin: 12px 0 6px; font-size: clamp(22px, 4vw, 30px); color: #3b2b24; }}
        .food-loading p {{ margin: 0; color: #745e50; font-size: 16px; }}
        @media (prefers-reduced-motion: reduce) {{
            .food-loading-images img {{ animation: none; }}
            .food-loading-images img:first-child {{ opacity: 1; }}
        }}
        </style>
        <div class="food-loading" role="status" aria-live="polite">
            <div class="food-loading-card">
                <div class="food-loading-images">{slides}</div>
                <div class="food-spinner" aria-hidden="true"></div>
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
for rank, match in enumerate(latest_recommendations[:4], 1):
    detail_id = catalog_id(match["restaurant_id"], match["name"])
    if detail_id in routes:
        ranked_routes.append((rank, routes[detail_id]))

with map_panel:
    st.html(f"""
        <div class="map-heading">
            <img src="data:image/webp;base64,{logo}" alt="밥싹">
            <h3>순헌관 주변 지도</h3>
        </div>
    """)
    st.iframe(_map_html(ranked_routes, st.session_state.get(MAP_KEY)), height=550, alt="순헌관 출발과 순위별 추천 도보 경로")
    if len(ranked_routes) < len(latest_recommendations[:4]):
        st.caption("경로 자료가 있는 후보만 지도에 표시해요.")


with results_region:
    search_query = st.session_state.pop("active_search_query", "")
    if search_query:
        st.session_state.pop(MAP_KEY, None)
        st.session_state.search_count += 1
        st.session_state.messages = []
        queries = st.session_state.pending_queries + [search_query]
        with st.container(key="results_content", border=False):
            loading_placeholder = st.empty()
            loading_placeholder.html(loading_screen())
            try:
                result = make_response(queries)
            except Exception:
                result = {"passed": False, "response": "검색 중 오류가 발생했어요. 잠시 후 다시 시도해 주세요.", "nodes": [], "tools": []}
            finally:
                loading_placeholder.empty()
                st.session_state.search_in_progress = False
        empty = not result.get("restaurants") and any(
            phrase in result["response"] for phrase in ("추천할 곳이 없", "가격표에서 예산", "식당 자료에서 확인", "조건에 맞는 메뉴를 확인")
        )
        retry = not empty and not result.get("restaurants") and any(
            phrase in result["response"] for phrase in ("다시 시도", "실패", "오류", "조건을 판별하지 못")
        )
        if not retry:
            st.session_state.pending_queries = [] if result["passed"] else queries
        assistant_message = {"role": "assistant", "content": result["response"], "nodes": result["nodes"], "tools": result["tools"], "restaurants": result.get("restaurants", []), "meal_time": result.get("meal_time")}
        assistant_message.update(suggestion=result.get("suggestion"), empty=empty, retry=search_query if retry else "")
        st.session_state.completed_query = search_query
        st.session_state.messages = [assistant_message]
        st.rerun()

    with st.container(key="results_content", height=500, border=False, autoscroll=False):
        results_placeholder = st.empty()
        with results_placeholder.container():
            if not st.session_state.messages:
                show_results_heading([])
                st.html(f"""
                    <div style="display:grid; justify-items:center; align-content:center; gap:16px;
                                min-height:calc(var(--panel-height, 500px) - 10rem)">
                        <img src="data:image/webp;base64,{logo}" alt="밥싹" class="welcome-logo"
                             style="width:min(190px, 60%); height:auto">
                        <span style="color:#738198; font-size:.9rem; text-align:center">
                            음식이나 카페를 검색하면 이곳에 결과가 표시돼요.
                        </span>
                    </div>
                """)
            else:
                message = st.session_state.messages[-1]
                if message["role"] == "assistant":
                    show_message(message, str(st.session_state.search_count))
