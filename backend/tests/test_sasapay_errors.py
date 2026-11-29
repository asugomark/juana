"""
SasaPay failures must be MESSAGES, never crashes — and the token cache must never outlive the credentials.
Real Flask app + throwaway SQLite; the network is faked. Run from the backend folder:

    python tests/test_sasapay_errors.py
"""
import os, sys, tempfile, json
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "juana_sasapay_test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.hangout import HangoutMember
from app.models.pass_model import Transaction
import app.utils.sasapay_client as sc

app = create_app(); c = app.test_client(); results = []
def check(name, cond, extra=""):
    results.append(cond); print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra else ""))
def register(email, name):
    r = c.post("/api/auth/register", json={"email": email, "password": "pw123456", "display_name": name, "birthdate": "1995-01-01"}).get_json()
    return r["token"], r["user"]["id"]
H = lambda t: {"Authorization": f"Bearer {t}"}

class R:
    def __init__(self, status, body=None): self.status_code = status; self.ok = status < 400; self._b = body or {}; self.text = json.dumps(self._b)
    def json(self): return self._b
token_calls = []
def fake_get(url, params=None, auth=None, timeout=None):
    token_calls.append((url, auth[0]))
    return R(200, {"access_token": "tok-" + auth[0], "expires_in": 3600}) if auth[0] == "good" else R(401, {"detail": "invalid_client"})
real_get, real_post = requests.get, requests.post
requests.get = fake_get

def cfg(client_id, base="https://api.sasapay.app"):
    app.config.update(SASAPAY_BASE_URL=base, SASAPAY_CLIENT_ID=client_id, SASAPAY_CLIENT_SECRET="s3cret", SASAPAY_MERCHANT_CODE="600000")
def raises(fn):
    try: fn(); return None
    except sc.SasaPayError as e: return str(e)

try:
    with app.app_context():
        db.create_all()
        host_t, host_id = register("host@t.co", "Host"); g_t, g_id = register("guest@t.co", "Guest")
        User.query.get(host_id).is_admin = True; db.session.commit()

        # ---- the failure from the log: Production + keys it doesn't accept ----
        cfg("bad")
        msg = raises(sc.get_access_token)
        check("rejected credentials raise a SasaPayError (was a raw HTTPError -> 500)", msg is not None)
        check("...whose message names the environment and says what to do", msg and "rejected" in msg and "Production" in msg and "Environment" in msg and "Settings" in msg, str(msg))
        n = len(token_calls); raises(sc.get_access_token)
        check("a failed sign-in is never cached (it asks SasaPay again)", len(token_calls) == n + 1)

        r = c.post("/api/passes/purchase", headers=H(g_t), json={"tier": "day", "phone_number": "0712345678"})
        check("buying a pass with bad credentials is a readable 502, not a 500 crash", r.status_code == 502 and "rejected" in r.get_json()["message"], f"{r.status_code} {r.get_json()}")

        h = c.post("/api/hangouts", headers=H(host_t), json={"title": "Trivia", "entry_price_cents": 20000, "venue": {"name": "F", "lat": -1.2, "lng": 36.8}}).get_json()
        r = c.post(f"/api/hangouts/{h['id']}/join", headers=H(g_t), json={"phone_number": "0712345678"})
        check("joining a paid hangout with bad credentials is a readable 502", r.status_code == 502 and "rejected" in r.get_json()["message"], f"{r.status_code}")
        check("...and leaves no half-member or phantom payment behind",
              HangoutMember.query.filter_by(hangout_id=h["id"], user_id=g_id).first() is None and Transaction.query.filter_by(user_id=g_id).first() is None)

        r = c.post("/api/admin/settings/sasapay/test", headers=H(host_t)).get_json()
        check("admin 'Test connection' reports the failure with the same helpful message", r["success"] is False and "rejected" in r["message"], str(r))

        # ---- the cache can't outlive the credentials ----
        sc._token_cache.clear(); token_calls.clear()
        cfg("good", "https://sandbox.sasapay.app")
        check("good credentials work", sc.get_access_token() == "tok-good" and len(token_calls) == 1)
        sc.get_access_token()
        check("...and are cached (no second sign-in)", len(token_calls) == 1)
        check("'Test connection' says Connected for the good keys", c.post("/api/admin/settings/sasapay/test", headers=H(host_t)).get_json()["success"] is True)

        cfg("bad", "https://sandbox.sasapay.app")
        check("after saving WRONG keys, the old token is NOT reused (this used to make Test say 'Connected')", raises(sc.get_access_token) is not None)
        check("...so 'Test connection' now correctly fails", c.post("/api/admin/settings/sasapay/test", headers=H(host_t)).get_json()["success"] is False)

        n = len(token_calls); cfg("good", "https://sandbox.sasapay.app"); sc.get_access_token()
        check("switching back to the good keys reuses its own cached token", len(token_calls) == n)
        cfg("good", "https://api.sasapay.app"); sc.get_access_token()
        check("switching Sandbox -> Production signs in afresh (separate cache per environment)", len(token_calls) == n + 1 and token_calls[-1][0].startswith("https://api.sasapay.app"))

        # ---- network trouble is a message too ----
        sc._token_cache.clear()
        def boom(*a, **k): raise requests.ConnectionError("dns failure")
        requests.get = boom
        check("SasaPay unreachable at sign-in -> readable error", "Couldn't reach SasaPay" in (raises(sc.get_access_token) or ""))
        requests.get = fake_get
        def slow(*a, **k): raise requests.Timeout("slow")
        requests.post = slow
        check("a timeout while requesting the prompt -> readable error", "Couldn't reach SasaPay" in (raises(lambda: sc.request_collection(
            phone_number="254712345678", amount=50, network_code="63902", account_reference="X", transaction_desc="x", callback_url="http://x")) or ""))
        requests.post = real_post

        cfg("")
        app.config.update(SASAPAY_CLIENT_SECRET="")
        check("no credentials at all still says 'not configured'", "not configured" in (raises(sc.get_access_token) or ""))
finally:
    requests.get, requests.post = real_get, real_post

print(f"\n{sum(results)}/{len(results)} checks passed"); sys.exit(0 if all(results) else 1)
