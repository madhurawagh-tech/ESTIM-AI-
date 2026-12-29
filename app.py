# ============================================================
# ESTIM AI
# AI-Based Construction Decision-Support System
# ============================================================
#
# EXTRA PACKAGE NEEDED (for GPS location in BuildConnect):
#     pip install streamlit-geolocation
#   (in Google Colab:  !pip install streamlit-geolocation )
#
# NOTE: Browser camera + GPS only work over HTTPS (or localhost).
# ============================================================

import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import numpy as np
import joblib
import sqlite3
import json
import os
import re
import sys
import subprocess
import hashlib
import secrets

from datetime import datetime
from io import BytesIO
from html import escape

# Pillow is used to stamp GPS details onto captured work photos
from PIL import Image, ImageDraw, ImageFont

# ------------------------------------------------------------
# GPS location component.
# If it is missing, the app tries to install it ONCE automatically.
# If that also fails, the app keeps working and BuildConnect shows
# a clear message instead of crashing.
# ------------------------------------------------------------
try:
    from streamlit_geolocation import streamlit_geolocation
    GEO_AVAILABLE = True
except ImportError:
    GEO_AVAILABLE = False
    if not os.environ.get("ESTIM_GEO_INSTALL_TRIED"):
        os.environ["ESTIM_GEO_INSTALL_TRIED"] = "1"
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "-q", "streamlit-geolocation"]
            )
            from streamlit_geolocation import streamlit_geolocation
            GEO_AVAILABLE = True
        except Exception:
            GEO_AVAILABLE = False

# ReportLab is used to generate PDF estimation reports
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle
)


# ============================================================
# 1. PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="ESTIM AI",
    page_icon="🏗️",
    layout="wide"
)


# ============================================================
# 2. BASIC SETTINGS
# ============================================================

DB_FILE = "estimai_history.db"

# Folder used for profile and work images
UPLOAD_FOLDER = "uploads"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

MENU_OPTIONS = [
    "🏠 Home",
    "📐 Estimation",
    "🔄 What-If Analysis",
    "📁 Project History",
    "📊 Model Results",
    "🤝 BuildConnect",
    "🏛️ Tenders"
]


# ============================================================
# 3. DATABASE CONNECTION
# ============================================================

def db():
    """Create a connection to the SQLite database."""
    return sqlite3.connect(DB_FILE, check_same_thread=False)


# ============================================================
# 4. DATABASE INITIALIZATION
# ============================================================

def init_db():

    con = db()

    # --------------------------------------------------------
    # User accounts (authentication)
    # --------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_admin INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    # --------------------------------------------------------
    # Project history table
    # --------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS projects(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_name TEXT NOT NULL,
            project_type TEXT NOT NULL,
            created_at TEXT NOT NULL,
            inputs_json TEXT NOT NULL,
            results_json TEXT NOT NULL
        )
    """)

    # --------------------------------------------------------
    # Construction professional profiles
    # --------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS professionals(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            location TEXT,
            services TEXT,
            contact TEXT,
            description TEXT,
            email TEXT,
            phone TEXT,
            profile_image TEXT,
            work_images TEXT,
            created_at TEXT NOT NULL
        )
    """)

    # --------------------------------------------------------
    # Private / unofficial work opportunities
    # --------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS work_posts(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT,
            description TEXT,
            location TEXT,
            budget TEXT,
            posted_by TEXT,
            contact TEXT,
            image TEXT,
            created_at TEXT NOT NULL
        )
    """)

    # --------------------------------------------------------
    # Messaging table (between registered users)
    # --------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER,
            receiver_id INTEGER,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # --------------------------------------------------------
    # Government tender links / records
    # --------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS tenders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            department TEXT,
            location TEXT,
            estimated_value TEXT,
            opening_date TEXT,
            closing_date TEXT,
            status TEXT,
            official_link TEXT,
            created_at TEXT NOT NULL
        )
    """)

    con.commit()
    con.close()


# Run database initialization
init_db()


# ============================================================
# 5. DATABASE MIGRATION
# ============================================================
# This makes the application safer if an older version of
# estimai_history.db already exists.

def add_missing_columns():

    con = db()

    # --------------------------------------------------------
    # Users table migration (in case an older/partial users
    # table exists without the columns this version needs)
    # --------------------------------------------------------
    user_columns = [
        row[1] for row in con.execute("PRAGMA table_info(users)").fetchall()
    ]

    user_new_columns = {
        "username": "TEXT",
        "password_hash": "TEXT",
        "salt": "TEXT",
        "is_admin": "INTEGER DEFAULT 0",
        "created_at": "TEXT"
    }

    for column, data_type in user_new_columns.items():
        if column not in user_columns:
            con.execute(f"ALTER TABLE users ADD COLUMN {column} {data_type}")

    # Check existing professional table columns
    columns = [
        row[1]
        for row in con.execute("PRAGMA table_info(professionals)").fetchall()
    ]

    new_columns = {
        "email": "TEXT",
        "phone": "TEXT",
        "whatsapp_no": "TEXT",
        "whatsapp_enabled": "INTEGER DEFAULT 0",
        "profile_image": "TEXT",
        "work_images": "TEXT",
        # GPS details (latitude / longitude / time) for each
        # camera-captured work photo, stored as JSON {path: {...}}
        "work_geo": "TEXT",
        "certificate_files": "TEXT",
        "licenses_certificates": "TEXT",
        "max_work_budget": "TEXT",
        "owner_user_id": "INTEGER"
    }

    work_columns = [
        row[1] for row in con.execute("PRAGMA table_info(work_posts)").fetchall()
    ]
    work_new_columns = {
        "whatsapp": "TEXT",
        "email": "TEXT",
        "duration": "TEXT"
    }
    for column, data_type in work_new_columns.items():
        if column not in work_columns:
            con.execute(f"ALTER TABLE work_posts ADD COLUMN {column} {data_type}")

    for column, data_type in new_columns.items():

        if column not in columns:

            con.execute(
                f"ALTER TABLE professionals ADD COLUMN {column} {data_type}"
            )

    con.commit()
    con.close()


add_missing_columns()


# ============================================================
# 6. LOAD MACHINE LEARNING MODELS
# ============================================================

@st.cache_resource
def load_models():

    return (
        # Building models
        joblib.load("construction_rf_model.pkl"),
        joblib.load("construction_feature_columns.pkl"),

        # Road models
        joblib.load("road_rf_model.pkl"),
        joblib.load("road_feature_columns.pkl"),

        # Road target scaler
        joblib.load("road_y_scaler.pkl")
    )


try:

    (
        building_rf,
        building_cols,
        road_rf,
        road_cols,
        road_scaler
    ) = load_models()

except FileNotFoundError as e:

    st.error(
        f"Required model file not found: {e.filename}. "
        "Keep all .pkl files beside app.py."
    )

    st.stop()


# ============================================================
# 7. MODEL PERFORMANCE VALUES
# ============================================================

# Scores are read from model_metrics.json, which train_models.py creates.
# The app deploys ONE model (Random Forest). The Decision Tree score is only
# the development-time comparison used to justify that choice.
try:
    with open("model_metrics.json") as _f:
        _metrics = json.load(_f)
except FileNotFoundError:
    st.error("model_metrics.json not found. Run train_models.py and keep the file beside app.py.")
    st.stop()

BUILDING_RF_R2 = _metrics["building_rf_r2"]
BUILDING_DT_R2 = _metrics["building_dt_r2"]

ROAD_RF_R2 = _metrics["road_rf_r2"]
ROAD_DT_R2 = _metrics["road_dt_r2"]

# R² shown as a percentage
BUILDING_RF_ACCURACY = round(BUILDING_RF_R2 * 100)
BUILDING_DT_ACCURACY = round(BUILDING_DT_R2 * 100)

ROAD_RF_ACCURACY = round(ROAD_RF_R2 * 100)
ROAD_DT_ACCURACY = round(ROAD_DT_R2 * 100)


# ============================================================
# 8. CONSTRUCTION PROFESSIONAL ROLES
# ============================================================

ROLES = [
    "Builder",
    "Contractor",
    "Crusher Owner",
    "Material Supplier",
    "Government / Civil Professional",
    "Other Construction Professional"
]


# ============================================================
# 9. HELPER FUNCTIONS
# ============================================================

def save_uploaded_file(uploaded_file, prefix="file"):

    if uploaded_file is None:
        return ""

    extension = os.path.splitext(uploaded_file.name)[1]

    filename = (
        f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
        f"{extension}"
    )

    path = os.path.join(UPLOAD_FOLDER, filename)

    with open(path, "wb") as f:
        f.write(uploaded_file.getbuffer())

    return path


def delete_file(path):

    if path and os.path.exists(path):

        try:
            os.remove(path)
        except:
            pass


# ============================================================
# 10. UI / CONTACT HELPERS
# ============================================================

def set_flash(message, kind="success"):
    st.session_state["flash_message"] = message
    st.session_state["flash_kind"] = kind

def show_flash():
    message = st.session_state.pop("flash_message", None)
    kind = st.session_state.pop("flash_kind", "success")
    if message:
        if kind == "error": st.error(message)
        elif kind == "warning": st.warning(message)
        elif kind == "info": st.info(message)
        else: st.success(message)

def notify(message, icon="✅"):
    """Small pop-up toast (silently skipped on older Streamlit versions)."""
    try:
        st.toast(message, icon=icon)
    except Exception:
        pass

def whatsapp_link(number):
    if not number: return ""
    digits = "".join(ch for ch in str(number) if ch.isdigit())
    if len(digits) == 10: digits = "91" + digits
    return f"https://wa.me/{digits}" if digits else ""

def parse_work_images(value):
    if not value: return []
    try:
        data = json.loads(value)
        return data if isinstance(data, list) else []
    except Exception: return []

def parse_work_geo(value):
    """Return the {image_path: {lat, lon, ...}} dictionary stored in work_geo."""
    if not value: return {}
    try:
        data = json.loads(value)
        return data if isinstance(data, dict) else {}
    except Exception: return {}

def maps_link(lat, lon):
    return f"https://www.google.com/maps?q={lat},{lon}"

def render_work_gallery(work_images, work_geo=None, columns_count=4):
    valid_images = [p for p in parse_work_images(work_images) if p and os.path.exists(p)]
    if not valid_images: return
    geo_map = parse_work_geo(work_geo)
    st.markdown("**🖼️ Work Gallery**")
    cols = st.columns(min(columns_count, len(valid_images)))
    for i, image_path in enumerate(valid_images):
        with cols[i % len(cols)]:
            st.image(image_path, use_container_width=True)
            geo = geo_map.get(image_path)
            if geo:
                st.caption(f"📍 {geo['lat']:.5f}, {geo['lon']:.5f}")
                st.markdown(f"[🗺️ View on map]({maps_link(geo['lat'], geo['lon'])})")


# ============================================================
# 10-UI. LIVELY CONSTRUCTION THEME (CSS + ANIMATED SCENE)
# ============================================================
# Everything below is pure HTML / SVG / CSS animation. No images
# need to be downloaded, so it works offline too.

BASE_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap');

/* ---------- Page fade-in ---------- */
.main .block-container { animation: cs-fade .5s ease; padding-top: 2rem; }
@keyframes cs-fade { from { opacity: 0; } to { opacity: 1; } }

/* ---------- Headings use the Poppins font ---------- */
.stApp h1, .stApp h2, .stApp h3, .stApp h4,
.cs-hero, .pg-banner, .side-brand { font-family: 'Poppins', sans-serif; }

/* ---------- Shared keyframes ---------- */
@keyframes cs-spin   { to { transform: rotate(360deg); } }
@keyframes cs-bob    { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-5px); } }
@keyframes cs-float  { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-4px); } }
@keyframes cs-drift  { from { transform: translateX(-220px); } to { transform: translateX(1120px); } }
@keyframes cs-drive  { from { transform: translateX(-160px); } to { transform: translateX(1060px); } }
@keyframes cs-swing  { from { transform: rotate(-7deg); } to { transform: rotate(7deg); } }
@keyframes cs-trolley{ from { transform: translateX(0); } to { transform: translateX(70px); } }
@keyframes cs-dash   { to { stroke-dashoffset: 64; } }
@keyframes cs-arm    { from { transform: rotate(-9deg); } to { transform: rotate(11deg); } }
@keyframes cs-pulse  { 0%,100% { opacity: .35; transform: scale(1); } 50% { opacity: .65; transform: scale(1.18); } }
@keyframes cs-tape   { to { background-position: 34px 0; } }

/* ---------- Animated scene pieces ---------- */
.cs-svg   { width: 100%; height: auto; display: block; }
.cs-cloud { animation: cs-drift 50s linear infinite; }
.cs-truck { animation: cs-drive 14s linear infinite; }
.cs-wheel { transform-box: fill-box; transform-origin: center; animation: cs-spin .7s linear infinite; }
.cs-trolley { animation: cs-trolley 9s ease-in-out infinite alternate; }
.cs-swing { transform-origin: 300px 36px; animation: cs-swing 2.4s ease-in-out infinite alternate; }
.cs-dashline { animation: cs-dash 1.1s linear infinite; }
.cs-arm   { transform-origin: 664px 222px; animation: cs-arm 3s ease-in-out infinite alternate; }
.cs-glow  { transform-box: fill-box; transform-origin: center; animation: cs-pulse 3s ease-in-out infinite; }
.cs-floor { animation-duration: 14s; animation-iteration-count: infinite; animation-timing-function: ease-out; opacity: 0; }

