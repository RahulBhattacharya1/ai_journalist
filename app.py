# app.py — Streamlit AI Journalist
# Mirrors the same template as AI Trip Planner and AI Financial Mentor:
# - Sidebar with provider, model, budget guardrails
# - Remote budget.py with runtime overrides
# - Offline fallback
# - OpenAI JSON response parser
# - Two-column card rendering

import os
import time
import json
import random
import datetime as dt
from dataclasses import dataclass
from typing import List, Tuple

import streamlit as st

try:
    from openai import OpenAI
except Exception:
    OpenAI = None

# ======================= App Config =======================
st.set_page_config(page_title="AI Journalist", layout="wide")

# ======================= Runtime Budget =======================
import types, urllib.request

BUDGET_URL = os.getenv(
    "BUDGET_URL",
    "https://raw.githubusercontent.com/RahulBhattacharya1/shared_config/main/budget.py",
)

_BUDGET_DEFAULTS = {
    "COOLDOWN_SECONDS": 30,
    "DAILY_LIMIT": 40,
    "HOURLY_SHARED_CAP": 250,
    "DAILY_BUDGET": 1.00,
    "EST_COST_PER_GEN": 1.00,
    "VERSION": "fallback-local",
}

def _fetch_remote_budget(url: str) -> dict:
    mod = types.ModuleType("budget_remote")
    with urllib.request.urlopen(url, timeout=5) as r:
        code = r.read().decode("utf-8")
    exec(compile(code, "budget_remote", "exec"), mod.__dict__)
    return {k: getattr(mod, k, _BUDGET_DEFAULTS[k]) for k in _BUDGET_DEFAULTS}

def get_budget(ttl_seconds: int = 300) -> dict:
    now = time.time()
    cache = st.session_state.get("_budget_cache")
    ts = st.session_state.get("_budget_cache_ts", 0)
    if cache and (now - ts) < ttl_seconds:
        return cache
    try:
        cfg = _fetch_remote_budget(BUDGET_URL)
    except Exception:
        cfg = _BUDGET_DEFAULTS.copy()
    cfg["DAILY_BUDGET"] = float(os.getenv("DAILY_BUDGET", cfg["DAILY_BUDGET"]))
    cfg["EST_COST_PER_GEN"] = float(os.getenv("EST_COST_PER_GEN", cfg["EST_COST_PER_GEN"]))
    st.session_state["_budget_cache"] = cfg
    st.session_state["_budget_cache_ts"] = now
    return cfg

_cfg = get_budget()
COOLDOWN_SECONDS  = int(_cfg["COOLDOWN_SECONDS"])
DAILY_LIMIT       = int(_cfg["DAILY_LIMIT"])
HOURLY_SHARED_CAP = int(_cfg["HOURLY_SHARED_CAP"])
DAILY_BUDGET      = float(_cfg["DAILY_BUDGET"])
EST_COST_PER_GEN  = float(_cfg["EST_COST_PER_GEN"])
CONFIG_VERSION    = str(_cfg.get("VERSION", "unknown"))

def _hour_bucket(now=None):
    now = now or dt.datetime.utcnow()
    return now.strftime("%Y-%m-%d-%H")

@st.cache_resource
def _shared_hourly_counters():
    return {}

def init_rate_limit_state():
    ss = st.session_state
    today = dt.date.today().isoformat()
    if "rl_date" not in ss or ss["rl_date"] != today:
        ss["rl_date"] = today
        ss["rl_calls_today"] = 0
        ss["rl_last_ts"] = 0.0
    ss.setdefault("rl_last_ts", 0.0)
    ss.setdefault("rl_calls_today", 0)

