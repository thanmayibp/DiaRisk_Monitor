"""
DiaRisk Monitor v7 — Fixed Flask Backend
Fixes:
  - ML-derived risk scoring (dynamic normalisation 0-10)
  - Proper session isolation per user/guest
  - Gamification only for logged-in users with real condition checks
  - Language persistence via session across all pages
  - Fresh session on login/logout/guest start
  - Fruity odour symptom preserved unchanged
"""
from flask import (Flask, render_template, request,
                   session, redirect, url_for, jsonify)
import json, os, datetime, hashlib, secrets

app = Flask(__name__)
app.secret_key = os.environ.get("DIARISK_SECRET", "diarisk-hackathon-2025-secret-v7")
DATA_FILE   = "data.json"
STREAK_FILE = "streaks.json"
USERS_FILE  = "users.json"

# ── ML-derived factor weights (from provided values) ─────────────────────────
ML_WEIGHTS = {
    # risk factors
    "age":               6.20,
    "frequent_urination":15.34,
    "excessive_thirst":  18.36,
    "excessive_hunger":   5.51,
    "sudden_weight_loss": 5.87,
    "frequent_infections":5.60,
    "blurred_vision":     7.50,
    "slow_healing":       5.02,
    "blood_pressure":     9.61,
    "insulin":            4.83,
    "family_history":     4.65,
    "dietary_habits":     3.89,
    "glucose":            3.51,
    "physical_activity":  3.36,
    "bmi":                2.93,
}

# Mapping from form values → ML weight keys
FACTOR_WEIGHT_MAP = {
    "family_history":  "family_history",
    "overweight":      "bmi",
    "sedentary":       "physical_activity",
    "age_over45":      "age",
    "high_bp_chol":    "blood_pressure",
    "poor_diet":       "dietary_habits",
    "insulin_resistance": "insulin",
}
SYMPTOM_WEIGHT_MAP = {
    "frequent_urination": "frequent_urination",
    "excessive_thirst":   "excessive_thirst",
    "increased_hunger":   "excessive_hunger",
    "fatigue":            "physical_activity",  # proxy
    "blurred_vision":     "blurred_vision",
    "slow_healing":       "slow_healing",
    "tingling":           "glucose",           # proxy
    "sudden_weight_loss": "sudden_weight_loss",
    "frequent_infections":"frequent_infections",
}

# ── Password hashing ──────────────────────────────────────────────────────────
def hash_password(password):
    salt = secrets.token_hex(16)
    h = hashlib.sha256((salt + password).encode()).hexdigest()
    return f"{salt}:{h}"

def verify_password(password, stored):
    try:
        salt, h = stored.split(":", 1)
        return hashlib.sha256((salt + password).encode()).hexdigest() == h
    except Exception:
        return False

# ── User storage ──────────────────────────────────────────────────────────────
def load_users():
    if not os.path.exists(USERS_FILE):
        return {}
    try:
        with open(USERS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}

def save_users(users):
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)

def get_user_by_email(email):
    return load_users().get(email.lower())

def create_user(name, email, password):
    users = load_users()
    email = email.lower().strip()
    if email in users:
        return None
    user = {
        "name": name.strip(),
        "email": email,
        "password_hash": hash_password(password),
        "created_at": datetime.datetime.now().isoformat(),
        "streak": {"current": 0, "best": 0, "last_updated": "", "weekly_data": [], "log": []},
        "active_challenges": [],   # FIX F: persisted per-user, never bleeds between users
        "language": "en",
        "age": None, "weight": None, "height": None,
    }
    users[email] = user
    save_users(users)
    return user

def update_user(email, updates):
    users = load_users()
    email = email.lower()
    if email in users:
        users[email].update(updates)
        save_users(users)

# ── Session reset helper ──────────────────────────────────────────────────────
# Keys cleared between assessments — does NOT include lang, guest_streak, active_challenges
ASSESSMENT_KEYS = [
    "role", "age", "weight", "height", "bmi", "diagnosed",
    "risk_factors", "risk_symptoms", "sleep_hrs", "activity_mins",
    "diet_pattern", "family_history", "glucose", "duration",
    "fruity_breath", "vitals", "ctrl_symptoms", "num_vitals",
    "result", "score", "category", "color", "ai_estimation", "gamification",
]

def clear_assessment_session():
    """Clear only assessment data; preserve language, streak, and identity."""
    for k in ASSESSMENT_KEYS:
        session.pop(k, None)

def clear_all_session():
    """Full reset on login/logout: wipes everything EXCEPT lang (user chose it)."""
    lang = session.get("lang", "en")  # preserve language choice across login/logout
    keys = list(session.keys())
    for k in keys:
        session.pop(k, None)
    session["lang"] = lang  # restore language
    # NOTE: guest_streak and active_challenges are intentionally cleared here.
    # For logged-in users these are loaded fresh from the DB after login.
    # For new guests these start empty — correct behaviour.

# ── Active-challenges helpers (FIX A + E) ────────────────────────────────────
def load_active_challenges():
    """
    Return the active_challenges list for the current user.
    - Logged-in  → read from users.json (DB-isolated, always fresh)
    - Guest      → read from Flask session (scoped to this browser session)
    """
    if session.get("user_email"):
        u = get_user_by_email(session["user_email"])
        if u:
            return list(u.get("active_challenges", []))
        return []
    return list(session.get("active_challenges", []))

