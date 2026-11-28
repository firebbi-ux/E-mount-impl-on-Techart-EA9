#!/usr/bin/env python3
"""Safety checks and bounded restore helpers for EA9 full-flash backups."""

FLASH_SIZE = 0x20000
BOOTLOADER_END = 0x5000
APP_BASE = 0x5000
APP_END = 0x16000
APP_SIZE = APP_END - APP_BASE
LOG_BASE = APP_END
REPORT_LEN = 64


def validate_backup(data):
    """Validate the complete backup and return its bootloader/app slices."""
    if len(data) != FLASH_SIZE:
        raise ValueError("backup must be exactly 128 KiB")
    boot = data[:BOOTLOADER_END]
    if not boot or all(b == 0xFF for b in boot) or all(b == 0x00 for b in boot):
        raise ValueError("bootloader backup region is blank or erased")
    if len(set(boot)) < 8:
        raise ValueError("bootloader backup region has implausibly little data")
    return boot, data[APP_BASE:APP_END]


def verify_bootloader_reads(backup_boot, first_read, second_read):
    """Validate backup/live reads without requiring mutable version bytes to match.

    CHECK/START version bookkeeping is mutable bootloader state. A failed update
    can change it while leaving the bootloader executable. Requiring a byte-for-
    byte match here would make an application-only recovery impossible.
    """
    expected = BOOTLOADER_END
    if len(backup_boot) != expected or len(first_read) != expected or len(second_read) != expected:
        raise ValueError("bootloader region read is incomplete")
    if first_read != second_read:
        raise ValueError("bootloader changed between independent reads")
    for label, region in (("backup", backup_boot), ("connected", first_read)):
        if all(b == 0xFF for b in region) or all(b == 0x00 for b in region):
            raise ValueError("%s bootloader region is blank or erased" % label)
        if len(set(region)) < 8:
            raise ValueError("%s bootloader region has implausibly little data" % label)
    # Deliberately do not compare first_read with backup_boot: the mutable
    # bootloader version declaration may legitimately differ after a failed
    # START. Backup identity is therefore not proven by this check.
    return True


def restore_application_payload(data):
    """Return the exact app partition; never include bootloader or TRACE LOG."""
    _boot, app = validate_backup(data)
    if len(app) != APP_SIZE:
        raise ValueError("backup application region is incomplete")
    return app

def make_sha256_manifest(data):
    import hashlib
    return hashlib.sha256(data).hexdigest() + "\n"

def verify_sha256_manifest(data, manifest_text):
    import hashlib
    fields = manifest_text.strip().split()
    if not fields or len(fields[0]) != 64:
        raise ValueError("missing or malformed SHA-256 manifest")
    expected = fields[0].lower()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ValueError("backup SHA-256 does not match its sidecar manifest")
    return actual

def restore_application_region(dev, payload, progress=None):
    """Stream exactly the application partition using the bootloader's DATA/ACK protocol.

    Do not issue READ/CHECK after START: while streaming, the bootloader treats
    every 64-byte report as the next DATA packet. The final ACK is the end of
    the host-side transfer, matching the reference Windows Flasher.
    """
    if len(payload) != APP_SIZE:
        raise ValueError("restore payload must be exactly the application partition")
    if APP_SIZE % REPORT_LEN:
        raise ValueError("application partition is not aligned to HID report size")
    for offset in range(0, APP_SIZE, REPORT_LEN):
        dev.send(payload[offset:offset + REPORT_LEN])
        if dev.recv() is None:
            raise TimeoutError("restore stream stopped receiving ACKs at 0x%05x" % offset)
        if progress is not None:
            progress((offset + REPORT_LEN) * 100 // APP_SIZE)
    return True