def can_call_now():
    init_rate_limit_state()
    ss = st.session_state
    now = time.time()
    remaining = int(max(0, ss["rl_last_ts"] + COOLDOWN_SECONDS - now))
    if remaining > 0:
        return (False, f"Wait {remaining}s before the next generation.", remaining)
    est_spend = ss["rl_calls_today"] * EST_COST_PER_GEN
    if est_spend >= DAILY_BUDGET:
        return (False, f"Daily cost limit reached (${DAILY_BUDGET:.2f}).", 0)
    if ss["rl_calls_today"] >= DAILY_LIMIT:
        return (False, f"Daily limit reached ({DAILY_LIMIT} generations).", 0)
    if HOURLY_SHARED_CAP > 0:
        bucket = _hour_bucket()
        counters = _shared_hourly_counters()
        if counters.get(bucket, 0) >= HOURLY_SHARED_CAP:
            return (False, "Hourly capacity reached.", 0)
    return (True, "", 0)

def record_successful_call():
    ss = st.session_state
    ss["rl_last_ts"] = time.time()
    ss["rl_calls_today"] += 1
    if HOURLY_SHARED_CAP > 0:
        bucket = _hour_bucket()
        counters = _shared_hourly_counters()
        counters[bucket] = counters.get(bucket, 0) + 1

# ======================= Data Models =======================
@dataclass
class Article:
    headline: str
    category: str
    summary: str

# ======================= UI Helpers =======================
def brand_h2(text: str, color: str):
    st.markdown(f"<h2 style='margin:.25rem 0 .75rem 0; color:{color}'>{text}</h2>", unsafe_allow_html=True)

def section_card(title: str, subtitle_html: str = "", links: List[Tuple[str, str]] = None):
    links = links or []
    items = " · ".join(f'<a href="{href}" target="_blank">{label}</a>' for label, href in links)
    st.markdown(
        f"""
<div style="border:1px solid #e5e7eb; padding:.75rem 1rem; border-radius:10px; margin-bottom:.75rem;">
  <div style="font-weight:600">{title}</div>
  {f'<div style="font-size:.95rem; margin:.2rem 0;">{subtitle_html}</div>' if subtitle_html else ''}
  {f'<div style="font-size:.9rem; opacity:.85;">{items}</div>' if items else ''}
</div>
        """,
        unsafe_allow_html=True
    )

# ======================= Offline Generator =======================
OFFLINE_ARTICLES = [
    ("Tech Stocks Rally Amid Market Optimism", "Finance", "Analysts note growth in AI-driven sectors."),
    ("Breakthrough in Renewable Energy Storage", "Science", "New battery tech promises longer grid resilience."),
    ("Local Elections See Record Turnout", "Politics", "Voters emphasize transparency and accountability."),
    ("Art Exhibit Showcases Digital Creators", "Culture", "Exploring AI’s role in modern art forms."),
    ("New Study Highlights Ocean Warming", "Environment", "Impacts on marine biodiversity under scrutiny."),
]

def offline_generate(topic: str, tone: str, seed: int):
    rng = random.Random(seed + len(topic) + len(tone))
    shuffled = OFFLINE_ARTICLES.copy()
    rng.shuffle(shuffled)
    # Wrap tuples into Article dataclasses
    return [Article(headline=h, category=c, summary=s) for h, c, s in shuffled[:5]]

# ======================= OpenAI Call =======================
def call_openai(model: str, topic: str, tone: str, length: str, temp: float, max_tokens: int):
    api_key = st.secrets.get("OPENAI_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY missing in Streamlit Secrets.")
    if OpenAI is None:
        raise RuntimeError("openai package not available.")

    client = OpenAI(api_key=api_key)

    sys = (
        "You are an AI journalist. Generate structured news article drafts.\n"
        "Return JSON only with one key: 'articles' "
        "(list of objects with keys: headline, category, summary).\n"
        "No prose, no markdown fences."
    )
    usr = (
        f"Topic: {topic}\n"
        f"Tone: {tone}\n"
        f"Length: {length}\n"
        "Provide 5–10 articles with engaging headlines, categories, and concise summaries."
    )

    resp = client.chat.completions.create(
        model=model,
        temperature=float(temp),
        max_tokens=int(max_tokens),
        messages=[{"role": "system", "content": sys}, {"role": "user", "content": usr}]
    )
    text = resp.choices[0].message.content.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1].strip()
    data = json.loads(text)
    raw = data.get("articles", [])
    return [Article(a.get("headline",""), a.get("category",""), a.get("summary","")) for a in raw][:10]

