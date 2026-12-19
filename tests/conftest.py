import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DSL_DATA_DIR", tempfile.mkdtemp(prefix="dsl-test-"))
os.environ["DSL_FAKE_LLM"] = "1"
