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
        data[0:8] = (0x20001690).to_bytes(4, "little") + (0x0000012D).to_bytes(4, "little")
        app = ea9_safety.APP_BASE
        data[app:app + 8] = (0x20001690).to_bytes(4, "little") + (app + 0x41).to_bytes(4, "little")
        return bytes(data)

    def test_backup_must_be_exactly_128_kib(self):
        with self.assertRaisesRegex(ValueError, "128 KiB"):
            ea9_safety.validate_backup(b"\x01" * (ea9_safety.FLASH_SIZE - 1))

    def test_blank_bootloader_is_rejected(self):
        data = bytearray(self.make_backup())
        data[:ea9_safety.BOOTLOADER_END] = b"\xff" * ea9_safety.BOOTLOADER_END
        with self.assertRaisesRegex(ValueError, "blank or erased"):
            ea9_safety.validate_backup(bytes(data))


    def test_backup_requires_valid_samd21_boot_vectors(self):
        data = bytearray(self.make_backup())
        data[:8] = b"\x95\x27\x68\x18\x03\x03\x00\x00"
        with self.assertRaisesRegex(ValueError, "initial stack pointer"):
            ea9_safety.validate_backup(bytes(data))

    def test_backup_rejects_repeated_read_request_capture(self):
        import struct
        data = bytearray(ea9_safety.FLASH_SIZE)
        for address in range(0, ea9_safety.FLASH_SIZE, ea9_safety.REPORT_LEN):
            request = b"\x95\x27\x68\x18\x03\x03" + struct.pack("<I", address)
            data[address:address + ea9_safety.REPORT_LEN] = request.ljust(
                ea9_safety.REPORT_LEN, b"\x00"
            )
        with self.assertRaisesRegex(ValueError, "initial stack pointer"):
            ea9_safety.validate_backup(bytes(data))

    def test_backup_requires_valid_samd21_application_vectors(self):
        data = bytearray(self.make_backup())
        app = ea9_safety.APP_BASE
        data[app:app + 8] = b"\xFF" * 8
        with self.assertRaisesRegex(ValueError, "application backup.*initial stack pointer"):
            ea9_safety.validate_backup(bytes(data))

        data = bytearray(self.make_backup())
        data[app + 4:app + 8] = (ea9_safety.APP_END + 1).to_bytes(4, "little")
        with self.assertRaisesRegex(ValueError, "application backup.*reset vector"):
            ea9_safety.validate_backup(bytes(data))

    def test_restore_payload_rejects_invalid_application_vectors(self):
        backup = bytearray(self.make_backup())
        app = ea9_safety.APP_BASE
        backup[app:app + 8] = b"\xFF" * 8
        with self.assertRaisesRegex(ValueError, "application backup"):
            ea9_safety.restore_application_payload(bytes(backup))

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



    def test_standalone_application_image_validation(self):
        def valid_image(size):
            image = bytearray(b"\xA5" * size)
            image[:8] = (0x20001690).to_bytes(4, "little") + (ea9_safety.APP_BASE + 0x41).to_bytes(4, "little")
            return bytes(image)

        with self.assertRaisesRegex(ValueError, "empty, too short"):
            ea9_safety.validate_application_image(b"")
        with self.assertRaisesRegex(ValueError, "empty, too short"):
            ea9_safety.validate_application_image("not binary")
        bad_reset = bytearray(b"\xA5" * 128)
        bad_reset[:8] = (0x20001690).to_bytes(4, "little") + (0x00000000).to_bytes(4, "little")
        with self.assertRaisesRegex(ValueError, "reset vector"):
            ea9_safety.validate_application_image(bytes(bad_reset))

        reset_beyond_file = bytearray(b"\xA5" * 128)
        reset_beyond_file[:8] = (
            (0x20001690).to_bytes(4, "little") +
            (ea9_safety.APP_BASE + 0x101).to_bytes(4, "little")
        )
        with self.assertRaisesRegex(ValueError, "beyond the supplied image data"):
            ea9_safety.validate_application_image(bytes(reset_beyond_file))

        # 68607 bytes is the largest payload whose rounded transfer plus the
        # final padding report remains entirely below the TRACE LOG boundary.
        largest = valid_image(68607)
        self.assertEqual(ea9_safety.validate_application_image(largest), largest)
        with self.assertRaisesRegex(ValueError, "past the LOG boundary"):
            ea9_safety.validate_application_image(valid_image(68608))

    def test_patch_application_configuration_preserves_all_other_bytes(self):
        current = bytes((i * 13 + 7) & 0xff for i in range(ea9_safety.APP_SIZE))
        offset = 0x1234
        block = b"CFG" * 17
        patched = ea9_safety.patch_application_configuration(current, offset, block)
        self.assertEqual(patched[:offset], current[:offset])
        self.assertEqual(patched[offset:offset + len(block)], block)
        self.assertEqual(patched[offset + len(block):], current[offset + len(block):])
        with self.assertRaisesRegex(ValueError, "outside"):
            ea9_safety.patch_application_configuration(current, ea9_safety.APP_SIZE - 2, b"123")

    def test_flash_protocol_order_and_ack_clocking(self):
        class ProtocolFake(FakeBootloader):
            def __init__(self):
                super().__init__()
                self.events = []
            def check(self):
                self.events.append(("CHECK",))
                return (2, 4, 1)
            def start(self, version):
                self.events.append(("START", tuple(version)))
            def send(self, payload):
                self.events.append(("DATA", bytes(payload)))
                super().send(payload)

        image = bytearray((i * 11 + 5) & 0xff for i in range(150))
        image[:8] = (0x20001690).to_bytes(4, "little") + (ea9_safety.APP_BASE + 0x41).to_bytes(4, "little")
        image = bytes(image)
        dev = ProtocolFake()
        seen_progress = []
        version = ea9_safety.flash_application_image(
            dev, image, (2, 4, 1), seen_progress.append
        )
        self.assertEqual(version, (2, 4, 1))
        self.assertEqual(dev.events[0], ("CHECK",))
        self.assertEqual(dev.events[1], ("START", (2, 4, 1)))
        data_events = [event for event in dev.events if event[0] == "DATA"]
        limit = (len(image) // 1024) * 1024 + 1024
        expected_count = (limit + ea9_safety.REPORT_LEN) // ea9_safety.REPORT_LEN
        self.assertEqual(len(data_events), expected_count)
        self.assertEqual(dev.acks, expected_count)
        self.assertTrue(all(len(event[1]) <= ea9_safety.REPORT_LEN for event in data_events))
        self.assertEqual(seen_progress[-1], 100)

    def test_flash_protocol_rejects_reset_vector_beyond_image_before_usb(self):
        class NoTouch:
            def check(self):
                raise AssertionError("CHECK must not be sent for an invalid image")
        image = bytearray(b"\xA5" * 128)
        image[:8] = (
            (0x20001690).to_bytes(4, "little") +
            (ea9_safety.APP_BASE + 0x101).to_bytes(4, "little")
        )
        with self.assertRaisesRegex(ValueError, "beyond the supplied image data"):
            ea9_safety.flash_application_image(NoTouch(), bytes(image), (2, 4, 1))

    def test_flash_protocol_rejects_invalid_version_before_usb(self):
        class NoTouch:
            def check(self):
                raise AssertionError("CHECK must not be sent for an invalid version")
        with self.assertRaisesRegex(ValueError, "invalid firmware version"):
            ea9_safety.flash_application_image(NoTouch(), b"firmware", (0, 0, 0))

    def test_flash_protocol_stops_on_missing_ack(self):
        class ProtocolFake(FakeBootloader):
            def check(self):
                return (2, 4, 1)
            def start(self, version):
                self.started = tuple(version)
        dev = ProtocolFake(fail_at=2)
        image = bytearray(b"\xA5" * 128)
        image[:8] = (0x20001690).to_bytes(4, "little") + (ea9_safety.APP_BASE + 0x41).to_bytes(4, "little")
        with self.assertRaisesRegex(TimeoutError, "ACKs"):
            ea9_safety.flash_application_image(dev, bytes(image), (2, 4, 1))
        self.assertEqual(len(dev.sent), 3)
        self.assertEqual(dev.acks, 3)

    def test_restore_protocol_starts_then_sends_only_app_data(self):
        class ProtocolFake(FakeBootloader):
            def __init__(self):
                super().__init__()
                self.events = []
            def start(self, version):
                self.events.append(("START", tuple(version)))
            def send(self, payload):
                self.events.append(("DATA", bytes(payload)))
                super().send(payload)
            def check(self):
                self.events.append(("CHECK",))
                return (2, 4, 1)
        payload = bytes((i * 7) & 0xff for i in range(ea9_safety.APP_SIZE))
        dev = ProtocolFake()
        self.assertTrue(ea9_safety.start_and_restore_application_region(
            dev, payload, (2, 4, 1)
        ))
        self.assertEqual(dev.events[0], ("START", (2, 4, 1)))
        self.assertTrue(all(event[0] == "DATA" for event in dev.events[1:]))
        self.assertEqual(len(dev.sent), ea9_safety.APP_SIZE // ea9_safety.REPORT_LEN)
        self.assertEqual(dev.acks, len(dev.sent))
        self.assertEqual(b"".join(dev.sent), payload)

    def test_restore_protocol_invalid_version_sends_nothing(self):
        class NoTouch:
            def start(self, version):
                raise AssertionError("START must not be sent")
        with self.assertRaisesRegex(ValueError, "invalid firmware version"):
            ea9_safety.start_and_restore_application_region(
                NoTouch(), b"\x00" * ea9_safety.APP_SIZE, (0, 0, 0)
            )


if __name__ == "__main__":
    unittest.main()
