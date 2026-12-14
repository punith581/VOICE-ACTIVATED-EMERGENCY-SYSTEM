import os
import re
import sqlite3
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "local-development-only-change-this")

# Render's free filesystem is temporary. This SQLite file is suitable for a demo,
# but use a managed persistent database before relying on this for real users.
DATABASE_PATH = os.environ.get("DATABASE_PATH", "instance/alertify.sqlite3")
Path(DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER_EXTERNAL_URL")),
)


def db_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    with db_connection() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                name TEXT NOT NULL,
                number TEXT NOT NULL,
                UNIQUE(username, number),
                FOREIGN KEY(username) REFERENCES users(username) ON DELETE CASCADE
            )
        """)


init_db()


def logged_in():
    return bool(session.get("user"))


def valid_e164(number):
    # International format: + followed by 8 to 15 digits; first digit is non-zero.
    return bool(re.fullmatch(r"\+[1-9]\d{7,14}", number or ""))


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok"})


@app.get("/")
def index():
    if logged_in():
        return redirect(url_for("dashboard"))
    return render_template("signin.html")


@app.get("/ma")
def dashboard():
    if not logged_in():
        return redirect(url_for("index"))
    return render_template("main.html", username=session["user"])


@app.post("/signup")
def signup():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        return jsonify(error="Username must be 3–32 characters (letters, numbers, _, ., -)."), 400
    if len(password) < 10:
        return jsonify(error="Use a password with at least 10 characters."), 400

    try:
        with db_connection() as db:
            db.execute(
                "INSERT INTO users(username, password_hash) VALUES (?, ?)",
                (username, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError:
        return jsonify(error="That username is already registered."), 409

    return jsonify(message="Account created. You can now log in."), 201


@app.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    with db_connection() as db:
        user = db.execute(
            "SELECT username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify(error="Invalid username or password."), 401

    session.clear()
    session["user"] = user["username"]
    return jsonify(message="Login successful.")


@app.post("/logout")
def logout():
    session.clear()
    return jsonify(message="Logged out.")


@app.get("/get_numbers")
def get_numbers():
    if not logged_in():
        return jsonify(error="Please log in."), 401
    with db_connection() as db:
        rows = db.execute(
            "SELECT id, name, number FROM contacts WHERE username = ? ORDER BY id",
            (session["user"],),
        ).fetchall()
    return jsonify(contacts=[dict(row) for row in rows])


@app.post("/register_contacts")
def register_contacts():
    if not logged_in():
        return jsonify(error="Please log in first."), 401

    data = request.get_json(silent=True) or {}
    contacts = data.get("contacts")
    if not isinstance(contacts, list) or not contacts:
        return jsonify(error="Add at least one emergency contact."), 400

    cleaned = []
    for item in contacts:
        if not isinstance(item, dict):
            return jsonify(error="Invalid contact data."), 400
        name = (item.get("name") or "").strip()
        number = (item.get("number") or "").strip()
        if not name or len(name) > 80 or not valid_e164(number):
            return jsonify(error=f"Check the name and international phone number for {name or 'this contact'}. Use +countrycode followed by digits."), 400
        cleaned.append((session["user"], name, number))

    try:
        with db_connection() as db:
            db.executemany(
                "INSERT OR IGNORE INTO contacts(username, name, number) VALUES (?, ?, ?)",
                cleaned,
            )
    except sqlite3.Error:
        app.logger.exception("Could not save emergency contacts")
        return jsonify(error="Could not save contacts. Please try again."), 500

    return jsonify(message="Emergency contacts saved."), 201


@app.delete("/contacts/<int:contact_id>")
def delete_contact(contact_id):
    if not logged_in():
        return jsonify(error="Please log in."), 401
    with db_connection() as db:
        result = db.execute(
            "DELETE FROM contacts WHERE id = ? AND username = ?",
            (contact_id, session["user"]),
        )
    if result.rowcount == 0:
        return jsonify(error="Contact not found."), 404
    return jsonify(message="Contact deleted.")


@app.post("/send_alert")
def send_alert():
    if not logged_in():
        return jsonify(error="Please log in."), 401

    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "Alertify emergency alert. I may need help.").strip()
    try:
        latitude = float(data.get("latitude"))
        longitude = float(data.get("longitude"))
    except (TypeError, ValueError):
        return jsonify(error="Location is required. Allow location access and try again."), 400

    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return jsonify(error="The location coordinates are invalid."), 400
    if len(message) > 500:
        return jsonify(error="Alert message is too long."), 400

    with db_connection() as db:
        rows = db.execute(
            "SELECT number FROM contacts WHERE username = ?",
            (session["user"],),
        ).fetchall()

    recipients = [row["number"] for row in rows]
    if not recipients:
        return jsonify(error="Add at least one emergency contact before sending an alert."), 400

    account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_PHONE_NUMBER")
    if not all((account_sid, auth_token, from_number)):
        return jsonify(error="SMS is not configured yet. Add the three Twilio environment variables in Render."), 503

    map_link = f"https://www.google.com/maps?q={latitude:.6f},{longitude:.6f}"
    body = f"ALERTIFY EMERGENCY ALERT\n{message}\nMy location: {map_link}"

    try:
        from twilio.rest import Client
        client = Client(account_sid, auth_token)
        sent = 0
        failures = 0
        for recipient in recipients:
            try:
                client.messages.create(body=body, from_=from_number, to=recipient)
                sent += 1
            except Exception:
                failures += 1
                app.logger.exception("Twilio could not send an alert to one saved contact")
        if sent == 0:
            return jsonify(error="Twilio could not send the alert. Check your Twilio account, sender number and verified recipients."), 502
        return jsonify(message=f"SMS submitted to {sent} contact(s).", sent=sent, failed=failures)
    except Exception:
        app.logger.exception("Twilio alert operation failed")
        return jsonify(error="SMS service error. Check the Render logs and Twilio configuration."), 502


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
