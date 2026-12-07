import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_kb_validator_passes():
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "validate_kb.py")], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout
