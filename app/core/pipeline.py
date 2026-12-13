"""
Tanılama hattı (pipeline).

CLI (main.py) ve GUI (workers.py) aynı kodu kullanır; böylece iki yerde ayrı
ayrı bakım yapmaya gerek kalmaz.

Akış: topla -> ayrıştır/sınıflandır -> grupla -> servis tanısı -> kök neden
      -> kural -> onarım çözümü -> (salt okunur) tanı komutlarını çalıştır
"""

from app.collectors.system import collect_system_info
from app.collectors.hardware import collect_hardware_info
from app.collectors.logs import collect_error_logs
from app.collectors.service_diagnostics import get_service_diagnostics

from app.analyzers.log_parser import parse_log_line
from app.analyzers.log_filter import group_logs
from app.analyzers.service_analyzer import analyze_service_error
from app.analyzers.root_cause import find_root_cause

from app.rules.service_rules import get_service_rule
from app.repair.repair_engine import get_repair, build_context
from app.repair.executor import run_info_commands

# Onarım gerektirmeyen / otomatik çözümü olmayan eylemler
NO_REPAIR_ACTIONS = (None, "", "ignore", "manual_review")


def parse_logs(raw_logs):
    parsed_logs = []

    for raw_log in raw_logs:
        parsed = parse_log_line(raw_log)

        if parsed:
            parsed_logs.append(parsed)

    return parsed_logs


def _no_diagnostics():
    return {
        "success": False,
        "status": "",
        "logs": "",
        "error": "",
        "error_code": None,
        "returncode": None,
    }


def analyze_group(group, service_cache=None, command_cache=None, run_diagnostics=True):
    """Tek bir problem grubunu analiz eder ve sonucu sözlük olarak döndürür."""
    service_cache = {} if service_cache is None else service_cache
    command_cache = {} if command_cache is None else command_cache

    original_category = group.get("category", "unknown")
    unit = group.get("unit")

    if unit:
        if unit not in service_cache:
            service_cache[unit] = get_service_diagnostics(unit)
        diagnostics = service_cache[unit]
    else:
        diagnostics = _no_diagnostics()

    analysis = analyze_service_error(group, diagnostics)
    analysis["category"] = original_category

    root_cause = find_root_cause(analysis, diagnostics)

    if root_cause["cause"] != "unknown":
        analysis["problem"] = root_cause["cause"]
        analysis["confidence"] = root_cause["confidence"]

    rule = get_service_rule(analysis)

    # Çözüm, kuralın bildirdiği kategorideki repair modülünde yaşar.
    category = rule.get("category") or original_category
    analysis["category"] = category

    action = rule.get("action")
    repair = None
    diagnostic_output = []

    if action not in NO_REPAIR_ACTIONS:
        repair = get_repair(category, action, build_context(analysis))

        if repair["success"] and run_diagnostics:
            commands = repair["solution"].get("commands") or []
            key = tuple(commands)

            if commands:
                if key not in command_cache:
                    command_cache[key] = run_info_commands(commands)
                diagnostic_output = command_cache[key]

    return {
        "group": group,
        "analysis": analysis,
        "root_cause": root_cause,
        "rule": rule,
        "repair": repair,
        "diagnostic_output": diagnostic_output,
    }


def _failed_result(group, exc):
    """Bir grubun analizi çökerse tüm tarama iptal olmasın."""
    analysis = analyze_service_error(group, {})
    reason = f"Analiz sırasında hata oluştu: {exc}"

    return {
        "group": group,
        "analysis": analysis,
        "root_cause": {
            "cause": analysis.get("problem", "unknown"),
            "explanation": reason,
            "confidence": 0.30,
            "category": analysis.get("category", "unknown"),
        },
        "rule": {
            "category": analysis.get("category", "unknown"),
            "action": "manual_review",
            "reason": reason,
        },
        "repair": None,
        "diagnostic_output": [],
    }


def run_diagnosis(progress=None, run_diagnostics=True, log_limit=100, since=None):
    """
    Tam tarama. ``progress(yüzde, mesaj)`` verilirse ilerleme bildirilir.
    ``since`` verilirse yalnızca o zamandan sonraki günlükler taranır.
    Dönüş: {"system", "hardware", "results"}
    Günlükler okunamazsa RuntimeError fırlatır.
    """
    def report(value, message):
        if progress:
            progress(value, message)

    report(5, "Sistem bilgileri okunuyor...")
    system = collect_system_info()
    hardware = collect_hardware_info()

    report(15, "Sistem günlükleri okunuyor...")
    logs = collect_error_logs(limit=log_limit, since=since)

    if not logs.get("success"):
        raise RuntimeError(logs.get("error") or "Loglar alınamadı.")

    report(30, "Günlükler analiz ediliyor...")

    groups = group_logs(parse_logs(logs.get("logs", [])))

    results = []
    service_cache = {}
    command_cache = {}
    total = max(len(groups), 1)

    for i, group in enumerate(groups):
        category = group.get("category", "unknown")

        report(
            40 + int((i / total) * 50),
            f"{category} problemi inceleniyor..."
        )

        try:
            results.append(
                analyze_group(group, service_cache, command_cache, run_diagnostics)
            )
        except Exception as exc:
            results.append(_failed_result(group, exc))

    report(100, "Tarama tamamlandı.")

    return {
        "system": system,
        "hardware": hardware,
        "results": results,
    }


def collect_actionable(results):
    """
    Sonuçlardan çalıştırılabilir onarımları toplar (aynı komut tekrar edilmez).
    Dönüş: (eylem listesi, yeniden_başlatma_gerekli_mi)
    Eylem: {"description", "command", "category", "problem"}
    """
    actions = []
    seen = set()
    reboot_needed = False

    for item in results:
        repair = item.get("repair")

        if not repair or not repair.get("success"):
            continue

        solution = repair["solution"]

        if solution.get("requires_reboot"):
            reboot_needed = True

        command = solution.get("command")

        if command and command not in seen:
            seen.add(command)
            actions.append({
                "description": solution.get("description", ""),
                "command": command,
                "category": item["analysis"].get("category", "unknown"),
                "problem": item["analysis"].get("problem", "unknown"),
            })

    return actions, reboot_needed
