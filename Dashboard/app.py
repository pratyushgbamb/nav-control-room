"""
THE NAV CONTROL ROOM — Streamlit dashboard v3.0
Zensar BFSI Program · Project 1 · Team: Akshay Jadhav, Deepa Pandey, Pratyush Bamb, Vikram Shetty

v3: multi-page control room · Google sign-in · maker-checker decisions with evidence upload (sent to the Apps Script
web app, which validates them and writes the audit trail; the dashboard never writes to the Sheet) · Replay and Live
environments · fund performance analytics · real-fund (UTI Nifty 50 Index Fund) NAV check · data-quality and audit views.
"""
import base64
import hashlib
import hmac
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from io import StringIO
from urllib.parse import quote

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import datetime as _dt

st.set_page_config(page_title="NAV Control Room", page_icon="🏦", layout="wide")

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_SHEET_ID = "159qLct6HLJG_qAqFAfPn9LOc2bUoog7x3tSHT51mE_k"
LABELS = ["STALE_PRICE", "FAT_FINGER", "SOURCE_VARIANCE", "MISSING_PRICE", "UNPROCESSED_DIVIDEND", "UNPROCESSED_SPLIT",
          "FEE_ERROR", "GENUINE_MARKET_MOVE", "BENIGN_NOISE", "UNEXPLAINED"]
ACTIONS = ["USE_SELECTED_PRICE", "CONFIRM_PRICE_MANUALLY", "BOOK_CORPORATE_ACTION", "RECALCULATE_FEE", "NO_ACTION", "INVESTIGATE"]
REASONS = ["VENDOR_ERROR", "CA_MISSED", "FEE_SETUP", "GENUINE_MOVE", "AI_MISREAD_EVIDENCE", "NEEDS_SENIOR", "CLEAN_RELEASE", "OTHER"]
SHOW_ADMIN = False
ADMIN_RULES = {"N02", "N03"}
ADMIN_COLS = ["Admin_NAV_1e4", "Admin_Break_bps", "N02", "N03"]
RULE_PLAIN = {
    "P01": "Missing price", "P02": "No valid price", "P03": "Stale price", "P04": "Fat-finger price",
    "P05": "Sources disagree", "P06": "Large price move", "P07": "Price not corroborated",
    "C01": "Missed dividend", "C02": "Missed stock split", "C03": "Split-like price drop", "C04": "Unexplained quantity change",
    "F01": "Fee mismatch", "F02": "Performance-fee mismatch", "F03": "Wrong fee day-count",
    "N01": "NAV outside expected range", "N02": "Differs from administrator", "N03": "Large administrator break",
    "N04": "Unexplained NAV move", "R02": "Ready to publish"}
LABEL_PLAIN = {
    "STALE_PRICE": "Stale price", "FAT_FINGER": "Fat-finger price", "SOURCE_VARIANCE": "Sources disagree",
    "MISSING_PRICE": "Missing price", "UNPROCESSED_DIVIDEND": "Missed dividend", "UNPROCESSED_SPLIT": "Missed stock split",
    "FEE_ERROR": "Fee error", "GENUINE_MARKET_MOVE": "Genuine market move", "BENIGN_NOISE": "No issue (noise)",
    "UNEXPLAINED": "Unexplained", "NO_AI": "No AI view", "RELEASE_MEMO": "Release memo"}
CASE_STATUS_PLAIN = {"NEW": "New", "AI_DONE": "Ready for review", "PENDING_CHECK": "Awaiting 2nd approval",
                     "ESCALATED": "Escalated", "CLOSED": "Closed"}
FUND_STATUS_PLAIN = {"RELEASED": "Published", "READY": "Ready to publish", "IN_REVIEW": "Under review", "BLOCKED": "Blocked"}


def plain_rule(r):
    return RULE_PLAIN.get(str(r), str(r))


def plain_label(lbl):
    s = str(lbl or "")
    return LABEL_PLAIN.get(s, s.replace("_", " ").title() if s else "—")
FUND_STATUS_COLOR = {"RELEASED": "#15803d", "READY": "#16a34a", "IN_REVIEW": "#d97706", "BLOCKED": "#dc2626"}
CASE_STATUS_COLOR = {"NEW": "#64748b", "AI_DONE": "#2563eb", "PENDING_CHECK": "#7c3aed", "ESCALATED": "#ea580c", "CLOSED": "#15803d"}
SERIES_COLORS = ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#dc2626", "#0891b2"]
MIME = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "csv": "text/csv",
        "txt": "text/plain", "eml": "message/rfc822",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xls": "application/vnd.ms-excel"}
MAX_FILE_MB = 10
TABS = {"Funds": "Fund_ID", "NAV_Runs": "Run_Key", "Cases": "Case_ID", "AI_Decisions": "AI_Call_ID", "Reviews": "Review_ID",
        "Release_Log": "Release_ID", "Reviewers": "Reviewer_Email", "NAV_Snapshots": "Snapshot_Key", "Price_Overrides": "Price_Key",
        "Calendar": "Date", "Run_Log": "Run_ID", "Flags": "Flag_ID", "RealFund_NAV": "RF_Key", "Prices": "Price_Key",
        "Positions": "Position_Key", "CorpActions": "CA_ID", "CA_Bookings": "Booking_ID", "Fee_Accruals": "Accrual_Key",
        "Rule_Catalogue": "Rule_ID", "Config": "Param_Key", "Securities": "Security_ID"}
DATE_COLS = {"Date", "Prev_Business_Day", "Ex_Date", "Pay_Date"}
TS_COLS = {"Timestamp", "Approved_At", "Start_Time", "End_Time", "Created_At", "Closed_At", "Called_At", "Captured_At",
           "Confirmed_At", "Computed_At", "Expected_Frozen_At"}

