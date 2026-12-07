# Kök neden tespitinin ürettiği özel problemler için kurallar.
# Her kural, çözümün hangi repair modülünde (category) bulunduğunu da söyler;
# böylece (kategori, çözüm) çifti her zaman tutarlı kalır.
_RULES = {
    "service_start_failure": {
        "category": "systemd",
        "action": "diagnose_service",
        "reason": "Servis başlatma hatasının nedeni belirlenemedi."
    },

    "service_not_found": {
        "category": "systemd",
        "action": "ignore",
        "reason": "Servis veya unit bulunamadı."
    },

    "temporary_scope": {
        "category": "systemd",
        "action": "ignore",
        "reason": "Geçici scope artık mevcut değil."
    },

    "missing_kernel_headers": {
        "category": "kernel",
        "action": "install_kernel_headers",
        "reason": "Kernel header paketleri eksik."
    },

    "kernel_reboot_required": {
        "category": "kernel",
        "action": "reboot_and_reconfigure_virtualbox",
        "reason": "Yeni kernel kuruldu ama sistem yeniden başlatılmadı."
    },

    "vmwgfx_hypervisor_incompatible": {
        "category": "graphics",
        "action": "check_graphics_configuration",
        "reason": "vmwgfx sürücüsü bu sanallaştırma ortamıyla uyumsuz."
    },
}


def get_service_rule(analysis):
    problem = analysis.get("problem", "unknown")

    if problem in _RULES:
        return dict(_RULES[problem])

    return {
        "category": analysis.get("category", "unknown"),
        "action": analysis.get("solution", "manual_review"),
        "reason": "Knowledge Base tarafından belirlenen çözüm."
    }
