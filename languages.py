"""
Language packs: everything that changes with the caller's language lives here.
Add a pack (e.g. Gulf Arabic) by copying one and changing the values.
"""

LANGS = {
    # Algerian Darija + French part names (the default).
    "dz": {
        "stt": {"transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
                "transcriptionLanguage": "ar-DZ"},
        "tts": {"ttsProvider": "Google", "ttsLanguage": "ar-XA", "voice": "ar-XA-Chirp3-HD-Charon"},
        "greeting": "السلام عليكم، معاك المساعد تاع محل قطع الغيار. واش تحوس عليه؟ For English, press star.",
        "fillers": ["دقيقة نشوفلك...", "دقيقة برك، راني نشوف...", "خليني نشوف في الستوك..."],
        "not_understood": "سمحلي، ما فهمتش مليح. تقدر تعاود؟",
    },
    "en": {
        "stt": {"transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
                "transcriptionLanguage": "en-US"},
        "tts": {"ttsProvider": "Google", "ttsLanguage": "en-US", "voice": "en-US-Chirp3-HD-Charon"},
        "hints": "brake pads,brake discs,oil filter,air filter,shock absorber,clutch kit,timing belt,"
                 "Kia,Hyundai,Chevrolet,Suzuki,Rio,Cerato,Sportage,Picanto,Atos,Accent,Elantra,"
                 "Aveo,Spark,Sail,Optra,Swift,Alto,front,rear",
        "welcome": "Hi! I'm the parts assistant of this Algerian auto-parts shop. "
                   "Which part are you looking for, and for which car?",
        "fillers": ["One moment, let me check...", "Just a second...", "Let me look in the stock..."],
        "not_understood": "Sorry, I didn't catch that. Could you say it again?",
        # Told to Gemini when the caller switches, so it answers in English from then on.
        "switch_note": "[The caller pressed star to switch to English. From now on reply only in "
                       "English, briefly, prices in Algerian dinars. The caller is probably testing the demo.]",
    },
}
DEFAULT_LANG = "dz"
SWITCH_KEY = "*"  # keypad key that switches the call to English


def language_message(lang: str) -> dict:
    """ConversationRelay 'language' message that switches STT and TTS mid-call."""
    pack = LANGS[lang]
    msg = {"type": "language", **pack["tts"], **pack["stt"]}
    if pack.get("hints"):
        msg["hints"] = pack["hints"]
    return msg