st.markdown("""
<style>
#MainMenu, footer {visibility: hidden;}
.block-container {padding-top: 3.4rem; padding-bottom: .5rem; max-width: 100%;}
.hero h1 {font-size: 1.5rem; margin: 0;}
.hero p {opacity: .7; margin: .1rem 0 .8rem 0;}
.topbar {display: flex; gap: 14px; align-items: center; flex-wrap: wrap; padding: 8px 12px; border-radius: 10px;
         background: rgba(127,127,127,.08); border: 1px solid rgba(127,127,127,.18); margin-bottom: 10px; font-size: .85rem;}
.topbar .dl {font-weight: 700;}
.tile {border-radius: 10px; padding: 10px 12px; background: rgba(127,127,127,.08); border: 1px solid rgba(127,127,127,.16);}
.tile .l {font-size: .68rem; text-transform: uppercase; letter-spacing: .06em; opacity: .7;}
.tile .v {font-size: 1.45rem; font-weight: 800; line-height: 1.2;}
.tile .s {font-size: .72rem; opacity: .7;}
.kpi {border-radius: 10px; padding: 10px 12px; background: rgba(127,127,127,.08); border: 1px solid rgba(127,127,127,.18);}
.kpi .l {font-size: .68rem; text-transform: uppercase; letter-spacing: .05em; opacity: .7;}
.kpi .v {font-size: 1.4rem; font-weight: 700; line-height: 1.25;}
.kpi .s {font-size: .75rem; opacity: .75;}
.chip {display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: .7rem; font-weight: 700;}
.pipe {display: flex; gap: 6px; flex-wrap: wrap;}
.pipe span {font-size: .8rem; padding: 6px 12px; border-radius: 8px; background: rgba(127,127,127,.12);}
.card {border-radius: 10px; padding: 10px 14px; background: rgba(127,127,127,.07); border: 1px solid rgba(127,127,127,.18); margin-bottom: .5rem;}
.small {font-size: .78rem; opacity: .8;}
.fund {border-radius: 10px; padding: 10px 12px; background: rgba(127,127,127,.07); border: 1px solid rgba(127,127,127,.18); border-left: 6px solid #64748b;}
.fund .fn {font-size: .75rem; opacity: .7;} .fund .nav {font-size: 1.25rem; font-weight: 700;} .fund .meta {font-size: .74rem; opacity: .8;}
.steps {display: flex; gap: 8px; flex-wrap: wrap;} .step {flex: 1 1 150px; border-radius: 10px; padding: 8px 10px; background: rgba(127,127,127,.07);}
.step .t {font-weight: 700; font-size: .8rem;} .step .d {font-size: .72rem; opacity: .8;}
.brand {display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;
        padding:10px 16px; margin-bottom:12px; border-radius:12px;
        background:linear-gradient(90deg, rgba(59,130,246,.22), rgba(124,58,237,.12)); border:1px solid rgba(127,127,127,.2);}
.brand .bl {display:flex; align-items:center; gap:12px;}
.brand .logo {font-size:1.6rem; color:#60a5fa;}
.brand .bt {font-size:1.25rem; font-weight:800; letter-spacing:.02em;}
.brand .bs {font-size:.78rem; opacity:.75;}
.brand .br {display:flex; gap:14px; align-items:center; font-size:.82rem; flex-wrap:wrap;}
.exec-hero {padding:14px 18px; border-radius:12px; background:rgba(127,127,127,.08); margin-bottom:12px;}
.exec-hero .eh-l {font-size:.75rem; text-transform:uppercase; letter-spacing:.06em; opacity:.7;}
.exec-hero .eh-m {font-size:1.6rem; font-weight:800; margin-top:2px;}
.flow {display:flex; gap:0; margin:6px 0 14px 0;}
.flow .fs {flex:1; padding:10px 12px; border-top:4px solid #475569; background:rgba(127,127,127,.06); position:relative;}
.flow .fs.ok {border-top-color:#16a34a;} .flow .fs.pend {border-top-color:#d97706;}
.flow .ft {font-size:1.15rem; font-weight:800;} .flow .fn {font-size:.82rem; font-weight:700;} .flow .fd {font-size:.72rem; opacity:.75;}
table.xt {width:100%; border-collapse:collapse; font-size:.88rem;}
table.xt th {text-align:left; font-size:.7rem; text-transform:uppercase; letter-spacing:.05em; opacity:.7; padding:6px 8px;
             border-bottom:1px solid rgba(127,127,127,.3);}
table.xt td {padding:8px; border-bottom:1px solid rgba(127,127,127,.15);}
[data-testid="stHorizontalBlock"]:has([data-testid="stPlotlyChart"]) {flex-direction: column !important; gap: .75rem;}
[data-testid="stHorizontalBlock"]:has([data-testid="stPlotlyChart"]) > [data-testid="stColumn"],
[data-testid="stHorizontalBlock"]:has([data-testid="stPlotlyChart"]) > [data-testid="column"] {
  width: 100% !important; min-width: 100% !important; flex: 1 1 100% !important;}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------- configuration & data access
def _secret(key, default=None):
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


def env_config():
    try:
        e = st.secrets.get("envs", {})
        out = {k: dict(v) for k, v in dict(e).items()}
    except Exception:
        out = {}
    return out or {"replay": {"label": "Replay", "sheet_id": DEFAULT_SHEET_ID, "webapp_url": ""}}


def _has_sa():
    try:
        return "gcp_service_account" in st.secrets
    except Exception:
        return False


def _serial_date(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))).strftime("%Y-%m-%d")
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none"):
        return ""
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    try:
        return pd.to_datetime(s, dayfirst=True).strftime("%Y-%m-%d")
    except Exception:
        return s


def _serial_ts(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))).strftime("%Y-%m-%d %H:%M:%S")
    return str(v)


@st.cache_data(ttl=120, show_spinner=False)
def load_tab(sheet_id, tab, key_col):
    try:
        if _has_sa():
            import gspread
            from google.oauth2.service_account import Credentials
            creds = Credentials.from_service_account_info(dict(st.secrets["gcp_service_account"]),
                                                          scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
            ws = gspread.authorize(creds).open_by_key(sheet_id).worksheet(tab)
            vals = ws.get_all_values(value_render_option="UNFORMATTED_VALUE", date_time_render_option="SERIAL_NUMBER")
            if not vals:
                return pd.DataFrame()
            df = pd.DataFrame(vals[1:], columns=[str(h).strip() for h in vals[0]])
        else:
            url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&headers=1&sheet={quote(tab)}"
            r = requests.get(url, timeout=30)
            r.raise_for_status()
            df = pd.read_csv(StringIO(r.text), dtype=str, keep_default_na=False)
            df.columns = [str(c).strip() for c in df.columns]
        df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]
        if key_col not in df.columns:
            return pd.DataFrame()
        for c in df.columns:
            if c in DATE_COLS:
                df[c] = df[c].apply(_serial_date)
            elif c in TS_COLS:
                df[c] = df[c].apply(_serial_ts)
        df = df[df[key_col].astype(str).str.strip() != ""].reset_index(drop=True)
        return df
    except Exception:
        return pd.DataFrame()


def T(tab):
    df = load_tab(ENV["sheet_id"], tab, TABS[tab])
    good_key = f"_lastgood_{env_key}_{tab}"
    if df is None or df.empty:
        if tab == "Reviewers":
            load_tab.clear()                      # don't keep an empty Reviewers list cached
        prev = st.session_state.get(good_key)
        if prev is not None and not prev.empty:
            df = prev                             # transient read failure: keep the last good copy
    else:
        st.session_state[good_key] = df
    if SHOW_ADMIN or df.empty:
        return df
    if tab == "Cases" and "Root_Rule_ID" in df:
        df = df[~df["Root_Rule_ID"].isin(ADMIN_RULES)]
    elif tab == "Flags" and "Rule_ID" in df:
        df = df[~df["Rule_ID"].isin(ADMIN_RULES)]
    elif tab in ("NAV_Runs", "NAV_Snapshots"):
        df = df.drop(columns=[c for c in ADMIN_COLS if c in df.columns])
    return df.reset_index(drop=True)


def num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float, np.integer, np.floating)):
        return None if pd.isna(v) else float(v)
    s = str(v).strip().replace(",", "").replace("₹", "")
    if s in ("", "—", "-", "nan", "NaN", "None") or s.startswith("#") or s.upper() == "NOT_COMPUTABLE":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def numcol(df, c):
    return pd.to_numeric(df[c], errors="coerce") if c in df.columns else pd.Series(np.nan, index=df.index)


def truthy(v):
    return v is True or str(v).strip().upper() == "TRUE"


def nav_text(v1e4):
    x = num(v1e4)
    return "NOT COMPUTABLE" if x is None else f"₹{x / 10000:,.4f}"


def fmt_bps(v, signed=True):
    x = num(v)
    return "—" if x is None else (f"{x:+.1f} bps" if signed else f"{x:.1f} bps")

def inr(x, dp=2):
    """Rupee amount in Indian digit grouping, e.g. ₹12,34,567.89."""
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    neg, x = x < 0, abs(float(x))
    whole, _, frac = f"{x:.{dp}f}".partition(".")
    if len(whole) > 3:
        head, tail, groups = whole[:-3], whole[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return ("−" if neg else "") + "₹" + whole + (f".{frac}" if dp else "")


def rupeeify(df):
    """Display copy: *_Paise columns → ₹ (2 dp), *_1e4 columns → ₹ per unit (4 dp)."""
    out, ren = df.copy(), {}
    for c in list(out.columns):
        if c.endswith("_Paise"):
            out[c] = [inr(num(v) / 100) if num(v) is not None else "—" for v in out[c]]
            ren[c] = c[:-6].replace("_", " ") + " (₹)"
        elif c.endswith("_1e4"):
            out[c] = [inr(num(v) / 10000, 4) if num(v) is not None else "—" for v in out[c]]
            ren[c] = c[:-4].replace("_", " ") + " (₹/unit)"
    return out.rename(columns=ren)


MONEY_RULES = {"P01", "P03", "C01", "F01", "F02"}   # rules whose observed/threshold values are paise


def rule_hits_display(show):
    out = show.copy()

    def conv(v, rule):
        x = num(v)
        if rule in MONEY_RULES and x is not None:
            return inr(x / 100)
        if isinstance(v, str) and "prev " in v:
            return re.sub(r"prev (\d+(?:\.\d+)?)", lambda m: "prev " + inr(float(m.group(1)) / 100), v)
        return v

    for col in ("Observed_Value", "Threshold_Value"):
        if col in out:
            out[col] = [str(conv(v, r)) for v, r in zip(out[col], out["Rule_ID"])]
    return out.rename(columns={"Observed_Value": "Observed", "Threshold_Value": "Threshold / expected",
                               "Est_NAV_Impact_bps": "Impact (bps)"})

def rupee_text(s):
    """Rewrites paise / 1e4 amounts in older AI text as rupees."""
    s = str(s or "")
    s = re.sub(r"([A-Za-z_.]*?)_Paise\b(\s*[:=]?\s*)(-?\d+(?:\.\d+)?)",
               lambda m: f"{m.group(1)}{m.group(2)}{inr(float(m.group(3)) / 100)}", s)
    s = re.sub(r"(-?\d[\d,]*(?:\.\d+)?)\s*paise\b",
               lambda m: inr(float(m.group(1).replace(",", "")) / 100), s, flags=re.I)
    s = re.sub(r"([A-Za-z_.]*?)_1e4\b(\s*[:=]?\s*)(-?\d+(?:\.\d+)?)",
               lambda m: f"{m.group(1)}{m.group(2)}{inr(float(m.group(3)) / 10000, 4)}", s)
    return s

def chip(text, color):
    return f'<span class="chip" style="background:{color}22;color:{color};border:1px solid {color}55">{text}</span>'


def kpis(items):
    cols = st.columns(len(items))
    for col, (label, value, sub) in zip(cols, items):
        col.markdown(f'<div class="kpi"><div class="l">{label}</div><div class="v">{value}</div><div class="s">{sub}</div></div>',
                     unsafe_allow_html=True)


def header(title, subtitle):
    st.markdown(f'<div class="hero"><h1>{title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)


def flash():
    f = st.session_state.pop("flash", None)
    if f:
        (st.success if f[0] == "ok" else st.error)(f[1])


def finish(resp, ok_msg=None):
    if resp.get("ok"):
        st.session_state["flash"] = ("ok", ok_msg or resp.get("message") or "Done.")
    else:
        st.session_state["flash"] = ("err", resp.get("error") or "Request failed.")
    st.cache_data.clear()
    st.rerun()


def api(action, data, timeout=120):
    url, secret = ENV.get("webapp_url"), _secret("navcr_secret")
    if not url or not secret:
        return {"ok": False, "error": "Web app URL or shared secret is not configured for this environment."}
    payload = json.dumps(data, separators=(",", ":"), default=str)
    ts, nonce = str(int(time.time())), uuid.uuid4().hex
    sig = hmac.new(secret.encode(), f"{action}|{ts}|{nonce}|{payload}".encode(), hashlib.sha256).hexdigest()
    try:
        r = requests.post(url, data=json.dumps({"action": action, "ts": ts, "nonce": nonce, "payload": payload, "sig": sig}),
                          headers={"Content-Type": "application/json"}, timeout=timeout)
        return r.json()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------------------- identity
def auth_configured():
    try:
        return "auth" in st.secrets
    except Exception:
        return False


def me():
    if not auth_configured():
        return None
    try:
        if not st.user.is_logged_in:
            return None
        return {"email": str(st.user.get("email") or "").strip().lower(), "name": str(st.user.get("name") or "")}
    except Exception:
        return None


def reviewer_map():
    rv = T("Reviewers")
    if rv.empty:
        return {}
    return {str(r["Reviewer_Email"]).strip().lower(): {"name": str(r.get("Name", "")), "role": str(r.get("Role", "")).upper()}
            for _, r in rv.iterrows()}


def role_of(u):
    return reviewer_map().get(u["email"], {}).get("role") if u else None

def access_gate():
    """Nothing is shown until the user is signed in and registered for this environment."""
    if not auth_configured():
        st.error("Sign-in is not configured, so access is disabled.")
        st.stop()
    u = me()
    if u is None:
        st.markdown('<div class="brand"><div class="bl"><span class="logo">◆</span><div><div class="bt">NAV Control Room</div>'
                    '<div class="bs">Restricted: authorised users only</div></div></div></div>', unsafe_allow_html=True)
        st.info("Please sign in with your registered Google account to continue.")
        st.button("🔐 Sign in with Google", on_click=st.login)
        st.stop()
    if not role_of(u):
        st.warning(f"{u['email']} is not authorised for {ENV.get('label', env_key)}. "
                   "Ask the administrator to add you to the Reviewers list.")
        st.button("Sign out", on_click=st.logout)
        st.stop()

def who(email):
    e = str(email or "").strip().lower()
    return reviewer_map().get(e, {}).get("name") or ("Unregistered" if e else "—")


# ---------------------------------------------------------------------------- shared data helpers
def ai_rows():
    ai = T("AI_Decisions")
    return {str(r["AI_Call_ID"]): r.to_dict() for _, r in ai.iterrows()} if not ai.empty else {}


def ai_coverage(exc):
    if exc.empty:
        return 0, 0
    m = ai_rows()
    return int(sum(str(m.get(str(x), {}).get("AI_Status", "")) in ("OK", "CACHED") for x in exc["Latest_AI_Call_ID"])), len(exc)


def age_text(ts):
    try:
        t = pd.Timestamp(ts).tz_localize(IST) if pd.Timestamp(ts).tzinfo is None else pd.Timestamp(ts)
        mins = (pd.Timestamp.now(tz=IST) - t).total_seconds() / 60
        return f"{mins:.0f} min" if mins < 120 else f"{mins / 60:.1f} h"
    except Exception:
        return "—"


def events():
    ev = []
    rl = T("Run_Log")
    for _, r in rl.iterrows():
        ev.append({"Time": r.get("End_Time") or r.get("Start_Time"), "Type": "RUN", "Actor": "System",
                   "Object": f"{r.get('Date', '')} · {r.get('Step', '')}", "Detail": f"{r.get('Status', '')} — {r.get('Message', '')}"})
    for _, r in T("AI_Decisions").iterrows():
        ev.append({"Time": r.get("Called_At"), "Type": "AI", "Actor": str(r.get("Model", ""))[:40], "Object": r.get("Case_ID"),
                   "Detail": f"{r.get('Classification', '')} · conf {r.get('Confidence', '')} · {r.get('Confidence_Band', '')} · {r.get('AI_Status', '')}"})
    for _, r in T("Reviews").iterrows():
        ok = truthy(r.get("Valid"))
        ev.append({"Time": r.get("Timestamp"), "Type": f"REVIEW · {r.get('Stage', 'MAKER') or 'MAKER'}", "Actor": who(r.get("Reviewer_Email")),
                   "Object": r.get("Case_ID"), "Detail": f"{r.get('Decision', '')} {r.get('Final_Classification', '')}"
                   + ("" if ok else f" — REJECTED: {r.get('Invalid_Reason', '')}")})
    for _, r in T("Release_Log").iterrows():
        ev.append({"Time": r.get("Approved_At"), "Type": "RELEASE", "Actor": who(r.get("Approved_By")),
                   "Object": f"{r.get('Date', '')} · {r.get('Fund_ID', '')}", "Detail": f"{r.get('Decision', '')} · NAV {nav_text(r.get('NAV_1e4_Released'))}"})
    for _, r in T("Price_Overrides").iterrows():
        ev.append({"Time": r.get("Confirmed_At"), "Type": "PRICE CONFIRMED", "Actor": who(r.get("Confirmed_By")),
                   "Object": f"{r.get('Date', '')} · {r.get('Security_ID', '')}", "Detail": f"₹{(num(r.get('Confirmed_Price_Paise')) or 0) / 100:,.2f}"})
    df = pd.DataFrame(ev)
    if df.empty:
        return df
    df["Time"] = df["Time"].astype(str)
    return df.sort_values("Time", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------- sidebar: environment, identity, date
ENVS = env_config()
with st.sidebar:
    env_key = st.selectbox("Environment", list(ENVS), format_func=lambda k: ENVS[k].get("label", k.title()), key="env")
ENV = ENVS[env_key]
ENV_MODE = "live" if "live" in env_key.lower() else "replay"

with st.sidebar:
    u = me()
    if not auth_configured():
        st.caption("Sign-in is not configured: read-only mode.")
    elif u is None:
        st.button("🔐 Sign in with Google", on_click=st.login, use_container_width=True)
    else:
        role = role_of(u)
        st.markdown(f"**{u['name'] or u['email']}**  \n" + (chip(role, "#2563eb") if role else chip("NOT REGISTERED", "#dc2626")),
                    unsafe_allow_html=True)
        st.button("Sign out", on_click=st.logout, use_container_width=True)
access_gate()
with st.sidebar:
    nav_all = T("NAV_Runs")
    if nav_all.empty:
        st.warning("NAV_Runs is empty for this environment.")
        dates = []
    else:
        frozen = nav_all[nav_all.get("Expected_Frozen_At", pd.Series("", index=nav_all.index)).astype(str).str.strip() != ""]
        dates = sorted((frozen if not frozen.empty else nav_all)["Date"].dropna().unique(), reverse=True)
    SEL_DATE = st.selectbox("Valuation date", dates, index=0, key=f"date_{env_key}") if dates else ""
    with st.expander("🎬 Demo clock"):
        st.toggle("Simulate the evening of the valuation date", key="demo_clock")
        st.time_input("Simulated time (IST)", value=_dt.time(21, 47), step=60, key="demo_time")
    if st.button("🔄 Refresh data", use_container_width=True):
        st.cache_data.clear()
        for k in [k for k in st.session_state if k.startswith("_lastgood_")]:
            del st.session_state[k]
        st.rerun()
    st.caption(f"Data refreshed at most every 30 s · {datetime.now(IST):%d %b %Y %H:%M} IST")
    st.markdown(f"[Open the Sheet](https://docs.google.com/spreadsheets/d/{ENV['sheet_id']}/edit)")


# ---------------------------------------------------------------------------- reusable panels
def mini_waterfall(r, height=300):
    prev, cur = num(r.get("Prev_NAV_1e4")), num(r.get("NAV_1e4"))
    comps = [num(r.get(c)) for c in ("Attr_Market_1e4", "Attr_Income_1e4", "Attr_Fees_1e4", "Attr_Residual_1e4")]
    if prev is None or cur is None or any(c is None for c in comps):
        st.info("Attribution not available (NAV not computable or no previous NAV).")
        return
    p, c = prev / 10000, cur / 10000
    m, inc, fee, res = (x / 10000 for x in comps)
    fig = go.Figure(go.Waterfall(measure=["absolute", "relative", "relative", "relative", "relative", "total"],
                                 x=["Yesterday's NAV", "Market move", "Dividends", "Fees", "Unexplained", "Today's NAV"], y=[p, m, inc, fee, res, c],
                                 text=[f"₹{p:.4f}", f"{m:+.4f}", f"{inc:+.4f}", f"{fee:+.4f}", f"{res:+.4f}", f"₹{c:.4f}"],
                                 textposition="outside", increasing={"marker": {"color": "#16a34a"}},
                                 decreasing={"marker": {"color": "#dc2626"}}, totals={"marker": {"color": "#2563eb"}}))
    levels = [p, p + m, p + m + inc, p + m + inc + fee, c]
    pad = max((max(levels) - min(levels)) * 0.4, p * 0.001)
    fig.update_yaxes(range=[min(levels) - pad, max(levels) + pad], title="₹ per unit")
    style(fig, height)
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig, use_container_width=True)


def evidence_panel(c, f):
    d, sec = c["Date"], str(c.get("Security_ID", "ALL"))
    funds = [x for x in str(c.get("Fund_IDs", "")).split(",") if x and x != "ALL"]
    if str(c.get("Case_Type")) == "RELEASE":
        ai = ai_rows().get(str(c.get("Latest_AI_Call_ID")), {})
        st.markdown(f'<div class="card"><b>Release recommendation:</b> {rupee_text(c.get("Final_Recommendation", ""))}</div>', unsafe_allow_html=True)
        if ai:
            st.caption(f"AI memo confidence {ai.get('Confidence', '—')} · guardrail {ai.get('Guardrail_Applied', 'NONE')} {ai.get('Guardrail_Reason', '')}")
        cases = T("Cases")
        closed = cases[(cases["Date"] == d) & (cases["Case_Type"] == "EXCEPTION") &
                       cases["Fund_IDs"].astype(str).str.split(",").apply(lambda x: funds[0] in x if funds else False)]
        st.markdown("**Exception cases on this fund-day**")
        if closed.empty:
            st.caption("None: clean fund-day (rule R02).")
        else:
            st.dataframe(closed[[x for x in ["Case_ID", "Root_Rule_ID", "Max_Severity", "Status", "Final_Recommendation"] if x in closed.columns]],
                         hide_index=True, use_container_width=True)
    if not f.empty:
        rc = T("Rule_Catalogue")
        names = dict(zip(rc["Rule_ID"], rc["Rule_Name"])) if not rc.empty else {}
        show = f[[x for x in ["Rule_ID", "Severity", "Fund_ID", "Source", "Observed_Value", "Threshold_Value", "Est_NAV_Impact_bps"] if x in f.columns]].copy()
        show.insert(1, "Check", show["Rule_ID"].map(plain_rule))
        st.markdown("**Why it was flagged**")
        st.dataframe(rule_hits_display(show), hide_index=True, use_container_width=True)
    if sec and sec != "ALL":
        pr = T("Prices")
        h = pr[(pr["Security_ID"] == sec) & (pr["Date"] <= d)].sort_values("Date").tail(8) if not pr.empty else pr
        if not h.empty:
            fig = go.Figure()
            for src, color in (("A", "#2563eb"), ("B", "#16a34a"), ("C", "#d97706")):
                fig.add_trace(go.Scatter(x=h["Date"], y=numcol(h, f"Price_{src}_Paise") / 100, mode="lines+markers",
                                         name=f"Source {src}", line=dict(color=color)))
            fig.add_trace(go.Scatter(x=h["Date"], y=numcol(h, "Selected_Price_Paise") / 100, mode="markers", name="Selected",
                                     marker=dict(symbol="diamond-open", size=13, color="#111827", line=dict(width=2))))
            style(fig, 280, f"{sec}: three sources, last {len(h)} days")
            fig.update_yaxes(title="₹ per share")
            st.plotly_chart(fig, use_container_width=True)
            today = h[h["Date"] == d]
            if not today.empty:
                t = today.iloc[0]
                st.caption(f"Selected source: **{t.get('Selected_Source', '—')}** · {t.get('Selection_Reason', '')} · "
                           f"volume {t.get('Volume_A', '—')}")
        ca = T("CorpActions")
        if not ca.empty:
            near = ca[(ca["Security_ID"] == sec)]
            near = near[pd.to_datetime(near["Ex_Date"], errors="coerce").sub(pd.Timestamp(d)).abs() <= pd.Timedelta(days=7)]
            if not near.empty:
                st.markdown("**Corporate actions within 7 days**")
                st.dataframe(rupeeify(near), hide_index=True, use_container_width=True)
                bk = T("CA_Bookings")
                if not bk.empty:
                    st.dataframe(rupeeify(bk[bk["CA_ID"].isin(near["CA_ID"])]), hide_index=True, use_container_width=True)
    if not f.empty and f["Rule_ID"].astype(str).str.startswith("F").any():
        fe = T("Fee_Accruals")
        rows = fe[(fe["Date"] == d) & fe["Fund_ID"].isin(funds)] if not fe.empty else fe
        if not rows.empty:
            st.markdown("**Booked vs recalculated fee**")
            st.dataframe(rupeeify(rows[[x for x in ["Fund_ID", "Accrual_Days", "Exp_Accrual_Days", "Basis_Net_Assets_Paise",
                                                    "Prev_Net_Assets_Paise", "Mgmt_Fee_Paise", "Recalc_Mgmt_Paise",
                                                    "Diff_Mgmt_Paise"] if x in rows.columns]]),
                         hide_index=True, use_container_width=True)
    nav = T("NAV_Runs")
    ctx = nav[(nav["Date"] == d) & nav["Fund_ID"].isin(funds)] if funds else nav.iloc[0:0]
    if not ctx.empty:
        st.markdown("**NAV context**")
        view = pd.DataFrame({"Fund": ctx["Fund_ID"], "NAV": ctx["NAV_1e4"].apply(nav_text),
                             "Expected": ctx["Expected_NAV_1e4"].apply(nav_text), "Dev vs expected": ctx["Dev_vs_Expected_bps"].apply(fmt_bps),
                             "Band": ctx["Band_bps"].apply(lambda v: fmt_bps(v, False)),
                             "Status": ctx["Fund_Day_Status"]})
        st.dataframe(view, hide_index=True, use_container_width=True)
        mini_waterfall(ctx.iloc[0], height=280)


def ai_panel(ai):
    if not ai or str(ai.get("Classification", "")) in ("", "NO_AI"):
        st.warning("No AI recommendation for this case (guardrail G4). Decide from the evidence and use OVERRIDE.")
        if ai:
            st.caption(f"Attempt detail: HTTP {ai.get('HTTP_Status_History') or ai.get('HTTP_Status', '')} · {ai.get('Rationale', '')}")
        return
    band = str(ai.get("Confidence_Band", ""))
    bcol = {"HIGH": "#16a34a", "MEDIUM": "#d97706", "LOW": "#dc2626"}.get(band, "#64748b")
    conf = num(ai.get("Confidence")) or 0
    c1, c2, c3 = st.columns(3)
    c1.markdown(f'<div class="kpi"><div class="l">Classification</div><div class="v" style="font-size:1.1rem">{plain_label(ai.get("Classification"))}</div>'
                f'<div class="s">is_error = {ai.get("Is_Error")}</div></div>', unsafe_allow_html=True)
    c2.markdown(f'<div class="kpi"><div class="l">Recommended action</div><div class="v" style="font-size:1.1rem">{ai.get("Recommended_Action")}</div>'
                f'<div class="s">source {ai.get("Recommended_Source", "—")} · impact {ai.get("AI_Impact_bps", "—")} bps</div></div>', unsafe_allow_html=True)
    c3.markdown(f'<div class="kpi"><div class="l">Confidence</div><div class="v">{conf:.2f}</div><div class="s">{chip(band or "—", bcol)}</div></div>',
                unsafe_allow_html=True)
    st.progress(min(max(conf, 0.0), 1.0))
    if band == "LOW":
        st.error("AI uncertain or in disagreement with the rules: verify the evidence before approving.")
    st.markdown(f'<div class="card"><b>Rationale.</b> {rupee_text(ai.get("Rationale", ""))}<br><span class="small">Evidence used: '
                f'{ai.get("Evidence_Used", "")}</span></div>', unsafe_allow_html=True)
    st.caption(f"Guardrails: {ai.get('Guardrail_Applied', 'NONE')} — {ai.get('Guardrail_Reason', '')} · Final recommendation: "
               f"{ai.get('Final_Recommendation', '')} · Model {ai.get('Model', '')} · Prompt {ai.get('Prompt_Version', '')} · "
               f"HTTP {ai.get('HTTP_Status_History') or ai.get('HTTP_Status', '')}")


def evidence_payload(files):
    out = []
    for up in files or []:
        b = up.getvalue()
        if len(b) > MAX_FILE_MB * 1024 * 1024:
            raise ValueError(f"{up.name} is larger than {MAX_FILE_MB} MB")
        ext = up.name.rsplit(".", 1)[-1].lower()
        out.append({"name": up.name, "mime": MIME.get(ext, up.type or "application/octet-stream"), "b64": base64.b64encode(b).decode()})
    return out


def maker_form(c, rules, ai):
    u = me()
    role = role_of(u)
    ai = ai or {}
    cid, status = c["Case_ID"], str(c["Status"])
    is_release = str(c.get("Case_Type")) == "RELEASE"
    if not u:
        st.info("Sign in to propose a decision.")
        return
    if not role:
        st.warning("Your account is not registered in the Reviewers tab.")
        return
    if role not in ("ACCOUNTANT", "SENIOR"):
        st.info("View-only access: decisions need an ACCOUNTANT or SENIOR role.")
        return
    if status == "ESCALATED" and role != "SENIOR":
        st.info("This case was escalated: only a SENIOR can act as maker.")
        return
    needs_price = any(r in ("P02", "P07") for r in rules)
    allow_price = needs_price or (str(c.get("Level")) == "SECURITY" and any(str(r).startswith("P") for r in rules))
    st.markdown(f"**Maker proposal** · you are {chip(role, '#2563eb')} · a different SENIOR must confirm it", unsafe_allow_html=True)

    # Decision and classification sit outside the form so the dependent fields appear immediately
    if is_release:
        decision = st.radio("Proposal", ["RELEASE", "HOLD"], horizontal=True, index=None, key=f"dec_{cid}")
        final_class = ""
    else:
        decision = st.radio("Decision", ["APPROVE", "OVERRIDE", "ESCALATE"], horizontal=True, index=None, key=f"dec_{cid}",
                            help="APPROVE = accept the AI classification · OVERRIDE = your own classification · ESCALATE = send to a SENIOR")
        final_class = st.selectbox("Final classification (your own label)", LABELS, index=None, key=f"fc_{cid}") \
            if decision == "OVERRIDE" else ""
    ai_label = str(ai.get("Classification", ""))
    needs_note = (final_class == "UNEXPLAINED") or (decision == "APPROVE" and ai_label == "UNEXPLAINED")
    note = ""
    if needs_note:
        note = st.text_area("What is unexplained? Describe what you checked and what remains open (at least 30 characters)",
                            key=f"ux_{cid}", height=100,
                            placeholder="e.g. Price sources agree and no corporate action is on record, but the residual of -14 bps "
                                        "persists after re-checking fees; awaiting custodian holdings statement.")
        st.caption("Tip: for an unexplained case, the usual action is INVESTIGATE.")

    with st.form(f"maker_{cid}"):
        if is_release:
            action = st.selectbox("Action taken", ["RELEASE_NAV", "HOLD_NAV"], index=None)
        else:
            action = st.selectbox("Action taken (required for APPROVE / OVERRIDE)", ACTIONS, index=None)
        reason_code = st.selectbox("Reason code (required for OVERRIDE / ESCALATE / HOLD)", REASONS, index=None)
        reason_text = st.text_area("Reason (at least 20 characters for OVERRIDE / ESCALATE / HOLD)", height=90)
        corrected_rs = st.text_input(
            "Confirmed price in ₹ per share, e.g. 1234.55 — " +
            ("REQUIRED: no corroborated price (rule P02/P07)" if needs_price
             else "OPTIONAL: only if the system's selected price is wrong (give the reason below)")) if allow_price else ""
        files = st.file_uploader("Attach evidence (vendor e-mail, exchange screenshot, calculation)", accept_multiple_files=True,
                                 type=list(MIME.keys()))
        ack = st.checkbox("I reviewed the evidence, not only the AI recommendation")
        submit = st.form_submit_button("Submit for checker approval", type="primary")

    if submit:
        if not decision:
            st.error("Choose a decision.")
            return
        if decision == "OVERRIDE" and not final_class:
            st.error("Choose your final classification.")
            return
        if needs_note and len(note.strip()) < 30:
            st.error("Describe what is unexplained (at least 30 characters).")
            return
        try:
            ev = evidence_payload(files)
        except ValueError as e:
            st.error(str(e))
            return
        corrected = ""
        if allow_price and corrected_rs.strip():
            try:
                corrected = str(int((Decimal(corrected_rs.replace(",", "").replace("₹", "").strip()) * 100)
                                    .quantize(Decimal(1), rounding=ROUND_HALF_UP)))
            except (InvalidOperation, ValueError):
                st.error("Enter the confirmed price in rupees, for example 1234.55.")
                return
        full_reason = reason_text.strip() + (f"\n[Unexplained detail] {note.strip()}" if needs_note else "")
        with st.spinner("Recording the proposal…"):
            resp = api("decide", {"caseId": cid, "decision": decision, "finalClass": final_class or "", "action": action or "",
                                  "reasonCode": reason_code or "", "reasonText": full_reason, "correctedPrice": corrected,
                                  "evidenceChecked": ack, "evidence": ev, "email": u["email"], "channel": "DASHBOARD"}, timeout=180)
        finish(resp, f"Proposal {resp.get('reviewId', '')} recorded: case {cid} is now {resp.get('status', '')}.")


def checker_panel(c):
    rv = T("Reviews")
    m = rv[rv["Review_ID"] == str(c.get("Pending_Review_ID", ""))] if not rv.empty else rv
    if m.empty:
        st.error("The maker proposal for this case was not found.")
        return
    m = m.iloc[0]
    links = [x for x in str(m.get("Evidence_Links", "")).split() if x.startswith("http")]
    ev_html = " · ".join(f'<a href="{x}" target="_blank">evidence {i + 1}</a>' for i, x in enumerate(links)) or "none attached"
    st.markdown(
        f'<div class="card"><b>Maker proposal {m["Review_ID"]}</b> by {who(m.get("Reviewer_Email"))} at {m.get("Timestamp")}<br>'
        f'Decision <b>{m.get("Decision")}</b> · classification <b>{m.get("Final_Classification") or "—"}</b> · '
        f'action {m.get("Action_Taken") or "—"} · confirmed price '
        f'{inr(num(m.get("Corrected_Price_Paise")) / 100) if num(m.get("Corrected_Price_Paise")) else "—"}<br>'
        f'Reason: {m.get("Reason_Code") or ""} {m.get("Reason_Text") or ""}<br>Evidence: {ev_html}</div>', unsafe_allow_html=True)
    u = me()
    role = role_of(u)
    if not u:
        st.info("Sign in as a SENIOR to check this proposal.")
        return
    if role != "SENIOR":
        st.info("Only a SENIOR can act as checker.")
        return
    if u["email"] == str(m.get("Reviewer_Email", "")).strip().lower():
        st.warning("Segregation of duties: you made this proposal, so another SENIOR must check it.")
        return
    with st.form(f"checker_{c['Case_ID']}"):
        decision = st.radio("Checker decision", ["CONFIRM", "RETURN"], horizontal=True, index=None)
        reason_code = st.selectbox("Reason code (required for RETURN)", REASONS, index=None)
        reason_text = st.text_area("Reason (at least 20 characters for RETURN)", height=80)
        files = st.file_uploader("Attach supporting evidence (optional)", accept_multiple_files=True, type=list(MIME.keys()))
        ack = st.checkbox("I reviewed the maker's evidence and the case evidence")
        submit = st.form_submit_button("Record checker decision", type="primary")
    if submit:
        if not decision:
            st.error("Choose CONFIRM or RETURN.")
            return
        try:
            ev = evidence_payload(files)
        except ValueError as e:
            st.error(str(e))
            return
        with st.spinner("Recording the checker decision…"):
            resp = api("decide", {"caseId": c["Case_ID"], "decision": decision, "reasonCode": reason_code or "",
                                  "reasonText": reason_text, "evidenceChecked": ack, "evidence": ev,
                                  "email": u["email"], "channel": "DASHBOARD"}, timeout=180)
        finish(resp, f"Checker decision recorded: case {c['Case_ID']} is now {resp.get('status', '')}.")


def history_panel(cid):
    rv = T("Reviews")
    h = rv[rv["Case_ID"] == cid].copy() if not rv.empty else rv
    if h.empty:
        st.caption("No decisions recorded yet.")
        return
    h.insert(1, "Reviewer", h["Reviewer_Email"].apply(who))
    cols = [x for x in ["Timestamp", "Reviewer", "Stage", "Decision", "Final_Classification", "Action_Taken", "Reason_Code",
                        "Reason_Text", "Valid", "Invalid_Reason", "Evidence_Count", "Evidence_SHA256", "Channel", "Review_ID"] if x in h.columns]
    st.dataframe(rupeeify(h[cols].iloc[::-1]), hide_index=True, use_container_width=True)


def render_case(cid):
    cases = T("Cases")
    row = cases[cases["Case_ID"] == cid]
    if row.empty:
        st.error("Case not found.")
        return
    c = row.iloc[0]
    status = str(c["Status"])
    fl = T("Flags")
    f = fl[fl["Case_ID"] == cid] if not fl.empty else fl
    rules = sorted(set(f["Rule_ID"].astype(str))) if not f.empty else []
    ai = ai_rows().get(str(c.get("Latest_AI_Call_ID")), {})
    sev = str(c.get("Max_Severity", ""))
    st.markdown(f'<div class="card"><b style="font-size:1.1rem">{cid}</b> &nbsp; {chip(CASE_STATUS_PLAIN.get(status, status), CASE_STATUS_COLOR.get(status, "#64748b"))} '
                f'{chip(sev, "#dc2626" if sev == "HARD" else "#d97706")} &nbsp; {c.get("Date")} · {c.get("Level")} · funds '
                f'{c.get("Fund_IDs")} · security {c.get("Security_ID")} · issue <b>{plain_rule(c.get("Root_Rule_ID"))}</b> · '
                f'est. impact {c.get("Est_NAV_Impact_bps")} bps · age {age_text(c.get("Created_At"))}</div>', unsafe_allow_html=True)
    t1, t2, t3, t4 = st.tabs(["🔎 Evidence", "🤖 AI recommendation", "✍️ Decision", "🕘 History"])
    with t1:
        evidence_panel(c, f)
    with t2:
        ai_panel(ai)
    with t3:
        if status == "CLOSED":
            st.success(f"Closed at {c.get('Closed_At')}: maker review {c.get('Latest_Review_ID')}, checker review "
                       f"{c.get('Checker_Review_ID', '—')}.")
        elif status == "PENDING_CHECK":
            checker_panel(c)
        else:
            maker_form(c, rules, ai)
    with t4:
        history_panel(cid)


def select_and_render(table, cols, key):
    if table.empty:
        st.info("Nothing to show for this selection.")
        return
    ev = st.dataframe(table[cols], hide_index=True, use_container_width=True, on_select="rerun",
                      selection_mode="single-row", key=key)
    rows = ev.selection.rows if ev is not None and hasattr(ev, "selection") else []
    rows = [i for i in rows if 0 <= i < len(table)]          # the list may have shrunk after a decision
    if rows:
        render_case(table.iloc[rows[0]]["Case_ID"])
    else:
        st.caption("Select a row to open the case.")


def with_ai_columns(df):
    m = ai_rows()
    df = df.copy()
    df["AI_Class"] = df["Latest_AI_Call_ID"].map(lambda x: m.get(str(x), {}).get("Classification", ""))
    df["AI_Conf"] = df["Latest_AI_Call_ID"].map(lambda x: m.get(str(x), {}).get("Confidence", ""))
    df["AI_Band"] = df["Latest_AI_Call_ID"].map(lambda x: m.get(str(x), {}).get("Confidence_Band", ""))
    return df

def case_icon(r):
    s = str(r.get("Status", ""))
    if s == "CLOSED":
        return "🟢"
    if s == "PENDING_CHECK":
        return "🟣"
    if s == "ESCALATED":
        return "🟠"
    return "🔴" if str(r.get("Max_Severity", "")) == "HARD" else "🟡"

# ---------------------------------------------------------------------------- dashboard helpers (Control Tower v3.1)
MATRIX_SCALE = [[0.0, "#15803d"], [0.25, "#15803d"], [0.25, "#1d4ed8"], [0.5, "#1d4ed8"],
                [0.5, "#b45309"], [0.75, "#b45309"], [0.75, "#b91c1c"], [1.0, "#b91c1c"]]


def style(fig, height=320, title=None, **kw):
    has_legend = any(getattr(t, "showlegend", None) is not False and getattr(t, "name", None) for t in fig.data) and len(fig.data) > 1
    top = (40 if title else 12) + (34 if has_legend else 0)
    fig.update_layout(
        template="plotly_white", height=height + (top - 16), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#ffffff",
        font=dict(family="Inter, Segoe UI, sans-serif", size=12, color="#0f172a"),
        margin=dict(l=10, r=10, t=top, b=10),
        legend=dict(orientation="h", x=0, xanchor="left", y=1.0, yanchor="bottom", bgcolor="rgba(0,0,0,0)",
                    font=dict(size=11)),
        hoverlabel=dict(bgcolor="#ffffff", font_color="#0f172a"))
    if title:
        fig.update_layout(title=dict(text=f"<b>{title}</b>", x=0, xanchor="left", y=1, yref="container", yanchor="top",
                                     pad=dict(t=10, l=4), font=dict(size=14, color="#0f172a")))
    fig.update_xaxes(gridcolor="#e2e8f0", zerolinecolor="#cbd5e1", linecolor="#cbd5e1")
    fig.update_yaxes(gridcolor="#e2e8f0", zerolinecolor="#cbd5e1", linecolor="#cbd5e1")
    return fig


def tiles(items):
    cols = st.columns(len(items))
    for col, (label, value, sub, color) in zip(cols, items):
        col.markdown(f'<div class="tile" style="border-top:3px solid {color}"><div class="l">{label}</div>'
                     f'<div class="v">{value}</div><div class="s">{sub}</div></div>', unsafe_allow_html=True)


def pipeline_html(day, exc, cday):
    rl, fl = T("Run_Log"), T("Flags")
    run = rl[(rl["Date"] == SEL_DATE) & (rl["Step"] == "FULL_PIPELINE")] if not rl.empty else rl
    ran = (not run.empty) and (run["Status"] == "SUCCESS").any()
    nfl = int((fl["Date"] == SEL_DATE).sum()) if not fl.empty else 0
    ok, n = ai_coverage(exc)
    closed = int((exc["Status"] == "CLOSED").sum()) if not exc.empty else 0
    pending = int((cday["Status"] == "PENDING_CHECK").sum()) if not cday.empty else 0
    rel = int((day["Fund_Day_Status"].astype(str).str.upper() == "RELEASED").sum())
    steps = [("Feeds", "✅" if ran else "▫️"), (f"Rules {nfl} flags", "✅" if ran else "▫️"),
             (f"AI {ok}/{n}", "✅" if ok == n else "⏳"), (f"Maker-checker {closed}/{n} · {pending} pending", "✅" if closed == n else "⏳"),
             (f"Released {rel}/{len(day)}", "✅" if rel == len(day) else "⏳")]
    return '<div class="pipe">' + "".join(f"<span>{i} {t}</span>" for t, i in steps) + "</div>"


def control_matrix(day, exc):
    controls = ["Prices", "Corp. actions", "Fees", "Expected NAV", "Attribution", "Release"]
    z, txt = [], []
    for _, r in day.iterrows():
        f = r["Fund_ID"]
        mine = exc[exc["Fund_IDs"].astype(str).str.split(",").apply(lambda x: f in x)] if not exc.empty else exc

        def case_cell(prefix):
            m = mine[mine["Root_Rule_ID"].astype(str).str.startswith(prefix)] if not mine.empty else mine
            if m.empty:
                return 0, "OK"
            op = m[m["Status"] != "CLOSED"]
            if op.empty:
                return 1, f"{len(m)} resolved"
            return (3 if (op["Max_Severity"] == "HARD").any() else 2), f"{len(op)} open"

        cells = [case_cell("P"), case_cell("C"), case_cell("F")]
        dev = num(r.get("Dev_vs_Expected_bps"))
        cells.append((3, "n/a") if dev is None else ((2 if truthy(r.get("N01")) else 0), f"{dev:+.0f} bps"))
        res, prev = num(r.get("Attr_Residual_1e4")), num(r.get("Prev_NAV_1e4"))
        rb = None if res is None or not prev else res / prev * 10000
        cells.append((3, "n/a") if rb is None else ((2 if truthy(r.get("N04")) else 0), f"{rb:+.1f} bps"))
        s = str(r.get("Fund_Day_Status", "")).upper()
        cells.append({"RELEASED": (0, "Published"), "READY": (1, "Ready to publish"), "IN_REVIEW": (2, "Under review"), "BLOCKED": (3, "Blocked")}.get(s, (2, s or "—")))
        z.append([c[0] for c in cells])
        txt.append([c[1] for c in cells])
    fig = go.Figure(go.Heatmap(z=z, x=controls, y=list(day["Fund_ID"]), text=txt, texttemplate="%{text}", zmin=0, zmax=3,
                               colorscale=MATRIX_SCALE, showscale=False, xgap=3, ygap=3, textfont=dict(color="white", size=11),
                               hovertemplate="%{y} · %{x}: %{text}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(side="top")
    style(fig, 320)
    fig.update_layout(margin=dict(l=8, r=8, t=40, b=8))   # room for the column labels at the top
    return fig


def deviation_chart(day):
    dev, band, y = numcol(day, "Dev_vs_Expected_bps"), numcol(day, "Band_bps"), day["Fund_ID"]
    colors = ["#64748b" if pd.isna(d) else ("#dc2626" if abs(d) > b else "#16a34a") for d, b in zip(dev, band.fillna(0))]
    fig = go.Figure(go.Bar(x=dev.fillna(0), y=y, orientation="h", marker_color=colors, name="Actual − expected",
                           text=["n/a" if pd.isna(d) else f"{d:+.0f}" for d in dev], textposition="outside"))
    for sign, show in ((1, True), (-1, False)):
        fig.add_trace(go.Scatter(x=sign * band, y=y, mode="markers", name="± band", showlegend=show,
                                 marker=dict(symbol="line-ns-open", size=22, color="#94a3b8", line=dict(width=2))))
    fig.add_vline(x=0, line_color="#94a3b8", line_width=1)
    fig.update_yaxes(autorange="reversed")
    return style(fig, 320)


def trend_chart(nav):
    df = nav[nav["Date"] <= SEL_DATE].copy()
    df["NAV"] = numcol(df, "NAV_1e4") / 10000
    piv = df.pivot_table(index="Date", columns="Fund_ID", values="NAV", aggfunc="last").sort_index().tail(20)
    reb = piv.apply(lambda s: s / s.dropna().iloc[0] * 100 if s.notna().any() else s)
    fig = go.Figure([go.Scatter(x=reb.index, y=reb[f], name=f, mode="lines", line=dict(width=2, color=SERIES_COLORS[i % 6]))
                     for i, f in enumerate(reb.columns)])
    return style(fig, 260, "NAV trend · last 20 days (rebased to 100)")


def donut(cday):
    if cday.empty:
        labels, values, colors, total = ["No cases"], [1], ["#334155"], 0
    else:
        vc = cday["Status"].value_counts()
        labels, values, total = list(vc.index), list(vc.values), int(vc.sum())
        colors = [CASE_STATUS_COLOR.get(s, "#64748b") for s in labels]
    fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.62, marker=dict(colors=colors), textinfo="value", sort=False))
    fig.add_annotation(text=f"<b>{total}</b><br>cases", showarrow=False, font=dict(size=14))
    return style(fig, 260, "Cases by status")


def gauge(ok, n):
    pct = ok / n * 100 if n else 100.0
    fig = go.Figure(go.Indicator(mode="gauge+number", value=pct, number={"suffix": "%"},
                                 gauge={"axis": {"range": [0, 100]}, "bar": {"color": "#3b82f6"},
                                        "steps": [{"range": [0, 60], "color": "rgba(220,38,38,.25)"},
                                                  {"range": [60, 90], "color": "rgba(217,119,6,.25)"},
                                                  {"range": [90, 100], "color": "rgba(22,163,74,.25)"}]}))
    return style(fig, 260, f"AI coverage · {ok}/{n} cases" if n else "AI coverage · no cases")


def top_bar(day, exc, cday):
    now = datetime.now(IST)
    env_col = "#16a34a" if ENV_MODE == "live" else "#7c3aed"
    dl_v, dl_s = deadline_info()
    dl = f'⏱ {dl_v} <span style="opacity:.75;font-weight:400">{dl_s}</span>'
    st.markdown(f'<div class="topbar">{chip(ENV.get("label", env_key).upper(), env_col)}<b>NAV date {SEL_DATE}</b>'
                f'<span class="dl">{dl}</span><span class="small">updated {now:%H:%M:%S} IST</span></div>', unsafe_allow_html=True)


def operate_panel():
    u = me()
    can = role_of(u) in ("ACCOUNTANT", "SENIOR")
    if ENV_MODE == "live":
        n_inj = st.number_input("Demo errors to plant (private answer key)", min_value=0, max_value=3, value=0, step=1)
        if st.button("⚡ Fetch & process latest trading day", type="primary", disabled=not can, use_container_width=True):
            finish(api("dispatch_live", {"inject": int(n_inj)}))
    elif st.button("▶ Process next replay date", type="primary", disabled=not can, use_container_width=True):
        finish(api("run_next", {}))
    if st.button("🤖 Retry AI on failed cases", disabled=not can, use_container_width=True):
        finish(api("retry_ai", {}))
    if not can:
        st.caption("Sign in with a registered reviewer account to operate the pipeline.")


def nav_board(day):
    snaps = T("NAV_Snapshots")
    cap = {r["Fund_ID"]: r.get("NAV_1e4_At_Capture") for _, r in snaps[snaps["Date"] == SEL_DATE].iterrows()} if not snaps.empty else {}
    cols = st.columns(len(day))
    for col, (_, r) in zip(cols, day.iterrows()):
        s = str(r.get("Fund_Day_Status", "")).upper()
        colr = FUND_STATUS_COLOR.get(s, "#64748b")
        nav, prev = num(r.get("NAV_1e4")), num(r.get("Prev_NAV_1e4"))
        if nav is not None and prev:
            d_rs, d_bps = (nav - prev) / 10000, (nav / prev - 1) * 10000
            c = "#16a34a" if d_rs >= 0 else "#dc2626"
            chg = f'<span style="color:{c};font-weight:700">{"▲" if d_rs >= 0 else "▼"} ₹{abs(d_rs):,.4f} ({d_bps:+.1f} bps)</span>'
        else:
            chg = '<span>no previous NAV</span>'
        na = num(r.get("Net_Assets_Paise"))
        aum = "—" if na is None else f"₹{na / 1e9:,.2f} cr"
        cap_nav = cap.get(r["Fund_ID"])
        cap_txt = "" if cap_nav is None or num(cap_nav) == nav else f" · at capture {nav_text(cap_nav)}"
        col.markdown(
            f'<div class="tile" style="border-left:5px solid {colr}">'
            f'<div class="l">{r["Fund_ID"]} · {str(r.get("Fund_Name", ""))[:30]}</div>'
            f'<div class="v">{nav_text(r.get("NAV_1e4"))}</div>'
            f'<div class="s">{chg}</div>'
            f'<div class="s">Net assets {aum} · {chip(FUND_STATUS_PLAIN.get(s, s or "—"), colr)}</div>'
            f'<div class="s">Expected {nav_text(r.get("Expected_NAV_1e4"))} {cap_txt}</div>'
            f'</div>', unsafe_allow_html=True)

CT_VIEWS = ["🧭 Overview", "📊 NAV checks", "⚙️ Workflow", "🕘 Activity"]

def render_stock_contributions(r):
    """Stock-by-stock split of the waterfall's 'Market move' (and 'Dividends') bar for one fund-day."""
    pos, sec = T("Positions"), T("Securities")
    p = pos[(pos["Date"] == r["Date"]) & (pos["Fund_ID"] == r["Fund_ID"])].copy() if not pos.empty else pos
    units, prev_nav = num(r.get("Units_Milli")), num(r.get("Prev_NAV_1e4"))
    eff = numcol(p, "Market_Effect_Paise") if not p.empty else pd.Series(dtype=float)
    if p.empty or not units or not prev_nav or eff.dropna().empty:
        st.caption("Stock-level breakdown not available (NAV not computable, or no previous day).")
        return
    comp = dict(zip(sec["Security_ID"], sec["Company_Name"])) if not sec.empty else {}
    prev_val = numcol(p, "Prev_Qty") * numcol(p, "Prev_Price_Paise")
    sf = numcol(p, "Split_Factor_Today").fillna(1)
    v = pd.DataFrame({
        "Stock": p["Security_ID"], "Company": p["Security_ID"].map(comp),
        "Weight yesterday %": prev_val / prev_val.sum() * 100,
        "Price change %": (numcol(p, "Selected_Price_Paise") * sf / numcol(p, "Prev_Price_Paise") - 1) * 100,
        "Market move (₹/unit)": eff * 10 / units,
        "Dividends (₹/unit)": numcol(p, "Expected_Div_Paise").fillna(0) * 10 / units,
        "Split / bonus today": np.where(sf != 1, sf.map(lambda x: f"{x:g}:1"), ""),
    })
    v["Contribution (bps)"] = (v["Market move (₹/unit)"] + v["Dividends (₹/unit)"]) / (prev_nav / 10000) * 10000
    v = v.sort_values("Contribution (bps)").reset_index(drop=True)

    st.markdown("**Which stocks moved the NAV?** · contribution of each holding to today's change")
    c1, c2 = st.columns([4, 6])
    fig = go.Figure(go.Bar(x=v["Contribution (bps)"], y=v["Stock"], orientation="h",
                           marker_color=np.where(v["Contribution (bps)"] >= 0, "#16a34a", "#dc2626"),
                           text=[f"{x:+.1f}" for x in v["Contribution (bps)"]], textposition="outside"))
    fig.add_vline(x=0, line_color="#94a3b8", line_width=1)
    c1.plotly_chart(style(fig, 40 + 28 * len(v), "Contribution to NAV change (bps)"), use_container_width=True,
                    config={"displayModeBar": False})
    c2.dataframe(v, hide_index=True, use_container_width=True, height=40 + 35 * len(v), column_config={
        "Weight yesterday %": st.column_config.NumberColumn(format="%.1f"),
        "Price change %": st.column_config.NumberColumn(format="%+.2f"),
        "Market move (₹/unit)": st.column_config.NumberColumn(format="%+.4f"),
        "Dividends (₹/unit)": st.column_config.NumberColumn(format="%+.4f"),
        "Contribution (bps)": st.column_config.NumberColumn(format="%+.1f")})
    tot_m, tot_d = v["Market move (₹/unit)"].sum(), v["Dividends (₹/unit)"].sum()
    bar_m, bar_d = (num(r.get("Attr_Market_1e4")) or 0) / 10000, (num(r.get("Attr_Income_1e4")) or 0) / 10000
    st.caption(f"Reconciliation: stocks add up to {tot_m:+.4f} ₹/unit market move (waterfall bar {bar_m:+.4f}) and "
               f"{tot_d:+.4f} ₹/unit dividends (bar {bar_d:+.4f}); any difference is rounding to ₹0.0001. "
               "Price changes are adjusted for splits and bonuses going ex today.")
              
def control_tower_body():
    nav, funds, cases = T("NAV_Runs"), T("Funds"), T("Cases")
    day = nav[nav["Date"] == SEL_DATE].copy() if (not nav.empty and SEL_DATE) else pd.DataFrame()
    if day.empty:
        st.info("No NAV rows for the selected date.")
        return
    if not funds.empty:
        day = day.merge(funds[["Fund_ID", "Fund_Name"]], on="Fund_ID", how="left")
    day = day.sort_values("Fund_ID").reset_index(drop=True)
    cday = cases[cases["Date"] == SEL_DATE] if not cases.empty else cases
    exc = cday[cday["Case_Type"] == "EXCEPTION"] if not cday.empty else cday

    # ---- always visible: status bar + four key tiles
    top_bar(day, exc, cday)
    if "Expected_Frozen_At" in day and (day["Expected_Frozen_At"].astype(str).str.strip() == "").all():
        st.info("Warm-up date: clean history used to estimate beta and the expected-NAV band; not checked by the rules. "
                + ("Use ⚙ Operate → Fetch & process latest trading day." if ENV_MODE == "live" else "Select a test date in the sidebar."))
    status = day["Fund_Day_Status"].astype(str).str.upper()
    open_m = (exc["Status"] != "CLOSED") if not exc.empty else pd.Series(dtype=bool)
    hard_open = int((open_m & (exc["Max_Severity"] == "HARD")).sum()) if not exc.empty else 0
    pending = int((cday["Status"] == "PENDING_CHECK").sum()) if not cday.empty else 0
    tiles([("Released", f"{int((status == 'RELEASED').sum())}/{len(day)}", f"{int((status == 'READY').sum())} ready for release", "#16a34a"),
           ("Blocked", int((status == "BLOCKED").sum()), "hard rule or NAV not computable", "#dc2626"),
           ("Open exceptions", int(open_m.sum()) if not exc.empty else 0, f"{hard_open} HARD · {len(exc)} raised today", "#d97706"),
           ("Awaiting checker", pending, "maker proposals", "#7c3aed")])

    st.markdown('<div style="height:14px"></div>', unsafe_allow_html=True)
    view = st.segmented_control("View", CT_VIEWS, default=CT_VIEWS[0], key="ct_view", label_visibility="collapsed") or CT_VIEWS[0]
    st.markdown('<div style="height:6px"></div>', unsafe_allow_html=True)

    # ---- 1. Overview: NAV per unit + control matrix
    if view == CT_VIEWS[0]:
        st.markdown("**NAV per unit** · change vs previous business day")
        nav_board(day)
        st.markdown('<div style="height:14px"></div>', unsafe_allow_html=True)
        st.markdown("**Control matrix** &nbsp; " + chip("OK", "#15803d") + " " + chip("Resolved / ready", "#1d4ed8") + " "
                    + chip("Review", "#b45309") + " " + chip("Critical", "#b91c1c"), unsafe_allow_html=True)
        st.plotly_chart(control_matrix(day, exc), use_container_width=True, config={"displayModeBar": False})

    # ---- 2. NAV checks: expected-NAV control, trend, administrator reconciliation
    elif view == CT_VIEWS[1]:
        dev, band = numcol(day, "Dev_vs_Expected_bps"), numcol(day, "Band_bps")
        moves = numcol(day, "NAV_Change_bps").abs()
        unx = (numcol(day, "Attr_Residual_1e4") / numcol(day, "Prev_NAV_1e4") * 10000).abs()
        tiles([("Outside expected band", int((dev.abs() > band).sum()), "funds", "#0891b2"),
               ("Largest unexplained move", "—" if unx.dropna().empty else f"{unx.max():.1f} bps", "NAV change not explained by market, dividends, fees", "#3b82f6"),
               ("Largest NAV move", "—" if moves.dropna().empty else f"{moves.max():.0f} bps", "vs previous business day", "#a78bfa")])
        c1, c2 = st.columns([5, 5])
        c1.markdown("**Actual NAV vs frozen expected NAV (bps)** &nbsp; " + chip("inside band", "#16a34a") + " "
                    + chip("outside band", "#dc2626"), unsafe_allow_html=True)
        c1.plotly_chart(deviation_chart(day), use_container_width=True, config={"displayModeBar": False})
        c2.markdown("**NAV trend** · last 20 days, rebased to 100")
        c2.plotly_chart(style(trend_chart(nav), 320), use_container_width=True, config={"displayModeBar": False})
        st.markdown("**Why did the NAV move?** · yesterday's NAV to today's, by driver")
        f_sel = st.selectbox("Fund", list(day["Fund_ID"]), key="ct_wf_fund",
                             format_func=lambda f: f"{f} · {dict(zip(day['Fund_ID'], day.get('Fund_Name', day['Fund_ID'])))[f]}")
        mini_waterfall(day[day["Fund_ID"] == f_sel].iloc[0], height=360)
        render_stock_contributions(day[day["Fund_ID"] == f_sel].iloc[0])

    # ---- 3. Workflow: pipeline, case status, AI coverage
    elif view == CT_VIEWS[2]:
        ok, n = ai_coverage(exc)
        st.markdown("**Pipeline for this date**")
        st.markdown(pipeline_html(day, exc, cday), unsafe_allow_html=True)
        c4, c5 = st.columns(2)
        c4.plotly_chart(donut(cday), use_container_width=True, config={"displayModeBar": False})
        c5.plotly_chart(gauge(ok, n), use_container_width=True, config={"displayModeBar": False})

    # ---- 4. Activity
    else:
        ev = events()
        if ev.empty:
            st.caption("No activity yet.")
        else:
            st.dataframe(ev.head(25), hide_index=True, use_container_width=True, height=460)
# ---------------------------------------------------------------------------- pages
def page_control_tower():
    flash()
    left, right = st.columns([5, 1])
    auto = left.toggle("Live auto-refresh (30 s)", value=True, key="ct_auto")
    with right.popover("⚙ Operate", use_container_width=True):
        operate_panel()

    @st.fragment(run_every=30 if auto else None)
    def body():
        control_tower_body()

    body()

def page_cases():
    flash()
    cases = T("Cases")
    if cases.empty:
        st.info("No cases yet.")
        return
    exc_all = cases[cases["Case_Type"] == "EXCEPTION"].copy()
    fids = sorted(T("Funds")["Fund_ID"].tolist()) if not T("Funds").empty else []
    fb = st.columns([1.6, 3, 1.4, 1.2])
    scope = fb[0].segmented_control("Dates", ["Selected date", "All dates"], default="Selected date") or "Selected date"
    statuses = fb[1].multiselect("Status", list(CASE_STATUS_COLOR), default=["NEW", "AI_DONE", "ESCALATED", "PENDING_CHECK"])
    sev = fb[2].multiselect("Severity", ["HARD", "WARN"], default=["HARD", "WARN"])
    fund = fb[3].selectbox("Fund", ["All"] + fids)

    base = exc_all[exc_all["Date"] == SEL_DATE] if scope == "Selected date" else exc_all
    open_ = base[base["Status"] != "CLOSED"]
    ok, n = ai_coverage(base)
    created = pd.to_datetime(open_["Created_At"], errors="coerce") if not open_.empty else pd.Series(dtype="datetime64[ns]")
    imp_open = numcol(open_, "Est_NAV_Impact_bps")
    tiles([("Open cases", len(open_), f"{len(base)} in scope", "#d97706"),
           ("HARD open", int((open_["Max_Severity"] == "HARD").sum()) if not open_.empty else 0, "block release", "#dc2626"),
           ("Awaiting checker", int((base["Status"] == "PENDING_CHECK").sum()) if not base.empty else 0, "maker proposals", "#7c3aed"),
           ("No AI result", n - ok, "decide from evidence (G4)", "#64748b"),
           ("Oldest open", age_text(created.min()) if created.notna().any() else "—", "since case creation", "#0891b2"),
           ("Largest potential impact", "—" if imp_open.dropna().empty else f"{imp_open.max():,.0f} bps",
            "if the flagged value had been used", "#3b82f6")])

    q = base[base["Status"].isin(statuses) & base["Max_Severity"].isin(sev)].copy()
    if fund != "All" and not q.empty:
        q = q[q["Fund_IDs"].astype(str).str.split(",").apply(lambda x: fund in x)]
    st.markdown('<div style="height:14px"></div>', unsafe_allow_html=True)
    left, right = st.container(), st.container()
    sel_id = None
    with left:
        st.markdown(f"**Queue** · {len(q)} case(s)")
        if q.empty:
            st.info("No cases match these filters.")
        else:
            q = with_ai_columns(q)
            q["Issue"] = q["Root_Rule_ID"].map(plain_rule)
            q["AI view"] = q["AI_Class"].map(plain_label)
            q["State"] = q["Status"].map(lambda s: CASE_STATUS_PLAIN.get(str(s), str(s)))
            q["●"] = q.apply(case_icon, axis=1)
            q["Impact"] = numcol(q, "Est_NAV_Impact_bps")
            q["AI conf"] = pd.to_numeric(q["AI_Conf"], errors="coerce")
            q["_hard_first"] = (q["Max_Severity"] != "HARD").astype(int)
            q = q.sort_values(["_hard_first", "Impact"], ascending=[True, False]).reset_index(drop=True)
            cols = ["●", "Case_ID"] + (["Date"] if scope == "All dates" else []) + \
                   ["Issue", "Fund_IDs", "Security_ID", "Impact", "AI view", "AI conf", "State"]
            ev = st.dataframe(
                q[cols], hide_index=True, use_container_width=True, height=560, on_select="rerun",
                selection_mode="single-row", key="wb_tbl",
                column_config={
                    "●": st.column_config.TextColumn("", width="small"),
                    "Case_ID": st.column_config.TextColumn("Case"),
                    "Root_Rule_ID": st.column_config.TextColumn("Rule", width="small"),
                    "Fund_IDs": st.column_config.TextColumn("Funds"),
                    "Security_ID": st.column_config.TextColumn("Security"),
                    "Impact": st.column_config.NumberColumn("Impact (bps)", format="%.1f"),
                    "AI_Class": st.column_config.TextColumn("AI label"),
                    "AI conf": st.column_config.ProgressColumn("AI conf.", min_value=0.0, max_value=1.0, format="%.2f"),
                })
            rows = ev.selection.rows if ev is not None and hasattr(ev, "selection") else []
            sel_id = q.iloc[rows[0]]["Case_ID"] if rows and 0 <= rows[0] < len(q) else None
            st.caption("🔴 HARD open · 🟡 WARN open · 🟠 escalated · 🟣 awaiting checker · 🟢 closed")
    with right:
        if sel_id:
            render_case(sel_id)
        else:
            st.markdown("**Case detail**")
            st.markdown('<div class="card">Select a case in the queue to open its evidence, AI recommendation and decision form.</div>',
                        unsafe_allow_html=True)

def page_checker():
    header("Checker Queue", "Second approval: a SENIOR other than the maker confirms or returns each proposal")
    flash()
    cases = T("Cases")
    q = cases[cases["Status"] == "PENDING_CHECK"].copy() if not cases.empty else cases
    if q.empty:
        st.success("No proposals awaiting a checker.")
        return
    rv = T("Reviews")
    rmap = {str(r["Review_ID"]): r for _, r in rv.iterrows()} if not rv.empty else {}
    q["Maker"] = q.get("Pending_Review_ID", "").map(lambda x: who(rmap.get(str(x), {}).get("Reviewer_Email")))
    q["Proposal"] = q.get("Pending_Review_ID", "").map(lambda x: rmap.get(str(x), {}).get("Decision", ""))
    q["Proposed_At"] = q.get("Pending_Review_ID", "").map(lambda x: rmap.get(str(x), {}).get("Timestamp", ""))
    q = q.sort_values("Proposed_At").reset_index(drop=True)
    cols = [x for x in ["Case_ID", "Case_Type", "Date", "Fund_IDs", "Security_ID", "Max_Severity", "Maker", "Proposal", "Proposed_At"] if x in q.columns]
    select_and_render(q, cols, "checker_tbl")


def page_release():
    header("Release Desk", f"Fund-day release decisions for {SEL_DATE or '—'} (maker proposes, a different SENIOR confirms)")
    flash()
    nav, cases, rel = T("NAV_Runs"), T("Cases"), T("Release_Log")
    day = nav[nav["Date"] == SEL_DATE].copy() if not nav.empty else nav
    rc = cases[(cases["Date"] == SEL_DATE) & (cases["Case_Type"] == "RELEASE")].copy() if not cases.empty else cases
    if not day.empty:
        latest = rc.sort_values("Created_At").groupby("Fund_IDs").tail(1).set_index("Fund_IDs") if not rc.empty else pd.DataFrame()
        view = pd.DataFrame({"Fund": day["Fund_ID"], "NAV": day["NAV_1e4"].apply(nav_text), "Status": day["Fund_Day_Status"],
                             "Release case": day["Fund_ID"].map(lambda f: latest.loc[f, "Case_ID"] if f in latest.index else "— (exceptions open)"),
                             "Case status": day["Fund_ID"].map(lambda f: latest.loc[f, "Status"] if f in latest.index else ""),
                             "Recommendation": day["Fund_ID"].map(lambda f: str(latest.loc[f, "Final_Recommendation"])[:90] if f in latest.index else "")})
        st.dataframe(view, hide_index=True, use_container_width=True)
    st.markdown("#### Act on a release case")
    if not rc.empty:
        rc = with_ai_columns(rc).sort_values("Case_ID").reset_index(drop=True)
        select_and_render(rc, [x for x in ["Case_ID", "Fund_IDs", "Status", "Final_Recommendation", "AI_Conf"] if x in rc.columns], "rel_tbl")
    else:
        st.caption("Release cases appear once every exception case on a fund-day is closed.")
    st.markdown("#### Release log")
    if rel.empty:
        st.caption("No releases recorded.")
    else:
        r = rel.copy()
        r["Checker"] = r["Approved_By"].apply(who)
        r["Maker"] = r.get("Maker_Email", pd.Series("", index=r.index)).apply(who)
        r["NAV released"] = r["NAV_1e4_Released"].apply(nav_text)
        st.dataframe(r[[x for x in ["Release_ID", "Date", "Fund_ID", "Decision", "NAV released", "Maker", "Checker", "Approved_At",
                                    "Four_Eyes", "Reason"] if x in r.columns]].iloc[::-1], hide_index=True, use_container_width=True)


def page_performance():
    flash()
    nav, funds, cal = T("NAV_Runs"), T("Funds"), T("Calendar")
    if nav.empty:
        st.info("No NAV history yet.")
        return
    df = nav.copy()
    df["NAV"] = numcol(df, "NAV_1e4") / 10000
    dates = sorted(df.loc[df["NAV"].notna(), "Date"].unique())
    if len(dates) < 3:
        st.info("At least three dates are needed.")
        return
    ids = sorted(df["Fund_ID"].unique())
    names = dict(zip(funds["Fund_ID"], funds["Fund_Name"])) if not funds.empty else {}
    betas = dict(zip(funds["Fund_ID"], funds["Beta"])) if (not funds.empty and "Beta" in funds) else {}

    c1, c2, c3 = st.columns([4, 4, 2])
    d0, d1 = c1.select_slider("Period", options=dates, value=(dates[0], dates[-1]))
    sel = c2.multiselect("Funds", ids, default=ids) or ids
    one = c3.selectbox("Detail fund", sel)
    sub = df[(df["Date"] >= d0) & (df["Date"] <= d1) & df["Fund_ID"].isin(sel)]
    piv = sub.pivot_table(index="Date", columns="Fund_ID", values="NAV", aggfunc="last").sort_index()

    rows = []
    for f in piv.columns:
        s = piv[f].dropna()
        if len(s) < 3:
            continue
        r = s.pct_change().dropna()
        rows.append({"Fund": f, "Name": names.get(f, ""), "Return %": round((s.iloc[-1] / s.iloc[0] - 1) * 100, 2),
                     "Volatility %": round(r.std(ddof=1) * np.sqrt(252) * 100, 2),
                     "Max drawdown %": round((s / s.cummax() - 1).min() * 100, 2),
                     "Beta": num(betas.get(f)), "Days": len(s)})
    stats = pd.DataFrame(rows)
    n01 = int(sub["N01"].apply(truthy).sum()) if "N01" in sub else 0
    unx = (numcol(sub, "Attr_Residual_1e4") / numcol(sub, "Prev_NAV_1e4") * 10000).abs()
    if not stats.empty:
        best, worst = stats.loc[stats["Return %"].idxmax()], stats.loc[stats["Return %"].idxmin()]
        dd = stats.loc[stats["Max drawdown %"].idxmin()]
        tiles([("Best fund", f"{best['Return %']:+.2f}%", f"{best['Fund']} · {d0} → {d1}", "#16a34a"),
               ("Worst fund", f"{worst['Return %']:+.2f}%", worst["Fund"], "#dc2626"),
               ("Avg volatility", f"{stats['Volatility %'].mean():.1f}%", "annualised", "#3b82f6"),
               ("Worst drawdown", f"{dd['Max drawdown %']:.2f}%", dd["Fund"], "#d97706"),
               ("Band breaches", n01, "fund-days outside expected band (N01)", "#0891b2"),
               ("Avg unexplained move", "—" if unx.dropna().empty else f"{unx.mean():.2f} bps",
                "—" if unx.dropna().empty else f"max {unx.max():.1f} bps", "#7c3aed")])

    g1, g2 = st.columns([6, 4])
    reb = piv.apply(lambda s: s / s.dropna().iloc[0] * 100 if s.notna().any() else s)
    fr = go.Figure([go.Scatter(x=reb.index, y=reb[f], name=f, line=dict(color=SERIES_COLORS[i % 6], width=2))
                    for i, f in enumerate(reb.columns)])
    nf = cal[(cal["Date"] >= d0) & (cal["Date"] <= d1)].sort_values("Date") if not cal.empty else cal
    if not nf.empty:
        nc = numcol(nf, "Nifty_Close")
        if nc.notna().any():
            fr.add_trace(go.Scatter(x=nf["Date"], y=nc / nc.dropna().iloc[0] * 100, name="Nifty 50",
                                    line=dict(color="#e5e7eb", dash="dash", width=1.5)))
        test = cal.loc[cal.get("Day_Role", pd.Series("", index=cal.index)) == "TEST", "Date"]
        if not test.empty and d0 <= test.min() <= d1:
            fr.add_vline(x=test.min(), line_dash="dot", line_color="#94a3b8")
            fr.add_annotation(x=test.min(), y=1, yref="paper", text="test window", showarrow=False, yanchor="bottom", font=dict(size=10))
    g1.plotly_chart(style(fr, 330, "NAV rebased to 100 vs Nifty 50"), use_container_width=True, config={"displayModeBar": False})
    ddf = piv.apply(lambda s: s / s.cummax() - 1) * 100
    fd = go.Figure([go.Scatter(x=ddf.index, y=ddf[f], name=f, fill="tozeroy", line=dict(color=SERIES_COLORS[i % 6], width=1))
                    for i, f in enumerate(ddf.columns)])
    g2.plotly_chart(style(fd, 330, "Drawdown %"), use_container_width=True, config={"displayModeBar": False})

    g3, g4 = st.columns([4, 6])
    with g3:
        st.markdown("**Risk and return by fund**")
        if stats.empty:
            st.caption("Not enough data in this period.")
        else:
            st.dataframe(stats, hide_index=True, use_container_width=True, height=300,
                         column_config={"Return %": st.column_config.NumberColumn(format="%+.2f"),
                                        "Volatility %": st.column_config.NumberColumn(format="%.2f"),
                                        "Max drawdown %": st.column_config.NumberColumn(format="%.2f"),
                                        "Beta": st.column_config.NumberColumn(format="%.2f")})
    o = sub[sub["Fund_ID"] == one].sort_values("Date")
    exp, band = numcol(o, "Expected_NAV_1e4") / 10000, numcol(o, "Band_bps")
    breach = o["N01"].apply(truthy) if "N01" in o else pd.Series(False, index=o.index)
    fbd = go.Figure()
    fbd.add_trace(go.Scatter(x=o["Date"], y=exp * (1 + band / 10000), line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fbd.add_trace(go.Scatter(x=o["Date"], y=exp * (1 - band / 10000), fill="tonexty", fillcolor="rgba(59,130,246,.15)",
                             line=dict(width=0), name="Expected band"))
    fbd.add_trace(go.Scatter(x=o["Date"], y=exp, name="Expected (frozen)", line=dict(color="#3b82f6", dash="dot")))
    fbd.add_trace(go.Scatter(x=o["Date"], y=o["NAV"], name="Actual", mode="lines+markers", line=dict(color="#e5e7eb"),
                             marker=dict(color=np.where(breach, "#dc2626", "#e5e7eb"), size=np.where(breach, 10, 4))))
    g4.plotly_chart(style(fbd, 330, f"{one}: actual NAV vs expected band (red = breach)"),
                    use_container_width=True, config={"displayModeBar": False})

    g5, g6 = st.columns([6, 4])
    prev = numcol(o, "Prev_NAV_1e4")
    fa = go.Figure([go.Bar(x=o["Date"], y=numcol(o, c) / prev * 10000, name=nm, marker_color=col)
                    for c, nm, col in (("Attr_Market_1e4", "Market", "#3b82f6"), ("Attr_Income_1e4", "Income", "#16a34a"),
                                       ("Attr_Fees_1e4", "Fees", "#d97706"), ("Attr_Residual_1e4", "Unexplained", "#dc2626"))])
    fa.update_layout(barmode="relative")
    g5.plotly_chart(style(fa, 300, f"{one}: daily NAV move by driver (bps)"), use_container_width=True, config={"displayModeBar": False})
    dv, bd = numcol(o, "Dev_vs_Expected_bps"), numcol(o, "Band_bps")
    fk = go.Figure(go.Bar(x=o["Date"], y=dv, marker_color=np.where(dv.abs() > bd, "#dc2626", "#16a34a")))
    g6.plotly_chart(style(fk, 300, f"{one}: actual minus expected NAV (bps)"), use_container_width=True, config={"displayModeBar": False})


def page_realfund():
    header("Real-Fund Check · UTI Nifty 50 Index Fund (Direct, Growth)",
           "AMFI scheme code 120716 · shadow NAV from public prices compared with the official NAV")
    rf = T("RealFund_NAV")
    if rf.empty:
        st.info("No rows yet. Run the GitHub workflow in mode 'realfund' for this environment (see the setup guide).")
        return
    rf = rf.sort_values("Date")
    for c in ("Official_NAV", "Shadow_NAV", "Tracking_Diff_bps", "Break_Threshold_bps", "Portfolio_Return_bps", "TER_bps", "Coverage_Pct"):
        rf[c] = numcol(rf, c)
    fin = rf[rf["Status"].isin(["MATCH", "BREAK"])]
    last = rf.iloc[-1]
    thr = float(last["Break_Threshold_bps"]) if pd.notna(last["Break_Threshold_bps"]) else 25.0
    kpis([("Latest date", last["Date"], str(last["Status"])),
          ("Official NAV", "—" if pd.isna(last["Official_NAV"]) else f"₹{last['Official_NAV']:,.4f}", str(last.get("Official_Source", ""))[:40]),
          ("Shadow NAV", f"₹{last['Shadow_NAV']:,.4f}", str(last["Method"])[:40]),
          ("Mean |difference|", f"{fin['Tracking_Diff_bps'].abs().mean():.1f} bps" if len(fin) else "—", f"{len(fin)} compared days"),
          ("Max |difference|", f"{fin['Tracking_Diff_bps'].abs().max():.1f} bps" if len(fin) else "—", f"threshold ±{thr:.0f} bps"),
          ("Breaks", int((fin["Status"] == "BREAK").sum()), "days above threshold")])
    f1 = go.Figure()
    f1.add_trace(go.Scatter(x=rf["Date"], y=rf["Official_NAV"], name="Official NAV (AMFI)", line=dict(color="#f59e0b", width=2.5)))
    f1.add_trace(go.Scatter(x=rf["Date"], y=rf["Shadow_NAV"], name="Shadow NAV (our calculation)", line=dict(color="#60a5fa", width=2, dash="dot")))
    f1.update_layout(height=340, margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.2), yaxis_title="₹ per unit")
    st.plotly_chart(f1, use_container_width=True)
    f2 = go.Figure(go.Bar(x=fin["Date"], y=fin["Tracking_Diff_bps"],
                          marker_color=np.where(fin["Status"] == "BREAK", "#dc2626", "#16a34a")))
    f2.add_hrect(y0=-thr, y1=thr, fillcolor="rgba(22,163,74,.08)", line_width=0)
    f2.update_layout(height=300, title="Official minus shadow (bps); green band = tolerance", margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(f2, use_container_width=True)
    st.dataframe(rf.iloc[::-1], hide_index=True, use_container_width=True)
    with st.expander("Method and limitations"):
        st.markdown(
            "- **Shadow NAV(t)** = official NAV(t−1) × (1 + portfolio return(t) − TER × days / 365). It is re-anchored to the official NAV daily, so errors do not accumulate.\n"
            "- **HOLDINGS method**: weights from the AMC's monthly portfolio (file `f6_portfolio.csv`), drift-adjusted with Yahoo prices, plus dividends going ex. "
            "**INDEX method** (no portfolio file): Nifty 50 price return, which excludes dividends, so ex-dividend days show larger differences.\n"
            "- This is a reasonableness check, not a reconstruction: units, cash and daily flows are not public, and Yahoo closes can differ from NSE's official close.\n"
            "- The TER is a configurable input; confirm it from the AMC's latest TER disclosure.")


DQ_VIEWS = ["📊 Source scorecard", "🔎 Security drill-down", "📅 Exceptions over time"]
SRC_COLOR = {"A": "#3b82f6", "B": "#16a34a", "C": "#f59e0b"}
SRC_NAME = {"A": "A · exchange close (primary)", "B": "B · vendor feed", "C": "C · vendor feed"}
SEL_COLOR = {"A": "#3b82f6", "MEDIAN": "#a78bfa", "B": "#16a34a", "C": "#f59e0b", "REVIEWER": "#22d3ee", "NONE": "#dc2626"}
PRICE_RULES = [("P01", "Missing"), ("P03", "Stale"), ("P04", "Fat-finger"), ("P05", "Variance")]


def cfg_value(key, default):
    cfg = T("Config")
    if cfg.empty or "Value" not in cfg:
        return default
    v = cfg.loc[cfg["Param_Key"] == key, "Value"]
    x = num(v.iloc[0]) if len(v) else None
    return default if x is None else x


def page_quality():
    flash()
    pr, fl, cal = T("Prices"), T("Flags"), T("Calendar")
    if pr.empty:
        st.info("No price data yet.")
        return
    dates = sorted(d for d in pr["Date"].unique() if d)
    role = cal.get("Day_Role", pd.Series("", index=cal.index)) if not cal.empty else pd.Series(dtype=str)
    test = sorted(d for d in cal.loc[role == "TEST", "Date"] if d in set(dates)) if not cal.empty else []
    default = (test[0], test[-1]) if test else (dates[0], dates[-1])
    c1, c2 = st.columns([2, 3])
    d0, d1 = c1.select_slider("Period", options=dates, value=default, key="dq_period")
    view = c2.segmented_control("View", DQ_VIEWS, default=DQ_VIEWS[0], key="dq_view") or DQ_VIEWS[0]
    tol = cfg_value("PRICE_VAR_TOL_BPS", 30.0)
    p = pr[(pr["Date"] >= d0) & (pr["Date"] <= d1)].copy()
    f = fl[(fl["Date"] >= d0) & (fl["Date"] <= d1)].copy() if not fl.empty else fl
    cm = numcol(p, "Clean_Median")
    for s in "ABC":
        p[f"dev_{s}"] = (numcol(p, f"Price_{s}_Paise") - cm).abs() / cm * 10000
    st.caption("Price levels show the final state after next-day vendor restatements; exception counts are as captured on the day. "
               f"Consensus = median of valid, non-stale, non-fat-finger sources; tolerance ±{tol:.0f} bps.")
    if view == DQ_VIEWS[0]:
        dq_scorecard(p, f, tol)
    elif view == DQ_VIEWS[1]:
        dq_drilldown(p, f, tol)
    else:
        dq_timeline(p, f)


def dq_scorecard(p, f, tol):
    n = len(p)
    sel = p["Selected_Source"].astype(str) if "Selected_Source" in p else pd.Series("", index=p.index)
    agree = ((p["dev_A"] <= tol) & (p["dev_B"] <= tol) & (p["dev_C"] <= tol)).mean() * 100 if n else 0.0
    rows = []
    for s in "ABC":
        valid = p[f"Valid_{s}"].apply(truthy) if f"Valid_{s}" in p else numcol(p, f"Price_{s}_Paise").notna()
        dev = p[f"dev_{s}"].dropna()
        fs = f[f["Source"] == s] if not f.empty else f
        r = {"Source": SRC_NAME[s],
             "Availability %": round(valid.mean() * 100, 2) if n else None,
             "Median |dev| bps": round(dev.median(), 2) if len(dev) else None,
             "95th pct |dev| bps": round(dev.quantile(0.95), 2) if len(dev) else None,
             "Within tolerance %": round((dev <= tol).mean() * 100, 2) if len(dev) else None}
        for rid, nm in PRICE_RULES:
            r[nm] = int((fs["Rule_ID"] == rid).sum()) if not fs.empty else 0
        r["Exceptions / 1,000 prices"] = round(len(fs) / n * 1000, 2) if n else None
        rows.append(r)
    sc = pd.DataFrame(rows)
    vend = sc.iloc[1:]
    best = vend.loc[vend["Exceptions / 1,000 prices"].idxmin(), "Source"].split(" ·")[0] if len(vend) and vend["Exceptions / 1,000 prices"].notna().any() else "—"
    tiles([("Prices compared", f"{n:,}", f"{p['Security_ID'].nunique()} securities × {p['Date'].nunique()} days", "#3b82f6"),
           ("All three agree", f"{agree:.1f}%", f"within ±{tol:.0f} bps of consensus", "#16a34a"),
           ("Primary (A) used", f"{(sel == 'A').mean() * 100:.1f}%" if n else "—", "exchange close selected", "#3b82f6"),
           ("Vendor fallback", f"{sel.isin(['MEDIAN', 'B', 'C']).mean() * 100:.1f}%" if n else "—", "A excluded, B/C used", "#d97706"),
           ("No price selected", int((sel == "NONE").sum()), "needed reviewer confirmation", "#dc2626"),
           ("Most reliable vendor", best, "fewest exceptions per 1,000 prices", "#a78bfa")])
    st.markdown("**Source scorecard**")
    st.dataframe(sc, hide_index=True, use_container_width=True, column_config={
        "Availability %": st.column_config.ProgressColumn("Availability %", min_value=0.0, max_value=100.0, format="%.2f"),
        "Within tolerance %": st.column_config.ProgressColumn("Within tolerance %", min_value=0.0, max_value=100.0, format="%.2f")})
    g1, g2 = st.columns(2)
    fb = go.Figure([go.Box(y=p[f"dev_{s}"].clip(upper=100), name=s, marker_color=SRC_COLOR[s], boxmean=True, boxpoints=False)
                    for s in "ABC"])
    fb.add_hline(y=tol, line_dash="dot", line_color="#dc2626")
    g1.plotly_chart(style(fb, 320, f"Distance from consensus (bps, capped at 100) · red line = tolerance"),
                    use_container_width=True, config={"displayModeBar": False})
    fe = go.Figure([go.Bar(x=list("ABC"), y=[int(((f["Source"] == s) & (f["Rule_ID"] == rid)).sum()) if not f.empty else 0 for s in "ABC"],
                           name=nm) for rid, nm in PRICE_RULES])
    fe.update_layout(barmode="stack")
    g2.plotly_chart(style(fe, 320, "Exceptions by source and type"), use_container_width=True, config={"displayModeBar": False})
    g3, g4 = st.columns(2)
    daily = p.groupby("Date")[["dev_A", "dev_B", "dev_C"]].median()
    fd = go.Figure([go.Scatter(x=daily.index, y=daily[f"dev_{s}"], name=s, line=dict(color=SRC_COLOR[s], width=2)) for s in "ABC"])
    fd.add_hline(y=tol, line_dash="dot", line_color="#dc2626")
    g3.plotly_chart(style(fd, 300, "Daily median distance from consensus (bps)"), use_container_width=True, config={"displayModeBar": False})
    if n:
        mix = pd.crosstab(p["Date"], sel, normalize="index") * 100
        fm = go.Figure([go.Bar(x=mix.index, y=mix[c], name=c, marker_color=SEL_COLOR.get(c, "#64748b")) for c in mix.columns])
        fm.update_layout(barmode="stack")
        fm.update_yaxes(title="% of securities")
        g4.plotly_chart(style(fm, 300, "Which source priced the NAV each day"), use_container_width=True, config={"displayModeBar": False})


def dq_drilldown(p, f, tol):
    fs = f[f["Rule_ID"].astype(str).str.startswith("P")] if not f.empty else f
    counts = fs.groupby("Security_ID").size().sort_values(ascending=False) if not fs.empty else pd.Series(dtype=int)
    secs = list(counts.index) + sorted(set(p["Security_ID"]) - set(counts.index))
    if not secs:
        st.info("No securities in this period.")
        return
    sec = st.selectbox("Security", secs, format_func=lambda s: f"{s} · {int(counts.get(s, 0))} exception(s)", key="dq_sec")
    h = p[p["Security_ID"] == sec].sort_values("Date")
    fsec = fs[fs["Security_ID"] == sec] if not fs.empty else fs
    tiles([("Days", len(h), "in period", "#3b82f6"),
           ("Exceptions", len(fsec), "price rules P01–P07", "#d97706")] +
          [(f"Max |dev| {s}", "—" if h[f"dev_{s}"].dropna().empty else f"{h[f'dev_{s}'].max():,.1f} bps", SRC_NAME[s].split(" · ")[1], SRC_COLOR[s])
           for s in "ABC"])
    fig = go.Figure([go.Scatter(x=h["Date"], y=numcol(h, f"Price_{s}_Paise") / 100, name=f"Source {s}", mode="lines+markers",
                                line=dict(color=SRC_COLOR[s], width=2)) for s in "ABC"])
    fig.add_trace(go.Scatter(x=h["Date"], y=numcol(h, "Selected_Price_Paise") / 100, name="Selected", mode="markers",
                             marker=dict(symbol="diamond-open", size=11, color="#e5e7eb", line=dict(width=2))))
    fig.update_yaxes(title="₹ per share")
    st.plotly_chart(style(fig, 340, f"{sec}: price by source (final state)"), use_container_width=True, config={"displayModeBar": False})
    fd = go.Figure([go.Bar(x=h["Date"], y=h[f"dev_{s}"].clip(upper=100), name=s, marker_color=SRC_COLOR[s]) for s in "ABC"])
    fd.add_hline(y=tol, line_dash="dot", line_color="#dc2626")
    fd.update_layout(barmode="group")
    st.plotly_chart(style(fd, 280, f"{sec}: distance from consensus by day (bps, capped at 100)"),
                    use_container_width=True, config={"displayModeBar": False})
    st.markdown("**Exceptions captured on the day**")
    if fsec.empty:
        st.caption("None in this period.")
    else:
        cols = [x for x in ["Date", "Rule_ID", "Source", "Observed_Value", "Threshold_Value", "Est_NAV_Impact_bps", "Case_ID"] if x in fsec.columns]
        st.dataframe(rule_hits_display(fsec[cols].sort_values("Date")), hide_index=True, use_container_width=True)


def dq_timeline(p, f):
    if f.empty:
        st.info("No exceptions in this period.")
        return
    fp = f.copy()
    fp["Src"] = fp["Source"].where(fp["Source"].isin(list("ABC")), "Non-price rules")
    ct = pd.crosstab(fp["Date"], fp["Src"])
    colors = {**SRC_COLOR, "Non-price rules": "#64748b"}
    fig = go.Figure([go.Bar(x=ct.index, y=ct[c], name=c, marker_color=colors.get(c, "#64748b")) for c in ct.columns])
    fig.update_layout(barmode="stack")
    st.plotly_chart(style(fig, 320, "Exceptions per day by source"), use_container_width=True, config={"displayModeBar": False})
    with st.expander("Rule hits by date (heatmap)"):
        pv = f.pivot_table(index="Rule_ID", columns="Date", values="Flag_ID", aggfunc="count", fill_value=0)
        fh = go.Figure(go.Heatmap(z=pv.values, x=list(pv.columns), y=list(pv.index), colorscale="Reds", hoverongaps=False))
        st.plotly_chart(style(fh, 380), use_container_width=True, config={"displayModeBar": False})
    with st.expander("Reviewer-confirmed prices (G2)"):
        po = T("Price_Overrides")
        if po.empty:
            st.caption("None.")
        else:
            q = po.copy()
            q["Confirmed_By"] = q["Confirmed_By"].apply(who)
            st.dataframe(rupeeify(q.iloc[::-1]), hide_index=True, use_container_width=True)
    with st.expander("AI service reliability"):
        ai = T("AI_Decisions")
        if ai.empty:
            st.caption("No AI calls yet.")
        else:
            case_ai = ai[ai["Call_Type"] == "CASE"]
            col = "HTTP_Status_History" if "HTTP_Status_History" in case_ai else "HTTP_Status"
            codes = case_ai[col].astype(str).str.replace("|", ",", regex=False).str.split(",").explode().str.strip()
            codes = codes[codes != ""].value_counts()
            fc = go.Figure(go.Bar(x=codes.index.astype(str), y=codes.values, marker_color="#a78bfa"))
            st.plotly_chart(style(fc, 280, "AI call outcomes (HTTP status per attempt)"), use_container_width=True,
                            config={"displayModeBar": False})

def page_audit():
    header("Audit Trail", "Who did what, when and why: runs, AI calls, maker-checker decisions, confirmed prices and releases")
    ev = events()
    if ev.empty:
        st.info("No events yet.")
        return
    c1, c2 = st.columns([2, 3])
    types = c1.multiselect("Event types", sorted(ev["Type"].unique()), default=sorted(ev["Type"].unique()))
    q = c2.text_input("Search (case, fund, security, person)")
    v = ev[ev["Type"].isin(types)]
    if q:
        v = v[v.apply(lambda r: q.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
    st.dataframe(v, hide_index=True, use_container_width=True, height=560)
    st.download_button("Download as CSV", v.to_csv(index=False).encode(), file_name=f"navcr_audit_{env_key}.csv", mime="text/csv")

def page_holdings():
    flash()
    pos, sec, funds = T("Positions"), T("Securities"), T("Funds")
    p = pos[pos["Date"] == SEL_DATE].copy() if not pos.empty else pos
    if p.empty:
        st.info("No holdings for the selected date.")
        return
    names = dict(zip(funds["Fund_ID"], funds["Fund_Name"])) if not funds.empty else {}
    fids = sorted(p["Fund_ID"].unique())
    f = st.selectbox("Fund", ["All funds"] + fids, format_func=lambda x: x if x == "All funds" else f"{x} · {names.get(x, '')}")
    if f != "All funds":
        p = p[p["Fund_ID"] == f]
    comp = dict(zip(sec["Security_ID"], sec["Company_Name"])) if not sec.empty else {}
    sect = dict(zip(sec["Security_ID"], sec["Sector"])) if not sec.empty else {}
    price, prev = numcol(p, "Selected_Price_Paise"), numcol(p, "Prev_Price_Paise")
    view = pd.DataFrame({"Fund": p["Fund_ID"], "Security": p["Security_ID"], "Company": p["Security_ID"].map(comp),
                         "Sector": p["Security_ID"].map(sect), "Quantity": numcol(p, "Quantity"), "Price (₹)": price / 100,
                         "Day change %": (price * numcol(p, "Split_Factor_Today").fillna(1) / prev - 1) * 100,
                         "Value (₹ cr)": numcol(p, "Market_Value_Paise") / 1e9, "Weight %": numcol(p, "Weight_bps") / 100})
    view = view.sort_values("Value (₹ cr)", ascending=False).reset_index(drop=True)
    top = view.iloc[0]
    tiles([("Holdings", len(view), f"{view['Security'].nunique()} securities", "#3b82f6"),
           ("Market value", inr(view["Value (₹ cr)"].sum()) + " cr", f"as of {SEL_DATE}", "#16a34a"),
           ("Largest holding", str(top["Security"]), "—" if pd.isna(top["Weight %"]) else f"{top['Weight %']:.1f}% of {top['Fund']}", "#d97706"),
           ("Not priced", int(view["Price (₹)"].isna().sum()), "awaiting a confirmed price", "#dc2626")])
    st.markdown('<div style="height:10px"></div>', unsafe_allow_html=True)
    c1, c2 = st.columns([6, 4])
    c1.dataframe(view if f == "All funds" else view.drop(columns=["Fund"]), hide_index=True, use_container_width=True, height=460,
                 column_config={"Quantity": st.column_config.NumberColumn(format="%d"),
                                "Price (₹)": st.column_config.NumberColumn(format="%.2f"),
                                "Day change %": st.column_config.NumberColumn(format="%+.2f"),
                                "Value (₹ cr)": st.column_config.NumberColumn(format="%.2f"),
                                "Weight %": st.column_config.ProgressColumn(min_value=0.0, max_value=25.0, format="%.1f")})
    by = view.groupby("Sector")["Value (₹ cr)"].sum().sort_values(ascending=False)
    fig = go.Figure(go.Pie(labels=by.index, values=by.values, hole=0.55, textinfo="label+percent", showlegend=False))
    c2.plotly_chart(style(fig, 460, "Value by sector"), use_container_width=True, config={"displayModeBar": False})

def manual_ca_calendar():
    for path in ("manual_corp_actions.csv", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "manual_corp_actions.csv")):
        if os.path.exists(path):
            return pd.read_csv(path, dtype=str).fillna("")
    return pd.DataFrame()


def page_corporate_actions():
    flash()
    ca, pos, cases, sec = T("CorpActions"), T("Positions"), T("Cases"), T("Securities")
    comp = dict(zip(sec["Security_ID"], sec["Company_Name"])) if not sec.empty else {}
    c1, c2 = st.columns([3, 3])
    scope = c1.segmented_control("Period", ["Around selected date (±10 days)", "All dates"],
                                 default="Around selected date (±10 days)", key="ca_scope") or "All dates"
    types = c2.multiselect("Type", ["DIVIDEND", "SPLIT"], default=["DIVIDEND", "SPLIT"],
                           format_func=lambda t: "Dividend" if t == "DIVIDEND" else "Split / bonus")
    cad = ca[ca["CA_Type"].isin(types)].copy() if not ca.empty else ca
    if not cad.empty and scope.startswith("Around") and SEL_DATE:
        lo = (pd.Timestamp(SEL_DATE) - pd.Timedelta(days=10)).strftime("%Y-%m-%d")
        hi = (pd.Timestamp(SEL_DATE) + pd.Timedelta(days=10)).strftime("%Y-%m-%d")
        cad = cad[(cad["Ex_Date"] >= lo) & (cad["Ex_Date"] <= hi)]
    issue_cases = cases[cases["Root_Rule_ID"].isin(["C01", "C02", "C03", "C04"])] if not cases.empty else cases
    rows = []
    for _, a in cad.iterrows():
        s, ex, typ = a["Security_ID"], a["Ex_Date"], a["CA_Type"]
        terms = (f"₹{(num(a.get('DPS_Paise')) or 0) / 100:,.2f} per share" if typ == "DIVIDEND"
                 else f"{a.get('Ratio_New')}:{a.get('Ratio_Old')} split / bonus")
        base = {"Stock": s, "Company": comp.get(s, ""), "Type": "Dividend" if typ == "DIVIDEND" else "Split / bonus",
                "Terms": terms, "Ex-date": ex, "Pay date": a.get("Pay_Date", "") if typ == "DIVIDEND" else "—",
                "Source": str(a.get("Origin", "")).title()}
        p = pos[(pos["Date"] == ex) & (pos["Security_ID"] == s)] if not pos.empty else pos
        if p.empty:
            rows.append({**base, "Fund": "—", "Expected": "—", "Booked": "—", "Status": "Not held, or date not yet processed", "Issue raised": "—"})
            continue
        for _, r in p.iterrows():
            f = r["Fund_ID"]
            if typ == "DIVIDEND":
                exp, bk = num(r.get("Expected_Div_Paise")) or 0, num(r.get("Booked_Div_Paise")) or 0
                if exp == 0:
                    status = "—"
                elif abs(bk - exp) < 0.5:
                    paid = str(a.get("Pay_Date", "")) and SEL_DATE and str(a.get("Pay_Date")) <= SEL_DATE
                    status = "💰 Paid into cash" if paid else "⏳ Receivable until pay date"
                elif bk == 0:
                    status = "❌ Not booked"
                else:
                    status = "⚠️ Amount differs"
                exp_t, bk_t = inr(exp / 100), inr(bk / 100)
            else:
                sf = num(r.get("Split_Factor_Today")) or 1
                pq, q = num(r.get("Prev_Qty")), num(r.get("Quantity"))
                ok = pq is not None and q is not None and abs(q - pq * sf) < 0.5
                status = "✅ Quantity adjusted" if ok else "❌ Quantity not adjusted"
                exp_t = "—" if pq is None else f"{pq:,.0f} → {pq * sf:,.0f} shares"
                bk_t = "—" if q is None else f"{q:,.0f} shares"
            cs = issue_cases[(issue_cases["Date"] == ex) & (issue_cases["Security_ID"] == s) &
                             issue_cases["Fund_IDs"].astype(str).str.split(",").apply(lambda x: f in x)] if not issue_cases.empty else issue_cases
            flag = ", ".join(f"{c['Case_ID']} ({CASE_STATUS_PLAIN.get(str(c['Status']), c['Status'])})" for _, c in cs.iterrows()) or "—"
            rows.append({**base, "Fund": f, "Expected": exp_t, "Booked": bk_t, "Status": status, "Issue raised": flag})
    view = pd.DataFrame(rows)

    n_ev = len(cad)
    n_div = int((cad["CA_Type"] == "DIVIDEND").sum()) if n_ev else 0
    n_flag = int((view["Issue raised"] != "—").sum()) if not view.empty else 0
    recv = 0.0
    if not ca.empty and not pos.empty and SEL_DATE:
        live_div = ca[(ca["CA_Type"] == "DIVIDEND") & (ca["Ex_Date"] <= SEL_DATE) & (ca["Pay_Date"] > SEL_DATE)]
        for _, a in live_div.iterrows():
            pp = pos[(pos["Date"] == a["Ex_Date"]) & (pos["Security_ID"] == a["Security_ID"])]
            recv += float(numcol(pp, "Booked_Div_Paise").fillna(0).sum()) / 100
    tiles([("Events", n_ev, "in the selected period", "#3b82f6"),
           ("Dividends", n_div, "cash dividends going ex", "#16a34a"),
           ("Splits / bonuses", n_ev - n_div, "quantity adjustments", "#a78bfa"),
           ("Issues raised", n_flag, "fund-events flagged on the ex-date", "#dc2626"),
           ("Receivables outstanding", inr(recv), f"dividends ex but unpaid at {SEL_DATE}", "#d97706")])
    st.markdown('<div style="height:10px"></div>', unsafe_allow_html=True)
    if n_ev:
        colors = {"DIVIDEND": "#16a34a", "SPLIT": "#a78bfa"}
        fig = go.Figure([go.Scatter(x=g["Ex_Date"], y=g["Security_ID"], mode="markers", name="Dividend" if t == "DIVIDEND" else "Split / bonus",
                                    marker=dict(size=14, color=colors.get(t, "#64748b"), symbol="diamond" if t == "SPLIT" else "circle"))
                         for t, g in cad.groupby("CA_Type")])
        if SEL_DATE:
            fig.add_vline(x=SEL_DATE, line_dash="dot", line_color="#94a3b8")
        st.plotly_chart(style(fig, 80 + 30 * cad["Security_ID"].nunique(), "Corporate actions by ex-date (dotted line = valuation date)"),
                        use_container_width=True, config={"displayModeBar": False})
        st.markdown("**Event by fund: what should have been booked, and what was**")
        st.dataframe(view, hide_index=True, use_container_width=True)
        st.caption("Status shows the current books. Errors corrected after the ex-date (e.g. by a vendor restatement) show as booked; "
                   "'Issue raised' shows what the system flagged on the ex-date itself.")
    else:
        st.info("No corporate actions in this period.")
    up = manual_ca_calendar()
    if not up.empty:
        last_done = max(T("NAV_Runs")["Date"]) if not T("NAV_Runs").empty else ""
        up = up[up["Ex_Date"] > last_done]
        if not up.empty:
            st.markdown("**Announced, not yet ex** · from the manual corporate-action calendar")
            st.dataframe(up.rename(columns={"Security_ID": "Stock", "CA_Type": "Type", "Ex_Date": "Ex-date",
                                            "Ratio_New": "New", "Ratio_Old": "Old", "DPS_Rs": "Dividend ₹/share"}),
                         hide_index=True, use_container_width=True)

def deadline_info():
    """Countdown to the 11:00 PM NAV deadline: real time, or a clearly labelled demo clock."""
    if st.session_state.get("demo_clock") and SEL_DATE:
        t = st.session_state.get("demo_time") or _dt.time(21, 47)
        d = pd.Timestamp(SEL_DATE).date()
        now_n, sub_tail = _dt.datetime.combine(d, t), f"simulated evening of {SEL_DATE} · {t:%H:%M} IST"
    else:
        now_n = datetime.now(IST).replace(tzinfo=None)
        today = now_n.strftime("%Y-%m-%d")
        sub_tail = "today" if SEL_DATE == today else f"today · viewing {SEL_DATE}"
    secs = (_dt.datetime.combine(now_n.date(), _dt.time(23, 0)) - now_n).total_seconds()
    if secs <= 0:
        return "Passed", f"11:00 PM deadline · {sub_tail}"
    return f"{int(secs // 3600)}h {int(secs % 3600 // 60):02d}m", f"to the 11:00 PM deadline · {sub_tail}"

# ---------------------------------------------------------------------------- branding + executive summary
def brand_header():
    u = me()
    who_txt = (u["name"] or u["email"]) if u else "Not signed in"
    env_col = "#16a34a" if ENV_MODE == "live" else "#7c3aed"
    st.markdown(
        f'<div class="brand"><div class="bl"><span class="logo">◆</span><div>'
        f'<div class="bt">NAV Control Room</div><div class="bs">Daily NAV assurance · a correct NAV, on time, every day</div></div></div>'
        f'<div class="br">{chip(ENV.get("label", env_key), env_col)}'
        + (chip(f"DEMO CLOCK {st.session_state.get('demo_time', _dt.time(21, 47)):%H:%M}", "#d97706") if st.session_state.get("demo_clock") else "")
        + f'<span>NAV date <b>{SEL_DATE or "—"}</b></span>'
        f'<span>👤 {who_txt}</span></div></div>', unsafe_allow_html=True)


def stage_time(ts):
    try:
        return pd.Timestamp(ts).strftime("%H:%M")
    except Exception:
        return "—"


def page_executive():
    flash()
    nav, funds, cases = T("NAV_Runs"), T("Funds"), T("Cases")
    rl, rv, rel = T("Run_Log"), T("Reviews"), T("Release_Log")
    day = nav[nav["Date"] == SEL_DATE].copy() if (not nav.empty and SEL_DATE) else pd.DataFrame()
    if day.empty:
        st.info("No NAV data for the selected date.")
        return
    if not funds.empty:
        day = day.merge(funds[["Fund_ID", "Fund_Name"]], on="Fund_ID", how="left")
    day = day.sort_values("Fund_ID")
    cday = cases[cases["Date"] == SEL_DATE] if not cases.empty else cases
    exc = cday[cday["Case_Type"] == "EXCEPTION"] if not cday.empty else cday
    status = day["Fund_Day_Status"].astype(str).str.upper()
    published = int((status == "RELEASED").sum())
    open_exc = int((exc["Status"] != "CLOSED").sum()) if not exc.empty else 0
    critical = int(((exc["Status"] != "CLOSED") & (exc["Max_Severity"] == "HARD")).sum()) if not exc.empty else 0
    pending = int((cday["Status"] == "PENDING_CHECK").sum()) if not cday.empty else 0
    closed = int((exc["Status"] == "CLOSED").sum()) if not exc.empty else 0

    dl, dl_sub = deadline_info()

    if published == len(day):
        msg, col = f"All {len(day)} funds published.", "#16a34a"
    elif critical:
        msg, col = f"{critical} critical issue(s) are blocking publication.", "#dc2626"
    elif open_exc or pending:
        msg, col = f"{open_exc} issue(s) under review · {pending} awaiting second approval.", "#d97706"
    else:
        msg, col = f"{len(day) - published} fund(s) checked and ready to publish.", "#2563eb"
    st.markdown(f'<div class="exec-hero" style="border-left:8px solid {col}"><div class="eh-l">Today on the NAV desk · {SEL_DATE}</div>'
                f'<div class="eh-m">{msg}</div></div>', unsafe_allow_html=True)
    tiles([("Funds published", f"{published}/{len(day)}", "released after two approvals", "#16a34a"),
           ("Issues caught today", len(exc), f"{critical} critical · {open_exc} still open", "#d97706"),
           ("Awaiting second approval", pending, "proposals for a senior to confirm", "#7c3aed"),
           ("Time to deadline", dl, dl_sub, "#3b82f6")])

    # how today's NAV process ran
    pipe = rl[(rl["Date"] == SEL_DATE) & (rl["Step"] == "FULL_PIPELINE")] if not rl.empty else rl
    t_in = stage_time(pipe["Start_Time"].min()) if not pipe.empty else "—"
    t_chk = stage_time(pipe["End_Time"].max()) if not pipe.empty else "—"
    ids = set(cday["Case_ID"]) if not cday.empty else set()
    rvd = rv[rv["Case_ID"].isin(ids) & rv["Valid"].apply(truthy)] if not rv.empty else rv
    t_rev = stage_time(rvd["Timestamp"].max()) if not rvd.empty else "—"
    reld = rel[rel["Date"] == SEL_DATE] if not rel.empty else rel
    t_pub = stage_time(reld["Approved_At"].max()) if not reld.empty else "—"
    stages = [("Market close", "15:30", "NSE closing prices", True),
              ("Data received", t_in, "3 price sources, corporate actions, fees", t_in != "—"),
              ("Checks complete", t_chk, f"{len(exc)} issue(s) found automatically", t_chk != "—"),
              ("Human review", t_rev, f"{closed}/{len(exc)} issues closed by maker + checker", len(exc) == 0 or closed == len(exc)),
              ("Published", t_pub, f"{published}/{len(day)} funds released", published == len(day))]
    st.markdown("**How today's NAV process ran**")
    st.markdown('<div class="flow">' + "".join(
        f'<div class="fs {"ok" if done else "pend"}"><div class="ft">{t}</div><div class="fn">{n}</div><div class="fd">{d}</div></div>'
        for n, t, d, done in stages) + "</div>", unsafe_allow_html=True)
    st.caption("Times show when each step ran (IST).")

    c1, c2 = st.columns([6, 4])
    with c1:
        st.markdown("**Fund status**")
        rows = ""
        for _, r in day.iterrows():
            s = str(r.get("Fund_Day_Status", "")).upper()
            colr = FUND_STATUS_COLOR.get(s, "#64748b")
            n_iss = int(exc["Fund_IDs"].astype(str).str.split(",").apply(lambda x: r["Fund_ID"] in x).sum()) if not exc.empty else 0
            chg = num(r.get("NAV_Change_bps"))
            chg_txt = "—" if chg is None else f'<span style="color:{"#16a34a" if chg >= 0 else "#dc2626"}">{chg / 100:+.2f}%</span>'
            rows += (f'<tr><td><b>{r["Fund_ID"]}</b> · {r.get("Fund_Name", "")}</td><td>{nav_text(r.get("NAV_1e4"))}</td>'
                     f'<td>{chg_txt}</td><td>{n_iss}</td><td>{chip(FUND_STATUS_PLAIN.get(s, s or "—"), colr)}</td></tr>')
        st.markdown('<table class="xt"><tr><th>Fund</th><th>NAV per unit</th><th>Day change</th><th>Issues</th><th>Status</th></tr>'
                    + rows + "</table>", unsafe_allow_html=True)
    with c2:
        allx = cases[cases["Case_Type"] == "EXCEPTION"] if not cases.empty else cases
        if not allx.empty:
            vc = allx["Root_Rule_ID"].map(plain_rule).value_counts().head(8).sort_values()
            fig = go.Figure(go.Bar(x=vc.values, y=vc.index, orientation="h", marker_color="#60a5fa",
                                   text=vc.values, textposition="outside"))
            st.plotly_chart(style(fig, 300, "Issues caught so far, by type"), use_container_width=True, config={"displayModeBar": False})
        rf = T("RealFund_NAV")
        if not rf.empty:
            td = numcol(rf[rf["Status"].isin(["MATCH", "BREAK"])], "Tracking_Diff_bps").abs()
            if td.notna().any():
                st.markdown(f'<div class="card">🏛️ <b>Real-fund check:</b> our recomputed NAV for UTI Nifty 50 Index Fund '
                            f'differs from the official AMFI NAV by <b>{td.mean():.1f} bps on average</b> over {td.notna().sum()} days.</div>',
                            unsafe_allow_html=True)

# ---------------------------------------------------------------------------- Ask the Desk v2 (internal data + optional web)
OFFICIAL_DOMAINS = ("sebi.gov.in", "amfiindia.com", "nseindia.com", "bseindia.com", "rbi.org.in", "incometax.gov.in",
                    "gov.in", "nic.in", "utimf.com")
ESTABLISHED_DOMAINS = ("reuters.com", "bloomberg.com", "economictimes.indiatimes.com", "livemint.com", "business-standard.com",
                       "moneycontrol.com", "thehindubusinessline.com", "financialexpress.com", "cnbctv18.com")
REL_COLOR = {"HIGH": "#16a34a", "MEDIUM": "#d97706", "LOW": "#dc2626"}
TAGS = {"[Internal data]": "🟢 **Internal data** ·", "[Web]": "🌐 **Web** ·", "[Market feed]": "📈 **Market feed** ·", "[Reference]": "📚 **Reference** ·", "[General knowledge]": "⚪ **General knowledge** ·"}
ASSIST_DISCLAIMER = ("Informational only; not investment advice. Web content is third-party and unverified: confirm it at the "
                     "original source. The assistant cannot take actions; decisions are made only through maker-checker review.")
ASSIST_SYSTEM = """You are the NAV desk assistant inside the NAV Control Room dashboard of an Indian mutual fund house.
You may use two kinds of information:
1. INTERNAL DATA: the JSON data pack from the NAV Control Room Sheet. It is the book of record. For anything about our
   funds, NAVs, issues, approvals or releases, use ONLY this data and never contradict it.
2. WEB, only when a search tool is available: public facts such as regulations, market news or company announcements.
Start every paragraph with exactly one tag: [Internal data], [Web] or [General knowledge].
Use [General knowledge] only when neither the data pack nor a web result supports the statement, and keep it short.
If something is not available, say so plainly. Never guess a number.
When searching the web, search only for public facts. Never put fund names, case IDs, NAV figures or people's names
from the data pack into a search.
You are read-only: you cannot approve, override, confirm prices or release NAVs. The only dashboard pages are: Executive
Summary, Control Tower, Review Cases, Second Approval, Publish NAV, Holdings, Fund Performance, Real-Fund Check, Price
Sources, Audit Trail. Never invent a page name.
If a figure relates to a security listed in securities_with_open_issues_today, say it is under review and may change.
MARKET FEED: external_market_quotes holds delayed third-party quotes (Yahoo Finance, NSE and BSE). Use it only for
questions about current market prices or to compare with our internal price; tag such paragraphs [Market feed] and
always give the quote date.
REFERENCE LIBRARY: reference_library holds checked regulatory and definitional facts. For such questions, use it first,
tag the paragraph [Reference], and cite the entry id in brackets, e.g. (R1). Never change the wording of a figure in it.
Write for a busy operations professional: short, specific, plain business language, no rule codes. Never give investment advice."""
SUGGESTED_QUESTIONS = ["Summarise today for the head of operations", "What needs my action right now?",
                       "How has each fund's NAV moved over the last two weeks?",
                       "What is SEBI's deadline for publishing a scheme's NAV?"]


def cfg_text(key, default=""):
    cfg = T("Config")
    if cfg.empty or "Value" not in cfg:
        return default
    v = cfg.loc[cfg["Param_Key"] == key, "Value"]
    return str(v.iloc[0]).strip() if len(v) and str(v.iloc[0]).strip() else default


def _rs(v, scale=100, dp=2):
    x = num(v)
    return None if x is None else round(x / scale, dp)

@st.cache_data(ttl=300, show_spinner=False)
def market_quote(ticker):
    """Latest NSE and BSE close from Yahoo Finance (free, delayed, unverified)."""
    out = {}
    if not ticker:
        return out
    try:
        import yfinance as yf
        for label, t in (("NSE", ticker), ("BSE", ticker.replace(".NS", ".BO"))):
            h = yf.Ticker(t).history(period="5d", auto_adjust=False)
            if len(h) and not pd.isna(h["Close"].iloc[-1]):
                out[label] = {"close_rs": round(float(h["Close"].iloc[-1]), 2), "date": h.index[-1].strftime("%Y-%m-%d")}
    except Exception:  # noqa: BLE001
        pass
    return out

# Curated reference library: each fact checked against the named source; re-verify before relying on it.
REFERENCE_VERIFIED = "28 Nov 2026"
REFERENCE_LIBRARY = [
    {"id": "R1", "topic": "NAV publication deadline", "tier": "Official",
     "fact": "AMCs must calculate the NAV every business day and publish it on the AMFI website and their own website by 11:00 pm.",
     "source": "SEBI circular via AMFI; scheme information documents", "url": "https://www.amfiindia.com/uploads/Reviewoftimelimitfordisclosureof_NAV_f5ebc65062.pdf"},
    {"id": "R2", "topic": "NAV precision", "tier": "Official",
     "fact": "NAV is calculated up to four decimal places.",
     "source": "HSBC Mutual Fund NAV disclosure document",
     "url": "https://www.assetmanagement.hsbc.co.in/assets/documents/mutual-funds/en/bc8913a7-a1ed-4c2f-a4b2-cf949dfb9782/nav-disclosure.pdf"},
    {"id": "R3", "topic": "Indicative NAV (iNAV) for ETFs", "tier": "Official",
     "fact": "For equity ETFs, the iNAV must be disclosed on the stock exchange during trading hours within a maximum lag of 15 seconds of the underlying market.",
     "source": "Scheme information document hosted on AMFI", "url": "https://portal.amfiindia.com/spages/14465.pdf"},
    {"id": "R4", "topic": "Intra-day NAV for ETF transactions with AMCs", "tier": "Official",
     "fact": "SEBI introduced an intra-day NAV for transactions in ETF units directly with AMCs (circular of 30 Jul 2021).",
     "source": "SEBI circular SEBI/HO/IMD/IMD-I/DOF5/P/CIR/2021/0606",
     "url": "https://www.sebi.gov.in/legal/circulars/jul-2021/circular-on-intra-day-net-asset-value-nav-for-transactions-in-units-of-exchange-traded-funds-directly-with-asset-management-companies_51520.html"},
    {"id": "R5", "topic": "Portfolio disclosure", "tier": "Official",
     "fact": "Mutual fund schemes disclose their portfolio monthly, within 10 days of the close of each month.",
     "source": "Scheme information document hosted on AMFI", "url": "https://portal.amfiindia.com/spages/13562.pdf"},
    {"id": "R6", "topic": "Tax on a mutual fund scheme's income", "tier": "Secondary",
     "fact": "A mutual fund scheme's own income (dividends, interest, capital gains) is exempt under section 10(23D) of the Income-tax Act, 1961; the Income-tax Act, 2025 (in force from 1 Apr 2026) continues this, with renumbered sections.",
     "source": "Taxmann analysis", "url": "https://www.taxmann.com/post/blog/mutual-fund-taxation-in-india"},
    {"id": "R7", "topic": "TDS on dividends paid to mutual funds", "tier": "Secondary",
     "fact": "Companies do not deduct TDS on dividends paid to mutual funds covered by section 10(23D) (section 196 of the 1961 Act), on a self-declaration by the fund.",
     "source": "Company dividend TDS FAQs (e.g. NIIT)", "url": "https://www.niit.com/authoring/Documents/TDS/FAQs%20on%20TDS%20on%20Dividend.pdf"},
    {"id": "R8", "topic": "NAV error materiality benchmark", "tier": "Secondary",
     "fact": "Luxembourg's CSSF Circular 24/856 (in force 1 Jan 2025) sets NAV-error materiality at 1% for equity UCITS, 0.5% for fixed income and mixed, and 0.2% for money market funds. No equivalent published SEBI threshold was found.",
     "source": "Clifford Chance briefing on CSSF 24/856", "url": "https://www.cliffordchance.com/content/dam/cliffordchance/briefings/2024/04/cssf-circular-24.pdf"},
    {"id": "R9", "topic": "Real fund used in the Real-Fund Check", "tier": "Secondary",
     "fact": "UTI Nifty 50 Index Fund - Direct Plan - Growth: AMFI scheme code 120716, ISIN INF789F01XA0.",
     "source": "Fund data aggregators (AMFI scheme code)", "url": "https://www.amfiindia.com/spages/NAVAll.txt"},
]

def build_chat_context(question="", use_web=False):
    nav, funds, cases = T("NAV_Runs"), T("Funds"), T("Cases")
    names = dict(zip(funds["Fund_ID"], funds["Fund_Name"])) if not funds.empty else {}
    day = nav[nav["Date"] == SEL_DATE] if not nav.empty else nav
    fund_rows = [{"fund": r["Fund_ID"], "name": names.get(r["Fund_ID"], ""), "nav_rs": _rs(r.get("NAV_1e4"), 10000, 4),
                  "change_bps": num(r.get("NAV_Change_bps")),
                  "status": FUND_STATUS_PLAIN.get(str(r.get("Fund_Day_Status", "")).upper(), r.get("Fund_Day_Status")),
                  "vs_expected_bps": num(r.get("Dev_vs_Expected_bps")), "expected_band_bps": num(r.get("Band_bps"))}
                 for _, r in day.iterrows()]
    ai, rv = ai_rows(), T("Reviews")
    rmap = {str(r["Review_ID"]): r for r in rv.to_dict("records")} if not rv.empty else {}

    def case_row(c, full):
        a = ai.get(str(c.get("Latest_AI_Call_ID")), {})
        row = {"case": c["Case_ID"], "date": c.get("Date"), "kind": "release" if str(c.get("Case_Type")) == "RELEASE" else "issue",
               "issue": plain_rule(c.get("Root_Rule_ID")), "severity": "critical" if str(c.get("Max_Severity")) == "HARD" else "warning",
               "status": CASE_STATUS_PLAIN.get(str(c.get("Status")), c.get("Status")), "funds": c.get("Fund_IDs"),
               "security": c.get("Security_ID"), "ai_view": plain_label(a.get("Classification"))}
        if full:
            m = rmap.get(str(c.get("Pending_Review_ID", "")), {})
            row.update({"est_impact_bps": num(c.get("Est_NAV_Impact_bps")), "ai_confidence": num(a.get("Confidence")),
                        "ai_rationale": str(a.get("Rationale", ""))[:300],
                        "pending_proposal": ({"maker": who(m.get("Reviewer_Email")), "decision": m.get("Decision")} if m else None)})
        return row

    cday = cases[cases["Date"] == SEL_DATE] if not cases.empty else cases
    exc_all = cases[cases["Case_Type"] == "EXCEPTION"].sort_values("Date").tail(60) if not cases.empty else cases
    history = {}
    if not nav.empty:
        h = nav[nav["Date"] <= SEL_DATE].copy()
        h["v"] = numcol(h, "NAV_1e4") / 10000
        for f, g in h.groupby("Fund_ID"):
            g = g.sort_values("Date").tail(30)
            history[f] = [[d, None if pd.isna(v) else round(float(v), 4)] for d, v in zip(g["Date"], g["v"])]
    lookups, pr, q = {}, T("Prices"), question.upper()
    if not pr.empty:
        for s in sorted(set(pr["Security_ID"])):
            if re.search(r"(?<![A-Z0-9&-])" + re.escape(str(s)) + r"(?![A-Z0-9&-])", q):
                g = pr[(pr["Security_ID"] == s) & (pr["Date"] <= SEL_DATE)].sort_values("Date").tail(8)
                lookups[f"prices_{s}"] = [{"date": r["Date"], "A_rs": _rs(r.get("Price_A_Paise")), "B_rs": _rs(r.get("Price_B_Paise")),
                                           "C_rs": _rs(r.get("Price_C_Paise")), "selected_rs": _rs(r.get("Selected_Price_Paise")),
                                           "selected_source": r.get("Selected_Source")} for _, r in g.iterrows()]
    for d in set(re.findall(r"\d{4}-\d{2}-\d{2}", question)):
        if not nav.empty:
            lookups[f"navs_{d}"] = [{"fund": r["Fund_ID"], "nav_rs": _rs(r.get("NAV_1e4"), 10000, 4), "status": r.get("Fund_Day_Status")}
                                    for _, r in nav[nav["Date"] == d].iterrows()]
        if not cases.empty:
            lookups[f"cases_{d}"] = [case_row(c, True) for _, c in cases[cases["Date"] == d].iterrows()]
    pos, sec = T("Positions"), T("Securities")
    holdings = {}
    if not pos.empty:
        for f, g in pos[pos["Date"] == SEL_DATE].groupby("Fund_ID"):
            holdings[f] = [{"security": r["Security_ID"], "quantity": num(r.get("Quantity")), "price_rs": _rs(r.get("Selected_Price_Paise")),
                            "value_rs_crore": _rs(r.get("Market_Value_Paise"), 1e9, 2), "weight_pct": _rs(r.get("Weight_bps"), 100, 2)}
                           for _, r in g.iterrows()]
    open_secs = sorted({str(c["Security_ID"]) for _, c in cday.iterrows()
                        if str(c.get("Status")) != "CLOSED" and str(c.get("Security_ID")) not in ("ALL", "")}) if not cday.empty else []
    quotes = {}
    if use_web and not sec.empty:
        tick = dict(zip(sec["Security_ID"], sec["Yahoo_Ticker"]))
        for name in [k[7:] for k in lookups if k.startswith("prices_")][:3]:
            qd = market_quote(str(tick.get(name, "")))
            if qd:
                vals = [v["close_rs"] for v in qd.values()]
                qd["nse_bse_agree_within_1pct"] = len(vals) == 2 and abs(vals[0] / vals[1] - 1) <= 0.01
                quotes[name] = qd
    rel, rf, ev, cfg, u = T("Release_Log"), T("RealFund_NAV"), events(), T("Config"), me()
    keys = ["PRICE_VAR_TOL_BPS", "STALE_MOVE_BPS", "FAT_RATIO", "BIG_MOVE_BPS", "MIN_SOURCES", "FEE_TOL_PAISE", "EXP_BAND_K",
            "MATERIALITY_BPS"]
    return {"environment": ENV.get("label", env_key), "nav_date": SEL_DATE, "data_read_at_ist": datetime.now(IST).strftime("%Y-%m-%d %H:%M"),
            "publication_deadline": "23:00 IST", "user": ({"name": u["name"] or u["email"], "role": role_of(u)} if u else None),
            "funds_today": fund_rows, "holdings_today": holdings, "securities_with_open_issues_today": open_secs,
            "external_market_quotes": quotes, "reference_library": {"verified_on": REFERENCE_VERIFIED, "entries": REFERENCE_LIBRARY}, "cases_today": [case_row(c, True) for _, c in cday.iterrows()],
            "releases_today": [{"fund": r["Fund_ID"], "decision": r.get("Decision"), "nav_rs": _rs(r.get("NAV_1e4_Released"), 10000, 4),
                                "checker": who(r.get("Approved_By")), "at": r.get("Approved_At")}
                               for _, r in rel[rel["Date"] == SEL_DATE].iterrows()] if not rel.empty else [],
            "issues_all_dates": [case_row(c, False) for _, c in exc_all.iterrows()],
            "nav_history_last_30_days_rs": history,
            "control_thresholds": {r["Param_Key"]: r["Value"] for _, r in cfg.iterrows() if r["Param_Key"] in keys} if not cfg.empty else {},
            "real_fund_check_recent": rf.sort_values("Date").tail(5)[["Date", "Official_NAV", "Shadow_NAV", "Tracking_Diff_bps", "Status"]]
            .to_dict("records") if not rf.empty else [],
            "recent_activity": ev.head(10).to_dict("records") if not ev.empty else [], "lookups_for_this_question": lookups}


def gemini_chat(history, context, use_web):
    out = {"text": "", "sources": [], "queries": [], "widget": "", "web_requested": use_web, "web_failed": False}
    key = _secret("gemini_api_key")
    model = (_secret("gemini_model") or cfg_text("AI_MODEL")).replace("models/", "").strip()
    if not key or not model:
        out["text"] = "⚠️ The assistant is not configured (gemini_api_key / gemini_model missing in Streamlit secrets)."
        return out
    contents = [{"role": "user", "parts": [{"text": "INTERNAL DATA pack (JSON):\n" + json.dumps(context, default=str)[:60000]}]},
                {"role": "model", "parts": [{"text": "[Internal data] Understood."}]}]
    for m in history[-10:]:
        contents.append({"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]})
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    last = None
    for with_web in ([True, False] if use_web else [False]):
        body = {"systemInstruction": {"parts": [{"text": ASSIST_SYSTEM}]}, "contents": contents,
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048}}
        if with_web:
            body["tools"] = [{"google_search": {}}]
        for attempt in range(3):
            try:
                last = requests.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body, timeout=90)
            except Exception as e:  # noqa: BLE001
                out["text"] = f"⚠️ The assistant could not be reached ({type(e).__name__})."
                return out
            if last.status_code in (429, 500, 503) and attempt < 2:
                time.sleep(4)
                continue
            break
        if last.status_code != 200:
            if with_web:
                out["web_error"] = f"HTTP {last.status_code}: {last.text[:180]}"
            continue                                   # web call refused: fall back to internal data only
        try:
            cand = last.json()["candidates"][0]
            out["text"] = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])).strip()
        except Exception:  # noqa: BLE001
            out["text"] = ""
        gm = cand.get("groundingMetadata") or {} if out["text"] else {}
        seen = set()
        for ch in gm.get("groundingChunks") or []:
            w = ch.get("web") or {}
            if w.get("uri") and w["uri"] not in seen and len(out["sources"]) < 8:
                seen.add(w["uri"])
                out["sources"].append({"title": w.get("title", ""), "uri": w["uri"]})
        out["queries"] = gm.get("webSearchQueries") or []
        out["widget"] = (gm.get("searchEntryPoint") or {}).get("renderedContent", "")
        out["web_failed"] = use_web and not with_web
        out["text"] = out["text"] or "I could not form an answer; please rephrase the question."
        return out
    out["text"] = f"⚠️ The assistant is unavailable right now (HTTP {last.status_code if last is not None else 'n/a'})."
    return out


def source_tier(src):
    d = str(src.get("title") or "").lower().strip()
    if any(d == x or d.endswith("." + x) for x in OFFICIAL_DOMAINS):
        return "Official", "#16a34a"
    if any(d == x or d.endswith("." + x) for x in ESTABLISHED_DOMAINS):
        return "Established media", "#d97706"
    return "Other", "#64748b"


def rate_answer(meta):
    """Reliability by rule, from where the answer came from (not the model's own claim)."""
    text, srcs = meta["text"], meta["sources"]
    tiers = [source_tier(s)[0] for s in srcs]
    parts = []
    if "[Reference]" in text:
        ids = sorted(set(re.findall(r"\bR\d+\b", text)))
        used = [e for e in REFERENCE_LIBRARY if e["id"] in ids]
        if used and all(e["tier"] == "Official" for e in used):
            parts.append(("HIGH", f"Reference library ({', '.join(ids)}): official sources, verified {REFERENCE_VERIFIED}"))
        else:
            parts.append(("MEDIUM", f"Reference library ({', '.join(ids) or 'no id cited'}): includes secondary sources, verified {REFERENCE_VERIFIED}"))
    if "[Internal data]" in text:
        ur = meta.get("under_review") or []
        parts.append(("MEDIUM", f"Internal data, but {', '.join(ur)} has an open issue: figure under review") if ur
                     else ("HIGH", "Internal data: NAV Control Room Sheet (book of record)"))
    if "[Market feed]" in text:
        q = meta.get("quotes") or {}
        ok = bool(q) and all(v.get("nse_bse_agree_within_1pct") for v in q.values())
        parts.append(("MEDIUM", "Market feed: Yahoo Finance; NSE and BSE quotes agree") if ok
                     else ("LOW", "Market feed: Yahoo Finance; single quote, or NSE and BSE disagree"))
    if "[Web]" in text or srcs:
        if tiers.count("Official") >= 1 or tiers.count("Established media") >= 2:
            parts.append(("MEDIUM", f"Web: {len(srcs)} source(s), {tiers.count('Official')} official"))
        else:
            parts.append(("LOW", f"Web: {len(srcs)} source(s), none official" if srcs else "Web statement without a returned source"))
    if "[General knowledge]" in text or not parts:
        parts.append(("LOW", "General knowledge of the AI model: not checked against any source"))
    level = min((p[0] for p in parts), key=["LOW", "MEDIUM", "HIGH"].index)
    return level, parts


def pretty_answer(text):
    for k, v in TAGS.items():
        text = text.replace(k, v)
    return text

def render_meta(meta):
    if meta["text"].startswith("⚠️"):
        return
    level, parts = rate_answer(meta)
    st.markdown(f'<div class="card"><b>Reliability: {chip(level, REL_COLOR[level])}</b><br>'
                + "<br>".join(f"{chip(lv, REL_COLOR[lv])} {why}" for lv, why in parts) + "</div>", unsafe_allow_html=True)
    if meta.get("web_failed"):
        st.caption("Web search was not available for this request. " + str(meta.get("web_error", "")))
    if meta["sources"]:
        with st.expander(f"Web sources ({len(meta['sources'])}) and searches used"):
            for s in meta["sources"]:
                tier, col = source_tier(s)
                st.markdown(f'{chip(tier, col)} <a href="{s["uri"]}" target="_blank">{s["title"] or "source"}</a>', unsafe_allow_html=True)
            if meta["queries"]:
                st.caption("Searches run: " + " · ".join(meta["queries"]))
            if meta.get("widget"):
                try:
                    st.html(meta["widget"])
                except Exception:  # noqa: BLE001
                    pass
    cited = [e for e in REFERENCE_LIBRARY if re.search(r"\b" + e["id"] + r"\b", meta["text"])]
    if cited:
        with st.expander(f"Reference entries cited ({len(cited)})"):
            for e in cited:
                tier_col = "#16a34a" if e["tier"] == "Official" else "#d97706"
                st.markdown(f'{chip(e["tier"], tier_col)} **{e["id"]} · {e["topic"]}** — <a href="{e["url"]}" target="_blank">'
                            f'{e["source"]}</a> · verified {REFERENCE_VERIFIED}', unsafe_allow_html=True)
    with st.expander("How this answer was produced"):
        st.caption(f"Web search requested: {meta.get('web_requested')} · web search worked: {not meta.get('web_failed')} · "
                   f"securities under review mentioned: {meta.get('under_review') or 'none'} · "
                   f"market quotes fetched: {meta.get('quotes') or 'none'}")
    k = abs(hash(meta["text"])) % 10**9
    d1, d2 = st.columns(2)
    d1.download_button("⬇ Download answer (.md)", data=meta["text"] + "\n\n---\n" + ASSIST_DISCLAIMER,
                       file_name=f"ask_the_desk_{SEL_DATE}.md", mime="text/markdown", key=f"dla_{k}",
                       use_container_width=True)
    if meta.get("data_pack"):
        d2.download_button("⬇ Download data used (.json)", data=meta["data_pack"],
                           file_name=f"ask_the_desk_data_{SEL_DATE}.json", mime="application/json", key=f"dld_{k}",
                           use_container_width=True)
    st.caption(ASSIST_DISCLAIMER)

def page_assistant():
    st.markdown("### 💬 Ask the Desk")
    if not _secret("gemini_api_key"):
        st.info("Add `gemini_api_key` (and `gemini_model`) to the Streamlit secrets to enable the assistant.")
        return
    c1, c2 = st.columns([2, 3])
    mode = c1.segmented_control("Sources", ["Internal data only", "Internal data + web"], default="Internal data only",
                                key="ask_mode") or "Internal data only"
    use_web = mode.endswith("web")
    c2.caption(f"Internal data: {ENV.get('label', env_key)} · NAV date {SEL_DATE or '—'} · read at {datetime.now(IST):%H:%M} IST. "
               + ("Web search is ON: public facts only; sources and searches are listed under each answer."
                  if use_web else "Web search is OFF: answers come only from the NAV Control Room data."))
    key = f"chat_{env_key}_{SEL_DATE}"
    hist = st.session_state.setdefault(key, [])
    prompt = None
    for col, q in zip(st.columns(len(SUGGESTED_QUESTIONS)), SUGGESTED_QUESTIONS):
        if col.button(q, use_container_width=True, key=f"sq_{q}"):
            prompt = q
    for m in hist:
        with st.chat_message(m["role"]):
            st.markdown(pretty_answer(m["content"]))
            if m.get("meta"):
                render_meta(m["meta"])
    prompt = st.chat_input("Ask about NAVs, issues, approvals, prices — or, with web on, public market and regulatory facts…") or prompt
    if prompt:
        hist.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Reading the data…" if not use_web else "Reading the data and checking outside sources…"):
                ctx = build_chat_context(prompt, use_web)
                meta = gemini_chat(hist, ctx, use_web)
                meta["under_review"] = [s for s in ctx.get("securities_with_open_issues_today", []) if s in meta["text"]]
                meta["quotes"] = ctx.get("external_market_quotes", {})
                meta["data_pack"] = json.dumps(ctx, default=str, indent=2)
            st.markdown(pretty_answer(meta["text"]))
            render_meta(meta)
        hist.append({"role": "assistant", "content": meta["text"], "meta": meta})
    if hist and st.button("Clear conversation"):
        st.session_state.pop(key, None)
        st.rerun()

# ---------------------------------------------------------------------------- navigation
brand_header()
pg = st.navigation({
    "Overview": [st.Page(page_executive, title="Executive Summary", icon="⭐", default=True),
                 st.Page(page_control_tower, title="Control Tower", icon="🛰️"),
                 st.Page(page_assistant, title="Ask the Desk", icon="💬")],
    "Operate": [st.Page(page_cases, title="Review Cases", icon="🧾"),
                st.Page(page_checker, title="Second Approval", icon="✅"),
                st.Page(page_release, title="Publish NAV", icon="🚦")],
    "Analyse": [st.Page(page_performance, title="Fund Performance", icon="📈"),
                st.Page(page_holdings, title="Holdings", icon="📂"),
                st.Page(page_corporate_actions, title="Corporate Actions", icon="📅"),
                st.Page(page_realfund, title="Real-Fund Check", icon="🏛️"),
                st.Page(page_quality, title="Price Sources", icon="🧪")],
    "Govern": [st.Page(page_audit, title="Audit Trail", icon="🗂️")],
})
pg.run()
