# Alertify - Render deployment preparation

## Files
- `app.py`: one Flask application (replaces the two-server arrangement)
- `templates/signin.html`: signup/login page
- `templates/main.html`: contacts, browser voice recognition, GPS and SMS interface
- `requirements.txt`: deployment dependencies

## Local run in PyCharm
1. Open the project folder in PyCharm.
2. Create/activate a virtual environment.
3. Install dependencies: `python -m pip install -r requirements.txt`
4. Set local environment variables if testing SMS:
   - `SECRET_KEY`: a long random value
   - `TWILIO_ACCOUNT_SID`
   - `TWILIO_AUTH_TOKEN`
   - `TWILIO_PHONE_NUMBER`
5. Run `app.py`.
6. Open `http://127.0.0.1:5000`.

Without Twilio variables, signup/login/contact management still works; SMS returns a clear configuration error.

## Render settings
- Root Directory: blank
- Build Command: `pip install -r requirements.txt`
- Start Command: `gunicorn app:app`
- Instance type: Free

Add these Render environment variables:
- `SECRET_KEY`: generate a long random secret; do not commit it.
- `TWILIO_ACCOUNT_SID`: from your Twilio console.
- `TWILIO_AUTH_TOKEN`: from your Twilio console.
- `TWILIO_PHONE_NUMBER`: your Twilio sender number in +countrycode format.

## Important limitations
- The SQLite database in this starter is stored on the service filesystem. Render free web services have an ephemeral filesystem; data can be lost on redeploy/restart. Use a persistent managed database before storing real accounts or emergency contacts.
- Browser speech recognition varies by browser/device, may require an internet connection, and is not guaranteed to run continuously in the background. The user must keep the page open and start listening.
- Browser microphone and geolocation require HTTPS in deployed use and user permission.
- Twilio trial accounts may only message verified destination numbers and may impose other restrictions.
- This is a student/demo starter, not a certified emergency-response service. Do not rely on it for real emergencies until security, persistence, SMS delivery and location accuracy have been independently tested.
