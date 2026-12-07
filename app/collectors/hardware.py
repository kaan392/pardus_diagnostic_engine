import psutil

# İlk çağrı her zaman 0.0 döner; burada "ısındırılır" ki sonraki çağrılar
# bloklamadan (interval=None) anlamlı değer versin.
psutil.cpu_percent(interval=None)


def collect_hardware_info():
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    return {
        "cpu_usage_percent": psutil.cpu_percent(interval=None),
        "ram_total_gb": round(memory.total / (1024 ** 3), 2),
        "ram_used_percent": memory.percent,
        "disk_total_gb": round(disk.total / (1024 ** 3), 2),
        "disk_used_percent": disk.percent,
    }
