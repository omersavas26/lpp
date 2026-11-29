"""First start only: write /data/settings.json with one saved provider that every job (LLM, STT, TTS) points at.
After that the UI owns the file (add more providers, switch per job); delete it to re-seed.
The provider's API key comes from the env var EP_PROV_<PROVIDER_ID>_API_KEY, never from here."""
import json
import os
from pathlib import Path

path = Path(os.environ.get("EP_DATA_DIR", "/data")) / "settings.json"
if path.exists():
    raise SystemExit(0)
e = os.environ.get
pid = "".join(c for c in e("PROVIDER_ID", "main").lower() if c.isalnum()) or "main"
base = e("PROVIDER_BASE_URL", "https://api.openai.com/v1")
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({
    "providers": [{"id": pid, "name": e("PROVIDER_NAME", "Default"), "base_url": base}],
    "llm": {"chat": {"provider_id": pid, "base_url": base, "model": e("LLM_MODEL", "gpt-4o-mini")}},
    "stt": {"provider": "openai_compatible",
            "openai_compatible": {"provider_id": pid, "base_url": base, "model": e("STT_MODEL", "whisper-1")}},
    "tts": {"provider": "openai_compatible",
            "openai_compatible": {"provider_id": pid, "base_url": base, "model": e("TTS_MODEL", "tts-1"),
                                  "voice": e("TTS_VOICE", "alloy")}},
    "conversation": {"language": e("LPP_LANGUAGE", "en")},
    "tools": {"enabled": {"web_search": True}},
    "resources": {"auto_light_on_low_ram": False},
}, indent=2))
print("seeded", path)
