"""
Komut çalıştırma katmanı.

Projedeki tüm komut çalıştırma işleri (CLI, GUI, tanı komutları) burada
toplanır. Amaçlar:

* Tanı (salt okunur) komutlarını güvenli şekilde çalıştırmak
  (``run_info_commands``) - tehlikeli komutlar çalıştırılmadan reddedilir.
* Onarım komutlarını yetkiyle çalıştırmak (``run_action`` / ``run_batch``).
* Yetkili komutların hepsini TEK bir pkexec penceresiyle çalıştırmak.
* Yapılan her işlemi kullanıcı günlüğüne yazmak (denetim izi).
"""

import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

DEFAULT_INFO_TIMEOUT = 8
DEFAULT_ACTION_TIMEOUT = 300
MAX_OUTPUT_CHARS = 3000

AUDIT_LOG = (
    Path.home() / ".local" / "share" / "pardus-diagnostic-engine" / "repair.log"
)


# ------------------------------------------------------------------
# Salt okunur (tanı) komut denetimi
# ------------------------------------------------------------------

_ALLOWED_REDIRECTS = re.compile(r"\d?>\s*/dev/null|2>&1")

_FORBIDDEN_WORDS = re.compile(
    r"(?<![\w./-])("
    r"reboot|shutdown|poweroff|halt|lock-sessions|"
    r"mkfs\S*|dd|rm|mv|cp|chmod|chown|chgrp|kill|killall|pkill|"
    r"tee|truncate|eval|xargs|bash|su|"
    r"insmod|rmmod|depmod|"
    r"systemctl\s+(?:start|stop|restart|reload|enable|disable|mask|unmask|"
    r"kill|reboot|poweroff|daemon-reload|isolate)"
    r")(?![\w-])"
)
# modprobe yalnızca --show-depends ile (modül yüklemeden bağımlılık listeleme) güvenlidir
_MODPROBE_LOADING = re.compile(r"(?<![\w./-])modprobe\b(?!\s+--show-depends)")
_PACKAGE_MUTATION = re.compile(
    r"\b(?:apt|apt-get)\s+(?:install|remove|purge|upgrade|dist-upgrade|"
    r"update|autoremove|clean|--fix-broken)\b"
    r"|\bdpkg\s+(?:--configure|-i|-r|-P|--install|--remove|--purge)\b"
)
_SIMULATION = re.compile(r"(?:^|\s)(?:-s|--simulate|--dry-run|--no-act)(?:\s|$)")


def is_safe_readonly(command):
    """(güvenli_mi, sebep) döndürür. Tanı komutları salt okunur olmalıdır."""
    if not command or not command.strip():
        return False, "Boş komut"

    cleaned = _ALLOWED_REDIRECTS.sub("", command)

    if ">" in cleaned:
        return False, "Dosyaya yönlendirme yapılamaz"

    if "sudo" in cleaned:
        if not re.search(r"\bsudo\s+(?:-l|-V|visudo\s+-c)\b", cleaned):
            return False, "Tanı komutunda yetki yükseltme kullanılamaz"

    if _MODPROBE_LOADING.search(cleaned):
        return False, "Modül yükleyen komut engellendi"

    if _FORBIDDEN_WORDS.search(cleaned):
        return False, "Sistemi değiştirebilecek komut engellendi"

    if _PACKAGE_MUTATION.search(cleaned) and not _SIMULATION.search(cleaned):
        return False, "Paket değiştiren komut tanı olarak çalıştırılamaz"

    return True, ""


# ------------------------------------------------------------------
# Düşük seviye çalıştırma
# ------------------------------------------------------------------

def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0


def has_gui_session():
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _env(plain_locale):
    env = dict(os.environ)
    if plain_locale:
        env["LC_ALL"] = "C"
        env["LANG"] = "C"
    return env


def _truncate(text, limit=MAX_OUTPUT_CHARS):
    text = (text or "").strip()
    if len(text) > limit:
        return text[:limit] + "\n... (çıktı kısaltıldı)"
    return text


def _run(argv, timeout, plain_locale=False):
    """(returncode, output, timed_out) döndürür. Süre aşımında süreç grubu öldürülür."""
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            env=_env(plain_locale),
            start_new_session=True,
        )
    except OSError as exc:
        return 127, f"Komut başlatılamadı: {exc}", False

    try:
        output, _ = proc.communicate(timeout=timeout)
        return proc.returncode, output or "", False
    except subprocess.TimeoutExpired:
        try:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            else:
                proc.kill()
        except OSError:
            pass
        output, _ = proc.communicate()
        return -9, output or "", True