def save_active_challenges(challenges):
    """
    Persist active_challenges for the current user.
    - Logged-in  → write to users.json
    - Guest      → write to Flask session
    """
    if session.get("user_email"):
        update_user(session["user_email"], {"active_challenges": challenges})
    else:
        session["active_challenges"] = challenges
        session.modified = True

# ── Streak helpers ────────────────────────────────────────────────────────────
def _streak_key():
    """Return a streak key for both logged-in and guest users."""
    if session.get("user_email"):
        return "user:" + session["user_email"].lower()
    # Guests get a session-scoped key; streak lives in Flask session (cleared on browser close)
    return "guest_session"

def load_streak(key):
    if key is None:
        return {}
    if key == "guest_session":
        # Guest streak lives entirely in Flask session — no file I/O
        return session.get("guest_streak", {})
    if key.startswith("user:"):
        u = get_user_by_email(key[5:])
        if u:
            return u.get("streak", {})
    if not os.path.exists(STREAK_FILE):
        return {}
    try:
        with open(STREAK_FILE) as f:
            return json.load(f).get(key, {})
    except Exception:
        return {}

def save_streak(key, streak_data):
    if key is None:
        return
    if key == "guest_session":
        # Guest streak stored only in Flask session (resets on browser close)
        session["guest_streak"] = streak_data
        session.modified = True
        return
    if key.startswith("user:"):
        update_user(key[5:], {"streak": streak_data})
        return
    all_streaks = {}
    if os.path.exists(STREAK_FILE):
        try:
            with open(STREAK_FILE) as f:
                all_streaks = json.load(f)
        except Exception:
            pass
    all_streaks[key] = streak_data
    with open(STREAK_FILE, "w") as f:
        json.dump(all_streaks, f, indent=2)

# ── General helpers ───────────────────────────────────────────────────────────
def save_record(data):
    records = []
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE) as f:
                records = json.load(f)
        except Exception:
            records = []
    records.append(data)
    with open(DATA_FILE, "w") as f:
        json.dump(records, f, indent=2)

def safe_float(val, default=0.0):
    try:
        return float(val)
    except (TypeError, ValueError):
        return default

# ── ML-based Risk Scoring ─────────────────────────────────────────────────────
# Fixed ceiling = sum of ALL possible weights (age + bmi + all factors + all symptoms).
# This ensures score is always proportional to actual selections, not just selected items.
# Without this, selecting any subset normalises to 10/10 because raw == max_possible.
ML_MAX_RAW = 105.54  # pre-computed: age(6.2)+bmi(2.93)+all_factors(26.34)+all_symptoms(70.07)

def compute_ml_risk_score(factors, symptoms, age, bmi):
    """
    Dynamic ML-derived risk score normalised to 0–10 using a fixed ceiling.
    Raw points accumulate ONLY for present factors/symptoms.
    Denominator is always ML_MAX_RAW so score reflects actual burden proportionally.
    """
    raw = 0.0

    # Age contribution — always evaluated, contributes only if threshold met
    if age >= 45:
        raw += ML_WEIGHTS["age"]
    elif age >= 35:
        raw += ML_WEIGHTS["age"] * 0.5

    # BMI contribution — always evaluated
    if bmi >= 30:
        raw += ML_WEIGHTS["bmi"]
    elif bmi >= 25:
        raw += ML_WEIGHTS["bmi"] * 0.65
    elif bmi >= 23:
        raw += ML_WEIGHTS["bmi"] * 0.35

    # Risk factors (only present ones add to raw)
    for factor in factors:
        key = FACTOR_WEIGHT_MAP.get(factor)
        if key and key not in ("age", "bmi"):  # age/bmi handled above
            raw += ML_WEIGHTS.get(key, 0)

    # Symptoms (only present ones add to raw)
    for symptom in symptoms:
        key = SYMPTOM_WEIGHT_MAP.get(symptom)
        if key:
            raw += ML_WEIGHTS.get(key, 0)

    normalized = min(round((raw / ML_MAX_RAW) * 10, 1), 10)
    return normalized


