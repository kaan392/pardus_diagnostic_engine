import os
import sys

if __package__ in (None, ""):
    project_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..")
    )
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

from app.core.pipeline import run_diagnosis
from app.repair.executor import run_action


def ask_confirmation():
    # Varsayılan HAYIR: boş Enter sistemde değişiklik yapmaz.
    answer = input("Onarım uygulansın mı? [e/H]: ").strip().lower()
    return answer in ("e", "evet", "y", "yes")


def print_system_info(system, hardware):
    print("\n[SYSTEM]")

    for key, value in system.items():
        print(f"{key}: {value}")

    print("\n[HARDWARE]")

    for key, value in hardware.items():
        print(f"{key}: {value}")


def print_diagnostic(item):
    group = item["group"]
    analysis = item["analysis"]
    root_cause = item["root_cause"]
    rule = item["rule"]

    print("\n--------------------")

    print("Category:", analysis.get("category", "unknown"))
    print("Problem:", analysis.get("problem", "unknown"))
    print("Service:", analysis.get("service"))
    print("Unit:", analysis.get("unit"))
    print("Count:", group.get("count", 1))
    print("Severity:", analysis.get("severity", "low"))
    print("Confidence:", analysis.get("confidence", 0.30))

    print("Root Cause:", root_cause["cause"])
    print("Explanation:", root_cause["explanation"])

    print("Action:", rule["action"])


def print_diagnostic_output(outputs):
    for entry in outputs:
        print(f"\n  $ {entry['command']}")

        for line in entry["output"].splitlines()[:15]:
            print(f"    {line}")


def handle_repair(item):
    """
    Repair sonucunu yazdırır; değişiklik yapan komut varsa
    yalnızca kullanıcı onayından sonra çalıştırır.
    """
    repair = item.get("repair")

    if repair is None:
        print("Repair: Bu problem için onarım gerekmiyor.")
        return

    if not repair["success"]:
        print("Repair Engine:", repair["error"])
        return

    solution = repair["solution"]

    print("Solution:", solution["description"])

    # Bilgi amaçlı komutlar (çıktıları tarama sırasında çalıştırıldı)
    if "commands" in solution:
        print("Commands:")

        for command in solution["commands"]:
            print(f"  {command}")

        print_diagnostic_output(item.get("diagnostic_output", []))

        for step in solution.get("manual_steps", []):
            print(f"  Elle yapılacak: {step}")

        return

    command = solution.get("command")

    if not command:
        return

    print("Command:", command)

    if solution.get("requires_confirmation", True):
        print("Requires Confirmation: Yes")
        print("\nBu işlem sisteminizde değişiklik yapabilir.")

        if not ask_confirmation():
            print("\nOnarım iptal edildi.")
            return

        print("\nKomut çalıştırılıyor...\n")

        result = run_action(command, interactive=True)

        if result["returncode"] == 0:
            print("\nOnarım komutu başarıyla tamamlandı.")
        else:
            print(
                f"\nOnarım komutu hata koduyla tamamlandı: "
                f"{result['returncode']}"
            )
    else:
        print("Requires Confirmation: No")
        print("\nBilgi amaçlı komut:", command)


def main():
    print("=== Pardus Diagnostic Engine ===")

    try:
        data = run_diagnosis()
    except RuntimeError as exc:
        print(f"\nLog alınamadı: {exc}")
        return

    print_system_info(data["system"], data["hardware"])

    print("\n[DIAGNOSTIC]")

    for item in data["results"]:
        print_diagnostic(item)
        handle_repair(item)


if __name__ == "__main__":
    main()