# ======================= Inputs & Sidebar =======================
st.title("AI Journalist")

with st.sidebar:
    st.subheader("Generator")
    provider = st.selectbox("Provider", ["OpenAI", "Offline (rule-based)"])
    model = st.selectbox("Model (OpenAI)", ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"])
    brand = "#0F62FE"
    temp = st.slider("Creativity (OpenAI)", 0.0, 1.0, 0.5, 0.05)
    max_tokens = st.slider("Max tokens (OpenAI)", 256, 2048, 900, 32)

    init_rate_limit_state()
    ss = st.session_state
    st.markdown("**Usage limits**")
    st.write(f"<span style='font-size:0.9rem'>Today: {ss['rl_calls_today']} / {DAILY_LIMIT} generations</span>", unsafe_allow_html=True)
    if HOURLY_SHARED_CAP > 0:
        counters = _shared_hourly_counters()
        used = counters.get(_hour_bucket(), 0)
        st.write(f"<span style='font-size:0.9rem'>Hour capacity: {used} / {HOURLY_SHARED_CAP}</span>", unsafe_allow_html=True)
    est_spend = ss['rl_calls_today'] * EST_COST_PER_GEN
    st.markdown(
        f"<span style='font-size:0.9rem'>Budget: &#36;{est_spend:.2f} / &#36;{DAILY_BUDGET:.2f}</span><br/>",
        unsafe_allow_html=True
    )
    st.markdown(
        f"<span style='font-size:0.8rem; opacity:0.8'>Version: {CONFIG_VERSION}</span>",
        unsafe_allow_html=True
    )

colA, colB = st.columns([1.3, 1])
with colA:
    topic = st.text_input("Topic", placeholder="e.g., Climate change, AI in healthcare")
    tone = st.selectbox("Tone", ["Neutral", "Investigative", "Optimistic", "Critical"])
with colB:
    length = st.selectbox("Length", ["Short (2-3 paragraphs)", "Medium (4-6 paragraphs)", "Long (7+ paragraphs)"])

col1, col2, col3 = st.columns([1,1,1])
allowed, reason, _ = can_call_now()
with col1:
    gen = st.button("Generate Articles", type="primary", disabled=(not topic.strip()) or (not allowed))
with col2:
    regen = st.button("Regenerate Suggestions")
with col3:
    clear = st.button("Clear")

if "seed" not in st.session_state:
    st.session_state.seed = 42
if clear:
    st.session_state.pop("results", None)

# ======================= Orchestrator =======================
def generate():
    if provider == "Offline (rule-based)":
        return offline_generate(topic.strip(), tone, st.session_state.seed), "offline"
    else:
        try:
            return call_openai(model, topic.strip(), tone, length, temp, max_tokens), "openai"
        except Exception as e:
            st.error(f"OpenAI error: {e}. Falling back to Offline mode.")
            return offline_generate(topic.strip(), tone, st.session_state.seed), "offline-fallback"

if (gen or regen) and topic.strip():
    allowed, reason, _ = can_call_now()
    if not allowed:
        st.warning(reason)
    else:
        results, mode = generate()
        st.session_state.results = (results, mode)
        record_successful_call()
        if regen:
            st.session_state.seed += 7

# ======================= Results =======================
if "results" in st.session_state:
    results, mode = st.session_state.results
    st.caption(f"Mode: {mode}")
    brand_h2(f"Generated Articles on {topic}", brand)
    st.write(f"Tone: {tone} | Length: {length}")
    brand_h2("Draft Headlines & Summaries", brand)
    if not results:
        st.info("No articles found.")
    else:
        cols = st.columns(2)
        for i, a in enumerate(results):
            with cols[i % 2]:
                subtitle = f"Category: {a.category}<br/>{a.summary}"
                section_card(a.headline, subtitle_html=subtitle)
else:
    st.info("Enter a topic and click Generate Articles.")
