"""
The "mood" a person shows while they're live on Nearby: what they're open to RIGHT NOW.
A fixed list, not free text — free text invites abuse. The app fetches this list from the server
(GET /api/nearby/moods) so labels can change without a front-end release and can never drift.

A mood is an invitation to a conversation, never consent to anything more; the wording below is
deliberately about talking, meeting and hanging out. It lives and dies with the Nearby session
(see utils/geo.py): cleared when the session ends, never stored as history.
"""
MOODS = [
    {"key": "chat",     "label": "Up for a chat",          "emoji": "💬"},
    {"key": "friends",  "label": "Meeting new friends",    "emoji": "🤝"},
    {"key": "dating",   "label": "Open to dating",         "emoji": "💛"},
    {"key": "hangouts", "label": "Here for the hangouts",  "emoji": "🎯"},
    {"key": "quiet",    "label": "Quiet, just browsing",   "emoji": "🌙"},
]
MOOD_KEYS = {m["key"] for m in MOODS}