def compute_ai_pre_lab_risk(age, bmi, family_history, sleep_hrs, activity_mins, diet_pattern):
    """
    AI pre-lab estimation using ML-scaled weights, independent per request.
    Output: 0–10
    """
    raw = 0.0
    # Age contribution (max weight 6.2)
    if age >= 60:
        raw += ML_WEIGHTS["age"]
    elif age >= 45:
        raw += ML_WEIGHTS["age"] * 0.75
    elif age >= 35:
        raw += ML_WEIGHTS["age"] * 0.4

    # BMI contribution (max weight 2.93)
    if bmi >= 30:
        raw += ML_WEIGHTS["bmi"]
    elif bmi >= 25:
        raw += ML_WEIGHTS["bmi"] * 0.65
    elif bmi >= 23:
        raw += ML_WEIGHTS["bmi"] * 0.35

    # Family history (max weight 4.65)
    if family_history == "yes":
        raw += ML_WEIGHTS["family_history"]
    elif family_history == "grandparent":
        raw += ML_WEIGHTS["family_history"] * 0.5

    # Sleep (proxy: physical_activity 3.36)
    if sleep_hrs < 5:
        raw += ML_WEIGHTS["physical_activity"]
    elif sleep_hrs < 7:
        raw += ML_WEIGHTS["physical_activity"] * 0.5

    # Activity (physical_activity 3.36)
    if activity_mins < 15:
        raw += ML_WEIGHTS["physical_activity"]
    elif activity_mins < 30:
        raw += ML_WEIGHTS["physical_activity"] * 0.5

    # Diet (dietary_habits 3.89)
    if diet_pattern == "poor":
        raw += ML_WEIGHTS["dietary_habits"]
    elif diet_pattern == "moderate":
        raw += ML_WEIGHTS["dietary_habits"] * 0.5

    # Max possible sum of all weights used above
    max_possible = (ML_WEIGHTS["age"] + ML_WEIGHTS["bmi"] + ML_WEIGHTS["family_history"] +
                    ML_WEIGHTS["physical_activity"] * 2 + ML_WEIGHTS["dietary_habits"])

    normalized = min(round((raw / max_possible) * 10, 1), 10)

    if normalized <= 3.5:
        tendency = "Low Tendency"
        color = "green"
        guidance = ("Your lifestyle indicators suggest low early risk. "
                    "Maintain healthy habits and get a routine checkup annually.")
    elif normalized <= 6.5:
        tendency = "Moderate Tendency"
        color = "orange"
        guidance = ("Some lifestyle factors may be increasing your risk. "
                    "Consider a fasting glucose test and consulting a doctor.")
    else:
        tendency = "Elevated Tendency"
        color = "red"
        guidance = ("Multiple risk factors detected. Please consult a healthcare "
                    "professional for proper screening within the next 2 weeks.")

    return {"score": normalized, "tendency": tendency, "color": color, "guidance": guidance}


def get_micro_actions(context):
    actions = []
    score = context.get("score", 0) or 0
    sleep = safe_float(context.get("sleep", 7))
    activity = safe_float(context.get("activity_mins", 30))
    bmi_high = context.get("bmi_high", False)
    streak_broken = context.get("streak_broken", False)
    if sleep < 6:
        actions.append({"icon": "🌙", "title": "Evening Wind-Down",
                        "desc": "Try a 15-minute walk 2 hours before bed — improves sleep and lowers morning glucose.",
                        "tag": "Sleep"})
    if activity < 20:
        actions.append({"icon": "🚶", "title": "5-Minute Movement",
                        "desc": "Set a reminder every 2 hours to stand and walk for 5 minutes.",
                        "tag": "Activity"})
    if bmi_high:
        actions.append({"icon": "🥗", "title": "Calorie Awareness",
                        "desc": "Reduce one high-calorie item per day. Replace sugary drinks with water or lime water.",
                        "tag": "Nutrition"})
    if score >= 7:
        actions.append({"icon": "🏥", "title": "Nearby Screening",
                        "desc": "Your risk level suggests lab screening soon. Visit a diagnostic center within 2 days.",
                        "tag": "Medical"})
    if streak_broken:
        actions.append({"icon": "💪", "title": "Streak Reset — You've Got This",
                        "desc": "Missing a day is okay. Tap check-in to restart your streak right now.",
                        "tag": "Motivation"})
    if not actions:
        actions.append({"icon": "⭐", "title": "Keep It Up",
                        "desc": "You're doing great! Continue current habits and check in daily.",
                        "tag": "Motivation"})
    return actions[:3]

