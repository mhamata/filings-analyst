"""Run the UI on synthetic demo data (no keys, no database) for design work."""
import os
import sys

os.environ["APP_MODE"] = "demo"
from streamlit.web import cli  # noqa: E402

sys.argv = ["streamlit", "run", "app.py", "--server.headless", "true",
            "--server.port", "8521", "--server.runOnSave", "true"]
sys.exit(cli.main())
