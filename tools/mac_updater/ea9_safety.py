#!/usr/bin/env python3
"""Safety checks and bounded transfer helpers for EA9 full-flash backups."""

FLASH_SIZE = 0x20000
BOOTLOADER_END = 0x5000
APP_BASE = 0x5000
APP_END = 0x16000
APP_SIZE = APP_END - APP_BASE
LOG_BASE = APP_END
REPORT_LEN = 64
MAGIC = b"\x95\x27\x68\x18"
CMD_START = b"\x01\x01"
CMD_CHECK = b"\x02\x02"
APP_SAFE_END = 0x16000


def validate_version(version):
    """Return a valid START version triplet; never invent a fallback."""
    version = tuple(version)
    if (len(version) != 3 or
            any(not isinstance(x, int) or not 0 <= x <= 255 for x in version) or
            version == (0, 0, 0)):
        raise ValueError("invalid firmware version declaration: %r" % (version,))
    return version


def validate_backup(data):
    """Validate the complete backup and return its bootloader/app slices."""
    if len(data) != FLASH_SIZE:
        raise ValueError("backup must be exactly 128 KiB")
    boot = data[:BOOTLOADER_END]
    if not boot or all(b == 0xFF for b in boot) or all(b == 0x00 for b in boot):
        raise ValueError("bootloader backup region is blank or erased")
    if len(set(boot)) < 8:
        raise ValueError("bootloader backup region has implausibly little data")

    # The LM-EA9 is SAMD21E17A: 16 KiB SRAM at 0x20000000 and the USB
    # bootloader occupies 0x0000..0x4FFF. A real Cortex-M vector table starts
    # with an aligned SRAM stack top followed by an odd (Thumb) reset vector
    # inside that bootloader region. This rejects captured READ request frames,
    # which otherwise look nonblank and pass a simple entropy check.
    initial_sp = int.from_bytes(boot[0:4], "little")
    reset_vector = int.from_bytes(boot[4:8], "little")
    if not (0x20000000 < initial_sp <= 0x20004000 and initial_sp % 4 == 0):
        raise ValueError("bootloader backup has an invalid SAMD21 initial stack pointer")
    reset_address = reset_vector & ~1
    if not (reset_vector & 1 and 0 < reset_address < BOOTLOADER_END):
        raise ValueError("bootloader backup has an invalid SAMD21 reset vector")

    # Validate the application vector table independently. A valid bootloader
    # does not make an erased or corrupt application image safe to restore.
    app = data[APP_BASE:APP_END]
    app_sp = int.from_bytes(app[0:4], "little")
    app_reset_vector = int.from_bytes(app[4:8], "little")
    app_reset_address = app_reset_vector & ~1
    if not (0x20000000 < app_sp <= 0x20004000 and app_sp % 4 == 0):
        raise ValueError("application backup has an invalid SAMD21 initial stack pointer")
    if not (app_reset_vector & 1 and APP_BASE <= app_reset_address < APP_END):
        raise ValueError("application backup has an invalid SAMD21 reset vector")
    return boot, app


def verify_bootloader_reads(backup_boot, first_read, second_read):
    """Require complete, stable live reads; this does NOT prove backup identity.

    CHECK/START bookkeeping may mutate. No immutable unique device identifier
    has been established in the documented protocol, so this function
    deliberately makes no identity claim and does not compare the backup.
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


def validate_application_image(image):
    """Validate a standalone application .bin against the writable app boundary."""
    if not isinstance(image, (bytes, bytearray)) or len(image) < 8:
        raise ValueError("firmware image is empty, too short, or is not binary data")
    image = bytes(image)
    initial_sp = int.from_bytes(image[0:4], "little")
    reset_vector = int.from_bytes(image[4:8], "little")
    reset_address = reset_vector & ~1
    if not (0x20000000 < initial_sp <= 0x20004000 and initial_sp % 4 == 0):
        raise ValueError("firmware image has an invalid SAMD21 initial stack pointer")
    if not (reset_vector & 1 and APP_BASE <= reset_address < APP_SAFE_END):
        raise ValueError("firmware image has an invalid SAMD21 application reset vector")
    if reset_address >= APP_BASE + len(image):
        raise ValueError("firmware image reset vector points beyond the supplied image data")
    limit = (len(image) // 1024) * 1024 + 1024
    transfer_bytes = limit + REPORT_LEN
    if APP_BASE + transfer_bytes > APP_SAFE_END:
        raise ValueError(
            "image plus bootloader padding would end at 0x%08x, past the LOG boundary 0x%08x"
            % (APP_BASE + transfer_bytes, APP_SAFE_END)
        )
    return image


def patch_application_configuration(current_image, offset, block):
    """Patch one bounded config block while preserving every other app byte."""
    if not isinstance(current_image, (bytes, bytearray)) or len(current_image) != APP_SIZE:
        raise ValueError("current application image must be exactly the application partition")
    if not isinstance(block, (bytes, bytearray)) or not block:
        raise ValueError("configuration block must be non-empty binary data")
    if not isinstance(offset, int) or offset < 0 or offset + len(block) > APP_SIZE:
        raise ValueError("configuration block lies outside the application partition")
    current_image = bytes(current_image)
    block = bytes(block)
    patched = bytearray(current_image)
    patched[offset:offset + len(block)] = block
    patched = bytes(patched)
    if patched[:offset] != current_image[:offset] or patched[offset + len(block):] != current_image[offset + len(block):]:
        raise ValueError("application bytes outside the configuration block changed")
    return patched


def flash_application_image(dev, image, version, progress=None):
    """Run the complete CHECK -> START -> ACK-clocked DATA write protocol."""
    version = validate_version(version)
    image = validate_application_image(image)
    # Keep the transfer-padding calculation in this scope: validation returns
    # normalized bytes; the protocol adds one final padding report.
    limit = (len(image) // 1024) * 1024 + 1024
    device_version = dev.check()
    dev.start(version)
    pos = 0
    last_pct = -1
    while pos <= limit:
        dev.send(image[pos:pos + REPORT_LEN])
        pos += REPORT_LEN
        if dev.recv() is None:
            raise TimeoutError("firmware stream stopped receiving ACKs at offset 0x%05x" % pos)
        pct = min(100, pos * 100 // limit)
        if progress is not None and pct != last_pct:
            last_pct = pct
            progress(pct)
    return device_version


def restore_application_region(dev, payload, progress=None):
    """Stream exactly the application partition, waiting for every DATA ACK.

    No READ/CHECK is legal after START: the bootloader interprets every report
    as DATA until the stream completes.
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


def start_and_restore_application_region(dev, payload, version, progress=None):
    """Validate START version, arm the bootloader, then stream app-only DATA."""
    version = validate_version(version)
    if len(payload) != APP_SIZE:
        raise ValueError("restore payload must be exactly the application partition")
    dev.start(version)
    return restore_application_region(dev, payload, progress)