# ── Auth routes ───────────────────────────────────────────────────────────────
@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = None
    if request.method == "POST":
        name     = request.form.get("name", "").strip()
        email    = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or not password:
            error = "All fields are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            user = create_user(name, email, password)
            if user is None:
                error = "An account with this email already exists."
            else:
                clear_all_session()
                session["user_email"] = email
                session["user_name"]  = user["name"]
                session["name"]       = user["name"]
                # Carry guest language preference across signup boundary
                incoming_lang = request.form.get("lang", "")
                valid_langs   = {"en", "hi", "kn"}
                final_lang = incoming_lang if incoming_lang in valid_langs else "en"
                session["lang"] = final_lang
                if final_lang != "en":
                    update_user(email, {"language": final_lang})
                # BONUS: Migrate guest streak to the new account so progress isn't lost
                guest_streak_json = request.form.get("guest_streak", "")
                if guest_streak_json:
                    try:
                        import json as _json
                        guest_streak = _json.loads(guest_streak_json)
                        if isinstance(guest_streak, dict) and guest_streak.get("current", 0) > 0:
                            update_user(email, {"streak": guest_streak})
                    except Exception:
                        pass
                # FIX A: active_challenges already initialized to [] in create_user.
                # load_active_challenges() will read from DB — no session bleed.
                return redirect(url_for("landing"))
    return render_template("signup.html", error=error)

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        email    = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user     = get_user_by_email(email)
        if not user or not verify_password(password, user["password_hash"]):
            error = "Invalid email or password."
        else:
            clear_all_session()
            session["user_email"] = email
            session["user_name"]  = user["name"]
            session["name"]       = user["name"]
            # Honour the language the user chose while browsing as a guest.
            # If they already had a saved language preference, keep it;
            # otherwise fall back to their stored profile language.
            incoming_lang = request.form.get("lang", "")
            user_lang     = user.get("language", "en")
            valid_langs   = {"en", "hi", "kn"}
            if incoming_lang in valid_langs and incoming_lang != "en":
                final_lang = incoming_lang  # guest choice wins over 'en' default
            elif user_lang in valid_langs:
                final_lang = user_lang
            else:
                final_lang = "en"
            session["lang"] = final_lang
            if final_lang != user_lang:
                update_user(email, {"language": final_lang})
            # FIX A+E: Load user's challenges from DB so they're immediately available.
            # active_challenges is now authoritative in users.json for logged-in users;
            # we do NOT load into session (load_active_challenges() reads DB directly).
            # Ensure the field exists for users created before this fix.
            if "active_challenges" not in user:
                update_user(email, {"active_challenges": []})
            return redirect(url_for("landing"))
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    clear_all_session()
    # FIX B: Return an intermediate HTML page that clears ALL guest localStorage
    # keys before redirecting home. This ensures the next user on this browser
    # starts completely fresh — no streaks, no language from the previous user.
    # Language is intentionally preserved (diarisk_lang) since it's a UI preference.
    return """<!DOCTYPE html>
<html><head><meta charset="utf-8">
<title>Logging out…</title>
<script>
(function() {
  try {
    // Clear all guest-data keys — these must never leak between users
    localStorage.removeItem('diarisk_guest_streak');
    // Note: diarisk_lang is intentionally preserved — it's a UI preference, not user data
  } catch(e) {}
  // Redirect to home after cleanup
  window.location.replace('/');
})();
</script>
</head><body style="font-family:sans-serif;text-align:center;padding:2rem;color:#555">
  <p>Logging out…</p>
</body></html>"""

@app.route("/set-lang", methods=["POST"])
def set_lang():
    data = request.get_json(silent=True) or {}
    lang = data.get("lang", "en")
    if lang not in ("en", "hi", "kn"):
        lang = "en"
    session["lang"] = lang
    if session.get("user_email"):
        update_user(session["user_email"], {"language": lang})
    return jsonify({"ok": True, "lang": lang})

# ── Profile API ───────────────────────────────────────────────────────────────
@app.route("/profile", methods=["GET"])
def get_profile():
    if not session.get("user_email"):
        return jsonify({"ok": False})
    u = get_user_by_email(session["user_email"])
    if not u:
        return jsonify({"ok": False})
    return jsonify({
        "ok": True,
        "name":   u.get("name", ""),
        "age":    u.get("age", ""),
        "weight": u.get("weight", ""),
        "height": u.get("height", ""),
    })

@app.route("/profile/update", methods=["POST"])
def update_profile_fields():
    if not session.get("user_email"):
        return jsonify({"ok": False})
    data    = request.get_json(silent=True) or {}
    allowed = {k: data[k] for k in ("age", "weight", "height") if k in data}
    if allowed:
        update_user(session["user_email"], allowed)
    return jsonify({"ok": True})

# ── Challenge day completion ──────────────────────────────────────────────────
@app.route("/challenges/complete-day", methods=["POST"])
def challenge_complete_day():
    """
    Mark today's goal complete for a challenge.
    FIX A: Challenges now read from / written to per-user DB store (not raw session).
    """
    payload      = request.get_json(silent=True) or {}
    challenge_id = request.form.get("challenge_id") or payload.get("challenge_id")
    # FIX A: always load from the correct per-user store
    active    = load_active_challenges()
    today     = datetime.date.today().isoformat()
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    updated = False
    result  = {"status": "not_found"}

    for ch in active:
        if ch["id"] == challenge_id:
            last_done = ch.get("last_completed_date", "")
            if last_done == today:
                result = {"status": "already_done", "progress": ch["progress"], "days": ch["days"]}
                break
            ch["progress"] = min(ch.get("progress", 0) + 1, ch["days"])
            ch["last_completed_date"] = today
            result = {"status": "ok", "progress": ch["progress"], "days": ch["days"],
                      "pct": int(ch["progress"] / ch["days"] * 100)}
            updated = True
            break

    if updated:
        # FIX A: persist to correct store (DB for logged-in, session for guest)
        save_active_challenges(active)
        # Increment streak
        user_key    = _streak_key()
        streak_data = load_streak(user_key)
        last_updated = streak_data.get("last_updated", "")
        if last_updated != today:
            current_streak = streak_data.get("current", 0)
            best_streak    = streak_data.get("best", 0)
            weekly_data    = streak_data.get("weekly_data", [])
            log            = streak_data.get("log", [])
            current_streak = current_streak + 1 if last_updated == yesterday else 1
            best_streak    = max(best_streak, current_streak)
            if today not in weekly_data:
                weekly_data.append(today)
            weekly_data = weekly_data[-30:]
            log.append({"date": today, "source": "challenge", "challenge_id": challenge_id})
            streak_data = {"current": current_streak, "best": best_streak,
                           "last_updated": today, "weekly_data": weekly_data, "log": log}
            save_streak(user_key, streak_data)
            result["streak"] = current_streak

    return jsonify(result)

