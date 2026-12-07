from app.analyzers.classifier import classify_log
from app.analyzers.log_parser import parse_log_line
from app.analyzers.log_filter import normalize_message, group_logs


def test_longest_pattern_wins():
    result = classify_log({"message": "Failed to start gdm.service - GNOME Display Manager."})
    assert result["category"] == "systemd"          # yeni systemd biçimi: generic eşleşme
    result = classify_log({"message": "Failed to start GNOME Display Manager."})
    assert result["category"] == "desktop"          # eski biçim: özel pattern daha uzun


def test_tie_break_is_deterministic():
    assert classify_log({"message": "gnome-shell crashed"})["category"] == "desktop"
    assert classify_log({"message": "Buffer I/O error on dev sda1"})["category"] == "storage"
    assert classify_log({"message": "Read-only file system"})["category"] == "storage"
    assert classify_log({"message": "Permission denied"})["category"] == "permissions"


def test_short_pattern_needs_word_boundary():
    assert classify_log({"message": "Oops: 0002 [#1] SMP"})["category"] == "kernel"
    assert classify_log({"message": "poopsie happened"})["category"] == "unknown"


def test_unit_extraction_modern_format():
    line = "Nov 12 10:00:00 pardus systemd[1]: Failed to start vboxadd.service - VirtualBox Guest Additions."
    assert parse_log_line(line)["unit"] == "vboxadd.service"


def test_description_is_not_taken_as_unit():
    line = "Nov 12 10:00:00 pardus systemd[1]: Failed to start GNOME Display Manager."
    parsed = parse_log_line(line)
    assert parsed["unit"] is None
    assert parsed["category"] == "desktop"


def test_unit_only_for_systemd_source():
    line = "Nov 12 10:00:00 pardus other[5]: Failed to start foo.service - x"
    assert parse_log_line(line)["unit"] is None


def test_noise_lines_skipped():
    assert parse_log_line("-- Boot abc --") is None
    assert parse_log_line("Hint: You are currently not seeing messages") is None
    assert parse_log_line("") is None


def test_normalize_message():
    assert normalize_message("error at 0x1f2e code 42") == "error at <HEX> code <N>"
    assert normalize_message("xfs failure") == "xfs failure"


def test_group_counts_duplicates():
    line = "Nov 12 10:00:00 pardus kernel: Buffer I/O error on dev sda1, logical block 77"
    other = "Nov 12 10:00:05 pardus kernel: Buffer I/O error on dev sda1, logical block 99"
    groups = group_logs([parse_log_line(line), parse_log_line(other)])
    assert len(groups) == 1 and groups[0]["count"] == 2
