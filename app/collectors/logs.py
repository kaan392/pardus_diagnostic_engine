import os
import subprocess


def _plain_env():
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


def _is_noise(line):
    # journalctl'in log olmayan satırları
    return line.startswith("-- ") or line.startswith("Hint:")


def collect_error_logs(limit=100, since=None):
    """since: "YYYY-MM-DD HH:MM:SS" - verilirse yalnızca o andan sonraki kayıtlar alınır."""
    command = [
        "journalctl",
        "-p", "err",
        "-b",
        "--no-pager",
        "-o", "short",
        "-n", str(int(limit)),
    ]

    if since:
        command += ["--since", str(since)]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=15,
            env=_plain_env(),
        )
    except FileNotFoundError:
        return {
            "success": False,
            "error": "journalctl bulunamadı (systemd gerekli).",
            "logs": [],
        }
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "error": "journalctl zaman aşımına uğradı.",
            "logs": [],
        }
    except OSError as exc:
        return {"success": False, "error": str(exc), "logs": []}

    if result.returncode != 0:
        return {
            "success": False,
            "error": result.stderr.strip(),
            "logs": [],
        }

    logs = [
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip() and not _is_noise(line.strip())
    ]

    return {
        "success": True,
        "error": None,
        "logs": logs,
    }