# ── Landing / Dashboard ───────────────────────────────────────────────────────
@app.route("/", methods=["GET"])
def landing():
    # Clear assessment data; keep user identity and active_challenges
    clear_assessment_session()

    is_logged_in = bool(session.get("user_email"))
    user_profile = None
    streak_data  = None
    today        = datetime.date.today().isoformat()
    already_checked = False

    if is_logged_in:
        u = get_user_by_email(session["user_email"])
        if u:
            user_profile = u
    # Load streak for ALL users (guests use session-based key)
    user_key    = _streak_key()
    streak_data = load_streak(user_key)
    last_updated = streak_data.get("last_updated", "")
    already_checked = (last_updated == today)

    last_result = session.get("result")

    return render_template("landing.html",
        is_logged_in=is_logged_in,
        user_profile=user_profile,
        last_result=last_result,
        streak_data=streak_data,
        already_checked=already_checked,
        active_challenges=load_active_challenges(),
        today=today)

@app.route("/start", methods=["POST"])
def start():
    # Clear previous assessment data first
    clear_assessment_session()

    session["role"]      = request.form.get("role", "Patient")
    session["name"]      = request.form.get("name", "").strip() or session.get("user_name", "")
    age_val    = request.form.get("age", "")
    weight_val = request.form.get("weight", "")
    height_val = request.form.get("height", "")

    # For logged-in users: use stored profile if fields blank
    if session.get("user_email"):
        u = get_user_by_email(session["user_email"])
        if u:
            if not age_val:    age_val    = str(u.get("age")    or "")
            if not weight_val: weight_val = str(u.get("weight") or "")
            if not height_val: height_val = str(u.get("height") or "")
            # Save any submitted values back to profile
            profile_update = {}
            if request.form.get("age"):    profile_update["age"]    = int(request.form.get("age", 0) or 0)
            if request.form.get("weight"): profile_update["weight"] = safe_float(request.form.get("weight", 0))
            if request.form.get("height"): profile_update["height"] = safe_float(request.form.get("height", 0))
            if profile_update:
                update_user(session["user_email"], profile_update)

    session["age"]       = int(age_val or 0)
    session["weight"]    = safe_float(weight_val)
    session["height"]    = safe_float(height_val)
    session["diagnosed"] = request.form.get("diagnosed", "no")

    if session["height"] > 0 and session["weight"] > 0:
        h_m = session["height"] / 100
        session["bmi"] = round(session["weight"] / (h_m * h_m), 1)
    else:
        session["bmi"] = 0

    if session["diagnosed"] == "yes":
        return redirect(url_for("control_step1"))
    return redirect(url_for("risk_step1"))

# ── Risk Assessment ───────────────────────────────────────────────────────────
@app.route("/risk-step-1", methods=["GET", "POST"])
def risk_step1():
    if request.method == "POST":
        session["risk_factors"]   = request.form.getlist("factors")
        session["sleep_hrs"]      = safe_float(request.form.get("sleep_hrs", 7))
        session["activity_mins"]  = safe_float(request.form.get("activity_mins", 30))
        session["diet_pattern"]   = request.form.get("diet_pattern", "moderate")
        session["family_history"] = request.form.get("family_history", "no")
        return redirect(url_for("risk_step2"))
    return render_template("risk_step1.html")

@app.route("/risk-step-2", methods=["GET", "POST"])
def risk_step2():
    if request.method == "POST":
        session["risk_symptoms"] = request.form.getlist("symptoms")
        return redirect(url_for("risk_results"))
    return render_template("risk_step2.html")

@app.route("/risk-results")
def risk_results():
    # Guard: if the user navigates here directly without completing the form
    # (e.g. second visit with no active session, or bookmark), redirect home
    # so they always fill out the form fresh and get a correct score.
    # "name" is set by /start, so its absence means no valid assessment session.
    if not session.get("name") and not session.get("user_email"):
        return redirect(url_for("landing"))

    factors  = list(session.get("risk_factors", []))
    symptoms = session.get("risk_symptoms", [])

    # Auto-add age_over45 if age qualifies and not already selected
    if session.get("age", 0) >= 45 and "age_over45" not in factors:
        factors.append("age_over45")

    # ML-derived score (dynamic, per-request)
    score = compute_ml_risk_score(
        factors, symptoms,
        age=session.get("age", 30),
        bmi=session.get("bmi", 22)
    )

    # Category thresholds (unchanged as required)
    if score <= 3:
        category, color = "Low Risk", "green"
        diet = ("Maintain a balanced, fibre-rich diet with whole grains, vegetables, "
                "and lean proteins. Stay hydrated and limit processed foods and added sugars.")
    elif score <= 6:
        category, color = "Prediabetic Risk", "orange"
        diet = ("Practice portion control and significantly reduce sugar and refined carbohydrates. "
                "Choose low-glycaemic index foods, increase dietary fibre, and avoid sugar-sweetened beverages.")
    else:
        category, color = "High Risk", "red"
        diet = ("Follow a strict low-sugar diet — eliminate processed sugars, white rice, and refined flour. "
                "Consult a doctor and registered dietitian immediately for a personalised management plan.")

    # AI pre-lab estimation (independent, fresh computation)
    ai_est = compute_ai_pre_lab_risk(
        age=session.get("age", 30),
        bmi=session.get("bmi", 22),
        family_history=session.get("family_history", "no"),
        sleep_hrs=session.get("sleep_hrs", 7),
        activity_mins=session.get("activity_mins", 30),
        diet_pattern=session.get("diet_pattern", "moderate"),
    )

    micro_actions = get_micro_actions({
        "score": score,
        "sleep": session.get("sleep_hrs", 7),
        "activity_mins": session.get("activity_mins", 30),
        "bmi_high": session.get("bmi", 0) >= 25,
    })

    record = {
        "timestamp": datetime.datetime.now().isoformat(),
        "role": session.get("role"),
        "name": session.get("name"),
        "age":  session.get("age"),
        "weight": session.get("weight"),
        "height": session.get("height"),
        "bmi": session.get("bmi"),
        "type": "risk_assessment",
        "score": score,
        "category": category,
        "color": color,
        "factors": factors,
        "symptoms": symptoms,
        "diet_advice": diet,
        "ai_estimation": ai_est,
        "sleep_hrs": session.get("sleep_hrs"),
        "activity_mins": session.get("activity_mins"),
    }
    # Save only for logged-in users
    if session.get("user_email"):
        save_record(record)

    session["result"] = record

    return render_template("risk_results.html",
        score=score, category=category, color=color, diet=diet,
        name=session.get("name"), age=session.get("age", ""),
        weight=session.get("weight", ""), bmi=session.get("bmi", 0),
        height=session.get("height", ""),
        report_date=datetime.datetime.now().strftime("%d %B %Y"),
        factors=factors, symptoms=symptoms,
        ai_est=ai_est, micro_actions=micro_actions,
        sleep_hrs=session.get("sleep_hrs", 7),
        activity_mins=session.get("activity_mins", 30),
        is_logged_in=bool(session.get("user_email")),
        lang=session.get("lang", "en"),
    )

# ── Control Assessment ────────────────────────────────────────────────────────
@app.route("/control-step-1", methods=["GET", "POST"])
def control_step1():
    if request.method == "POST":
        session["glucose"] = {
            "fbs":       request.form.get("fbs", "").strip(),
            "ppbs":      request.form.get("ppbs", "").strip(),
            "rbs":       request.form.get("rbs", "").strip(),
            "frequency": request.form.get("testing_freq", "regular"),
        }
        session["duration"]      = request.form.get("duration", "lt1")
        session["fruity_breath"] = request.form.get("fruity_breath", "no")
        return redirect(url_for("control_step2"))
    return render_template("control_step1.html")

@app.route("/control-step-2", methods=["GET", "POST"])
def control_step2():
    if request.method == "POST":
        session["vitals"]        = request.form.getlist("vitals")
        session["ctrl_symptoms"] = request.form.getlist("symptoms")
        session["num_vitals"]    = {
            "bmi":    request.form.get("bmi_val", ""),
            "bp_sys": request.form.get("bp_sys", ""),
            "bp_dia": request.form.get("bp_dia", ""),
            "hr":     request.form.get("hr", ""),
            "hba1c":  request.form.get("hba1c", ""),
        }
        return redirect(url_for("control_results"))
    return render_template("control_step2.html")