def log_action(command, returncode, note=""):
    """Denetim izi - başarısız olsa bile uygulamayı etkilemez."""
    try:
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{stamp}\trc={returncode}\t{command}"
        if note:
            line += f"\t{note}"
        with open(AUDIT_LOG, "a", encoding="utf-8") as handle:
            handle.write(line.replace("\n", " ") + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------
# Tanı komutları
# ------------------------------------------------------------------

def run_info_commands(commands, timeout=DEFAULT_INFO_TIMEOUT):
    """Salt okunur tanı komutlarını çalıştırıp çıktısını döndürür."""
    results = []

    for command in commands or []:
        safe, reason = is_safe_readonly(command)

        if not safe:
            results.append({
                "command": command,
                "returncode": None,
                "output": f"Çalıştırılmadı: {reason}",
                "timed_out": False,
                "skipped": True,
            })
            continue

        code, output, timed_out = _run(["sh", "-c", command], timeout, True)

        results.append({
            "command": command,
            "returncode": code,
            "output": _truncate(output) or "(çıktı yok)",
            "timed_out": timed_out,
            "skipped": False,
        })

    return results


# ------------------------------------------------------------------
# Onarım komutları
# ------------------------------------------------------------------

_SUDO_AT_COMMAND_POSITION = re.compile(r"(^|[;&|(]\s*)sudo\s+")


def needs_privilege(command):
    return command.strip().startswith("sudo ")


def strip_sudo(command):
    """Zaten root iken komut içindeki 'sudo' önekleri gereksizdir."""
    return _SUDO_AT_COMMAND_POSITION.sub(r"\1", command.strip())


def _privileged_argv(shell_command):
    if is_root():
        return ["sh", "-c", strip_sudo(shell_command)]
    if shutil.which("pkexec"):
        return ["pkexec", "sh", "-c", strip_sudo(shell_command)]
    return None


def run_action(command, timeout=DEFAULT_ACTION_TIMEOUT, interactive=False):
    """
    Tek bir onarım komutunu çalıştırır.

    interactive=True (CLI): çıktı doğrudan terminale akar, sudo terminalden
    parola isteyebilir. GUI için interactive=False kullanılır.
    """
    privileged = needs_privilege(command)

    if interactive:
        shell_cmd = strip_sudo(command) if (privileged and is_root()) else command
        try:
            code = subprocess.run(["sh", "-c", shell_cmd]).returncode
        except OSError as exc:
            code = 127
            print(f"Komut başlatılamadı: {exc}")
        log_action(command, code, "cli")
        return {"command": command, "returncode": code, "output": ""}

    if privileged:
        argv = _privileged_argv(command)
        if argv is None:
            log_action(command, 127, "pkexec yok")
            return {
                "command": command,
                "returncode": 127,
                "output": "Yetkili işlem için pkexec bulunamadı.",
            }
    else:
        argv = ["sh", "-c", command]

    code, output, timed_out = _run(argv, timeout)
    if timed_out:
        output = (output + "\nZaman aşımı: komut durduruldu.").strip()

    log_action(command, code, "gui")
    return {"command": command, "returncode": code, "output": _truncate(output)}


_BATCH_SCRIPT = (
    'n=0; for c in "$@"; do n=$((n+1)); echo "@@START $n"; '
    'sh -c "$c" 2>&1; echo "@@RC $n $?"; done'
)
_MARKER = re.compile(r"^@@START (\d+)$", re.M)
_RC_MARKER = re.compile(r"^@@RC (\d+) (-?\d+)$", re.M)


def _parse_batch_output(output, count):
    chunks = {}
    starts = list(_MARKER.finditer(output))

    for i, match in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(output)
        chunks[int(match.group(1))] = output[match.end():end]

    results = []
    for index in range(1, count + 1):
        body = chunks.get(index)
        if body is None:
            results.append((None, ""))
            continue
        rc_match = _RC_MARKER.search(body)
        code = int(rc_match.group(2)) if rc_match else None
        text = _RC_MARKER.sub("", body).strip()
        results.append((code, text))
    return results


def run_batch(commands, progress=None, timeout=900):
    """
    Komut listesini çalıştırır. Yetki gerektirenlerin hepsi TEK pkexec
    penceresiyle çalışır (parola bir kez sorulur). Sonuçlar girdi sırasıyla
    döner: [{"command", "returncode", "output"}].
    """
    def report(percent, message):
        if progress:
            progress(percent, message)

    total = len(commands)
    results = [None] * total
    root_indexes = [i for i, c in enumerate(commands) if needs_privilege(c)]
    user_indexes = [i for i in range(total) if i not in root_indexes]

    done = 0

    for i in user_indexes:
        report(int(done / max(total, 1) * 90), f"[{done + 1}/{total}] Çalıştırılıyor...")
        results[i] = run_action(commands[i])
        done += 1

    if root_indexes:
        report(int(done / max(total, 1) * 90), "Yetkilendirme isteniyor...")
        root_commands = [strip_sudo(commands[i]) for i in root_indexes]

        if is_root() or shutil.which("pkexec"):
            prefix = [] if is_root() else ["pkexec"]
            argv = prefix + ["sh", "-c", _BATCH_SCRIPT, "sh"] + root_commands
            code, output, timed_out = _run(argv, timeout)
            parsed = _parse_batch_output(output, len(root_commands))

            for position, index in enumerate(root_indexes):
                rc, text = parsed[position]
                if rc is None:
                    if code in (126, 127) and not output.strip():
                        text = "Yetkilendirme reddedildi veya iptal edildi."
                    elif timed_out:
                        text = "Zaman aşımı: komut durduruldu."
                    else:
                        text = text or output.strip() or "Komut çalıştırılamadı."
                    rc = code if code not in (None, 0) else 1
                results[index] = {
                    "command": commands[index],
                    "returncode": rc,
                    "output": _truncate(text),
                }
                log_action(commands[index], rc, "batch")
        else:
            for index in root_indexes:
                results[index] = {
                    "command": commands[index],
                    "returncode": 127,
                    "output": "Yetkili işlem için pkexec bulunamadı.",
                }
                log_action(commands[index], 127, "pkexec yok")

        done += len(root_indexes)

    report(100, "Tamamlandı")
    return results


def reboot_system():
    """Sistemi yeniden başlatır (kullanıcı onayından sonra çağrılmalıdır)."""
    argv = _privileged_argv("systemctl reboot")
    if argv is None:
        return False
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    log_action("systemctl reboot", 0, "kullanıcı onayı")
    return True
