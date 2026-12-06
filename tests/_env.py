"""Shared test environment: must be imported before any autopilot module."""
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["AUTOPILOT_PROJECT_ROOT"] = str(TMP)
os.environ["AUTOPILOT_SECRETS"] = str(TMP / "tokens.json")
os.environ["AUTOPILOT_RUNLOG"] = str(TMP / "runs.log")
os.environ["AUTOPILOT_DATA"] = str(TMP / "data")
for k in ["META_APP_ID", "META_APP_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
          "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"]:
    os.environ[k] = "x"