@app.route("/control-results")
def control_results():
    # Guard: redirect to home if no valid assessment session exists
    if not session.get("name") and not session.get("user_email"):
        return redirect(url_for("landing"))
    emergency = (session.get("fruity_breath") == "yes")
    g    = session.get("glucose", {})
    fbs  = safe_float(g.get("fbs"))
    ppbs = safe_float(g.get("ppbs"))
    rbs  = safe_float(g.get("rbs"))
    freq = g.get("frequency", "regular")

    glucose_score  = min((12 if fbs >= 130 else 0) + (12 if ppbs >= 180 else 0) +
                         (8 if rbs >= 200 else 0) + (8 if freq == "rare_never" else 0), 40)
    duration_score = {"lt1": 2, "1to2": 4, "3to4": 6, "5": 8, "gt5": 10}.get(session.get("duration", "lt1"), 2)
    vitals_score   = min(sum({"bmi_high": 6, "high_bp": 6, "high_hr": 4, "inactive": 4}.get(v, 0)
                             for v in session.get("vitals", [])), 20)
    symptoms_score = min(sum({"frequent_urination": 3, "excessive_thirst": 3, "fatigue": 3,
                               "blurred_vision": 3, "slow_healing": 3, "tingling": 3,
                               "frequent_infections": 2}.get(s, 0)
                              for s in session.get("ctrl_symptoms", [])), 20)
    total_raw = glucose_score + duration_score + vitals_score + symptoms_score
    score = round((total_raw / 90) * 10, 1) if not emergency else None

    if emergency:
        category, color, diet = "Emergency", "emergency", ""
    elif score <= 3:
        category, color = "Well Controlled", "green"
        diet = ("Excellent work! Continue your current routine. Maintain consistent meal timing, "
                "prioritise whole foods, and keep monitoring glucose levels regularly.")
    elif score <= 6:
        category, color = "Moderately Controlled", "orange"
        diet = ("Reduce carbohydrate portions, avoid sugary snacks, increase vegetable and fibre intake, "
                "and follow a structured meal plan with your dietitian.")
    elif score <= 8:
        category, color = "Poorly Controlled", "red"
        diet = ("Strictly limit sugar and refined carbs. Work closely with your healthcare provider "
                "for a personalised meal plan. Monitor glucose after every meal.")
    else:
        category, color = "Critical", "critical"
        diet = ("Seek immediate medical advice. Follow a medically supervised diet. "
                "Avoid all added sugars and high-glycaemic foods until glucose is stabilised.")

    num_vitals    = session.get("num_vitals", {})
    micro_actions = get_micro_actions({
        "score": score or 0,
        "bmi_high": "bmi_high" in session.get("vitals", []),
        "activity_mins": 0 if "inactive" in session.get("vitals", []) else 40,
    })
    graph_data = {
        "fbs": fbs or None, "ppbs": ppbs or None, "rbs": rbs or None,
        "bmi": safe_float(num_vitals.get("bmi")) if num_vitals.get("bmi") else None,
        "bp_sys": safe_float(num_vitals.get("bp_sys")) if num_vitals.get("bp_sys") else None,
        "bp_dia": safe_float(num_vitals.get("bp_dia")) if num_vitals.get("bp_dia") else None,
        "hr": safe_float(num_vitals.get("hr")) if num_vitals.get("hr") else None,
        "hba1c": safe_float(num_vitals.get("hba1c")) if num_vitals.get("hba1c") else None,
        "duration_yrs": {"lt1": "<1", "1to2": "1-2", "3to4": "3-4", "5": "5", "gt5": "5+"}.get(session.get("duration", "lt1"), "?"),
        "symptoms": session.get("ctrl_symptoms", []),
        "vitals_checked": session.get("vitals", []),
    }

    record = {
        "timestamp": datetime.datetime.now().isoformat(),
        "role": session.get("role"),
        "name": session.get("name"),
        "age":  session.get("age"),
        "weight": session.get("weight"),
        "type": "control_assessment",
        "emergency": emergency,
        "glucose": g, "num_vitals": num_vitals,
        "duration": session.get("duration"),
        "vitals": session.get("vitals", []),
        "symptoms": session.get("ctrl_symptoms", []),
        "score": score, "category": category, "color": color, "diet_advice": diet,
    }
    if session.get("user_email"):
        save_record(record)

    session["result"] = record

    return render_template("control_results.html",
        score=score, category=category, color=color, diet=diet,
        name=session.get("name"), emergency=emergency,
        graph_data=json.dumps(graph_data),
        micro_actions=micro_actions,
        symptoms=session.get("ctrl_symptoms", []),
        vitals=session.get("vitals", []),
        is_logged_in=bool(session.get("user_email")),
        lang=session.get("lang", "en"),
    )

# ── Streak Dashboard ──────────────────────────────────────────────────────────
@app.route("/streak", methods=["GET"])
def streak_dashboard():
    is_logged_in = bool(session.get("user_email"))
    name = session.get("user_name") or session.get("name", "User")
    score = category = None
    if session.get("result"):
        score    = session["result"].get("score")
        category = session["result"].get("category")

    today = datetime.date.today().isoformat()
    # Load streak for BOTH logged-in and guest users
    user_key    = _streak_key()
    streak_data = load_streak(user_key)
    current_streak = streak_data.get("current", 0)
    best_streak    = streak_data.get("best", 0)
    last_updated   = streak_data.get("last_updated", "")
    weekly_data    = streak_data.get("weekly_data", [])
    already_checked = (last_updated == today)
    week_days = []
    consistency = 0

    for i in range(6, -1, -1):
        d = (datetime.date.today() - datetime.timedelta(days=i)).isoformat()
        week_days.append({
            "date": d,
            "short": ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][
                (datetime.date.today() - datetime.timedelta(days=i)).weekday()],
            "checked": d in weekly_data,
        })
    consistency = round((sum(1 for d in week_days if d["checked"]) / 7) * 100)

    return render_template("streak.html",
        name=name, score=score, category=category,
        current_streak=current_streak, best_streak=best_streak,
        last_checkin=last_updated, today=today,
        already_checked=already_checked,
        week_days=week_days, consistency=consistency,
        active_challenges=load_active_challenges(),
        is_logged_in=is_logged_in,
        lang=session.get("lang", "en"),
    )

