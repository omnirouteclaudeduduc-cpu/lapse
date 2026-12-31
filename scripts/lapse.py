"""Run lapse straight from the plugin or extension folder, without installing anything."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from lapse.cli import main  # noqa: E402

raise SystemExit(main())
