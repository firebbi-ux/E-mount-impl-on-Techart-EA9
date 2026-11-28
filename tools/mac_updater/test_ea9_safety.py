import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import ea9_safety


class FakeBootloader:
    def __init__(self, fail_at=None):
        self.sent = []
        self.acks = 0
        self.fail_at = fail_at

    def send(self, payload):
        self.sent.append(bytes(payload))

    def recv(self):
        index = self.acks
        self.acks += 1
        return None if index == self.fail_at else b"ACK"


class SafetyTests(unittest.TestCase):
    def make_backup(self):
        data = bytearray((i * 17 + 3) & 0xFF for i in range(ea9_safety.FLASH_SIZE))
        return bytes(data)

    def test_backup_must_be_exactly_128_kib(self):
        with self.assertRaisesRegex(ValueError, "128 KiB"):
            ea9_safety.validate_backup(b"\x01" * (ea9_safety.FLASH_SIZE - 1))

    def test_blank_bootloader_is_rejected(self):
        data = bytearray(self.make_backup())
        data[:ea9_safety.BOOTLOADER_END] = b"\xff" * ea9_safety.BOOTLOADER_END
        with self.assertRaisesRegex(ValueError, "blank or erased"):
            ea9_safety.validate_backup(bytes(data))

    def test_restore_payload_is_exact_app_partition(self):
        backup = self.make_backup()
        payload = ea9_safety.restore_application_payload(backup)
        self.assertEqual(len(payload), ea9_safety.APP_SIZE)
        self.assertEqual(payload, backup[ea9_safety.APP_BASE:ea9_safety.APP_END])

    def test_sha256_manifest_detects_corruption(self):
        backup = self.make_backup()
        manifest = ea9_safety.make_sha256_manifest(backup)
        self.assertEqual(ea9_safety.verify_sha256_manifest(backup, manifest),
                         hashlib.sha256(backup).hexdigest())
        with self.assertRaisesRegex(ValueError, "does not match"):
            ea9_safety.verify_sha256_manifest(backup + b"x", manifest)

    def test_bootloader_reads_must_be_complete_and_stable(self):
        backup_boot = self.make_backup()[:ea9_safety.BOOTLOADER_END]
        ea9_safety.verify_bootloader_reads(backup_boot, backup_boot, backup_boot)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            ea9_safety.verify_bootloader_reads(backup_boot, b"", backup_boot)
        changed = bytearray(backup_boot)
        changed[100] ^= 1
        with self.assertRaisesRegex(ValueError, "between independent reads"):
            ea9_safety.verify_bootloader_reads(backup_boot, backup_boot, bytes(changed))

    def test_restore_sends_only_app_partition_and_waits_for_each_ack(self):
        payload = bytes((i & 0xFF) for i in range(ea9_safety.APP_SIZE))
        dev = FakeBootloader()
        self.assertTrue(ea9_safety.restore_application_region(dev, payload))
        self.assertEqual(len(dev.sent), ea9_safety.APP_SIZE // ea9_safety.REPORT_LEN)
        self.assertTrue(all(len(packet) == ea9_safety.REPORT_LEN for packet in dev.sent))
        self.assertEqual(dev.acks, len(dev.sent))
        self.assertEqual(b"".join(dev.sent), payload)

    def test_restore_stops_at_first_missing_ack(self):
        payload = b"\x5a" * ea9_safety.APP_SIZE
        dev = FakeBootloader(fail_at=3)
        with self.assertRaisesRegex(TimeoutError, "ACKs"):
            ea9_safety.restore_application_region(dev, payload)
        self.assertEqual(len(dev.sent), 4)
        self.assertEqual(dev.acks, 4)


if __name__ == "__main__":
    unittest.main()