@app.route("/streak/checkin", methods=["POST"])
def streak_checkin():
    """Streak check-in — available for both logged-in and guest users."""

    user_key    = _streak_key()
    streak_data = load_streak(user_key)
    today       = datetime.date.today().isoformat()
    yesterday   = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    current_streak = streak_data.get("current", 0)
    best_streak    = streak_data.get("best", 0)
    last_updated   = streak_data.get("last_updated", "")
    weekly_data    = streak_data.get("weekly_data", [])
    log            = streak_data.get("log", [])

    if last_updated == today:
        return jsonify({"status": "already_checked",
                        "current_streak": current_streak,
                        "best_streak": best_streak,
                        "last_updated": today,
                        "weekly_data": weekly_data})

    log.append({
        "date": today,
        "sleep": request.form.get("sleep", ""),
        "activity_mins": request.form.get("activity_mins", ""),
        "diet_ok": request.form.get("diet_ok", "no"),
        "mood": request.form.get("mood", "ok"),
        "glucose_checked": request.form.get("glucose_checked", "no"),
    })
    current_streak = current_streak + 1 if last_updated == yesterday else 1
    best_streak    = max(best_streak, current_streak)
    if today not in weekly_data:
        weekly_data.append(today)
    weekly_data = weekly_data[-30:]
    streak_data = {"current": current_streak, "best": best_streak,
                   "last_updated": today, "weekly_data": weekly_data, "log": log}
    save_streak(user_key, streak_data)
    return jsonify({"status": "ok",
                    "current_streak": current_streak,
                    "best_streak": best_streak,
                    "last_updated": today,
                    "weekly_data": weekly_data})

@app.route("/streak/restore", methods=["POST"])
def streak_restore():
    """
    Guest streak recovery: JS calls this on page load with localStorage data.
    Writes it into Flask session so the server-rendered page is consistent.
    Ignored for logged-in users (their streak lives in the users file).
    """
    if session.get("user_email"):
        return jsonify({"ok": False, "reason": "logged_in"})
    payload = request.get_json(silent=True) or {}

    # FIX D: Validate weekly_data — only accept real ISO dates within last 60 days
    today_date = datetime.date.today()
    min_date   = (today_date - datetime.timedelta(days=60)).isoformat()
    max_date   = today_date.isoformat()

    def is_valid_date(d):
        if not isinstance(d, str) or len(d) != 10:
            return False
        try:
            datetime.date.fromisoformat(d)
            return min_date <= d <= max_date
        except ValueError:
            return False

    raw_weekly  = payload.get("weekly_data", [])
    clean_weekly = [d for d in raw_weekly if is_valid_date(d)]

    # Validate last_updated
    last_updated = str(payload.get("last_updated", ""))
    if not is_valid_date(last_updated):
        last_updated = ""

    # Clamp current/best to sane values (max 60 = max possible in 60-day window)
    current_val = min(max(int(payload.get("current", 0)), 0), 60)
    best_val    = min(max(int(payload.get("best",    0)), 0), 60)
    best_val    = max(best_val, current_val)  # best can't be less than current

    restored = {
        "current":      current_val,
        "best":         best_val,
        "last_updated": last_updated,
        "weekly_data":  clean_weekly,
        "log":          list(payload.get("log", []))[-30:],  # keep only last 30 log entries
    }
    session["guest_streak"] = restored
    session.modified = True
    return jsonify({"ok": True})

# ── Challenges ────────────────────────────────────────────────────────────────
CHALLENGES_DB = {
    "sugar_reset": {"id": "sugar_reset", "name": "7-Day Sugar Reset", "icon": "🍬",
                    "desc": "Avoid added sugars for 7 days", "days": 7},
    "steps_10k":   {"id": "steps_10k",   "name": "10K Steps Challenge",   "icon": "👟",
                    "desc": "Walk 10,000 steps daily for 5 days",          "days": 5},
    "sleep_fix":   {"id": "sleep_fix",   "name": "5-Day Sleep Fix",       "icon": "😴",
                    "desc": "Sleep 7–8 hours for 5 consecutive days",      "days": 5},
}

@app.route("/challenges", methods=["GET"])
def challenges():
    return render_template("challenges.html",
        active_challenges=load_active_challenges(),
        name=session.get("name", "User"),
        today=datetime.date.today().isoformat(),
        is_logged_in=bool(session.get("user_email")),
        lang=session.get("lang", "en"),
    )

@app.route("/challenges/join", methods=["POST"])
def join_challenge():
    challenge_id = request.form.get("challenge_id")
    # FIX A: load from correct per-user store
    active = load_active_challenges()
    if challenge_id in CHALLENGES_DB:
        ch = CHALLENGES_DB[challenge_id].copy()
        ch["start_date"] = datetime.date.today().isoformat()
        ch["progress"] = 0
        ch["last_completed_date"] = ""
        if not any(a["id"] == challenge_id for a in active):
            active.append(ch)
    # FIX A: persist to correct per-user store
    save_active_challenges(active)
    return redirect(url_for("challenges"))

# ── Download Report ───────────────────────────────────────────────────────────
@app.route("/download-report")
def download_report():
    r = session.get("result", {})
    if not r:
        return redirect(url_for("landing"))
    now         = datetime.datetime.now()
    user_key    = _streak_key()
    streak_data = load_streak(user_key) if user_key else {}
    return render_template("report.html",
        r=r,
        report_date=now.strftime("%d %B %Y"),
        report_time=now.strftime("%I:%M %p"),
        current_year=now.year,
        streak=streak_data.get("current", 0),
        spct=round((r.get("score", 0) / 10) * 100) if r.get("score") is not None else 0,
        is_logged_in=bool(session.get("user_email")),
        lang=session.get("lang", "en"),
    )

if __name__ == "__main__":
    app.run(debug=True, port=5050)