/* ---------- Hero banner (login page + home page) ---------- */
.cs-hero { border-radius: 22px; overflow: hidden; margin-bottom: 18px;
           box-shadow: 0 12px 34px rgba(15,39,71,.28);
           background: linear-gradient(135deg,#0f2747,#123b63 58%,#0d9488); }
.cs-hero-top { padding: 26px 30px 12px 30px; }
.cs-hero-top h1 { margin: 0 0 4px 0 !important; padding: 0 !important; color: #ffffff !important;
                  font-weight: 700; font-size: 2.3rem; letter-spacing: .5px; }
.cs-hero-top p  { margin: 0 !important; color: #e0f2fe !important; font-size: 1.02rem; opacity: .95; }
.cs-chip { display: inline-block; padding: 6px 12px; margin: 10px 6px 0 0; border-radius: 999px;
           background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.25);
           font-size: 13px; color: #ffffff !important; animation: cs-float 3.2s ease-in-out infinite; }
.cs-chip:nth-child(2n) { animation-delay: -1.1s; }
.cs-chip:nth-child(3n) { animation-delay: -2.1s; }

/* ---------- Page banner (every inner page) ---------- */
.pg-banner { display: flex; align-items: center; gap: 16px; padding: 18px 24px;
             border-radius: 16px 16px 0 0;
             background: linear-gradient(135deg,#0f2747,#123b63 60%,#0d9488); }
.pg-banner h2 { margin: 0 !important; padding: 0 !important; color: #ffffff !important;
                font-size: 1.6rem; font-weight: 700; }
.pg-banner p  { margin: 2px 0 0 0 !important; color: #cfe9ff !important; font-size: .95rem; }
.pg-icon { font-size: 2.3rem; animation: cs-bob 2.4s ease-in-out infinite; }
.cs-tape { height: 9px; border-radius: 0 0 16px 16px; margin-bottom: 22px;
           background: repeating-linear-gradient(45deg,#facc15 0 12px,#1e293b 12px 24px);
           background-size: 34px 34px; animation: cs-tape .9s linear infinite; }

/* ---------- Cards, metrics, buttons ---------- */
div[data-testid="stMetric"] { background: rgba(37,99,235,.08); border: 1px solid rgba(100,116,139,.28);
           border-radius: 14px; padding: 12px 16px; transition: transform .2s ease, box-shadow .2s ease; }
div[data-testid="stMetric"]:hover { transform: translateY(-3px); box-shadow: 0 8px 20px rgba(13,148,136,.22); }
div[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 16px; }
div[data-testid="stForm"] { border-radius: 16px; border: 1px solid rgba(100,116,139,.3);
           background: rgba(148,163,184,.06); padding: 20px; }
div.stButton > button, div.stDownloadButton > button, div[data-testid="stFormSubmitButton"] > button {
           border-radius: 12px; font-weight: 600; transition: all .2s ease; }
div.stButton > button:hover, div.stDownloadButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover {
           transform: translateY(-2px); box-shadow: 0 6px 16px rgba(13,148,136,.28); border-color: #0d9488; color: #0d9488; }
button[data-baseweb="tab"] { font-weight: 600; }
div[data-testid="stImage"] { display: flex; justify-content: center; }
div[data-testid="stImage"] img { border-radius: 14px; }

/* ---------- Profile chips ---------- */
.role-chip, .loc-chip { display: inline-block; padding: 4px 12px; margin: 0 8px 8px 0; border-radius: 999px;
           font-size: 13px; font-weight: 600; }
.role-chip { background: rgba(37,99,235,.15); border: 1px solid rgba(37,99,235,.45); color: #3b82f6; }
.loc-chip  { background: rgba(13,148,136,.15); border: 1px solid rgba(13,148,136,.45); color: #14b8a6; }

/* ---------- Sidebar ---------- */
section[data-testid="stSidebar"] { background: linear-gradient(180deg,#0b1f3a,#0f2f55 62%,#0d6b64); }
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] *,
section[data-testid="stSidebar"] label *,
section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] * { color: #e2e8f0 !important; }
section[data-testid="stSidebar"] hr { border-color: rgba(255,255,255,.18); }
section[data-testid="stSidebar"] div[role="radiogroup"] > label { padding: 8px 12px; border-radius: 10px;
           margin-bottom: 4px; transition: background .2s ease, transform .2s ease; }
section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover { background: rgba(255,255,255,.12); transform: translateX(4px); }
section[data-testid="stSidebar"] button { background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.28); }
section[data-testid="stSidebar"] button p { color: #ffffff !important; }
.side-brand { font-size: 1.5rem; font-weight: 700; color: #ffffff !important; margin-bottom: 2px; }
.cs-gear { display: inline-block; animation: cs-spin 6s linear infinite; }
.user-card { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 14px;
           background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.2); }
.user-card .avatar { width: 40px; height: 40px; border-radius: 50%; display: flex; align-items: center;
           justify-content: center; font-weight: 700; font-size: 1.1rem; color: #ffffff !important;
           background: linear-gradient(135deg,#2563eb,#0d9488); }
.user-card b, .user-card small { color: #ffffff !important; }

/* ---------- Smooth scrolling, focus + press states ---------- */
html { scroll-behavior: smooth; }
:focus-visible { outline: 2px solid #0d9488 !important; outline-offset: 2px; }
div.stButton > button:active, div.stDownloadButton > button:active,
div[data-testid="stFormSubmitButton"] > button:active { transform: translateY(0) scale(.97); box-shadow: none; }
div[data-baseweb="input"]:focus-within, div[data-baseweb="textarea"]:focus-within,
div[data-baseweb="select"]:focus-within { box-shadow: 0 0 0 3px rgba(13,148,136,.28); border-radius: 10px;
           transition: box-shadow .2s ease; }

/* ---------- Primary (form) buttons get the brand gradient ---------- */
div[data-testid="stFormSubmitButton"] > button { background: linear-gradient(135deg,#0d9488,#2563eb); border: none; }
div[data-testid="stFormSubmitButton"] > button p { color: #ffffff !important; }
div[data-testid="stFormSubmitButton"] > button:hover { filter: brightness(1.1); color: #ffffff; border-color: transparent; }

/* ---------- Polished components ---------- */
div[data-testid="stAlert"] { border-radius: 12px; }
div[data-testid="stExpander"] { border-radius: 14px; transition: box-shadow .2s ease; }
div[data-testid="stExpander"]:hover { box-shadow: 0 4px 14px rgba(15,39,71,.14); }
div[data-testid="stDataFrame"] { border-radius: 12px; overflow: hidden; border: 1px solid rgba(100,116,139,.25); }
div[data-testid="stCameraInput"] { border-radius: 14px; overflow: hidden; }
div[data-testid="stVerticalBlockBorderWrapper"] { transition: border-color .25s ease; }
div[data-testid="stVerticalBlockBorderWrapper"]:hover { border-color: rgba(13,148,136,.65); }
div[data-baseweb="tab-list"] { gap: 6px; }
button[data-baseweb="tab"] { border-radius: 10px 10px 0 0; transition: background .2s ease; }
button[data-baseweb="tab"]:hover { background: rgba(13,148,136,.12); }
[data-testid="stBaseLinkButton-secondary"], div.stLinkButton > a { border-radius: 12px; font-weight: 600; transition: all .2s ease; }
[data-testid="stBaseLinkButton-secondary"]:hover, div.stLinkButton > a:hover { transform: translateY(-2px); box-shadow: 0 6px 16px rgba(13,148,136,.28); }
.stProgress > div > div > div > div { background-image: linear-gradient(to right,#0d9488,#2563eb); }
::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-thumb { background: rgba(100,116,139,.45); border-radius: 8px; }
::-webkit-scrollbar-thumb:hover { background: rgba(13,148,136,.7); }

/* ---------- Responsive: tablet ---------- */
@media (max-width: 992px) {
  .main .block-container { padding-left: 1.3rem; padding-right: 1.3rem; }
  .cs-hero-top { padding: 20px 22px 10px 22px; }
  .cs-hero-top h1 { font-size: 1.9rem; }
  .pg-banner h2 { font-size: 1.35rem; }
}

/* ---------- Responsive: mobile ---------- */
@media (max-width: 640px) {
  .main .block-container { padding: 1rem .8rem 2rem .8rem; }
  .cs-hero { border-radius: 16px; }
  .cs-hero-top { padding: 16px 16px 8px 16px; }
  .cs-hero-top h1 { font-size: 1.5rem; }
  .cs-hero-top p { font-size: .9rem; }
  .cs-chip { font-size: 11.5px; padding: 4px 9px; margin: 8px 4px 0 0; }
  .pg-banner { padding: 14px 16px; gap: 12px; }
  .pg-banner h2 { font-size: 1.15rem; }
  .pg-banner p { font-size: .82rem; }
  .pg-icon { font-size: 1.8rem; }
  div[data-testid="stMetric"] { padding: 10px 12px; }
  div[data-testid="stForm"] { padding: 14px; }
  div[data-testid="stHorizontalBlock"] { flex-wrap: wrap; gap: .75rem; }
  div[data-testid="stHorizontalBlock"] > div[data-testid="column"],
  div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] { min-width: 100% !important; flex: 1 1 100% !important; }
}

/* ---------- Respect "reduce motion" settings ---------- */
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  .cs-hero *, .pg-banner *, .cs-tape, .cs-chip, .cs-gear { animation: none !important; }
  .cs-floor { opacity: 1 !important; }
}

/* ---------- Work-photo camera card (mobile-style viewfinder) ---------- */
.wp-head { display: flex; align-items: center; gap: 12px; margin: 6px 0 2px 0; }
.wp-head .wp-ico { font-size: 1.8rem; width: 46px; height: 46px; display: flex; align-items: center;
           justify-content: center; border-radius: 14px; background: linear-gradient(135deg,#0d9488,#2563eb); }
.wp-head small { opacity: .7; }
.gps-pill { display: inline-flex; align-items: center; gap: 8px; padding: 6px 14px; border-radius: 999px;
           font-size: 13px; font-weight: 600; margin: 2px 6px 6px 0; transition: all .4s ease; }
.gps-wait { background: rgba(245,158,11,.16); border: 1px solid rgba(245,158,11,.6); color: #f59e0b; }
.gps-ok   { background: rgba(34,197,94,.16); border: 1px solid rgba(34,197,94,.6); color: #22c55e; }
.gps-time { background: rgba(100,116,139,.18); border: 1px solid rgba(100,116,139,.45); }
.gps-dot { width: 9px; height: 9px; border-radius: 50%; background: #f59e0b; animation: gps-pulse 1.2s ease-in-out infinite; }
@keyframes gps-pulse { 0%,100% { box-shadow: 0 0 0 0 rgba(245,158,11,.7); } 50% { box-shadow: 0 0 0 7px rgba(245,158,11,0); } }
div[data-testid="stCameraInput"] { position: relative; border-radius: 16px; overflow: hidden;
           border: 1px solid rgba(100,116,139,.4); box-shadow: 0 6px 20px rgba(0,0,0,.25); padding: 6px; }
div[data-testid="stCameraInput"] video, div[data-testid="stCameraInput"] img { border-radius: 14px; }
div[data-testid="stCameraInput"]::before { content: ""; position: absolute; inset: 14px; pointer-events: none; z-index: 5; border-radius: 12px;
           background:
             linear-gradient(#fff,#fff) top left / 22px 3px no-repeat, linear-gradient(#fff,#fff) top left / 3px 22px no-repeat,
             linear-gradient(#fff,#fff) top right / 22px 3px no-repeat, linear-gradient(#fff,#fff) top right / 3px 22px no-repeat,
             linear-gradient(#fff,#fff) bottom left / 22px 3px no-repeat, linear-gradient(#fff,#fff) bottom left / 3px 22px no-repeat,
             linear-gradient(#fff,#fff) bottom right / 22px 3px no-repeat, linear-gradient(#fff,#fff) bottom right / 3px 22px no-repeat;
           opacity: .75; }
div[data-testid="stCameraInput"] button { display: block; margin: 10px auto 4px auto; width: auto !important; min-width: 170px;
           border-radius: 999px; padding: 8px 26px; background: linear-gradient(135deg,#0d9488,#2563eb); border: 3px solid #ffffff;
           box-shadow: 0 4px 14px rgba(13,148,136,.45); transition: transform .15s ease; }
div[data-testid="stCameraInput"] button p { color: #ffffff !important; font-weight: 700; }
div[data-testid="stCameraInput"] button:hover { transform: scale(1.05); color: #ffffff; }
div[data-testid="stCameraInput"] button:active { transform: scale(.94); }

/* ---------- Footer ---------- */
.estim-footer { text-align: center; opacity: .75; font-size: 13px; padding: 6px 0 14px 0; }
"""


def inject_global_css():
    """Inject the global stylesheet (including the building-floor keyframes)."""

    # One keyframe per building floor so each floor "appears" one after
    # another, then the whole building resets and starts again.
    floor_css = ""
    for i in range(6):
        start = 4 + i * 13
        floor_css += (
            f"@keyframes cs-floor{i} {{"
            f"0%,{start}% {{ opacity:0; transform: translateY(-28px); }} "
            f"{start + 6}%,90% {{ opacity:1; transform: translateY(0); }} "
            f"100% {{ opacity:0; transform: translateY(0); }} }} "
            f".cs-f{i} {{ animation-name: cs-floor{i}; }} "
        )

    st.markdown("<style>" + BASE_CSS + floor_css + "</style>", unsafe_allow_html=True)


def construction_scene():
    """Animated construction-site SVG: crane, rising building, excavator, truck, clouds."""

    def cloud(y, duration, delay):
        return (
            f'<g class="cs-cloud" style="animation-duration:{duration}s;animation-delay:-{delay}s">'
            f'<g fill="#ffffff" opacity=".92">'
            f'<ellipse cx="0" cy="{y}" rx="38" ry="13"/>'
            f'<ellipse cx="-22" cy="{y + 4}" rx="24" ry="10"/>'
            f'<ellipse cx="24" cy="{y + 5}" rx="26" ry="10"/>'
            f'<ellipse cx="6" cy="{y - 8}" rx="22" ry="12"/>'
            f'</g></g>'
        )

    # Distant skyline
    skyline = ""
    for x, h in [(20, 70), (50, 100), (80, 55), (330, 60), (360, 85), (560, 60),
                 (590, 90), (620, 50), (790, 80), (820, 112), (850, 62)]:
        skyline += f'<rect x="{x}" y="{250 - h}" width="26" height="{h}" fill="#7fb7e6" opacity=".5"/>'

    # Building floors (rise one by one)
    floors = ""
    for i, y in enumerate([214, 178, 142, 106, 70]):
        fill = "#e2e8f0" if i % 2 == 0 else "#cbd5e1"
        windows = "".join(
            f'<rect x="{x}" y="{y + 10}" width="24" height="16" rx="2" fill="#7dd3fc"/>'
            for x in (142, 176, 210, 244)
        )
        floors += (
            f'<g class="cs-floor cs-f{i}">'
            f'<rect x="130" y="{y}" width="150" height="36" fill="{fill}" stroke="#94a3b8" stroke-width="1"/>'
            f'{windows}</g>'
        )

    # Flag on the roof (appears last)
    flag = (
        '<g class="cs-floor cs-f5">'
        '<line x1="205" y1="70" x2="205" y2="40" stroke="#475569" stroke-width="2"/>'
        '<polygon points="205,40 232,47 205,54" fill="#ef4444"/></g>'
    )

    # Crane lattice
    lattice = ""
    for yy in range(40, 250, 30):
        lattice += (
            f'<line x1="413" y1="{yy}" x2="427" y2="{yy + 30}"/>'
            f'<line x1="427" y1="{yy}" x2="413" y2="{yy + 30}"/>'
        )

    parts = [
        '<svg class="cs-svg" viewBox="0 0 900 300" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet">',
        '<defs><linearGradient id="cs-sky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#38bdf8"/><stop offset="1" stop-color="#e0f2fe"/>'
        '</linearGradient></defs>',
        '<rect width="900" height="300" fill="url(#cs-sky)"/>',
        # Sun
        '<circle class="cs-glow" cx="800" cy="58" r="44" fill="#fef08a" opacity=".45"/>',
        '<circle cx="800" cy="58" r="26" fill="#fde047"/>',
        # Skyline + clouds
        skyline,
        cloud(52, 46, 4), cloud(95, 62, 30), cloud(34, 54, 18),
        # Ground, sidewalk, road, moving lane markings
        '<rect x="0" y="250" width="900" height="12" fill="#94a3b8"/>',
        '<rect x="0" y="262" width="900" height="38" fill="#334155"/>',
        '<line class="cs-dashline" x1="0" y1="284" x2="900" y2="284" stroke="#fde68a" stroke-width="3" stroke-dasharray="30 34"/>',
        # Dirt mound + excavator with moving arm
        '<path d="M556 250 Q588 212 622 250 Z" fill="#a16207"/>',
        '<rect x="650" y="238" width="76" height="12" rx="6" fill="#1e293b"/>',
        '<rect x="660" y="212" width="46" height="26" rx="3" fill="#f59e0b"/>',
        '<rect x="684" y="198" width="24" height="18" rx="3" fill="#fbbf24"/>',
        '<rect x="689" y="202" width="14" height="10" fill="#bae6fd"/>',
        '<g class="cs-arm">'
        '<polyline points="664,222 626,184 606,214" fill="none" stroke="#f59e0b" stroke-width="7" stroke-linejoin="round" stroke-linecap="round"/>'
        '<polygon points="598,212 614,212 618,228 596,226" fill="#475569"/></g>',
        # Building under construction + scaffold
        '<line x1="124" y1="250" x2="124" y2="64" stroke="#f59e0b" stroke-width="2"/>',
        '<line x1="286" y1="250" x2="286" y2="64" stroke="#f59e0b" stroke-width="2"/>',
        floors,
        flag,
        # Tower crane
        '<rect x="404" y="244" width="32" height="6" fill="#475569"/>',
        '<rect x="413" y="30" width="14" height="214" fill="none" stroke="#f59e0b" stroke-width="3"/>',
        f'<g stroke="#b45309" stroke-width="1.5">{lattice}</g>',
        '<rect x="250" y="26" width="300" height="8" fill="#f59e0b"/>',
        '<rect x="520" y="34" width="28" height="24" fill="#64748b"/>',
        '<polygon points="413,30 427,30 420,6" fill="#f59e0b"/>',
        '<line x1="420" y1="6" x2="258" y2="26" stroke="#475569" stroke-width="1.2"/>',
        '<line x1="420" y1="6" x2="540" y2="26" stroke="#475569" stroke-width="1.2"/>',
        '<rect x="428" y="36" width="20" height="16" rx="2" fill="#ffffff" stroke="#475569"/>',
        '<rect x="434" y="39" width="10" height="8" fill="#bae6fd"/>',
        # Moving trolley with swinging load
        '<g class="cs-trolley">'
        '<rect x="292" y="34" width="16" height="6" fill="#334155"/>'
        '<g class="cs-swing">'
        '<line x1="300" y1="40" x2="300" y2="100" stroke="#1e293b" stroke-width="1.6"/>'
        '<line x1="272" y1="104" x2="300" y2="100" stroke="#1e293b" stroke-width="1.2"/>'
        '<line x1="328" y1="104" x2="300" y2="100" stroke="#1e293b" stroke-width="1.2"/>'
        '<rect x="272" y="104" width="56" height="9" fill="#ef4444"/>'
        '<rect x="296" y="95" width="8" height="6" fill="#facc15"/>'
        '</g></g>',
        # Traffic cones
        '<polygon points="330,250 336,232 342,250" fill="#f97316"/>',
        '<polygon points="352,250 358,232 364,250" fill="#f97316"/>',
        # Dump truck driving along the road with spinning wheels
        '<g class="cs-truck">'
        '<rect x="0" y="246" width="70" height="26" rx="3" fill="#f59e0b"/>'
        '<polygon points="6,246 20,236 40,240 62,246" fill="#78716c"/>'
        '<rect x="72" y="252" width="34" height="20" rx="3" fill="#ef4444"/>'
        '<rect x="92" y="255" width="12" height="9" fill="#bae6fd"/>'
        '<rect x="0" y="272" width="106" height="6" fill="#1e293b"/>'
        '<g class="cs-wheel"><circle cx="20" cy="280" r="9" fill="#0f172a"/><line x1="20" y1="272" x2="20" y2="288" stroke="#e2e8f0" stroke-width="2"/></g>'
        '<g class="cs-wheel"><circle cx="86" cy="280" r="9" fill="#0f172a"/><line x1="86" y1="272" x2="86" y2="288" stroke="#e2e8f0" stroke-width="2"/></g>'
        '</g>',
        '</svg>'
    ]

    return "".join(parts)


def hero_html(title, subtitle, chips=None):
    """Hero banner: title + chips on top, animated construction scene below."""

    chips_html = "".join(f'<span class="cs-chip">{c}</span>' for c in (chips or []))

    return (
        '<div class="cs-hero"><div class="cs-hero-top">'
        f'<h1>🏗️ {title}</h1><p>{subtitle}</p><div>{chips_html}</div></div>'
        + construction_scene() +
        '</div>'
    )


def page_banner(icon, title, subtitle=""):
    """Gradient page header with an animated hazard-tape strip."""

    st.markdown(
        f'<div class="pg-banner"><div class="pg-icon">{icon}</div>'
        f'<div><h2>{title}</h2><p>{subtitle}</p></div></div>'
        '<div class="cs-tape"></div>',
        unsafe_allow_html=True
    )


# ============================================================
# 10A. GPS CAMERA CAPTURE FOR WORK PHOTOS
# ============================================================
# Work photos can no longer be picked from the gallery. The user
# opens the camera, the browser GPS location is read, and the photo
# is stamped with latitude / longitude / time before it is saved.

def stamp_photo(image_bytes, lat, lon, captured_at):
    """Burn the GPS coordinates and time into the bottom of the photo."""

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = img.size

    font_size = max(14, width // 40)

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", font_size)
    except Exception:
        font = ImageFont.load_default()

    text = f"GPS: {lat:.6f}, {lon:.6f}  |  {captured_at}"
    bbox = draw.textbbox((0, 0), text, font=font)
    pad = max(6, font_size // 2)

    draw.rectangle(
        [0, height - bbox[3] - 2 * pad, width, height],
        fill=(0, 0, 0, 150)
    )
    draw.text(
        (pad, height - pad - bbox[3]),
        text,
        fill=(255, 255, 255, 255),
        font=font
    )

    out = BytesIO()
    img.save(out, format="JPEG", quality=88)
    return out.getvalue()


def geo_work_capture(prefix):
    """
    Mobile-style live camera + GPS capture card.
    Captured photos wait in st.session_state[prefix + '_pending_photos']
    until the profile is saved (see commit_pending_photos).
    Session-state keys used by the profile logic are unchanged.
    """

    pending_key = f"{prefix}_pending_photos"
    ver_key = f"{prefix}_cam_ver"
    open_key = f"{prefix}_cam_open"        # UI: is the camera card open?
    auto_key = f"{prefix}_gps_auto"        # UI: auto GPS trigger already fired?

    if pending_key not in st.session_state:
        st.session_state[pending_key] = []
    if ver_key not in st.session_state:
        st.session_state[ver_key] = 0
    if open_key not in st.session_state:
        st.session_state[open_key] = False

    # ---------- UI IMPROVEMENT: section header ----------
    st.markdown(
        '<div class="wp-head"><span class="wp-ico">📸</span><div>'
        '<b>Work Photos</b><br><small>Live camera + GPS-verified location</small>'
        '</div></div>',
        unsafe_allow_html=True
    )
    st.caption(
        "Photos must be taken live and are stamped with your GPS location. "
        "Gallery uploads are not allowed for work images."
    )

    pending = st.session_state[pending_key]

    # Photos already captured but not yet saved with the profile
    if pending:
        st.write(f"**{len(pending)} photo(s) captured — they will be saved with your profile.**")
        cols = st.columns(min(4, len(pending)))
        for i, item in enumerate(pending):
            with cols[i % len(cols)]:
                st.image(item["bytes"], use_container_width=True)
                st.markdown(
                    f'<span class="gps-pill gps-ok">📍 {item["lat"]:.4f}, {item["lon"]:.4f}</span>',
                    unsafe_allow_html=True
                )
                if st.button("❌ Remove", key=f"{prefix}_rm_{item['id']}", use_container_width=True):
                    st.session_state[pending_key] = [
                        p for p in pending if p["id"] != item["id"]
                    ]
                    st.rerun()

    # ---------- UI IMPROVEMENT: action button instead of checkbox ----------
    if not st.session_state[open_key]:
        if st.button(
            "📸 Capture Live Work Photo",
            key=f"{prefix}_open_btn",
            type="primary",
            use_container_width=True
        ):
            st.session_state[open_key] = True
            st.session_state[auto_key] = False
            st.rerun()
        return

    if not GEO_AVAILABLE:
        st.error(
            "GPS component not installed. Install it with "
            "`pip install streamlit-geolocation` (in Google Colab: "
            "`!pip install streamlit-geolocation`), then stop and restart "
            "the Streamlit app."
        )
        if st.button("✖ Close camera", key=f"{prefix}_close_btn"):
            st.session_state[open_key] = False
            st.rerun()
        return

    # ---------- UI IMPROVEMENT: camera card ----------
    with st.container(border=True):

        top_left, top_mid, top_right = st.columns([5, 1, 2])

        # Status pill is filled in after the GPS result is known
        pill_slot = top_left.empty()

        with top_mid:
            # Existing GPS component (logic unchanged)
            try:
                location = streamlit_geolocation(key=f"{prefix}_geo")
            except TypeError:
                # Older versions of the package do not accept a key
                location = streamlit_geolocation()

        with top_right:
            if st.button("✖ Close", key=f"{prefix}_close_btn", use_container_width=True):
                st.session_state[open_key] = False
                st.rerun()

        lat = location.get("latitude") if isinstance(location, dict) else None
        lon = location.get("longitude") if isinstance(location, dict) else None
        accuracy = location.get("accuracy") if isinstance(location, dict) else None
        has_gps = lat is not None and lon is not None

        # ---------- UI IMPROVEMENT: live GPS status pill ----------
        if has_gps:
            acc_text = f" · ±{accuracy:.0f} m" if accuracy else ""
            pill_slot.markdown(
                f'<span class="gps-pill gps-ok">📍 GPS Verified • {lat:.5f}, {lon:.5f}{acc_text}</span>',
                unsafe_allow_html=True
            )
        else:
            pill_slot.markdown(
                '<span class="gps-pill gps-wait"><span class="gps-dot"></span>'
                '📡 Acquiring GPS signal...</span>',
                unsafe_allow_html=True
            )

            # Best-effort automatic trigger of the GPS button (once per open).
            # If the browser blocks it, the user can tap the small 📍 button.
            if not st.session_state.get(auto_key):
                st.session_state[auto_key] = True
                components.html(
                    """
                    <script>
                    (function () {
                      var tries = 0;
                      var timer = setInterval(function () {
                        tries++;
                        try {
                          var frames = window.parent.document.querySelectorAll('iframe');
                          for (var i = 0; i < frames.length; i++) {
                            var src = frames[i].getAttribute('src') || '';
                            if (src.indexOf('streamlit_geolocation') > -1) {
                              var d = frames[i].contentDocument;
                              var b = d && d.querySelector('button');
                              if (b) { b.click(); clearInterval(timer); return; }
                            }
                          }
                        } catch (e) {}
                        if (tries > 25) { clearInterval(timer); }
                      }, 400);
                    })();
                    </script>
                    """,
                    height=0
                )

            st.caption("Allow location access when your browser asks. If the status stays amber, tap the 📍 button above.")

        cam_key = f"{prefix}_cam_{st.session_state[ver_key]}"
        time_key = f"{prefix}_shot_time_{st.session_state[ver_key]}"

        # ---------- UI IMPROVEMENT: viewfinder-styled camera ----------
        shot = st.camera_input(
            "Frame the work site and tap the shutter",
            key=cam_key
        )

        if shot is not None:

            # Remember when the photo was taken (used for the stamp too)
            if time_key not in st.session_state:
                st.session_state[time_key] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            shot_time = st.session_state[time_key]

            # Hide the widget's own preview; we show a cleaner card below
            st.markdown(
                f"<style>.st-key-{cam_key} {{ display:none; }}</style>",
                unsafe_allow_html=True
            )

            # ---------- UI IMPROVEMENT: preview + retake flow ----------
            st.markdown("**Photo preview**")
            st.image(shot, use_container_width=True)

            gps_badge = (
                f'<span class="gps-pill gps-ok">📍 {lat:.5f}, {lon:.5f}</span>'
                if has_gps else
                '<span class="gps-pill gps-wait"><span class="gps-dot"></span>📡 Waiting for GPS</span>'
            )
            st.markdown(
                f'<span class="gps-pill gps-time">🕒 {shot_time}</span> {gps_badge}',
                unsafe_allow_html=True
            )

            b1, b2 = st.columns(2)

            with b1:
                if st.button(
                    "🔄 Retake Photo",
                    key=f"{prefix}_retake_{st.session_state[ver_key]}",
                    use_container_width=True
                ):
                    # New camera widget key = camera resets
                    st.session_state[ver_key] += 1
                    st.rerun()

            with b2:
                if st.button(
                    "➕ Add Photo with GPS Tag",
                    key=f"{prefix}_add_{st.session_state[ver_key]}",
                    type="primary",
                    use_container_width=True,
                    disabled=not has_gps
                ):
                    stamped = stamp_photo(shot.getvalue(), lat, lon, shot_time)

                    st.session_state[pending_key].append({
                        "id": secrets.token_hex(4),
                        "bytes": stamped,
                        "lat": float(lat),
                        "lon": float(lon),
                        "accuracy": float(accuracy) if accuracy else None,
                        "captured_at": shot_time
                    })

                    # New camera widget key = camera resets for the next photo
                    st.session_state[ver_key] += 1
                    notify("Work photo added with GPS tag", "📍")
                    st.rerun()

            if not has_gps:
                st.warning("A GPS location is required before the photo can be added.")


def commit_pending_photos(prefix):
    """Write pending camera photos to disk. Returns (paths, geo_dict)."""

    items = st.session_state.get(f"{prefix}_pending_photos", [])
    paths = []
    geo = {}

    for item in items:
        filename = (
            f"workgps_{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{item['id']}.jpg"
        )
        path = os.path.join(UPLOAD_FOLDER, filename)

        with open(path, "wb") as f:
            f.write(item["bytes"])

        paths.append(path)
        geo[path] = {
            "lat": item["lat"],
            "lon": item["lon"],
            "accuracy": item["accuracy"],
            "captured_at": item["captured_at"]
        }

    return paths, geo


# ============================================================
# 10B. AUTHENTICATION
# ============================================================

COMMON_PASSWORDS = {
    "password", "password1", "password@123", "password123", "qwerty123",
    "12345678", "123456789", "admin123", "admin@123", "welcome1",
    "welcome@123", "abc12345", "iloveyou1", "letmein123", "p@ssw0rd"
}


def validate_username(username):
    """Return a list of problems with the username (empty list = valid)."""

    u = username.strip()
    errors = []

    if not u:
        return ["Username cannot be empty."]

    if not u[0].isalpha():
        errors.append(
            "Username must start with a letter (it cannot start with a number "
            "or symbol, and cannot be only numbers)."
        )

    if len(u) < 4 or len(u) > 20:
        errors.append("Username must be between 4 and 20 characters long.")

    if re.search(r"[^A-Za-z0-9_]", u):
        errors.append(
            "Username may contain only letters, numbers and underscore (_). "
            "No spaces or other symbols."
        )

    return errors


def password_checks(password):
    """List of (rule, passed) pairs used for the live strength checklist."""

    return [
        ("At least 8 characters", len(password) >= 8),
        ("One uppercase letter (A-Z)", bool(re.search(r"[A-Z]", password))),
        ("One lowercase letter (a-z)", bool(re.search(r"[a-z]", password))),
        ("One number (0-9)", bool(re.search(r"[0-9]", password))),
        ("One special character (@ # $ % ! &)", bool(re.search(r"[^A-Za-z0-9\s]", password))),
    ]


def validate_password(password, username=""):
    """Return a list of problems with the password (empty list = strong)."""

    errors = []

    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")

    if len(password) > 64:
        errors.append("Password must be at most 64 characters long.")

    if re.search(r"\s", password):
        errors.append("Password must not contain spaces.")

    if not re.search(r"[A-Z]", password):
        errors.append("Password must contain at least one uppercase letter (A-Z).")

    if not re.search(r"[a-z]", password):
        errors.append("Password must contain at least one lowercase letter (a-z).")

    if not re.search(r"[0-9]", password):
        errors.append("Password must contain at least one number (0-9).")

    if not re.search(r"[^A-Za-z0-9\s]", password):
        errors.append("Password must contain at least one special character (e.g. @ # $ % ! &).")

    if username and username.strip().lower() in password.lower():
        errors.append("Password must not contain your username.")

    if password.lower() in COMMON_PASSWORDS:
        errors.append("This password is too common. Choose a less predictable one.")

    return errors


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()
    return pwd_hash, salt


def create_user(username, password, is_admin=False):

    username = username.strip()

    con = db()

    # Case-insensitive duplicate check ("Raj" and "raj" are the same user)
    existing = con.execute(
        "SELECT id FROM users WHERE LOWER(username)=LOWER(?)",
        (username,)
    ).fetchone()

    if existing:
        con.close()
        return False, "That username is already taken."

    pwd_hash, salt = hash_password(password)

    con.execute(
        """
        INSERT INTO users(username, password_hash, salt, is_admin, created_at)
        VALUES(?,?,?,?,?)
        """,
        (
            username,
            pwd_hash,
            salt,
            int(is_admin),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        )
    )

    con.commit()
    con.close()

    return True, "Account created successfully."


def verify_user(username, password):

    con = db()

    row = con.execute(
        "SELECT id, username, password_hash, salt, is_admin FROM users WHERE LOWER(username)=LOWER(?)",
        (username.strip(),)
    ).fetchone()

    con.close()

    if not row:
        return None

    user_id, real_username, stored_hash, salt, is_admin = row

    check_hash, _ = hash_password(password, salt)

    if check_hash == stored_hash:
        return {
            "id": user_id,
            "username": real_username,
            "is_admin": bool(is_admin)
        }

    return None


def auth_page():

    # Animated construction hero (crane, rising building, excavator, truck)
    st.markdown(
        hero_html(
            "ESTIM AI",
            "AI-Based Construction Decision-Support System",
            ["🤖 Machine Learning", "🏠 Building", "🛣️ Road",
             "💰 Cost Estimation", "🤝 BuildConnect", "🏛️ Tenders"]
        ),
        unsafe_allow_html=True
    )

    _, center, _ = st.columns([1, 1.7, 1])

    with center:

        tab_login, tab_signup = st.tabs(["🔑 Login", "🆕 Sign Up"])

        # ----------------------------------------------------
        # LOGIN
        # ----------------------------------------------------
        with tab_login:

            st.markdown("#### 👷 Welcome back")
            st.caption("Log in to continue to your estimates, projects and BuildConnect.")

            with st.form("login_form"):

                username = st.text_input("Username")
                password = st.text_input("Password", type="password")

                submitted = st.form_submit_button(
                    "Login", use_container_width=True
                )

            if submitted:

                with st.spinner("Signing you in..."):
                    user = verify_user(username, password)

                if user:
                    st.session_state["user"] = user
                    set_flash(f"👋 Welcome back, {user['username']}!")
                    st.rerun()
                else:
                    st.error("Invalid username or password.")

        # ----------------------------------------------------
        # SIGN UP (live username check + password strength meter)
        # ----------------------------------------------------
        with tab_signup:

            st.markdown("#### 🧱 Create your account")

            success_msg = st.session_state.pop("signup_success", None)
            if success_msg:
                st.success(success_msg + " Please log in from the Login tab.")

            sv = st.session_state.get("signup_ver", 0)

            new_username = st.text_input(
                "Choose a Username",
                placeholder="e.g. site_engineer1",
                key=f"su_user_{sv}"
            )

            if new_username:
                user_errors = validate_username(new_username)
                if user_errors:
                    for err in user_errors:
                        st.caption(f"❌ {err}")
                else:
                    st.caption("✅ Username looks good.")
            else:
                st.caption("4–20 characters, starts with a letter, only letters, numbers and _.")

            new_password = st.text_input(
                "Choose a Password",
                type="password",
                key=f"su_pass_{sv}"
            )

            if new_password:
                checks = password_checks(new_password)
                score = sum(1 for _, ok in checks if ok)
                labels = {0: "Very weak", 1: "Very weak", 2: "Weak", 3: "Fair", 4: "Good", 5: "Strong"}

                st.progress(score / 5)
                st.caption(f"Password strength: **{labels[score]}**")

                for rule, ok in checks:
                    st.caption(("✅ " if ok else "⬜ ") + rule)

                if re.search(r"\s", new_password):
                    st.caption("❌ Password must not contain spaces.")
            else:
                st.caption("Use 8+ characters with uppercase, lowercase, a number and a special character.")

            confirm_password = st.text_input(
                "Confirm Password",
                type="password",
                key=f"su_conf_{sv}"
            )

            if st.button("Create Account", use_container_width=True, key=f"su_btn_{sv}"):

                username_errors = validate_username(new_username)
                password_errors = validate_password(new_password, new_username)

                if not new_username.strip() or not new_password:
                    st.error("Please fill in all fields.")
                elif username_errors:
                    for err in username_errors:
                        st.error(err)
                elif password_errors:
                    for err in password_errors:
                        st.error(err)
                elif new_password != confirm_password:
                    st.error("Passwords do not match.")
                else:
                    is_admin = new_username.strip().lower() == "admin"
                    with st.spinner("Creating your account..."):
                        ok, msg = create_user(new_username, new_password, is_admin)
                    if ok:
                        # New widget keys = the sign-up form clears itself
                        st.session_state["signup_ver"] = sv + 1
                        st.session_state["signup_success"] = msg
                        st.rerun()
                    else:
                        st.error(msg)

    st.markdown(
        '<div class="estim-footer">ESTIM AI | AI-Based Construction Decision-Support System | RSM Polytechnic</div>',
        unsafe_allow_html=True
    )

    st.stop()


def send_message(sender_user_id, receiver_user_id, text):

    con = db()

    con.execute(
        """
        INSERT INTO messages(sender_id, receiver_id, message, created_at)
        VALUES(?,?,?,?)
        """,
        (
            int(sender_user_id),
            int(receiver_user_id),
            text,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        )
    )

    con.commit()
    con.close()


def get_conversation(user_a, user_b):

    con = db()

    df = pd.read_sql_query(
        """
        SELECT * FROM messages
        WHERE (sender_id=? AND receiver_id=?) OR (sender_id=? AND receiver_id=?)
        ORDER BY id ASC
        """,
        con,
        params=[int(user_a), int(user_b), int(user_b), int(user_a)]
    )

    con.close()

    return df


# ============================================================
# 10C. BUILDING PREDICTION
# ============================================================

def predict_building(values):

    df = pd.DataFrame([values])
    df = pd.get_dummies(df, dtype=int)
    df = df.reindex(columns=building_cols, fill_value=0)

    model = building_rf

    prediction = model.predict(df)[0]
    prediction = np.where(np.abs(prediction) < 1e-10, 0, prediction)
    prediction = np.maximum(prediction, 0)

    return dict(
        zip(
            [
                "Cement", "Sand", "Aggregate", "Steel", "Bricks",
                "Paint", "Material Cost", "Labour Cost",
                "Total Construction Cost"
            ],
            map(float, prediction)
        )
    )


# ============================================================
# 11. ROAD PREDICTION
# ============================================================

def predict_road(values):

    df = pd.DataFrame([values])

    df = pd.get_dummies(
        df,
        columns=["Road_Type", "Soil_Type", "Construction_Quality"],
        dtype=int
    )

    df = df.reindex(columns=road_cols, fill_value=0)

    model = road_rf

    scaled_prediction = model.predict(df)
    prediction = road_scaler.inverse_transform(scaled_prediction)[0]

    prediction = np.where(np.abs(prediction) < 1e-10, 0, prediction)
    prediction = np.maximum(prediction, 0)

    return dict(
        zip(
            [
                "Aggregate", "Sand", "Cement", "Bitumen", "Steel",
                "Material Cost", "Labour Cost", "Total Construction Cost"
            ],
            map(float, prediction)
        )
    )


# ============================================================
# 12. PDF REPORT GENERATION
# ============================================================

def create_pdf(project_type, project_name, inputs, results, selected_model="Random Forest"):

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "TitleStyle", parent=styles["Title"], fontSize=19,
        alignment=TA_CENTER, textColor=colors.HexColor("#11233E"), spaceAfter=8
    )

    subtitle_style = ParagraphStyle(
        "SubtitleStyle", parent=styles["Normal"], fontSize=10,
        alignment=TA_CENTER, textColor=colors.HexColor("#64748B"), spaceAfter=12
    )

    heading_style = ParagraphStyle(
        "HeadingStyle", parent=styles["Heading2"], fontSize=13,
        textColor=colors.HexColor("#2563EB"), spaceBefore=8, spaceAfter=8
    )

    normal_style = ParagraphStyle(
        "NormalStyle", parent=styles["Normal"], fontSize=9, leading=13
    )

    story = [
        Paragraph("ESTIM AI - AI-Based Construction Decision-Support System", title_style),
        Paragraph(f"{escape(str(project_name))} | {project_type} Construction", subtitle_style),
        Paragraph("AI-Based Material Requirement and Cost Estimation", subtitle_style),
        Paragraph("Project Parameters", heading_style)
    ]

    def make_table(data, header_color):

        table = Table(data, colWidths=[230, 270])

        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_color)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D9E2ED")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F8FC")]),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6)
        ]))

        return table

    story.append(
        make_table(
            [["Parameter", "Value"]] + [[str(k), str(v)] for k, v in inputs.items()],
            "#11233E"
        )
    )

    story += [Spacer(1, 18), Paragraph("Estimation Results", heading_style)]

    story.append(
        make_table(
            [["Item", "Estimated Value"]] + [[str(k), str(v)] for k, v in results.items()],
            "#0D9488"
        )
    )

    story += [
        Spacer(1, 20),
        Paragraph(f"Selected Model: {escape(str(selected_model))}", normal_style),
        Spacer(1, 8),
        Paragraph("Generated using a trained Machine Learning model.", normal_style),
        Spacer(1, 8),
        Paragraph(
            "Presented by: Madhura Dhatrak | "
            "Diploma in Artificial Intelligence & Machine Learning | "
            "RSM Polytechnic",
            normal_style
        )
    ]

    doc.build(story)
    buffer.seek(0)

    return buffer.getvalue()


# ============================================================
# 12B. UNITS + COMPARISON PDF (used by What-If and Project History)
# ============================================================

QUANTITY_UNITS = {
    "Building": {"Cement": "bags", "Sand": "m³", "Aggregate": "m³",
                 "Steel": "kg", "Bricks": "units", "Paint": "litres"},
    "Road": {"Aggregate": "m³", "Sand": "m³", "Cement": "tonnes",
             "Bitumen": "tonnes", "Steel": "tonnes"}
}

COST_KEYS = ["Material Cost", "Labour Cost", "Total Construction Cost"]


def create_comparison_pdf(project_type, old_view, new_view, original, changed):
    """PDF with inputs side by side, then quantities + cost differences."""

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "CmpTitle", parent=styles["Title"], fontSize=19,
        alignment=TA_CENTER, textColor=colors.HexColor("#11233E"), spaceAfter=8
    )
    subtitle_style = ParagraphStyle(
        "CmpSub", parent=styles["Normal"], fontSize=10,
        alignment=TA_CENTER, textColor=colors.HexColor("#64748B"), spaceAfter=12
    )
    heading_style = ParagraphStyle(
        "CmpHead", parent=styles["Heading2"], fontSize=13,
        textColor=colors.HexColor("#2563EB"), spaceBefore=8, spaceAfter=8
    )
    normal_style = ParagraphStyle(
        "CmpNormal", parent=styles["Normal"], fontSize=9, leading=13
    )

    def table(data, widths, header_color, highlight_rows=()):
        t = Table(data, colWidths=widths, repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_color)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D9E2ED")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F8FC")]),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6)
        ]
        for r in highlight_rows:
            style.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#FEF3C7")))
        t.setStyle(TableStyle(style))
        return t

    units = QUANTITY_UNITS[project_type]

    story = [
        Paragraph("ESTIM AI - What-If Comparison Report", title_style),
        Paragraph(f"{project_type} Construction | Original vs Changed Scenario", subtitle_style),
        Paragraph(f"Generated on {datetime.now().strftime('%Y-%m-%d %H:%M')}", subtitle_style),
        Paragraph("1. Project Parameters (changed values are highlighted)", heading_style)
    ]

    # ---- Inputs side by side ----
    input_rows = [["Parameter", "Original", "Changed"]]
    highlight = []
    for key in old_view.keys():
        o, n = str(old_view[key]), str(new_view.get(key, ""))
        input_rows.append([key, o, n])
        if o != n:
            highlight.append(len(input_rows) - 1)
    story.append(table(input_rows, [170, 165, 165], "#11233E", highlight))

    # ---- Quantities ----
    story += [Spacer(1, 16), Paragraph("2. Material Quantities", heading_style)]
    qty_rows = [["Material", "Original", "Changed", "Difference"]]
    for name, unit in units.items():
        o, n = original[name], changed[name]
        qty_rows.append([f"{name} ({unit})", f"{o:,.2f}", f"{n:,.2f}", f"{n - o:+,.2f}"])
    story.append(table(qty_rows, [150, 115, 115, 120], "#0D9488"))

    # ---- Costs ----
    story += [Spacer(1, 16), Paragraph("3. Cost Comparison", heading_style)]
    cost_rows = [["Cost Item", "Original", "Changed", "Difference"]]
    for name in COST_KEYS:
        o, n = original[name], changed[name]
        cost_rows.append([name, f"Rs. {o:,.2f}", f"Rs. {n:,.2f}", f"{'+' if n - o >= 0 else '-'}Rs. {abs(n - o):,.2f}"])
    story.append(table(cost_rows, [150, 115, 115, 120], "#2563EB"))

    # ---- Summary ----
    diff = changed["Total Construction Cost"] - original["Total Construction Cost"]
    if diff > 0:
        summary = f"Estimated total cost increases by Rs. {diff:,.2f}."
    elif diff < 0:
        summary = f"Estimated total cost decreases by Rs. {abs(diff):,.2f}."
    else:
        summary = "There is no change in the estimated total cost."

    story += [
        Spacer(1, 16),
        Paragraph("Summary", heading_style),
        Paragraph(summary, normal_style),
        Spacer(1, 14),
        Paragraph("Generated using trained Machine Learning models (Random Forest).", normal_style),
        Spacer(1, 8),
        Paragraph(
            "Presented by: Madhura Dhatrak | "
            "Diploma in Artificial Intelligence & Machine Learning | "
            "RSM Polytechnic",
            normal_style
        )
    ]

    doc.build(story)
    buffer.seek(0)

    return buffer.getvalue()


# ============================================================
# 13. BUILDING INPUT FORM
# ============================================================

def building_inputs(prefix):

    c1, c2, c3 = st.columns(3)

    with c1:
        area_type = st.selectbox("Area Type", ["Urban", "Semi-Urban", "Rural"], key=prefix + "_area_type")
        built_up_area = st.number_input("Built-Up Area (sq.ft)", min_value=100.0, value=2000.0, step=100.0, key=prefix + "_area")
        floors = st.number_input("Number of Floors", min_value=1, max_value=10, value=2, step=1, key=prefix + "_floors")

    with c2:
        wall = st.selectbox("Wall Thickness (inches)", [6, 9, 12], key=prefix + "_wall")
        roof = st.selectbox("Roof Type", ["RCC Flat Roof", "Sloped RCC Roof", "Metal Sheet Roof"], key=prefix + "_roof")
        soil = st.selectbox("Soil Type", ["Good", "Medium", "Weak"], key=prefix + "_soil")

    with c3:
        paint = st.selectbox("Paint Type", ["Distemper", "Acrylic Emulsion", "Premium Emulsion"], key=prefix + "_paint")
        flooring = st.selectbox("Flooring", ["Ceramic Tiles", "Vitrified Tiles", "Granite"], key=prefix + "_flooring")
        quality = st.selectbox("Construction Quality", ["Economy", "Standard", "Premium"], key=prefix + "_quality")

    return {
        "Area_Type": area_type,
        "Built_Up_Area_sqft": built_up_area,
        "Floors": floors,
        "Wall_Thickness_inches": wall,
        "Roof_Type": roof,
        "Soil_Type": soil,
        "Paint_Type": paint,
        "Flooring": flooring,
        "Construction_Quality": quality
    }


# ============================================================
# 14. ROAD INPUT FORM
# ============================================================

def road_inputs(prefix):

    c1, c2, c3 = st.columns(3)

    with c1:
        road_type = st.selectbox("Road Type", ["Asphalt", "Concrete"], key=prefix + "_type")
        road_length = st.number_input("Road Length (km)", min_value=0.1, value=5.0, step=0.1, key=prefix + "_length")
        road_width = st.number_input("Road Width (m)", min_value=1.0, value=7.5, step=0.1, key=prefix + "_width")

    with c2:
        road_thickness = st.number_input("Road Thickness (m)", min_value=0.01, value=0.20, step=0.01, key=prefix + "_thickness")
        lanes = st.number_input("Number of Lanes", min_value=1, max_value=8, value=2, step=1, key=prefix + "_lanes")

    with c3:
        soil = st.selectbox("Soil Type", ["Weak", "Medium", "Strong"], key=prefix + "_soil")
        quality = st.selectbox("Construction Quality", ["Standard", "Premium"], key=prefix + "_quality")

    return {
        "Road_Type": road_type,
        "Road_Length_km": road_length,
        "Road_Width_m": road_width,
        "Road_Thickness_m": road_thickness,
        "Number_of_Lanes": lanes,
        "Soil_Type": soil,
        "Construction_Quality": quality
    }


# ============================================================
# 15. INPUT DISPLAY FUNCTIONS
# ============================================================

def building_input_view(v):
    return {
        "Area Type": v["Area_Type"],
        "Built-Up Area": f'{v["Built_Up_Area_sqft"]:,.0f} sq.ft',
        "Number of Floors": v["Floors"],
        "Wall Thickness": f'{v["Wall_Thickness_inches"]} inches',
        "Roof Type": v["Roof_Type"],
        "Soil Type": v["Soil_Type"],
        "Paint Type": v["Paint_Type"],
        "Flooring": v["Flooring"],
        "Construction Quality": v["Construction_Quality"]
    }


def road_input_view(v):
    return {
        "Road Type": v["Road_Type"],
        "Road Length": f'{v["Road_Length_km"]:,.2f} km',
        "Road Width": f'{v["Road_Width_m"]:,.2f} m',
        "Road Thickness": f'{v["Road_Thickness_m"]:,.2f} m',
        "Number of Lanes": v["Number_of_Lanes"],
        "Soil Type": v["Soil_Type"],
        "Construction Quality": v["Construction_Quality"]
    }


# ============================================================
# 16. RESULT DISPLAY FUNCTIONS
# ============================================================

def building_result_view(r):
    return {
        "Cement Required": f'{r["Cement"]:,.2f} bags',
        "Sand Required": f'{r["Sand"]:,.2f} m³',
        "Aggregate Required": f'{r["Aggregate"]:,.2f} m³',
        "Steel Required": f'{r["Steel"]:,.2f} kg',
        "Bricks Required": f'{r["Bricks"]:,.2f} units',
        "Paint Required": f'{r["Paint"]:,.2f} litres',
        "Material Cost": f'₹{r["Material Cost"]:,.2f}',
        "Labour Cost": f'₹{r["Labour Cost"]:,.2f}',
        "Total Construction Cost": f'₹{r["Total Construction Cost"]:,.2f}'
    }


def road_result_view(r):
    return {
        "Aggregate Required": f'{r["Aggregate"]:,.2f} m³',
        "Sand Required": f'{r["Sand"]:,.2f} m³',
        "Cement Required": f'{r["Cement"]:,.2f} tonnes',
        "Bitumen Required": f'{r["Bitumen"]:,.2f} tonnes',
        "Steel Required": f'{r["Steel"]:,.2f} tonnes',
        "Material Cost": f'₹{r["Material Cost"]:,.2f}',
        "Labour Cost": f'₹{r["Labour Cost"]:,.2f}',
        "Total Construction Cost": f'₹{r["Total Construction Cost"]:,.2f}'
    }


# ============================================================
# 17. SAVE PROJECT
# ============================================================

def save_project(name, project_type, inputs, results):

    con = db()

    con.execute(
        """
        INSERT INTO projects(project_name, project_type, created_at, inputs_json, results_json)
        VALUES(?,?,?,?,?)
        """,
        (
            name, project_type,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            json.dumps(inputs), json.dumps(results)
        )
    )

    con.commit()
    con.close()


# ============================================================
# 18. SHOW BUILDING RESULTS
# ============================================================

def show_building_results(r):

    c1, c2, c3 = st.columns(3)

    with c1:
        st.metric("🧱 Cement", f'{r["Cement"]:,.2f} bags')
        st.metric("🏖️ Sand", f'{r["Sand"]:,.2f} m³')
        st.metric("🪨 Aggregate", f'{r["Aggregate"]:,.2f} m³')

    with c2:
        st.metric("🔩 Steel", f'{r["Steel"]:,.2f} kg')
        st.metric("🧱 Bricks", f'{r["Bricks"]:,.2f} units')
        st.metric("🎨 Paint", f'{r["Paint"]:,.2f} litres')

    with c3:
        st.metric("Material Cost", f'₹{r["Material Cost"]:,.2f}')
        st.metric("Labour Cost", f'₹{r["Labour Cost"]:,.2f}')
        st.metric("Total Cost", f'₹{r["Total Construction Cost"]:,.2f}')


# ============================================================
# 19. SHOW ROAD RESULTS
# ============================================================

def show_road_results(r):

    c1, c2 = st.columns(2)

    with c1:
        st.metric("🪨 Aggregate", f'{r["Aggregate"]:,.2f} m³')
        st.metric("🏖️ Sand", f'{r["Sand"]:,.2f} m³')
        st.metric("🧱 Cement", f'{r["Cement"]:,.2f} tonnes')
        st.metric("🛢️ Bitumen", f'{r["Bitumen"]:,.2f} tonnes')

    with c2:
        st.metric("🔩 Steel", f'{r["Steel"]:,.2f} tonnes')
        st.metric("Material Cost", f'₹{r["Material Cost"]:,.2f}')
        st.metric("Labour Cost", f'₹{r["Labour Cost"]:,.2f}')
        st.metric("Total Cost", f'₹{r["Total Construction Cost"]:,.2f}')


# ============================================================
# 20. HOME PAGE (interactive)
# ============================================================

def get_tender_count():
    con = db()
    count = con.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]
    con.close()
    return count


def go_to(page_name):
    # The sidebar radio is created with key="nav_radio", so Streamlit reads
    # its selection from st.session_state["nav_radio"] on every rerun.
    # Setting that key directly (before the widget is recreated) is what
    # actually moves the selection — a separate "nav_page" variable would
    # be ignored once the widget's own session-state key exists.
    # Used as an on_click callback: callbacks run BEFORE the sidebar radio
    # is created on the next run, so changing its key here is allowed, and
    # Streamlit reruns automatically afterwards (no st.rerun() needed).
    st.session_state["nav_radio"] = page_name


def home_page(current_user):

    # Animated construction hero
    st.markdown(
        hero_html(
            "ESTIM AI",
            "AI-Based Construction Decision-Support System",
            ["🤖 Machine Learning", "🏠 Building", "🛣️ Road",
             "📊 Prediction", "💰 Cost Estimation"]
        ),
        unsafe_allow_html=True
    )

    st.write(f"Welcome back, **{current_user['username']}**! Smarter Estimates. Better Planning. Faster Construction.")

    con = db()
    project_count = con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    professional_count = con.execute("SELECT COUNT(*) FROM professionals").fetchone()[0]
    work_count = con.execute("SELECT COUNT(*) FROM work_posts").fetchone()[0]
    my_messages = con.execute(
        "SELECT COUNT(*) FROM messages WHERE sender_id=? OR receiver_id=?",
        (current_user["id"], current_user["id"])
    ).fetchone()[0]
    recent_projects = pd.read_sql_query(
        "SELECT project_name, project_type, created_at FROM projects ORDER BY id DESC LIMIT 5",
        con
    )
    con.close()

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        st.metric("🏠 Building R²", f"{BUILDING_RF_R2:.4f}")
    with c2:
        st.metric("🛣️ Road R²", f"{ROAD_RF_R2:.4f}")
    with c3:
        st.metric("📁 Saved Projects", project_count)
    with c4:
        st.metric("🤝 Professionals", professional_count)

    st.divider()

    st.subheader("🔄 ESTIM AI Workflow")

    st.info(
        "User Input → Data Preprocessing → "
        "Trained ML Model → Prediction → "
        "Material Quantities + Cost → "
        "Result Display → PDF Report"
    )

    st.divider()

    st.subheader("🌐 Platform Activity")

    c1, c2, c3 = st.columns(3)

    with c1:
        st.metric("💼 Work Opportunities", work_count)
    with c2:
        st.metric("💬 Your Messages", my_messages)
    with c3:
        st.metric("🏛️ Tender Records", get_tender_count())

    st.divider()

    st.subheader("⚡ Main Features — jump right in")

    f1, f2, f3, f4 = st.columns(4)

    with f1:
        with st.container(border=True):
            st.markdown("### 📐 Estimation\nPredict construction materials and cost.")
            st.button(
                "Open Estimation", key="nav_est", use_container_width=True,
                on_click=go_to, args=("📐 Estimation",)
            )

    with f2:
        with st.container(border=True):
            st.markdown("### 🔄 What-If\nChange parameters and compare estimates.")
            st.button(
                "Open What-If", key="nav_whatif", use_container_width=True,
                on_click=go_to, args=("🔄 What-If Analysis",)
            )

    with f3:
        with st.container(border=True):
            st.markdown("### 🤝 BuildConnect\nFind construction professionals and opportunities.")
            st.button(
                "Open BuildConnect", key="nav_bc", use_container_width=True,
                on_click=go_to, args=("🤝 BuildConnect",)
            )

    with f4:
        with st.container(border=True):
            st.markdown("### 🏛️ Tenders\nAccess official government tender portals.")
            st.button(
                "Open Tenders", key="nav_tenders", use_container_width=True,
                on_click=go_to, args=("🏛️ Tenders",)
            )

    if not recent_projects.empty:
        st.divider()
        st.subheader("🕓 Recently Saved Projects")
        st.dataframe(recent_projects, use_container_width=True, hide_index=True)


# ============================================================
# 12C. SMART ESTIMATOR HELPERS (rate index adjustment + feature importance)
# ============================================================

BUILDING_INPUT_NAMES = [
    "Area_Type", "Built_Up_Area_sqft", "Floors", "Wall_Thickness_inches",
    "Roof_Type", "Soil_Type", "Paint_Type", "Flooring", "Construction_Quality"
]

ROAD_INPUT_NAMES = [
    "Road_Type", "Road_Length_km", "Road_Width_m", "Road_Thickness_m",
    "Number_of_Lanes", "Soil_Type", "Construction_Quality"
]


def rate_adjustment_controls(key):
    """Slider that applies a price-index / inflation adjustment to the predicted costs."""

    st.markdown("### 📈 Rate Index Adjustment (DSR / SSR)")
    st.caption(
        "The AI model is trained on base-year rates. Use this slider to apply the price index "
        "or inflation adjustment that applies to your estimate (for example, the current "
        "Maharashtra PWD SSR / CPWD DSR cost index compared with the base year). "
        "Material, labour and total cost are multiplied by the factor; quantities do not change."
    )

    return st.slider(
        "Rate index adjustment (%)",
        min_value=-20.0, max_value=50.0, value=0.0, step=0.5,
        key=key + "_rate_adj",
        help="0% = base model rates. +8% means all costs are 8% higher than base."
    )


def apply_rate_adjustment(results, pct):
    """Return a copy of the results with the three cost values scaled by the index."""

    if not pct:
        return dict(results)

    factor = 1 + pct / 100
    adjusted = dict(results)

    for key in ["Material Cost", "Labour Cost", "Total Construction Cost"]:
        adjusted[key] = adjusted[key] * factor

    return adjusted


def with_adjustment_note(input_view, pct):
    """Add the rate adjustment to the inputs shown in the PDF (only when used)."""

    view = dict(input_view)
    if pct:
        view["Rate Index Adjustment"] = f"{pct:+.1f}%"
    return view


def importance_table(model, columns, input_names):
    """Random Forest feature importance, with the 0/1 encoded columns added back
    together so each ORIGINAL input (e.g. Soil_Type) gets one score."""

    totals = {}

    for column, value in zip(columns, model.feature_importances_):
        base = next(
            (name for name in input_names if column == name or column.startswith(name + "_")),
            column
        )
        totals[base] = totals.get(base, 0.0) + float(value)

    table = pd.DataFrame({
        "Input": [name.replace("_", " ") for name in totals.keys()],
        "Importance (%)": [round(v * 100, 2) for v in totals.values()]
    })

    return table.sort_values("Importance (%)", ascending=False).reset_index(drop=True)


def show_importance_chart(model, columns, input_names):
    """Bar chart of which inputs influence the model most."""

    table = importance_table(model, columns, input_names)

    try:
        import altair as alt

        chart = (
            alt.Chart(table)
            .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
            .encode(
                x=alt.X("Importance (%):Q"),
                y=alt.Y("Input:N", sort="-x", title=None),
                tooltip=["Input", "Importance (%)"]
            )
        )
        st.altair_chart(chart, use_container_width=True)

    except ImportError:
        st.bar_chart(table.set_index("Input"))

    top = table.iloc[0]
    st.caption(
        f"The model relies most on **{top['Input']}** ({top['Importance (%)']:.1f}% of its "
        "decisions). Importance comes from `model.feature_importances_` of the trained Random Forest."
    )


# ============================================================
# 21. ESTIMATION PAGE
# ============================================================

def estimation():

    page_banner("📐", "Construction Estimation", "Enter project parameters to generate an AI-based construction estimate")

    project_type = st.radio("Select Construction Type", ["Building", "Road"], horizontal=True)

    project_name = st.text_input("Project Name", "My Construction Project")

    if project_type == "Building":

        st.subheader("🏠 Building Construction")

        values = building_inputs("estimate_building")

        st.markdown("### 🤖 AI Model")
        building_selected = "Random Forest"
        st.info(f"Prediction model: **{building_selected} Regressor** · R² score on test data: **{BUILDING_RF_R2:.4f}**")

        rate_pct = rate_adjustment_controls("estimate_building")

        if st.button("🔮 Predict Building Estimate", use_container_width=True):

            with st.spinner("Running the AI model..."):
                base_results = predict_building(values)
                results = apply_rate_adjustment(base_results, rate_pct)
                save_project(project_name, "Building", values, results)

            notify("Estimate saved to Project History", "🏗️")
            st.success("Estimate generated and saved successfully!")
            st.subheader("🤖 Selected Model")
            st.success(f"{building_selected} selected for Building estimation.")

            if rate_pct:
                st.info(
                    f"Rate index adjustment **{rate_pct:+.1f}%** applied. "
                    f"Base AI total: ₹{base_results['Total Construction Cost']:,.0f} → "
                    f"Adjusted total: ₹{results['Total Construction Cost']:,.0f}"
                )

            show_building_results(results)

            st.markdown("### 🔍 Why this cost? Feature importance")
            show_importance_chart(building_rf, building_cols, BUILDING_INPUT_NAMES)

            pdf_data = create_pdf(
                "Building", project_name,
                with_adjustment_note(building_input_view(values), rate_pct), building_result_view(results),
                building_selected
            )

            st.download_button(
                "📄 Download Building PDF", pdf_data,
                f"{project_name}_Building.pdf", "application/pdf",
                use_container_width=True
            )

    else:

        st.subheader("🛣️ Road Construction")

        values = road_inputs("estimate_road")

        st.markdown("### 🤖 AI Model")
        road_selected = "Random Forest"
        st.info(f"Prediction model: **{road_selected} Regressor** · R² score on test data: **{ROAD_RF_R2:.4f}**")

        rate_pct = rate_adjustment_controls("estimate_road")

        if st.button("🔮 Predict Road Estimate", use_container_width=True):

            with st.spinner("Running the AI model..."):
                base_results = predict_road(values)
                results = apply_rate_adjustment(base_results, rate_pct)
                save_project(project_name, "Road", values, results)

            notify("Estimate saved to Project History", "🛣️")
            st.success("Estimate generated and saved successfully!")
            st.subheader("🤖 Selected Model")
            st.success(f"{road_selected} selected for Road estimation.")

            if rate_pct:
                st.info(
                    f"Rate index adjustment **{rate_pct:+.1f}%** applied. "
                    f"Base AI total: ₹{base_results['Total Construction Cost']:,.0f} → "
                    f"Adjusted total: ₹{results['Total Construction Cost']:,.0f}"
                )

            show_road_results(results)

            st.markdown("### 🔍 Why this cost? Feature importance")
            show_importance_chart(road_rf, road_cols, ROAD_INPUT_NAMES)

            pdf_data = create_pdf(
                "Road", project_name,
                with_adjustment_note(road_input_view(values), rate_pct), road_result_view(results),
                road_selected
            )

            st.download_button(
                "📄 Download Road PDF", pdf_data,
                f"{project_name}_Road.pdf", "application/pdf",
                use_container_width=True
            )


# ============================================================
# 22. WHAT-IF ANALYSIS
# ============================================================

def what_if():

    page_banner("🔄", "What-If Analysis", "Change parameters and compare the new ML estimate with the original")

    project_type = st.radio("Construction Type", ["Building", "Road"], horizontal=True, key="what_if_type")

    st.markdown("### Original Parameters")
    if project_type == "Building":
        old_values = building_inputs("old_building")
    else:
        old_values = road_inputs("old_road")

    st.markdown("### Changed Parameters")
    if project_type == "Building":
        new_values = building_inputs("new_building")
    else:
        new_values = road_inputs("new_road")

    if st.button("🔄 Compare Original vs Changed", use_container_width=True):

        with st.spinner("Comparing estimates..."):
            if project_type == "Building":
                original = predict_building(old_values)
                changed = predict_building(new_values)
                old_view = building_input_view(old_values)
                new_view = building_input_view(new_values)
            else:
                original = predict_road(old_values)
                changed = predict_road(new_values)
                old_view = road_input_view(old_values)
                new_view = road_input_view(new_values)

        # Stored so the result (and the PDF button) stay visible after a download click
        st.session_state["whatif_cmp"] = {
            "type": project_type,
            "original": original, "changed": changed,
            "old_view": old_view, "new_view": new_view
        }

    cmp = st.session_state.get("whatif_cmp")

    if cmp and cmp["type"] == project_type:

        original, changed = cmp["original"], cmp["changed"]

        rows = []
        for item in original.keys():
            rows.append({
                "Item": item,
                "Original": original[item],
                "Changed": changed[item],
                "Difference": changed[item] - original[item]
            })

        result_df = pd.DataFrame(rows)

        st.subheader("📊 Comparison")

        st.dataframe(
            result_df.style.format(
                {"Original": "{:,.2f}", "Changed": "{:,.2f}", "Difference": "{:,.2f}"}
            ),
            use_container_width=True,
            hide_index=True
        )

        difference = changed["Total Construction Cost"] - original["Total Construction Cost"]

        if difference > 0:
            st.warning(f"Estimated total cost increases by ₹{difference:,.2f}.")
        elif difference < 0:
            st.info(f"Estimated total cost decreases by ₹{abs(difference):,.2f}.")
        else:
            st.info("No change in estimated total cost.")

        # ---------- NEW: downloadable comparison PDF ----------
        comparison_pdf = create_comparison_pdf(
            cmp["type"], cmp["old_view"], cmp["new_view"], original, changed
        )

        st.download_button(
            "📄 Download Comparison PDF", comparison_pdf,
            f"WhatIf_Comparison_{cmp['type']}.pdf", "application/pdf",
            use_container_width=True
        )


# ============================================================
# 23. PROJECT HISTORY
# ============================================================

def history():

    page_banner("📁", "Project History", "Search, review, download and manage your saved estimates")

    search = st.text_input("🔎 Search by project name")
    project_type = st.selectbox("Filter by Type", ["All", "Building", "Road"])

    con = db()
    query = "SELECT * FROM projects WHERE project_name LIKE ?"
    params = [f"%{search}%"]

    if project_type != "All":
        query += " AND project_type = ?"
        params.append(project_type)

    query += " ORDER BY id DESC"

    df = pd.read_sql_query(query, con, params=params)
    con.close()

    if df.empty:
        st.info("No saved projects found.")
        return

    def project_views(r):
        """Parse one saved project into raw + display dictionaries."""
        inp = json.loads(r.inputs_json)
        res = json.loads(r.results_json)
        if r.project_type == "Building":
            return inp, res, building_input_view(inp), building_result_view(res)
        return inp, res, road_input_view(inp), road_result_view(res)

    # ---------- NEW: project list with a Download PDF button beside each name ----------
    st.markdown("#### 📋 Saved Projects")

    head = st.columns([0.7, 3, 1.3, 2.2, 1.8])
    for col, label in zip(head, ["**ID**", "**Project Name**", "**Type**", "**Created At**", "**PDF**"]):
        col.markdown(label)

    for _, r in df.iterrows():
        _, _, in_v, res_v = project_views(r)
        pdf_bytes = create_pdf(r.project_type, r.project_name, in_v, res_v)

        c = st.columns([0.7, 3, 1.3, 2.2, 1.8])
        c[0].write(int(r.id))
        c[1].write(r.project_name)
        c[2].write("🏠 Building" if r.project_type == "Building" else "🛣️ Road")
        c[3].write(r.created_at)
        c[4].download_button(
            "📄 Download PDF", pdf_bytes,
            f"{r.project_name}_History.pdf", "application/pdf",
            key=f"hist_pdf_{int(r.id)}",
            use_container_width=True
        )

    st.divider()

    selected_id = st.selectbox(
        "Select Project",
        df.id.tolist(),
        format_func=lambda x: f'{x} - {df.loc[df.id == x, "project_name"].iloc[0]}'
    )

    row = df[df.id == selected_id].iloc[0]
    inputs, results, input_view, result_view = project_views(row)

    st.markdown(f"### 🗂️ {row.project_name}")
    st.caption(f"{row.project_type} project · saved on {row.created_at}")

    # ---------- NEW: readable, interactive details (no raw JSON) ----------
    tab_in, tab_out = st.tabs(["📝 Project Inputs", "📊 Estimated Outputs & Cost"])

    with tab_in:
        items = list(input_view.items())
        for start in range(0, len(items), 3):
            cols = st.columns(3)
            for col, (label, value) in zip(cols, items[start:start + 3]):
                with col:
                    with st.container(border=True):
                        st.caption(label)
                        st.markdown(f"**{value}**")

    with tab_out:
        total = results["Total Construction Cost"]
        material = results["Material Cost"]
        labour = results["Labour Cost"]

        k1, k2, k3 = st.columns([1.6, 1, 1])

        with k1:
            st.markdown(
                '<div style="border-radius:16px;padding:18px 22px;color:#ffffff;'
                'background:linear-gradient(135deg,#0f2747,#123b63 58%,#0d9488);'
                'box-shadow:0 8px 22px rgba(15,39,71,.25);">'
                '<div style="font-size:.9rem;opacity:.85;">Total Construction Cost</div>'
                f'<div style="font-size:1.9rem;font-weight:700;">₹{total:,.2f}</div></div>',
                unsafe_allow_html=True
            )
        with k2:
            st.metric("Material Cost", f"₹{material:,.2f}")
        with k3:
            st.metric("Labour Cost", f"₹{labour:,.2f}")

        st.markdown("#### 🧱 Material Quantities")

        units = QUANTITY_UNITS[row.project_type]
        qty_items = [(name, results[name], unit) for name, unit in units.items() if name in results]

        for start in range(0, len(qty_items), 3):
            cols = st.columns(3)
            for col, (name, value, unit) in zip(cols, qty_items[start:start + 3]):
                with col:
                    st.metric(name, f"{value:,.2f} {unit}")

        with st.expander("📋 View quantities as a table"):
            st.dataframe(
                pd.DataFrame({
                    "Material": [q[0] for q in qty_items],
                    "Quantity": [f"{q[1]:,.2f}" for q in qty_items],
                    "Unit": [q[2] for q in qty_items]
                }),
                use_container_width=True,
                hide_index=True
            )

    if st.button("🗑️ Delete Selected Project", use_container_width=True):
        con = db()
        con.execute("DELETE FROM projects WHERE id=?", (int(selected_id),))
        con.commit()
        con.close()
        set_flash("🗑️ Project deleted successfully.")
        st.rerun()


# ============================================================
# 24. BUILDCONNECT - PROFESSIONAL NETWORK
# ============================================================

def buildconnect(current_user):

    page_banner("🤝", "BuildConnect", "Builders, contractors, suppliers and professionals — connected")

    st.write(
        "Connect builders, contractors, crusher owners, "
        "material suppliers and other construction professionals. "
        "Profiles can include licenses, certificates, project-budget "
        "capacity, profile photos and GPS-tagged work galleries. You can "
        "message any professional directly from their profile card below."
    )

    tabs = st.tabs([
        "🔎 Find Professionals",
        "👤 Create Profile",
        "✏️ Edit My Profile",
        "🗑️ Delete My Profile"
    ])

    # ========================================================
    # TAB 1 - FIND PROFESSIONALS (+ integrated messaging)
    # ========================================================

    with tabs[0]:

        st.subheader("🔎 Find Construction Professionals")

        c1, c2 = st.columns(2)

        with c1:
            role_filter = st.selectbox("Professional Type", ["All"] + ROLES, key="find_role")

        with c2:
            location_filter = st.text_input("📍 Search Location", key="find_location")

        con = db()
        query = "SELECT * FROM professionals WHERE 1=1"
        params = []

        if role_filter != "All":
            query += " AND role = ?"
            params.append(role_filter)

        if location_filter:
            query += " AND location LIKE ?"
            params.append(f"%{location_filter}%")

        query += " ORDER BY id DESC"

        df = pd.read_sql_query(query, con, params=params)
        con.close()

        if df.empty:
            st.info("No professional profiles found.")
        else:
            for _, profile in df.iterrows():

                with st.container(border=True):

                    c1, c2 = st.columns([1, 4])

                    with c1:
                        if profile["profile_image"] and os.path.exists(profile["profile_image"]):
                            st.image(profile["profile_image"], width=130)
                        else:
                            st.markdown("<div style='text-align:center;font-size:48px;'>👤</div>", unsafe_allow_html=True)

                    with c2:

                        st.subheader(profile["name"])
                        st.markdown(
                            f'<span class="role-chip">🏷️ {escape(str(profile["role"]))}</span>'
                            f'<span class="loc-chip">📍 {escape(str(profile["location"] or "Not specified"))}</span>',
                            unsafe_allow_html=True
                        )
                        st.write(f"**Services / Materials:** {profile['services']}")
                        st.write(f"**Description:** {profile['description']}")

                        if "licenses_certificates" in profile.index and profile["licenses_certificates"]:
                            st.write(f"**📜 Licenses / Certificates:** {profile['licenses_certificates']}")

                        certificate_files_display = parse_work_images(
                            profile["certificate_files"] if "certificate_files" in profile.index else "[]"
                        )
                        valid_certificates = [p for p in certificate_files_display if p and os.path.exists(p)]
                        if valid_certificates:
                            with st.expander("📎 View Uploaded Licenses / Certificates"):
                                for cert_path in valid_certificates:
                                    with open(cert_path, "rb") as cert_file:
                                        st.download_button(
                                            "⬇️ Download " + os.path.basename(cert_path),
                                            data=cert_file.read(),
                                            file_name=os.path.basename(cert_path),
                                            key=f"cert_{profile['id']}_{os.path.basename(cert_path)}"
                                        )

                        if "max_work_budget" in profile.index and profile["max_work_budget"]:
                            st.write(f"**💰 Maximum Work / Project Budget:** {profile['max_work_budget']}")

                        if profile["email"]:
                            st.write(f"📧 {profile['email']}")

                        if profile["phone"]:
                            st.write(f"📞 {profile['phone']}")

                        if (
                            "whatsapp_no" in profile.index
                            and "whatsapp_enabled" in profile.index
                            and int(profile["whatsapp_enabled"] or 0) == 1
                            and profile["whatsapp_no"]
                        ):
                            wa_url = whatsapp_link(profile["whatsapp_no"])
                            if wa_url:
                                st.link_button("💬 Contact on WhatsApp", wa_url, use_container_width=True)

                    render_work_gallery(
                        profile["work_images"],
                        profile["work_geo"] if "work_geo" in profile.index else None
                    )

                    # ------------------------------------------------
                    # Integrated in-app messaging (per profile)
                    # ------------------------------------------------
                    owner_id = profile["owner_user_id"] if "owner_user_id" in profile.index else None

                    if owner_id and not pd.isna(owner_id) and int(owner_id) == current_user["id"]:
                        st.caption("This is your own profile.")
                    elif owner_id and not pd.isna(owner_id):
                        with st.expander(f"💬 Message {profile['name']}"):
                            conv = get_conversation(current_user["id"], int(owner_id))
                            if conv.empty:
                                st.caption("No messages yet. Start the conversation below.")
                            else:
                                for _, m in conv.iterrows():
                                    who = "You" if m["sender_id"] == current_user["id"] else profile["name"]
                                    st.markdown(f"**{who}:** {m['message']}  \n*{m['created_at']}*")
                            msg_text = st.text_area("Write a message", key=f"msg_text_{profile['id']}")
                            if st.button("📨 Send", key=f"msg_send_{profile['id']}", use_container_width=True):
                                if msg_text.strip():
                                    send_message(current_user["id"], int(owner_id), msg_text.strip())
                                    st.rerun()
                                else:
                                    st.error("Please write a message before sending.")
                    else:
                        st.caption("This professional hasn't linked an account yet — use the contact details above.")

    # ========================================================
    # TAB 2 - CREATE PROFILE
    # ========================================================
    # This tab does not use st.form: the live camera and GPS
    # components must be able to interact with the page immediately,
    # which a form would block. A version number in every widget key
    # is bumped after saving so the whole form resets cleanly.

    with tabs[1]:

        st.subheader("👤 Create Your Professional Profile")
        st.info("Create your profile once. You can edit or delete it later from the other tabs.")

        cv = st.session_state.get("create_profile_ver", 0)

        name = st.text_input("Name / Business Name", key=f"cp_name_{cv}")
        role = st.selectbox("Professional Type", ROLES, key=f"cp_role_{cv}")
        location = st.text_input("📍 Location / City", key=f"cp_location_{cv}")
        email = st.text_input("📧 Email", key=f"cp_email_{cv}")
        phone = st.text_input("📞 Phone / Direct Contact", key=f"cp_phone_{cv}")
        whatsapp_no = st.text_input(
            "💬 WhatsApp Number (Optional)",
            placeholder="Example: 9876543210",
            key=f"cp_wa_{cv}"
        )
        whatsapp_enabled = st.checkbox(
            "Show WhatsApp contact button on my profile",
            value=False,
            key=f"cp_wa_enabled_{cv}"
        )
        services = st.text_input("Services / Materials", key=f"cp_services_{cv}")
        description = st.text_area("Short Description", key=f"cp_desc_{cv}")

        licenses_certificates = st.text_area(
            "📜 Licenses / Certificates (Optional)",
            placeholder="Example: Contractor License, Civil Engineering Certificate, GST/Registration, Safety Certificate...",
            key=f"cp_lic_{cv}"
        )

        certificate_files = st.file_uploader(
            "📎 Upload License / Certificate Documents (Optional)",
            type=["pdf", "png", "jpg", "jpeg"],
            accept_multiple_files=True,
            key=f"cp_cert_files_{cv}"
        )

        max_work_budget = st.text_input(
            "💰 Maximum Work / Project Budget You Can Handle (Optional)",
            placeholder="Example: Up to ₹1.5 Crore",
            key=f"cp_budget_{cv}"
        )

        profile_image = st.file_uploader(
            "📷 Profile Image", type=["png", "jpg", "jpeg"], key=f"cp_profile_img_{cv}"
        )

        st.divider()

        # Work photos: live camera + GPS only (no gallery upload)
        geo_work_capture(f"create_{cv}")

        st.divider()

        submit = st.button("➕ Create Profile", use_container_width=True, key=f"cp_submit_{cv}")

        if submit:

            if not name.strip():
                st.error("Please enter your name or business name.")
            else:

                profile_path = save_uploaded_file(profile_image, "profile")

                # GPS-tagged camera photos
                work_paths, work_geo = commit_pending_photos(f"create_{cv}")

                certificate_paths = []
                for certificate in certificate_files:
                    path = save_uploaded_file(certificate, "certificate")
                    if path:
                        certificate_paths.append(path)

                con = db()

                con.execute(
                    """
                    INSERT INTO professionals(
                        name, role, location, services, contact, description,
                        email, phone, whatsapp_no, whatsapp_enabled,
                        profile_image, work_images, work_geo, certificate_files,
                        licenses_certificates, max_work_budget, owner_user_id, created_at
                    )
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        name.strip(), role, location.strip(), services.strip(),
                        phone.strip(), description.strip(), email.strip(), phone.strip(),
                        whatsapp_no.strip(), int(whatsapp_enabled and bool(whatsapp_no.strip())),
                        profile_path, json.dumps(work_paths), json.dumps(work_geo),
                        json.dumps(certificate_paths),
                        licenses_certificates.strip(), max_work_budget.strip(),
                        current_user["id"],
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    )
                )

                con.commit()
                con.close()

                # Reset the whole form by moving to a fresh set of widget keys
                st.session_state["create_profile_ver"] = cv + 1

                set_flash("✅ Profile created successfully! You can now find, edit or delete it from BuildConnect.")
                st.rerun()

    # ========================================================
    # TAB 3 - EDIT MY PROFILE
    # ========================================================

    with tabs[2]:

        st.subheader("✏️ Edit Your Profile")

        con = db()
        profiles = pd.read_sql_query(
            "SELECT * FROM professionals WHERE owner_user_id=? ORDER BY id DESC",
            con, params=[current_user["id"]]
        )
        con.close()

        if profiles.empty:
            st.info("You don't have a profile yet. Create one from the 'Create Profile' tab.")
        else:

            selected_id = st.selectbox(
                "Select Your Profile",
                profiles.id.tolist(),
                format_func=lambda x: f'{x} - {profiles.loc[profiles.id == x, "name"].iloc[0]}',
                key="edit_profile_select"
            )

            profile = profiles[profiles.id == selected_id].iloc[0]

            existing_images_preview = parse_work_images(profile["work_images"])
            existing_geo_preview = parse_work_geo(
                profile["work_geo"] if "work_geo" in profile.index else None
            )
            existing_certificate_files = parse_work_images(
                profile["certificate_files"] if "certificate_files" in profile.index else "[]"
            )
            valid_existing_certificates = [p for p in existing_certificate_files if p and os.path.exists(p)]

            if valid_existing_certificates:
                st.markdown("### 📜 Current Licenses / Certificates")
                for cert_path in valid_existing_certificates:
                    with open(cert_path, "rb") as cert_file:
                        st.download_button(
                            "⬇️ Download " + os.path.basename(cert_path),
                            data=cert_file.read(),
                            file_name=os.path.basename(cert_path),
                            key=f"edit_cert_{selected_id}_{os.path.basename(cert_path)}"
                        )

            valid_preview_images = [p for p in existing_images_preview if p and os.path.exists(p)]
            if valid_preview_images:
                st.markdown("### 🖼️ Current Work Images")
                preview_cols = st.columns(min(4, len(valid_preview_images)))
                for i, image_path in enumerate(valid_preview_images):
                    with preview_cols[i % len(preview_cols)]:
                        st.image(image_path, use_container_width=True)
                        geo = existing_geo_preview.get(image_path)
                        if geo:
                            st.caption(f"📍 {geo['lat']:.5f}, {geo['lon']:.5f}")

            # New work photos: live camera + GPS (outside the form,
            # because camera/GPS components cannot work inside st.form)
            st.divider()
            edit_prefix = f"edit_{selected_id}"
            geo_work_capture(edit_prefix)
            st.divider()

            with st.form("edit_profile_form"):

                new_name = st.text_input("Name / Business Name", value=profile["name"])

                current_role_index = ROLES.index(profile["role"]) if profile["role"] in ROLES else 0
                new_role = st.selectbox("Professional Type", ROLES, index=current_role_index)

                new_location = st.text_input("📍 Location / City", value=profile["location"] or "")
                new_email = st.text_input("📧 Email", value=profile["email"] or "")
                new_phone = st.text_input("📞 Phone / Direct Contact", value=profile["phone"] or "")

                new_whatsapp = st.text_input(
                    "💬 WhatsApp Number (Optional)",
                    value=(profile["whatsapp_no"] if "whatsapp_no" in profile.index else "") or "",
                    placeholder="Example: 9876543210"
                )

                new_whatsapp_enabled = st.checkbox(
                    "Show WhatsApp contact button on my profile",
                    value=bool(int(profile["whatsapp_enabled"] or 0)) if "whatsapp_enabled" in profile.index else False
                )

                new_services = st.text_input("Services / Materials", value=profile["services"] or "")
                new_description = st.text_area("Short Description", value=profile["description"] or "")

                new_licenses_certificates = st.text_area(
                    "📜 Licenses / Certificates (Optional)",
                    value=(profile["licenses_certificates"] if "licenses_certificates" in profile.index else "") or "",
                    placeholder="List your licenses, registrations and certificates."
                )

                new_certificate_files = st.file_uploader(
                    "📎 Add New License / Certificate Documents (Optional)",
                    type=["pdf", "png", "jpg", "jpeg"],
                    accept_multiple_files=True,
                    key="edit_certificate_files"
                )

                new_max_work_budget = st.text_input(
                    "💰 Maximum Work / Project Budget You Can Handle (Optional)",
                    value=(profile["max_work_budget"] if "max_work_budget" in profile.index else "") or "",
                    placeholder="Example: Up to ₹1.5 Crore"
                )

                new_profile_image = st.file_uploader(
                    "Replace Profile Image", type=["png", "jpg", "jpeg"], key="edit_profile_image"
                )

                remove_existing_images = st.checkbox(
                    "🗑️ Remove all existing work images when updating",
                    value=False,
                    key="remove_existing_work_images"
                )

                update = st.form_submit_button("💾 Update Profile", use_container_width=True)

            if update:

                profile_image_path = profile["profile_image"]

                if new_profile_image:
                    if profile_image_path:
                        delete_file(profile_image_path)
                    profile_image_path = save_uploaded_file(new_profile_image, "profile")

                existing_work_images = parse_work_images(profile["work_images"])
                existing_work_geo = parse_work_geo(
                    profile["work_geo"] if "work_geo" in profile.index else None
                )

                if remove_existing_images:
                    for old_image in existing_work_images:
                        delete_file(old_image)
                    existing_work_images = []
                    existing_work_geo = {}

                # Add newly captured GPS-tagged camera photos
                new_paths, new_geo = commit_pending_photos(edit_prefix)
                existing_work_images.extend(new_paths)
                existing_work_geo.update(new_geo)
                st.session_state[f"{edit_prefix}_pending_photos"] = []

                existing_certificate_files = parse_work_images(
                    profile["certificate_files"] if "certificate_files" in profile.index else "[]"
                )

                for certificate in new_certificate_files:
                    path = save_uploaded_file(certificate, "certificate")
                    if path:
                        existing_certificate_files.append(path)

                con = db()

                con.execute(
                    """
                    UPDATE professionals
                    SET name=?, role=?, location=?, services=?, contact=?, description=?,
                        email=?, phone=?, whatsapp_no=?, whatsapp_enabled=?,
                        profile_image=?, work_images=?, work_geo=?, certificate_files=?,
                        licenses_certificates=?, max_work_budget=?
                    WHERE id=? AND owner_user_id=?
                    """,
                    (
                        new_name.strip(), new_role, new_location.strip(), new_services.strip(),
                        new_phone.strip(), new_description.strip(), new_email.strip(), new_phone.strip(),
                        new_whatsapp.strip(), int(new_whatsapp_enabled and bool(new_whatsapp.strip())),
                        profile_image_path, json.dumps(existing_work_images),
                        json.dumps(existing_work_geo),
                        json.dumps(existing_certificate_files),
                        new_licenses_certificates.strip(), new_max_work_budget.strip(),
                        int(selected_id), current_user["id"]
                    )
                )

                con.commit()
                con.close()

                set_flash("✅ Profile updated successfully! Your changes are now visible in the profile and dashboard.")
                st.rerun()

    # ========================================================
    # TAB 4 - DELETE MY PROFILE
    # ========================================================

    with tabs[3]:

        st.subheader("🗑️ Delete Your Profile")

        con = db()
        profiles = pd.read_sql_query(
            "SELECT * FROM professionals WHERE owner_user_id=? ORDER BY id DESC",
            con, params=[current_user["id"]]
        )
        con.close()

        if profiles.empty:
            st.info("You don't have a profile to delete.")
        else:

            selected_id = st.selectbox(
                "Select Profile to Delete",
                profiles.id.tolist(),
                format_func=lambda x: f'{x} - {profiles.loc[profiles.id == x, "name"].iloc[0]}',
                key="delete_profile_select"
            )

            profile = profiles[profiles.id == selected_id].iloc[0]

            st.warning("Deleting the profile will remove the profile information from the database.")

            confirm = st.checkbox("I understand that I want to delete this profile.")

            if st.button("🗑️ Delete Profile", disabled=not confirm, use_container_width=True):

                delete_file(profile["profile_image"])

                try:
                    work_images = json.loads(profile["work_images"] or "[]")
                    for image in work_images:
                        delete_file(image)
                except:
                    pass

                try:
                    certificate_files = json.loads(
                        profile["certificate_files"] if "certificate_files" in profile.index else "[]"
                    )
                    for certificate in certificate_files:
                        delete_file(certificate)
                except:
                    pass

                con = db()
                con.execute(
                    "DELETE FROM professionals WHERE id=? AND owner_user_id=?",
                    (int(selected_id), current_user["id"])
                )
                con.commit()
                con.close()

                set_flash("✅ Profile deleted successfully!")
                st.rerun()


# ============================================================
# 26. TENDERS (official tender links + work opportunities)
# ============================================================

def tenders_page(current_user):

    page_banner("🏛️", "Tenders", "Official government tender portals and private work opportunities")

    # Work Opportunities now comes first, Official Tenders second
    work_tab, tender_tab = st.tabs(["💼 Work Opportunities", "🏛️ Official Tenders"])

    # ========================================================
    # OFFICIAL TENDERS
    # ========================================================

    with tender_tab:

        st.write(
            "Official government tender opportunities should "
            "be checked through the relevant government portals. "
            "ESTIM AI does not create or claim to publish official "
            "government tenders."
        )

        st.info("Use official government websites for tender details, registration and submission.")

        st.subheader("🌐 Official Government e-Procurement")

        st.link_button(
            "Open Government e-Procurement Portal",
            "https://eprocure.gov.in/eprocure/app",
            use_container_width=True
        )

        st.divider()

        # ----------------------------------------------------
        # Saved tender links — visible to everyone, read-only.
        # Adding/managing links is admin-only (see below).
        # ----------------------------------------------------

        # "Available Tender Links" heading and empty-state message removed.
        # Links added by an admin still appear here, but only when they exist.
        con = db()
        tenders_df = pd.read_sql_query(
            "SELECT * FROM tenders ORDER BY id DESC", con
        )
        con.close()

        for _, tender in tenders_df.iterrows():
            with st.container(border=True):
                st.subheader(tender["title"])
                if tender["department"]:
                    st.write(f"**Department:** {tender['department']}")
                if tender["location"]:
                    st.write(f"**📍 Location:** {tender['location']}")
                if tender["estimated_value"]:
                    st.write(f"**Estimated Value:** {tender['estimated_value']}")
                if tender["opening_date"]:
                    st.write(f"**Opening Date:** {tender['opening_date']}")
                if tender["closing_date"]:
                    st.write(f"**Closing Date:** {tender['closing_date']}")
                if tender["official_link"]:
                    st.link_button("🌐 Open Official Tender Link", tender["official_link"])

        # ----------------------------------------------------
        # Admin-only: add an official tender link
        # ----------------------------------------------------

        if current_user.get("is_admin"):

            st.divider()

            with st.expander("➕ Add Official Tender Link (Admin)"):

                st.write(
                    "This stores a link to an official tender source (for "
                    "example, a direct link from an official government "
                    "e-procurement website). It does not automatically "
                    "verify or scrape tender data. Only administrators can "
                    "add or manage these links."
                )

                with st.form("official_tender_form"):

                    title = st.text_input("Tender / Portal Name")
                    department = st.text_input("Department / Authority")
                    location = st.text_input("Location")
                    value = st.text_input("Estimated Value")
                    opening = st.date_input("Opening Date")
                    closing = st.date_input("Closing Date")
                    official_link = st.text_input("Official Tender Link (from official website)")

                    submit = st.form_submit_button("💾 Save Tender Link", use_container_width=True)

                if submit:

                    if not title.strip():
                        st.error("Please enter the tender title.")
                    elif not official_link.strip():
                        st.error("Please enter the official tender link.")
                    else:

                        con = db()
                        con.execute(
                            """
                            INSERT INTO tenders(
                                title, department, location, estimated_value,
                                opening_date, closing_date, status, official_link, created_at
                            )
                            VALUES(?,?,?,?,?,?,?,?,?)
                            """,
                            (
                                title.strip(), department.strip(), location.strip(), value.strip(),
                                str(opening), str(closing), "Official Link", official_link.strip(),
                                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            )
                        )
                        con.commit()
                        con.close()

                        set_flash("✅ Official tender link saved successfully!")
                        st.rerun()

    # ========================================================
    # WORK OPPORTUNITIES (moved here from BuildConnect)
    # ========================================================

    with work_tab:

        st.subheader("💼 Unofficial Work Opportunities")
        st.write("Post private construction work so suitable builders, contractors and professionals can contact you.")
        work_tabs = st.tabs(["🔎 Find Work", "➕ Upload Work"])

        with work_tabs[0]:
            c1, c2 = st.columns(2)
            with c1:
                work_search = st.text_input("🔎 Search Work", key="work_search")
            with c2:
                work_location = st.text_input("📍 Place", key="work_location")

            con = db()
            query = "SELECT * FROM work_posts WHERE 1=1"
            params = []
            if work_search:
                query += " AND (title LIKE ? OR description LIKE ? OR category LIKE ?)"
                v = f"%{work_search}%"
                params += [v, v, v]
            if work_location:
                query += " AND location LIKE ?"
                params.append(f"%{work_location}%")
            query += " ORDER BY id DESC"
            work_df = pd.read_sql_query(query, con, params=params)
            con.close()

            if work_df.empty:
                st.info("No unofficial work opportunities found.")
            else:
                for _, work in work_df.iterrows():
                    with st.container(border=True):
                        st.subheader(f"💼 {work['title']}")
                        if work.get('budget'): st.write(f"**💰 Budget:** {work['budget']}")
                        if work.get('location'): st.write(f"**📍 Place:** {work['location']}")
                        if work.get('duration'): st.write(f"**⏱️ Duration:** {work['duration']}")
                        if work.get('contact'): st.write(f"**📞 Contact:** {work['contact']}")
                        if work.get('email'): st.write(f"**✉️ Email:** {work['email']}")
                        if work.get('description'): st.write(f"**Description:** {work['description']}")
                        buttons = st.columns(2)
                        if work.get('whatsapp'):
                            link = whatsapp_link(work['whatsapp'])
                            if link:
                                buttons[0].link_button("💬 WhatsApp", link, use_container_width=True)
                        if work.get('email'):
                            buttons[1].link_button("✉️ Email", f"mailto:{work['email']}", use_container_width=True)
                        if work.get('image') and os.path.exists(work['image']):
                            st.image(work['image'], width=300)

        with work_tabs[1]:
            with st.form("post_work_form"):
                work_name = st.text_input("Work Name")
                budget = st.text_input("💰 Budget")
                place = st.text_input("📍 Place")
                contact = st.text_input("📞 Contact No.")
                whatsapp = st.text_input("💬 WhatsApp No. (Optional)")
                email = st.text_input("✉️ Email (Optional)")
                duration = st.text_input("⏱️ Work Duration", placeholder="e.g. 6 months")
                description = st.text_area("Work Details (Optional)")
                work_image = st.file_uploader("🖼️ Work Image (Optional)", type=["png", "jpg", "jpeg"], key="post_work_image")
                post_work = st.form_submit_button("➕ Upload Work", use_container_width=True)

            if post_work:
                if not work_name.strip():
                    st.error("Please enter the work name.")
                elif not place.strip():
                    st.error("Please enter the work place.")
                else:
                    image_path = save_uploaded_file(work_image, "work_post")
                    con = db()
                    con.execute(
                        """INSERT INTO work_posts(title, category, description, location, budget, posted_by, contact, image, created_at, whatsapp, email, duration) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (work_name.strip(), "Unofficial Work", description.strip(), place.strip(), budget.strip(), current_user["username"], contact.strip(), image_path, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), whatsapp.strip(), email.strip(), duration.strip())
                    )
                    con.commit()
                    con.close()
                    set_flash("✅ Unofficial work uploaded successfully!")
                    st.rerun()


# ============================================================
# 27. MODEL RESULTS PAGE
# ============================================================

def model_results():

    page_banner("📊", "Model Evaluation", "Random Forest vs Decision Tree for Building and Road estimation")

    st.markdown(
        "**About ESTIM AI:** ESTIM AI is an AI-based construction decision-support system. "
        "It uses trained Random Forest and Decision Tree regression models to predict material "
        "quantities and cost estimates for Building and Road construction projects, and pairs that "
        "with What-If analysis, project history, a BuildConnect professional network with in-app "
        "messaging, and access to official government tender resources."
    )

    st.divider()

    st.write("Development comparison of the two regression models. The app deploys the Random Forest model for all predictions.")

    st.subheader("🛣️ Road Construction")

    road_df = pd.DataFrame({
        "Model": ["Random Forest", "Decision Tree"],
        "R² Score": [ROAD_RF_R2, ROAD_DT_R2]
    })

    st.dataframe(road_df, use_container_width=True, hide_index=True)

    st.success("Random Forest has the higher R² score among the supplied road model results.")

    st.subheader("🏠 Building Construction")

    building_df = pd.DataFrame({
        "Model": ["Random Forest", "Decision Tree"],
        "R² Score": [BUILDING_RF_R2, BUILDING_DT_R2]
    })

    st.dataframe(building_df, use_container_width=True, hide_index=True)

    st.success("Random Forest has the higher supplied R² score for Building Construction.")

    st.divider()

    st.subheader("🎯 Model Accuracy")

    accuracy_df = pd.DataFrame({
        "Construction Type": ["Road", "Road", "Building", "Building"],
        "Model": ["Random Forest", "Decision Tree", "Random Forest", "Decision Tree"],
        "Accuracy": [
            f"{ROAD_RF_ACCURACY}%", f"{ROAD_DT_ACCURACY}%",
            f"{BUILDING_RF_ACCURACY}%", f"{BUILDING_DT_ACCURACY}%"
        ]
    })

    st.dataframe(accuracy_df, use_container_width=True, hide_index=True)

    a1, a2, a3, a4 = st.columns(4)

    with a1:
        st.metric("🛣️ Road — Random Forest", f"{ROAD_RF_ACCURACY}%")
    with a2:
        st.metric("🛣️ Road — Decision Tree", f"{ROAD_DT_ACCURACY}%")
    with a3:
        st.metric("🏠 Building — Random Forest", f"{BUILDING_RF_ACCURACY}%")
    with a4:
        st.metric("🏠 Building — Decision Tree", f"{BUILDING_DT_ACCURACY}%")

    # ---------- NEW: model selection conclusion ----------
    st.divider()

    st.subheader("✅ Conclusion: Why Random Forest Was Selected")

    with st.container(border=True):
        st.markdown("#### 🛣️ Road Estimation")
        st.write(
            f"Random Forest was selected because it achieved higher accuracy "
            f"({ROAD_RF_ACCURACY}%) compared to the Decision Tree model."
        )

    with st.container(border=True):
        st.markdown("#### 🏠 Building Estimation")
        st.write(
            f"Random Forest was selected because it achieved higher accuracy "
            f"({BUILDING_RF_ACCURACY}%) compared to the Decision Tree model."
        )


# ============================================================
# GLOBAL CSS
# ============================================================

inject_global_css()


# ============================================================
# AUTHENTICATION GATE
# ============================================================

if "user" not in st.session_state:
    auth_page()

current_user = st.session_state["user"]


# ============================================================
# SIDEBAR MENU
# ============================================================

st.sidebar.markdown(
    '<div class="side-brand"><span class="cs-gear">⚙️</span> ESTIM AI</div>',
    unsafe_allow_html=True
)
st.sidebar.caption("AI-Based Construction Decision-Support System")
st.sidebar.divider()

# The radio's own key ("nav_radio") is its single source of truth. Setting
# it here only seeds the very first run; after that, Streamlit keeps using
# whatever is in st.session_state["nav_radio"] (updated either by the user
# clicking the radio, or by go_to() when a Home-page button is clicked).
if "nav_radio" not in st.session_state:
    st.session_state["nav_radio"] = "🏠 Home"

st.sidebar.markdown("### ☰ Menu")

page = st.sidebar.radio(
    "Select Section",
    MENU_OPTIONS,
    key="nav_radio",
    label_visibility="collapsed"
)

st.sidebar.divider()

st.sidebar.markdown(
    f'<div class="user-card"><div class="avatar">{escape(current_user["username"][:1].upper())}</div>'
    f'<div><b>{escape(current_user["username"])}</b><br>'
    f'<small>{"🛡️ Administrator" if current_user["is_admin"] else "👷 Member"}</small></div></div>',
    unsafe_allow_html=True
)

st.sidebar.write("")

if st.sidebar.button("🚪 Logout", use_container_width=True):
    del st.session_state["user"]
    st.rerun()

st.sidebar.divider()
st.sidebar.caption("Madhura Dhatrak")
st.sidebar.caption("Diploma in Artificial Intelligence & Machine Learning")
st.sidebar.caption("RSM Polytechnic")

# ============================================================
# GLOBAL FLASH MESSAGES
# ============================================================

show_flash()


# ============================================================
# 29. PAGE ROUTING
# ============================================================

if page == "🏠 Home":
    home_page(current_user)

elif page == "📐 Estimation":
    estimation()

elif page == "🔄 What-If Analysis":
    what_if()

elif page == "📁 Project History":
    history()

elif page == "📊 Model Results":
    model_results()

elif page == "🤝 BuildConnect":
    buildconnect(current_user)

elif page == "🏛️ Tenders":
    tenders_page(current_user)


# ============================================================
# 30. FOOTER
# ============================================================

st.markdown("---")

st.markdown(
    '<div class="estim-footer">ESTIM AI | AI-Based Construction Decision-Support System | RSM Polytechnic</div>',
    unsafe_allow_html=True
)
