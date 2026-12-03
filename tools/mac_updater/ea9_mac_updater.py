#!/usr/bin/env python3
"""Cross-platform Qt GUI flasher for the project-built EA9 POWER shutdown-diagnostic firmware."""

import os
import re
import sys
import struct
import hashlib
import logging
import faulthandler
import hid
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QRadioButton,
    QTextEdit, QVBoxLayout, QWidget,
)

if getattr(sys, "frozen", False):
    BASE_DIR = sys._MEIPASS
    EA9_BIN = os.path.join(BASE_DIR, "firmware", "ea9-rebuild-power.bin")
    FW_CS = os.path.join(BASE_DIR, "win_src", "Firmware.cs")
    WIN_DOCS_DIR = os.path.join(BASE_DIR, "win_docs")
    HW_IMG = os.path.join(BASE_DIR, "win_assets", "hw_version.jpg")
else:
    REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    sys.path.insert(0, os.path.join(REPO_DIR, "tools"))
    sys.path.insert(0, os.path.join(REPO_DIR, "tools", "win_updater"))
    EA9_BIN = os.path.join(REPO_DIR, "build", "ea9-rebuild-power.bin")
    FW_CS = os.path.join(REPO_DIR, "tools", "win_updater", "src", "Firmware.cs")
    WIN_DOCS_DIR = os.path.join(REPO_DIR, "tools", "win_updater")
    HW_IMG = os.path.join(REPO_DIR, "tools", "win_updater", "assets", "hw_version.jpg")

import cfgblock     # noqa: E402
import ea9_safety   # noqa: E402
import gen_optical  # noqa: E402
import lens_config_txt  # noqa: E402

def _configure_diagnostics():
    try:
        if os.name == "nt":
            log_root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            log_dir = os.path.join(log_root, "EA9ProjectPOWER", "Logs")
        else:
            log_dir = os.path.join(os.path.expanduser("~"), "Library", "Logs", "EA9ProjectPOWER")
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, "ea9-trace-lab.log")
        logging.basicConfig(filename=log_path, level=logging.INFO,
            format="%(asctime)s %(levelname)s %(threadName)s %(message)s", encoding="utf-8")
        handle = open(log_path, "a", buffering=1, encoding="utf-8")
        faulthandler.enable(file=handle, all_threads=True)
        return handle
    except Exception:
        return None

_DIAGNOSTIC_FILE = _configure_diagnostics()

def _handle_uncaught_exception(exc_type, exc_value, exc_tb):
    logging.critical("Uncaught application exception", exc_info=(exc_type, exc_value, exc_tb))
    sys.__excepthook__(exc_type, exc_value, exc_tb)

sys.excepthook = _handle_uncaught_exception

VID = 0x0483
PID = 0x575A
MAGIC = b"\x95\x27\x68\x18"
CMD_START = b"\x01\x01"
CMD_CHECK = b"\x02\x02"
CMD_READ = b"\x03\x03"
REPORT_LEN = 64
APP_BASE = 0x00005000
APP_SAFE_END = 0x00016000
SLOT_APERTURES = ("f/2.5", "f/2.8", "f/3.2", "f/3.5", "f/4.0", "f/4.5", "f/5.0", "f/5.6")
DEFAULT_NAME = "Community EA9 Adapter"
APP_NAME = "EA9 逆向工程实验室"
APP_NAME_EN = "EA9 Reverse Engineering Laboratory"
APP_VERSION = "1.0.1"
APP_RELEASE_DATE = "2026-12-03"
APP_AUTHOR_ZH = "司小南 & ChatGPT"
APP_AUTHOR_EN = "Firebbi & ChatGPT"
FOCAL_MIN, FOCAL_MAX = 8, 600
XPD_MIN, XPD_MAX = 1.0, 1000.0


def load_declared_version():
    try:
        with open(FW_CS, "r", encoding="utf-8-sig") as f:
            txt = f.read()
        m = re.search(r"DeclaredVersion\s*=\s*\{\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\}", txt)
        if m:
            return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except OSError:
        pass
    return (2, 4, 0)


def load_changelog(zh):
    fname = "changelog.zh.txt" if zh else "changelog.txt"
    path = os.path.join(WIN_DOCS_DIR, fname)
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return f.read()
    except OSError as e:
        return f"(无法读取更新说明 / Release notes unavailable: {e})"


class HelpDialog(QDialog):
    def __init__(self, parent, title, ok_text, sections, image_path=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(480, 260)
        self.setMaximumSize(900, 820)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(12)

        if image_path:
            pix = QPixmap(image_path)
            if not pix.isNull():
                if pix.width() > 540:
                    pix = pix.scaledToWidth(540, Qt.SmoothTransformation)
                img_lbl = QLabel()
                img_lbl.setPixmap(pix)
                img_lbl.setAlignment(Qt.AlignCenter)
                v.addWidget(img_lbl)
            else:
                v.addWidget(QLabel(f"(picture unavailable: {image_path})"))

        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(10)
        for heading, body in sections:
            if heading:
                hl = QLabel(f"<b>{heading}</b>")
                hl.setWordWrap(True)
                content_layout.addWidget(hl)
            bl = QLabel(body)
            bl.setWordWrap(True)
            bl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            content_layout.addWidget(bl)
        content_layout.addStretch(1)
        scroll.setWidget(content)
        v.addWidget(scroll, 1)

        btns = QDialogButtonBox(QDialogButtonBox.Ok)
        btns.button(QDialogButtonBox.Ok).setText(ok_text)
        btns.accepted.connect(self.accept)
        v.addWidget(btns)
        self.resize(620, min(720, max(320, self.sizeHint().height())))
        self.adjustSize()


class AdaptiveMessageBox:
    """Consistent, word-wrapped and resizable message dialogs."""

    @staticmethod
    def _show(parent, title, text, icon, buttons, default_button):
        box = QMessageBox(parent)
        box.setWindowTitle(title)
        box.setText(str(text))
        box.setIcon(icon)
        box.setStandardButtons(buttons)
        if default_button != QMessageBox.NoButton:
            box.setDefaultButton(default_button)
        box.setSizeGripEnabled(True)
        box.setMinimumWidth(520)
        box.setMaximumWidth(900)
        for label in box.findChildren(QLabel):
            label.setWordWrap(True)
            label.setMinimumWidth(480)
        return box.exec()

    @staticmethod
    def warning(parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton):
        return AdaptiveMessageBox._show(parent, title, text, QMessageBox.Warning, buttons, defaultButton)

    @staticmethod
    def information(parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton):
        return AdaptiveMessageBox._show(parent, title, text, QMessageBox.Information, buttons, defaultButton)

    @staticmethod
    def critical(parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton):
        return AdaptiveMessageBox._show(parent, title, text, QMessageBox.Critical, buttons, defaultButton)

    @staticmethod
    def question(parent, title, text, buttons=QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.NoButton):
        return AdaptiveMessageBox._show(parent, title, text, QMessageBox.Question, buttons, defaultButton)


class HidBootloader:
    def __init__(self, path):
        self.dev = hid.device()
        self.dev.open_path(path)
        self.dev.set_nonblocking(0)

    def close(self):
        try:
            self.dev.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def send(self, payload):
        buf = b"\x00" + payload + b"\x00" * (REPORT_LEN - len(payload))
        self.dev.write(buf)

    def recv(self, timeout_ms=5000):
        rep = self.dev.read(REPORT_LEN, timeout_ms)
        return bytes(rep) if rep else None

    def _expect(self, cmd):
        rep = self.recv()
        if rep is None:
            raise TimeoutError("Device timed out / 设备响应超时")
        if rep[:4] != MAGIC or rep[4:6] != cmd:
            raise IOError(f"Bad reply / 异常响应: {rep[:8].hex(' ')}")
        return rep

    def check(self):
        self.send(MAGIC + CMD_CHECK)
        rep = self._expect(CMD_CHECK)
        return (rep[6], rep[7], rep[8])

    def start(self, version):
        self.send(MAGIC + CMD_START + bytes(version))
        self._expect(CMD_START)

    def read_at(self, address):
        self.send(MAGIC + CMD_READ + struct.pack("<I", address))
        rep = self.recv()
        if rep is None:
            raise TimeoutError(f"No readback from flash 0x{address:08x}")
        return rep


class BackupWorker(QThread):
    progress = Signal(int, str)
    completed = Signal(bool, str)

    def __init__(self, path, output_path, zh):
        super().__init__()
        self.path = path
        self.output_path = output_path
        self.zh = zh

    def run(self):
        try:
            total = 0x20000
            data = bytearray()
            with HidBootloader(self.path) as dev:
                version = dev.check()
                self.progress.emit(0, (
                    f"已连接引导程序 {version[0]}.{version[1]}.{version[2]}，开始只读备份…"
                    if self.zh else
                    f"Bootloader {version[0]}.{version[1]}.{version[2]} connected; starting read-only backup..."
                ))
                for address in range(0, total, REPORT_LEN):
                    chunk = dev.read_at(address)
                    if chunk is None or len(chunk) != REPORT_LEN:
                        raise IOError(f"Invalid READ response at 0x{address:05x}")
                    data.extend(chunk)
                    pct = min(100, len(data) * 100 // total)
                    if pct % 5 == 0:
                        self.progress.emit(pct, (
                            f"只读备份中… {pct}%"
                            if self.zh else f"Read-only backup... {pct}%"
                        ))
                # One sequential full-flash read is the backup. Do not issue
                # a second USB pass over the bootloader after reaching 100%.
                # File integrity is checked locally after the HID handle closes.
            if len(data) != total:
                raise IOError(f"Backup length is {len(data)}, expected {total}")
            ea9_safety.validate_backup(bytes(data))
            digest = hashlib.sha256(data).hexdigest()
            temp_path = self.output_path + ".partial"
            try:
                with open(temp_path, "wb") as target:
                    target.write(data)
                    target.flush()
                    os.fsync(target.fileno())
                with open(temp_path, "rb") as check_file:
                    saved = check_file.read()
                if len(saved) != total or hashlib.sha256(saved).hexdigest() != digest:
                    raise IOError("saved backup failed size/SHA-256 verification")
                os.replace(temp_path, self.output_path)
                manifest_path = self.output_path + ".sha256"
                manifest_temp = manifest_path + ".partial"
                with open(manifest_temp, "w", encoding="ascii") as manifest:
                    manifest.write(ea9_safety.make_sha256_manifest(saved))
                    manifest.flush()
                    os.fsync(manifest.fileno())
                with open(manifest_temp, "r", encoding="ascii") as manifest:
                    ea9_safety.verify_sha256_manifest(saved, manifest.read())
                os.replace(manifest_temp, manifest_path)
            finally:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
                if os.path.exists(self.output_path + ".sha256.partial"):
                    os.unlink(self.output_path + ".sha256.partial")
            sidecar_note = ""
            try:
                lens_slots = lens_config_txt.slots_from_flash(bytes(data))
                txt_path = os.path.splitext(self.output_path)[0] + "-lens-config.txt"
                txt_temp = txt_path + ".partial"
                with open(txt_temp, "w", encoding="utf-8") as txt_file:
                    txt_file.write(lens_config_txt.format_txt(lens_slots))
                    txt_file.flush()
                    os.fsync(txt_file.fileno())
                os.replace(txt_temp, txt_path)
                sidecar_note = f"\n镜头清单：{txt_path}" if self.zh else f"\nLens list: {txt_path}"
            except Exception as sidecar_error:
                sidecar_note = (f"\n警告：备份成功，但镜头清单生成失败：{sidecar_error}"
                                if self.zh else
                                f"\nWarning: backup succeeded, but lens TXT generation failed: {sidecar_error}")
                logging.exception("Lens TXT sidecar generation failed")
            self.completed.emit(True, (
                f"当前全部设置已成功读取并备份（完整 Flash，128 KiB）。\nSHA-256：{digest}{sidecar_note}\n未发送任何写入指令。现在可以安全拔下 USB 线。"
                if self.zh else
                f"Current firmware and complete flash backup saved (128 KiB).\nSHA-256: {digest}{sidecar_note}\nNo write command was sent. You may safely unplug the USB cable."
            ))
        except Exception as e:
            self.completed.emit(False, (
                f"备份失败：{e}" if self.zh else f"Backup failed: {e}"
            ))


class FlashWorker(QThread):
    progress = Signal(int, str)
    finished = Signal(bool, str)

    def __init__(self, path, image, declare_ver, zh):
        super().__init__()
        self.path = path
        self.image = image
        self.declare_ver = declare_ver
        self.zh = zh

    def run(self):
        try:
            with HidBootloader(self.path) as dev:
                # The protocol helper owns the complete CHECK/START/DATA/ACK
                # sequence so it can be exercised without Qt or physical USB.
                def report_progress(pct):
                    wmsg = f"正在写入固件… {pct}%" if self.zh else f"Writing firmware... {pct}%"
                    self.progress.emit(pct, wmsg)

                msg0 = ("正在准备固件写入…" if self.zh else "Preparing firmware transfer...")
                self.progress.emit(0, msg0)
                ea9_safety.flash_application_image(
                    dev, self.image, self.declare_ver, report_progress
                )

            ok_msg = ("固件写入成功！现在请拔下 USB 线。"
                      if self.zh else
                      "The firmware was written successfully. Unplug the USB cable now.")
            self.finished.emit(True, ok_msg)
        except Exception as e:
            err_msg = f"写入失败：{e}" if self.zh else f"Writing failed: {e}"
            self.finished.emit(False, err_msg)


class LensConfigWorker(QThread):
    """Read the current app twice, patch only CfgAnchor, then restore that image."""
    progress = Signal(int, str)
    finished = Signal(bool, str)

    def __init__(self, path, hw_version, slots, declare_ver, zh):
        super().__init__()
        self.path = path
        self.hw_version = hw_version
        self.slots = slots
        self.declare_ver = declare_ver
        self.zh = zh

    def _read_app(self, dev):
        data = bytearray()
        for address in range(ea9_safety.APP_BASE, ea9_safety.APP_END, REPORT_LEN):
            chunk = dev.read_at(address)
            if chunk is None or len(chunk) != REPORT_LEN:
                raise IOError(f"Incomplete application READ at 0x{address:05x}")
            data.extend(chunk)
        if len(data) != ea9_safety.APP_SIZE:
            raise IOError("Application readback length is incomplete")
        return bytes(data)

    def run(self):
        try:
            with HidBootloader(self.path) as dev:
                self.progress.emit(0, (
                    "正在读取当前应用区两次，确认固件内容稳定…"
                    if self.zh else
                    "Reading the current application twice to confirm stable contents..."
                ))
                current = self._read_app(dev)
                second = self._read_app(dev)
                if current != second:
                    raise IOError("Current application changed between independent reads")

                initial_sp = int.from_bytes(current[0:4], "little")
                reset_vector = int.from_bytes(current[4:8], "little")
                reset_address = reset_vector & ~1
                if not (0x20000000 < initial_sp <= 0x20004000 and initial_sp % 4 == 0):
                    raise ValueError("Current application has an invalid SAMD21 stack pointer")
                if not (reset_vector & 1 and ea9_safety.APP_BASE <= reset_address < ea9_safety.APP_END):
                    raise ValueError("Current application has an invalid SAMD21 reset vector")

                at = cfgblock.find(current)
                block = cfgblock.pack(self.hw_version, self.slots)
                patched = ea9_safety.patch_application_configuration(
                    current, at, block
                )
                if patched[at:at + cfgblock.SIZE] != block:
                    raise ValueError("Lens configuration block verification failed")

                old_digest = hashlib.sha256(current).hexdigest()
                new_digest = hashlib.sha256(patched).hexdigest()
                self.progress.emit(5, (
                    f"配置块位于应用区偏移 0x{at:05X}；原镜像 SHA-256：{old_digest[:16]}…；"
                    f"更新后：{new_digest[:16]}…"
                    if self.zh else
                    f"CfgAnchor at app offset 0x{at:05X}; current image SHA-256: {old_digest[:16]}…; "
                    f"patched: {new_digest[:16]}…"
                ))
                # The bootloader accepts only a sequential app-region stream.
                # The payload comes from this device; all bytes outside CfgAnchor
                # are byte-identical. No bundled or selected firmware is used.
                ea9_safety.start_and_restore_application_region(
                    dev, patched, self.declare_ver,
                    lambda pct: self.progress.emit(5 + pct * 95 // 100, (
                        f"只更新镜头配置（应用区数据流）… {pct}%"
                        if self.zh else f"Updating lens configuration (application stream)... {pct}%"
                    ))
                )
            self.finished.emit(True, (
                "镜头配置更新完成：应用区数据流全部收到 ACK。镜像来自设备当前固件，CfgAnchor 以外的应用字节保持逐字节不变；引导区和 TRACE 日志区未写入。未执行写后回读验证。"
                if self.zh else
                "Lens configuration update completed; every application DATA packet received an ACK. The image came from the connected device; every byte outside CfgAnchor was preserved exactly. Bootloader and TRACE LOG were not written. No post-write readback was performed."
            ))
        except (Exception, SystemExit) as e:
            self.finished.emit(False, (
                f"镜头配置更新失败：{e}" if self.zh else f"Lens configuration update failed: {e}"
            ))


class RestoreWorker(QThread):
    progress = Signal(int, str)
    finished = Signal(bool, str)

    def __init__(self, path, backup_path, declare_ver, zh):
        super().__init__()
        self.path = path
        self.backup_path = backup_path
        self.declare_ver = declare_ver
        self.zh = zh

    def _read_range(self, dev, start, end):
        data = bytearray()
        for address in range(start, end, REPORT_LEN):
            chunk = dev.read_at(address)
            if len(chunk) != REPORT_LEN:
                raise IOError(f"Incomplete flash READ at 0x{address:05x}")
            data.extend(chunk)
        return bytes(data)

    def run(self):
        try:
            with open(self.backup_path, "rb") as source:
                backup = source.read()
            backup_boot, _ = ea9_safety.validate_backup(backup)
            payload = ea9_safety.restore_application_payload(backup)
            digest = hashlib.sha256(backup).hexdigest()
            manifest_path = self.backup_path + ".sha256"
            with open(manifest_path, "r", encoding="ascii") as manifest:
                ea9_safety.verify_sha256_manifest(backup, manifest.read())
            with HidBootloader(self.path) as dev:
                # Require two complete, identical reads before recovery. The
                # validator intentionally tolerates mutable version bookkeeping,
                # but read failures or unstable reads must stop before START.
                first = self._read_range(dev, 0, ea9_safety.BOOTLOADER_END)
                second = self._read_range(dev, 0, ea9_safety.BOOTLOADER_END)
                ea9_safety.verify_bootloader_reads(backup_boot, first, second)

                # The restore stream is bounded to the app partition. Do not
                # pre-read TRACE LOG: it is not modified by this operation.
                self.progress.emit(0, (
                    f"正在从备份中提取原应用固件（SHA-256 {digest[:16]}…）…"
                    if self.zh else
                    f"Restoring original application from backup (SHA-256 {digest[:16]}…)..."
                ))

                self.progress.emit(0, (
                    "正在恢复原应用区（逐包等待 ACK）…"
                    if self.zh else "Restoring original application (waiting for each DATA ACK)..."
                ))
                ea9_safety.start_and_restore_application_region(
                    dev, payload, self.declare_ver,
                    lambda pct: self.progress.emit(pct, (
                        f"正在恢复原应用区… {pct}%"
                        if self.zh else f"Restoring original application... {pct}%"
                    ))
                )
                # No commands after the final DATA ACK. The bootloader is still
                # in DATA streaming mode; READ/CHECK would be treated as DATA.
            self.finished.emit(True, (
                "原应用区数据流已完成，全部数据包均收到 ACK。未执行写后回读；USB 引导区与 TRACE 日志区未发送写入数据。现在可以拔下 USB 线。"
                if self.zh else
                "Application DATA stream completed; every packet received an ACK. No post-write readback was performed. No write data was sent to the USB bootloader or TRACE LOG regions. You may unplug the USB cable."
            ))
        except Exception as e:
            self.finished.emit(False, (
                f"恢复失败：{e}" if self.zh else f"Restore failed: {e}"
            ))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.declare_ver = (2, 4, 1)  # bootloader declaration; camera 0x07 version remains in image
        self.trace_sha256 = None
        self.zh = True
        self.base_image = None
        self.custom_image = None
        self.custom_firmware_path = None
        self.custom_firmware_sha256 = None
        self.seen_path = None
        self.device_ok = False
        self.busy = False
        self.worker = None
        self.backup_worker = None
        self.backup_output_path = None
        self.config_loaded_from_flash = False
        self.boot_ver = None

        self.resize(1160, 900)
        self.setMinimumSize(1040, 820)
        logo_path = os.path.join(BASE_DIR if getattr(sys, 'frozen', False) else os.path.dirname(__file__), 'assets', 'e9-lab-logo.svg')
        if os.path.isfile(logo_path):
            self.setWindowIcon(QIcon(logo_path))
        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setSpacing(8)

        # 顶部：更新说明标签 + 语言切换
        top_row = QHBoxLayout()
        self.notes_lbl = QLabel()
        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["中文", "English"])
        self.lang_combo.currentIndexChanged.connect(self.on_lang_changed)
        self.brand_icon_lbl = QLabel()
        logo_pix = QPixmap(logo_path)
        if not logo_pix.isNull():
            self.brand_icon_lbl.setPixmap(logo_pix.scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            top_row.addWidget(self.brand_icon_lbl)
        self.brand_name_lbl = QLabel(self._t(APP_NAME_EN, APP_NAME))
        self.brand_name_lbl.setStyleSheet("font-weight: 700;")
        top_row.addWidget(self.brand_name_lbl)
        top_row.addStretch()
        top_row.addWidget(self.lang_combo)
        lay.addLayout(top_row)

        # 更新说明标题位于品牌栏下方；只有正文允许垂直滚动。
        self.notes_lbl.setStyleSheet("font-weight: 600;")
        lay.addWidget(self.notes_lbl)
        self.notes_box = QTextEdit()
        self.notes_box.setReadOnly(True)
        self.notes_box.setFixedHeight(140)
        self.notes_box.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.notes_box.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.notes_box, 0)

        self._install_about_menu()

        # 硬件版本 + 帮助链接
        hw_row = QHBoxLayout()
        self.hw_lbl = QLabel()
        self.hw_combo = QComboBox()
        self.hw_combo.addItems(["2", "1"])
        self.hw_help = self._make_help_link(self.show_hw_help)
        hw_row.addWidget(self.hw_lbl)
        hw_row.addWidget(self.hw_combo)
        hw_row.addSpacing(8)
        hw_row.addWidget(self.hw_help)
        hw_row.addStretch()
        lay.addLayout(hw_row)

        # 模式选择 + 帮助链接
        mode_row = QHBoxLayout()
        self.mode_lbl = QLabel()
        self.multi_radio = QRadioButton()
        self.single_radio = QRadioButton()
        self.multi_radio.setChecked(True)
        bg = QButtonGroup(self)
        bg.addButton(self.multi_radio)
        bg.addButton(self.single_radio)
        self.multi_radio.toggled.connect(self.update_mode)
        self.focal_help = self._make_help_link(self.show_focal_help)
        mode_row.addWidget(self.mode_lbl)
        mode_row.addWidget(self.multi_radio)
        mode_row.addWidget(self.single_radio)
        mode_row.addSpacing(8)
        mode_row.addWidget(self.focal_help)
        mode_row.addStretch()
        lay.addLayout(mode_row)

        # 单镜头面板
        self.single_box = QGroupBox()
        sg = QGridLayout(self.single_box)
        self.s_focal_lbl = QLabel()
        self.s_xpd_lbl = QLabel()
        self.s_name_lbl = QLabel()
        self.single_focal = QLineEdit("50")
        self.single_focal.setMaxLength(4)
        self.single_xpd = self._make_xpd_spin()
        self.single_xpd_help = self._make_help_link(self.show_xpd_help)
        self.single_name = QLineEdit(DEFAULT_NAME)
        self.single_name.setMaxLength(63)
        self.single_focal.textChanged.connect(lambda txt: self._auto_xpd(txt, self.single_xpd))

        xpd_row = QHBoxLayout()
        xpd_row.setContentsMargins(0, 0, 0, 0)
        xpd_row.addWidget(self.single_xpd)
        xpd_row.addSpacing(8)
        xpd_row.addWidget(self.single_xpd_help)
        xpd_row.addStretch()

        sg.addWidget(self.s_focal_lbl, 0, 0)
        sg.addWidget(self.single_focal, 0, 1)
        sg.addWidget(self.s_xpd_lbl, 1, 0)
        sg.addLayout(xpd_row, 1, 1)
        sg.addWidget(self.s_name_lbl, 2, 0)
        sg.addWidget(self.single_name, 2, 1)
        lay.addWidget(self.single_box)

        # 多镜头表格
        self.multi_box = QGroupBox()
        mg = QGridLayout(self.multi_box)
        self.col_heads = [QLabel() for _ in range(4)]
        for c, h in enumerate(self.col_heads):
            mg.addWidget(h, 0, c)

        self.slot_focal = []
        self.slot_name = []
        self.slot_xpd = []
        for i, ap in enumerate(SLOT_APERTURES):
            f = QLineEdit()
            f.setMaxLength(4)
            f.setMaximumWidth(90)
            n = QLineEdit()
            n.setMaxLength(63)
            n.setMinimumWidth(220)
            n.setToolTip(self._t("Lens name (up to 63 ASCII characters)", "镜头名称（最多 63 个 ASCII 字符）"))
            n.setVisible(True)
            x = self._make_xpd_spin()
            x.setMaximumWidth(105)
            x.setVisible(True)
            f.textChanged.connect(lambda _t, fn=f, nm=n, xp=x: self._on_slot_focal(fn, nm, xp))
            self.slot_focal.append(f)
            self.slot_name.append(n)
            self.slot_xpd.append(x)
            mg.addWidget(QLabel(ap), i + 1, 0)
            mg.addWidget(f, i + 1, 1)
            mg.addWidget(n, i + 1, 2)
            mg.addWidget(x, i + 1, 3)
        mg.setColumnMinimumWidth(0, 54)
        mg.setColumnMinimumWidth(1, 76)
        mg.setColumnMinimumWidth(2, 220)
        mg.setColumnMinimumWidth(3, 82)
        mg.setColumnStretch(0, 1)
        mg.setColumnStretch(1, 15)
        mg.setColumnStretch(2, 38)
        mg.setColumnStretch(3, 15)
        mg.setHorizontalSpacing(10)
        mg.setVerticalSpacing(6)
        lay.addWidget(self.multi_box)

        # 多镜头模式右下角：如何选择出瞳距离？
        slot_help_row = QHBoxLayout()
        slot_help_row.addStretch()
        self.slot_xpd_help = self._make_help_link(self.show_xpd_help)
        slot_help_row.addWidget(self.slot_xpd_help)
        lay.addLayout(slot_help_row)

        # 设备与进度条
        self.device_lbl = QLabel()
        self.device_lbl.setFixedHeight(42)
        self.device_lbl.setMinimumWidth(0)
        lay.addWidget(self.device_lbl)

        # 两组管理操作采用不同的柔和色系；组内按钮横向、等宽并居中。
        action_row = QHBoxLayout()
        action_row.setSpacing(18)

        self.lens_group = QGroupBox()
        self.lens_group.setObjectName("lensActionGroup")
        backup_actions = QHBoxLayout(self.lens_group)
        backup_actions.setContentsMargins(16, 20, 16, 16)
        backup_actions.setSpacing(12)
        backup_actions.addStretch(1)
        self.load_lens_btn = QPushButton()
        self._style_write_button(self.load_lens_btn)
        self.load_lens_btn.clicked.connect(self.on_load_lens_config)
        self.save_lens_btn = QPushButton()
        self._style_write_button(self.save_lens_btn)
        self.save_lens_btn.clicked.connect(self.on_save_lens_config)
        self.write_config_only_btn = QPushButton()
        self.write_config_only_btn.setEnabled(False)
        self.write_config_only_btn.setMinimumHeight(36)
        self._style_write_button(self.write_config_only_btn)
        self.write_config_only_btn.clicked.connect(self.on_write_lens_config)
        for button in (self.load_lens_btn, self.save_lens_btn, self.write_config_only_btn):
            button.setMinimumWidth(0)
            button.setFixedHeight(36)
            backup_actions.addWidget(button, 1)
        backup_actions.addStretch(1)

        self.firmware_group = QGroupBox()
        self.firmware_group.setObjectName("firmwareActionGroup")
        device_actions = QHBoxLayout(self.firmware_group)
        device_actions.setContentsMargins(16, 20, 16, 16)
        device_actions.setSpacing(12)
        device_actions.addStretch(1)
        self.backup_btn = QPushButton()
        self.backup_btn.setEnabled(False)
        self._style_write_button(self.backup_btn)
        self.backup_btn.clicked.connect(self.on_backup)
        self.restore_btn = QPushButton()
        self.restore_btn.setEnabled(False)
        self.restore_btn.setMinimumHeight(36)
        self._style_write_button(self.restore_btn)
        self.restore_btn.clicked.connect(self.on_restore)
        for button in (self.backup_btn, self.restore_btn):
            button.setMinimumWidth(0)
            button.setFixedHeight(36)
            device_actions.addWidget(button, 1)
        device_actions.addStretch(1)

        # Group boxes inherit the active operating-system palette.
        for group in (self.lens_group, self.firmware_group):
            group.setStyleSheet("QGroupBox { margin-top: 8px; padding-top: 8px; }")


        action_row.addWidget(self.lens_group, 3)
        action_row.addWidget(self.firmware_group, 2)
        lay.addLayout(action_row)

        # 自选固件路径：选择只做本地校验，写入必须由用户单独触发。
        self.custom_firmware_group = QGroupBox()
        custom_layout = QHBoxLayout(self.custom_firmware_group)
        custom_layout.setContentsMargins(16, 18, 16, 14)
        custom_layout.setSpacing(12)
        self.custom_firmware_info = QLabel()
        self.custom_firmware_info.setWordWrap(True)
        self.custom_select_btn = QPushButton()
        self._style_write_button(self.custom_select_btn)
        self.custom_select_btn.setFixedHeight(36)
        self.custom_select_btn.setMinimumWidth(150)
        self.custom_select_btn.clicked.connect(self.on_choose_custom_firmware)
        self.custom_write_btn = QPushButton()
        self.custom_write_btn.setFixedHeight(36)
        self.custom_write_btn.setMinimumWidth(150)
        self._style_write_button(self.custom_write_btn)
        self.custom_write_btn.setEnabled(False)
        self.custom_write_btn.clicked.connect(self.on_write_custom_firmware)
        custom_layout.addWidget(self.custom_firmware_info, 1)
        custom_layout.addWidget(self.custom_select_btn)
        custom_layout.addWidget(self.custom_write_btn)
        self.custom_firmware_group.setStyleSheet("QGroupBox { margin-top: 8px; padding-top: 8px; }")
        lay.addWidget(self.custom_firmware_group)

        primary_row = QHBoxLayout()
        primary_row.setContentsMargins(0, 8, 0, 4)
        primary_row.addStretch()
        self.write_lens_btn = QPushButton()
        self.write_lens_btn.setEnabled(False)
        self.write_lens_btn.setMinimumHeight(38)
        self.write_lens_btn.setMaximumHeight(40)
        self._style_primary_write_button(self.write_lens_btn)
        self.write_lens_btn.clicked.connect(self.on_write_builtin_firmware_and_lens_config)
        primary_row.addWidget(self.write_lens_btn, 0, Qt.AlignCenter)
        primary_row.addStretch()
        lay.addLayout(primary_row)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(16)
        lay.addWidget(self.bar)

        self.status_lbl = QLabel()
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setFixedHeight(38)
        self.status_lbl.setMinimumWidth(0)
        lay.addWidget(self.status_lbl)

        try:
            with open(EA9_BIN, "rb") as bf:
                self.base_image = bf.read()
            if not self.base_image or len(self.base_image) > 0x10000:
                raise ValueError("POWER image is empty or exceeds the application flash region")
            # The original updater stores lens calibration in the CfgAnchor block
            # inside the application image. Validate it before enabling any flash.
            cfgblock.find(self.base_image)
            self.trace_sha256 = hashlib.sha256(self.base_image).hexdigest()
        except Exception as e:
            self.base_image = None
            self.status_lbl.setText(f"无法读取内置 POWER 诊断固件 ea9-rebuild-power.bin：{e}")

        self.apply_text()
        self.update_mode()
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll_usb)
        self.poll_timer.start(2000)
        self.poll_usb()

    def _t(self, en, zh):
        return zh if self.zh else en

    @staticmethod
    def _make_help_link(handler):
        lbl = QLabel()
        lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lbl.setOpenExternalLinks(False)
        lbl.setCursor(Qt.PointingHandCursor)
        lbl.linkActivated.connect(lambda _href: handler())
        return lbl

    def show_hw_help(self):
        dlg = HelpDialog(
            self,
            self._t("Adapter Version", "转接环版本"),
            self._t("OK", "确定"),
            [
                (self._t("What is the difference", "有什么区别"),
                 self._t(
                     "Version 1 has less room past infinity than version 2. To focus at infinity, "
                     "version 1 has to retract all the way to its end stop. On version 2 the firmware "
                     "does not need to, which is easier on the mechanism and gives it a longer life.",
                     "版本 1 在无穷远之外的余量比版本 2 小。为了对焦到无穷远，版本 1 必须一直退到机械限位；"
                     "版本 2 的固件则不需要这样做，对机构的磨损更小，寿命也更长。"
                 )),
                (self._t("How to choose", "如何选择"),
                 self._t(
                     "Only if your adapter is version 1 hardware (see the picture) "
                     "and it cannot focus at infinity, try version 1.",
                     "只有当你的转接环是版本 1 的硬件（见上图），并且无法对焦到无穷远时，才尝试选择版本 1。"
                 )),
            ],
            image_path=HW_IMG,
        )
        dlg.exec()

    def show_focal_help(self):
        dlg = HelpDialog(
            self,
            self._t("Focal Length", "焦距"),
            self._t("OK", "确定"),
            [
                (self._t("Single Lens", "单镜头"),
                 self._t(
                     "Choose this if you only use one lens. The aperture is then fixed while you "
                     "shoot, so it cannot be changed by mistake.",
                     "如果你只使用一支镜头，请选择这一项。拍摄时光圈固定不变，不会被误操作改动。"
                 )),
                (self._t("Multiple Lenses", "多镜头"),
                 self._t(
                     "Enter each lens's details in the row of the aperture you want to use for it. "
                     "To change lenses, set the camera to that aperture and press the shutter: the "
                     "adapter will restart and switch to that lens's details. Remember to set the "
                     "aperture back to its widest value before you shoot again.",
                     "把每支镜头的信息填在你想用来选择它的那个光圈所在的行。换镜头时，把相机设为对应的光圈"
                     "并按下快门：转接环会重启，并切换到这支镜头的信息。再次拍摄前，记得把光圈调回最大。"
                 )),
            ],
        )
        dlg.exec()

    def show_xpd_help(self):
        dlg = HelpDialog(
            self,
            self._t("Exit Pupil", "出瞳距离"),
            self._t("OK", "确定"),
            [
                ("",
                 self._t(
                     "Exit pupil distance is the axial distance from the camera sensor plane to the lens's exit pupil "
                     "(the virtual image of the aperture stop viewed from the rear). It governs the chief ray angle at "
                     "the edges of the sensor and is used to compensate off-axis PDAF bias.\n\n"
                     "1. Exit pupil distance should not be assumed equal to focal length; in fact, in most cases it is not. "
                     "The initial default preselected by this software is for reference only; please refer to the typical "
                     "patterns of different optical designs below for testing and step-by-step adjustment:\n"
                     "- Rangefinder lenses (e.g. M-mount): compact, typically shorter exit pupil (wide angles often 30-45 mm).\n"
                     "- SLR wide/standard lenses (e.g. MD/M42): retrofocus/double-Gauss designs push the exit pupil farther "
                     "from the sensor (often 55-80 mm, longer than focal length).\n"
                     "- Telephoto lenses (85 mm+): telephoto designs often have an exit pupil shorter than their focal length "
                     "(typically 60-95 mm).\n\n"
                     "2. Calibration tip (AF-C mode): Focus on a high-contrast target near the left/right edges of the "
                     "phase-detect area. If the centre is sharp while the edges show consistent front/back focus, adjust "
                     "the value in 1-2 mm steps (and fine-tune in 0.5 mm steps) to compensate for lens optics, adapter "
                     "vignetting and the sensor filter stack.",
                     "出瞳距离是指在无限远对焦状态下，镜头“出瞳（从镜头后方看进去的光圈虚像）”到相机传感器焦平面之间的距离。"
                     "它决定了斜射光线进入传感器边缘的角度，直接影响画面左右两侧相位对焦（PDAF）的准确性。\n\n"
                     "1. 不可一概而论等于焦距，事实上大多数时候出瞳距离并不等效于焦距，本软件给出的原始出瞳值仅供参考，"
                     "请参照以下不同光学结构镜头的典型规律进行测试以及步进式调整：\n"
                     "• 旁轴镜头（如原生 M 口）：结构紧凑无反光镜箱，广角/标头出瞳距离通常较短（如 35mm 旁轴常在 32～42 mm）。\n"
                     "• 单反广角与标头（如 MD/M42）：反望远或双高斯结构会把出瞳推远，实际出瞳往往明显大于焦距（常见 55～80 mm）。\n"
                     "• 中长焦摄远镜头（85mm 及以上）：出瞳距离反而经常小于其焦距（多在 60～95 mm 区间）。\n\n"
                     "2. 实拍校准建议：\n"
                     "无镜片机械转接环本身不改变无限远基准出瞳，但转接环内壁与 EA9 内部通道可能对大光圈边缘光束造成轻微裁切。"
                     "若 AF-C 模式下画面正中心准焦而左右边缘偏焦，建议以 1～2 mm 为步进向大或向小测试，锁定方向后再用 0.5 mm 步进收口微调。"
                 )),
            ],
        )
        dlg.exec()

    @staticmethod
    def _style_write_button(button):
        button.setStyleSheet(
            "QPushButton { background-color: #245B9A; color: #FFFFFF; "
            "border: 1px solid #3677B9; border-radius: 7px; padding: 6px 10px; "
            "font-weight: 600; } "
            "QPushButton:hover { background-color: #1D4F87; } "
            "QPushButton:disabled { background-color: palette(button); "
            "color: palette(mid); border: 1px solid palette(mid); }"
        )

    @staticmethod
    def _style_primary_write_button(button):
        button.setStyleSheet(
            "QPushButton { background-color: #176B5B; color: #FFFFFF; "
            "font-weight: 700; border: 1px solid #238875; border-radius: 7px; "
            "padding: 7px 18px; } "
            "QPushButton:hover { background-color: #125747; } "
            "QPushButton:disabled { background-color: palette(button); "
            "color: palette(mid); border: 1px solid palette(mid); }"
        )

    def _install_about_menu(self):
        self.about_action = QAction(self)
        self.about_action.triggered.connect(self.show_about)
        self.about_menu = self.menuBar().addMenu("")
        self.about_menu.addAction(self.about_action)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self._refresh_about_menu_text()

    def _refresh_about_menu_text(self):
        if hasattr(self, "about_menu"):
            self.about_menu.setTitle(self._t("Help", "帮助"))
            self.about_action.setText(self._t(
                "About EA9 Reverse Engineering Laboratory…",
                "关于 EA9 逆向工程实验室…"
            ))

    def show_about(self):
        if self.zh:
            text = (
                f"{APP_NAME}\n版本：v{APP_VERSION}\n发布日期：{APP_RELEASE_DATE}\n\n"
                "开源研究项目\n\n项目简介\n"
                "EA9 逆向工程实验室是一项围绕 Techart EA9 转接环开展的开源逆向工程研究项目。"
                "项目致力于通过协议分析、固件研究、硬件测试与软件开发，持续探索 Sony E 卡口通信机制及 EA9 转接环的功能实现，"
                "并为相关研究提供固件管理、镜头配置、数据备份与恢复等工具。\n\n"
                f"作者\n{APP_AUTHOR_ZH}\n\n特别致谢\n"
                "特别感谢魏子谦（Weiziqian）在 Sony E 卡口协议研究、Techart EA9 逆向工程及相关开源项目中作出的卓越贡献。"
                "同时感谢 GitHub 提供的开源协作平台及其生态，为相关研究成果的交流、积累与持续发展提供重要支持。"
            )
        else:
            text = (
                f"{APP_NAME_EN}\nVersion: v{APP_VERSION}\nRelease date: {APP_RELEASE_DATE}\n\n"
                "Open-source research project\n\nAbout the Project\n"
                "EA9 Reverse Engineering Laboratory is an open-source reverse engineering research project focused on the Techart EA9 adapter. "
                "Through protocol analysis, firmware research, hardware testing, and software development, the project investigates Sony E-mount "
                "communication mechanisms and the functional implementation of the EA9 adapter. It also provides tools for firmware management, "
                "lens configuration, data backup, and recovery.\n\n"
                f"Authors\n{APP_AUTHOR_EN}\n\nSpecial Thanks\n"
                "Our special thanks go to Weiziqian (魏子谦) for his outstanding contributions to Sony E-mount protocol research, "
                "Techart EA9 reverse engineering, and related open-source projects. We also sincerely thank GitHub for providing the "
                "open-source collaboration platform and ecosystem that support the sharing, accumulation, and continued development of research findings."
            )
        QMessageBox.about(
            self,
            self._t("关于 EA9 逆向工程实验室", "About EA9 Reverse Engineering Laboratory"),
            text
        )

    def on_lang_changed(self, idx):
        self.zh = (idx == 0)
        self.apply_text()

    def apply_text(self):
        v = self.declare_ver
        self.setWindowTitle(self._t(
            f"{APP_NAME_EN} · v{APP_VERSION}",
            f"{APP_NAME} · v{APP_VERSION}"
        ))
        self.brand_name_lbl.setText(self._t(APP_NAME_EN, APP_NAME))
        self.notes_lbl.setText(self._t("Release notes", "更新说明"))
        self.notes_box.setPlainText(load_changelog(self.zh))
        self._refresh_about_menu_text()
        self.hw_lbl.setText(self._t("POWER diagnostic firmware:", "POWER 诊断固件："))
        how = self._t("How to choose?", "如何选择？")
        self.hw_help.setText(f'<a href="#">{how}</a>')
        self.focal_help.setText(f'<a href="#">{how}</a>')
        self.single_xpd_help.setText(f'<a href="#">{how}</a>')
        how_xpd = self._t("How to choose the exit pupil?", "如何选择出瞳距离？")
        self.slot_xpd_help.setText(f'<a href="#">{how_xpd}</a>')
        self.mode_lbl.setText(self._t("Focal length:", "焦距模式："))
        self.multi_radio.setText(self._t("Multiple Lenses (switch by aperture)", "多镜头（用光圈切换）"))
        self.single_radio.setText(self._t("Single Lens (fixed aperture)", "单镜头（固定光圈）"))
        self.single_box.setTitle(self._t("Single Lens Settings", "单镜头设置"))
        self.s_focal_lbl.setText(self._t("Focal length (mm):", "焦距 (mm)："))
        self.s_xpd_lbl.setText(self._t("Exit pupil (mm, 0.5 step):", "出瞳距离 (mm，0.5 步进)："))
        self.s_name_lbl.setText(self._t("Lens name (ASCII only):", "镜头名称（仅英文/数字/符号）："))
        self.multi_box.setTitle(self._t("Multiple Lenses (leave focal empty if unused)", "多镜头设置（焦距留空表示未启用）"))
        heads = (
            [self._t("Aperture", "光圈"), self._t("Focal (mm)", "焦距 (mm)"),
             self._t("Lens Name (ASCII)", "镜头名称 (ASCII)"), self._t("Exit Pupil (mm)", "出瞳距离 (mm)")]
        )
        for h, txt in zip(self.col_heads, heads):
            h.setText(txt)
        self.lens_group.setTitle(self._t("Lens Configuration", "镜头配置管理"))
        self.firmware_group.setTitle(self._t("Device & Firmware", "设备与固件管理"))
        self.backup_btn.setText(self._t("Read and back up current firmware", "读取并备份当前固件"))
        self.load_lens_btn.setText(self._t("Open lens configuration file", "打开镜头配置文件"))
        self.save_lens_btn.setText(self._t("Save lens configuration file", "保存镜头配置文件"))
        self.restore_btn.setText(self._t("Restore firmware from backup", "从备份恢复固件"))
        self.write_config_only_btn.setText(self._t(
            "Write lens configuration", "写入镜头配置"
        ))
        self.write_lens_btn.setText(self._t(
            "Write bundled firmware + lens configuration", "写入内置固件和镜头配置"
        ))
        self.custom_firmware_group.setTitle(self._t(
            "Custom firmware (firmware only)", "自选固件（仅写入固件）"
        ))
        self.custom_select_btn.setText(self._t(
            "Choose custom firmware", "选择自选固件"
        ))
        self.custom_write_btn.setText(self._t(
            "Write custom firmware", "写入自选固件"
        ))
        self._refresh_custom_firmware_label()
        self.write_lens_btn.setFixedWidth(min(420, self.write_lens_btn.sizeHint().width() + 28))
        self._refresh_status_text()

    def _refresh_status_text(self):
        v = self.declare_ver
        if self.base_image is None:
            return
        if self.device_ok and self.boot_ver:
            b = self.boot_ver
            self.device_lbl.setText(self._t(
                f"Device: Connected — Techart EA9\nBootloader version: {b[0]}.{b[1]}.{b[2]}",
                f"设备：已连接 — Techart EA9\n引导版本：{b[0]}.{b[1]}.{b[2]}"
            ))
            self.status_lbl.setText(self._t(
                f"Ready to write firmware {v[0]}.{v[1]}.{v[2]}.",
                f"可以写入固件 {v[0]}.{v[1]}.{v[2]}。"
            ))
        elif self.seen_path is None:
            self.device_lbl.setText(self._t("Adapter: Not connected", "转接环：未连接"))
            self.status_lbl.setText(self._t(
                "Please connect the adapter to this Mac by USB (removed from camera).",
                "请用 USB 线将转接环连接到 Mac（请勿装在相机上）。"
            ))

    @staticmethod
    def _make_xpd_spin():
        s = QDoubleSpinBox()
        s.setRange(XPD_MIN, XPD_MAX)
        s.setSingleStep(0.5)
        s.setDecimals(1)
        s.setSpecialValueText(" ")
        s.setValue(XPD_MIN)
        return s

    @staticmethod
    def _auto_xpd(text, spin):
        t = text.strip()
        if t.isdigit() and int(t) > 0:
            val = gen_optical.auto_xpd(int(t))
            spin.setValue(float(max(XPD_MIN, min(XPD_MAX, val))))
        else:
            spin.setValue(XPD_MIN)

    def _on_slot_focal(self, f_edit, n_edit, x_spin):
        t = f_edit.text().strip()
        active = t.isdigit() and int(t) > 0
        n_edit.setVisible(True)
        x_spin.setVisible(True)
        n_edit.setEnabled(True)
        x_spin.setEnabled(True)
        if active:
            self._auto_xpd(t, x_spin)
        else:
            x_spin.setValue(XPD_MIN)

    def update_mode(self):
        single = self.single_radio.isChecked()
        self.single_box.setVisible(single)
        self.multi_box.setVisible(not single)
        self.slot_xpd_help.setVisible(not single)

    def poll_usb(self):
        if self.busy:
            return
        devs = hid.enumerate(VID, PID)
        path = devs[0]["path"] if devs else None
        if path == self.seen_path:
            return
        self.seen_path = path
        self.device_ok = False
        self.boot_ver = None
        self.write_lens_btn.setEnabled(False)
        self.write_config_only_btn.setEnabled(False)
        self.backup_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self._refresh_custom_controls()
        if path is None:
            self._refresh_status_text()
            return
        try:
            with HidBootloader(path) as dev:
                self.boot_ver = dev.check()
            self.device_ok = True
            self._refresh_status_text()
            self.write_lens_btn.setEnabled(self.base_image is not None)
            self.write_config_only_btn.setEnabled(True)
            self.backup_btn.setEnabled(True)
            self.restore_btn.setEnabled(True)
            self._refresh_custom_controls()
        except Exception as e:
            self.device_lbl.setText(self._t("Adapter: Not responding", "转接环：无响应"))
            self.status_lbl.setText(self._t(f"No answer ({e})", f"转接环没有响应（{e}）"))

    def _refresh_custom_firmware_label(self):
        if self.custom_image is None:
            self.custom_firmware_info.setText(self._t(
                "No custom firmware selected. Choose a standalone application .bin file.",
                "尚未选择自选固件。请选择独立的应用程序 .bin 文件。"
            ))
            return
        size = len(self.custom_image)
        digest = self.custom_firmware_sha256 or hashlib.sha256(self.custom_image).hexdigest()
        name = os.path.basename(self.custom_firmware_path or "")
        self.custom_firmware_info.setText(self._t(
            f"Selected: {name}  |  {size:,} bytes  |  SHA-256: {digest}",
            f"已选择：{name}  |  {size:,} 字节  |  SHA-256：{digest}"
        ))

    def _refresh_custom_controls(self):
        if not hasattr(self, "custom_select_btn"):
            return
        self.custom_select_btn.setEnabled(not self.busy)
        self.custom_write_btn.setEnabled(
            not self.busy and self.device_ok and bool(self.seen_path)
            and self.custom_image is not None
        )

    def on_choose_custom_firmware(self):
        if self.busy:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, self._t("Choose custom firmware", "选择自选固件"),
            os.path.expanduser("~"),
            "Application firmware (*.bin);;All files (*)"
        )
        if not path:
            return
        self.custom_image = None
        self.custom_firmware_path = None
        self.custom_firmware_sha256 = None
        self._refresh_custom_firmware_label()
        self._refresh_custom_controls()
        if not path.lower().endswith(".bin"):
            AdaptiveMessageBox.warning(self, self.windowTitle(), self._t(
                "Select a standalone application .bin file, not a full-flash backup.",
                "请选择独立应用程序 .bin 文件，不要选择完整 Flash 备份。"
            ))
            return
        try:
            with open(path, "rb") as source:
                image = source.read()
            image = ea9_safety.validate_application_image(image)
            digest = hashlib.sha256(image).hexdigest()
        except Exception as e:
            QMessageBox.warning(self, self.windowTitle(), self._t(
                f"Custom firmware rejected: {e}",
                f"自选固件校验失败，已拒绝加载：{e}"
            ))
            return
        self.custom_image = image
        self.custom_firmware_path = path
        self.custom_firmware_sha256 = digest
        self._refresh_custom_firmware_label()
        self._refresh_custom_controls()
        self.status_lbl.setText(self._t(
            "Custom firmware validated locally. No device write has occurred.",
            "自选固件已通过本地边界校验，尚未向设备写入任何数据。"
        ))

    def on_write_custom_firmware(self):
        if (not self.device_ok or not self.seen_path or self.busy
                or self.custom_image is None):
            return
        name = os.path.basename(self.custom_firmware_path or "")
        size = len(self.custom_image)
        digest = self.custom_firmware_sha256 or hashlib.sha256(self.custom_image).hexdigest()
        prompt = self._t(
            f"Write this custom firmware image to the connected EA9?\n\n"
            f"File: {name}\nSize: {size:,} bytes\nSHA-256: {digest}\n\n"
            "This writes firmware only. Lens configuration in this window will NOT be merged or changed. "
            "The bootloader and TRACE LOG region are outside the permitted write range. "
            "Keep USB connected until the final DATA ACK. Continue?",
            f"确定向已连接的 EA9 写入以下自选固件吗？\n\n"
            f"文件：{name}\n大小：{size:,} 字节\nSHA-256：{digest}\n\n"
            "本操作只写入固件，不会合并或修改当前界面中的镜头配置。"
            "引导区和 TRACE 日志区不在允许写入范围内。必须保持 USB 连接，直到最后一个 DATA ACK。确认继续？"
        )
        if QMessageBox.warning(
            self, self.windowTitle(), prompt,
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Cancel
        ) != QMessageBox.Ok:
            return
        self._start_firmware_write(self.custom_image)

    def _start_firmware_write(self, image):
        self.busy = True
        self.write_lens_btn.setEnabled(False)
        self.write_config_only_btn.setEnabled(False)
        self.custom_write_btn.setEnabled(False)
        self.custom_select_btn.setEnabled(False)
        self.backup_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.bar.setValue(0)
        self.worker = FlashWorker(self.seen_path, image, self.declare_ver, self.zh)
        self.worker.progress.connect(
            lambda p, msg: (self.bar.setValue(p), self.status_lbl.setText(msg))
        )
        self.worker.finished.connect(self.on_done)
        self.worker.start()

    def on_backup(self):
        if not self.device_ok or not self.seen_path or self.busy:
            return
        default_name = "ea9-full-flash-backup.bin"
        output_path, _ = QFileDialog.getSaveFileName(
            self, self._t("Save full flash backup", "保存完整 Flash 备份"),
            os.path.join(os.path.expanduser("~"), default_name),
            "Binary files (*.bin);;All files (*)",
        )
        if not output_path:
            return
        prompt = self._t(
            "This operation only reads the adapter's 128 KiB flash. It does not erase or write firmware. Continue?",
            "此操作只读取转接环的 128 KiB Flash，不擦除、不写入固件。确认开始备份？"
        )
        if AdaptiveMessageBox.question(
            self, self.windowTitle(), prompt,
            QMessageBox.Ok | QMessageBox.Cancel
        ) != QMessageBox.Ok:
            return

        self.busy = True
        self.backup_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.write_lens_btn.setEnabled(False)
        self.write_config_only_btn.setEnabled(False)
        self._refresh_custom_controls()
        self.bar.setValue(0)
        self.backup_output_path = output_path
        self.backup_worker = BackupWorker(self.seen_path, output_path, self.zh)
        self.backup_worker.progress.connect(self._on_backup_progress)
        self.backup_worker.completed.connect(self.on_backup_done)
        self.backup_worker.start()

    def _on_backup_progress(self, pct, msg):
        self.bar.setValue(max(0, min(100, int(pct))))
        self.status_lbl.setText(str(msg))

    def on_backup_done(self, ok, msg):
        logging.info("Backup worker completed ok=%s message=%r", ok, msg)
        self.busy = False
        if self.device_ok:
            self.backup_btn.setEnabled(True)
            self.restore_btn.setEnabled(True)
            self.write_lens_btn.setEnabled(self.base_image is not None)
            self.write_config_only_btn.setEnabled(True)
        self._refresh_custom_controls()
        self.status_lbl.setText(msg)
        if ok:
            self.bar.setValue(100)
            # Backup completion is intentionally independent from lens-config
            # parsing and UI mutation. Loading is a separate user-triggered action.
            logging.info("Backup UI completion: showing success dialog")
            AdaptiveMessageBox.information(self, self.windowTitle(), msg)
            logging.info("Backup UI completion: success dialog closed")
        else:
            logging.error("Backup worker reported failure: %s", msg)
            AdaptiveMessageBox.critical(self, self.windowTitle(), msg)
        # Do not immediately reopen the HID handle from this completion slot.
        # The backup worker has closed it; normal polling handles later USB events.
        logging.info("Backup completion UI settled; device_ok=%s path_present=%s",
                     self.device_ok, bool(self.seen_path))

    def _apply_lens_slots(self, slots):
        active = [(i, s) for i, s in enumerate(slots) if s[0] > 0]
        if len(active) == 1 and active[0][0] == 0:
            mm, name, xpd = active[0][1]
            self.single_radio.setChecked(True)
            self.single_focal.setText(str(mm))
            self.single_name.setText(name)
            self.single_xpd.setValue(float(xpd))
        else:
            self.multi_radio.setChecked(True)
            self.single_focal.setText("")
            self.single_name.setText(DEFAULT_NAME)
            for i, (mm, name, xpd) in enumerate(slots):
                f, n, x = self.slot_focal[i], self.slot_name[i], self.slot_xpd[i]
                f.blockSignals(True)
                f.setText(str(mm) if mm else "")
                f.blockSignals(False)
                self._on_slot_focal(f, n, x)
                n.setText(name if mm else "")
                # Keep unused slots genuinely empty; do not seed an optical
                # value that could be mistaken for a configured lens.
                x.setValue(float(xpd) if mm else XPD_MIN)
        self.update_mode()

    def on_load_lens_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self._t("Open EA9 lens TXT", "打开 EA9 镜头 TXT"),
            os.path.expanduser("~"), "EA9 lens configuration (*.txt);;Text files (*.txt)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as source:
                slots = lens_config_txt.parse_txt(source.read())
            self._apply_lens_slots(slots)
            self.status_lbl.setText(self._t(f"Loaded lens configuration: {path}",
                                             f"已载入镜头配置：{path}"))
        except Exception as e:
            logging.exception("Lens TXT import failed")
            QMessageBox.warning(self, self.windowTitle(),
                self._t(f"Could not load lens TXT: {e}", f"无法读取镜头 TXT：{e}"))

    def on_save_lens_config(self):
        try:
            _, slots = self._collect_slots()
            content = lens_config_txt.format_txt(slots)
        except Exception as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, self._t("Save EA9 lens TXT", "保存 EA9 镜头 TXT"),
            os.path.join(os.path.expanduser("~"), "ea9-lens-config.txt"),
            "EA9 lens configuration (*.txt)"
        )
        if not path:
            return
        if not path.lower().endswith(".txt"):
            path += ".txt"
        try:
            with open(path, "w", encoding="utf-8") as target:
                target.write(content)
            self.status_lbl.setText(self._t(f"Saved lens configuration: {path}",
                                             f"镜头配置已保存：{path}"))
        except OSError as e:
            QMessageBox.critical(self, self.windowTitle(), str(e))

    def _collect_slots(self):
        hw = int(self.hw_combo.currentText())
        single = self.single_radio.isChecked()
        rows = ([(self.single_focal, self.single_name, self.single_xpd, "")]
                if single else
                [(self.slot_focal[i], self.slot_name[i], self.slot_xpd[i],
                  f"{SLOT_APERTURES[i]} " + self._t("row: ", "行："))
                 for i in range(8)])
        slots = [(0, "", 0.0)] * 8
        for i, (fe, ne, xs, where) in enumerate(rows):
            ft = fe.text().strip()
            if not ft:
                continue
            if not ft.isdigit():
                raise ValueError(self._t(f"{where}Focal must be whole mm.", f"{where}焦距必须是整数。"))
            mm = int(ft)
            if mm == 0:
                continue
            if not (FOCAL_MIN <= mm <= FOCAL_MAX):
                raise ValueError(self._t(
                    f"{where}Focal must be {FOCAL_MIN}~{FOCAL_MAX} mm.",
                    f"{where}焦距必须在 {FOCAL_MIN}~{FOCAL_MAX} mm 之间。"
                ))
            name = ne.text().strip() or DEFAULT_NAME
            if len(name) > 63 or any(ord(c) < 0x20 or ord(c) > 0x7E for c in name):
                raise ValueError(self._t(
                    f"{where}Name must be <=63 printable ASCII chars.",
                    f"{where}镜头名称最多 63 字符，且只允许英文、数字和符号。"
                ))
            xs.interpretText()
            xpd = round(xs.value(), 1)
            if not (XPD_MIN <= xpd <= XPD_MAX):
                raise ValueError(self._t(
                    f"{where}Exit pupil must be {XPD_MIN}~{XPD_MAX} mm.",
                    f"{where}出瞳距离必须在 {XPD_MIN}~{XPD_MAX} mm 之间。"
                ))
            slots[i] = (mm, name, xpd)

        active = [i for i, (mm, _, _) in enumerate(slots) if mm > 0]
        if not active:
            raise ValueError(self._t("Enter at least one lens focal length.", "请至少配置一支镜头的焦距。"))
        return hw, slots

    def on_write_builtin_firmware_and_lens_config(self):
        if not self.device_ok or not self.seen_path or self.base_image is None or self.busy:
            return
        try:
            hw, slots = self._collect_slots()
            # Patch the original updater's lens-calibration block into a copy of
            # our project POWER diagnostic image; never modify the bundled base image.
            block = cfgblock.pack(hw, slots)
            at = cfgblock.find(self.base_image)
            patched = bytearray(self.base_image)
            patched[at:at + cfgblock.SIZE] = block
            patched = bytes(patched)
            if patched[at:at + cfgblock.SIZE] != block:
                raise ValueError("Lens configuration block verification failed")
        except (ValueError, SystemExit) as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return

        digest = hashlib.sha256(patched).hexdigest()
        lines = [self._t(f"Adapter version: {hw}", f"转接环版本：{hw}")]
        active = [(i, s) for i, s in enumerate(slots) if s[0] > 0]
        if len(active) == 1 and active[0][0] == 0:
            _, (mm, name, xpd) = active[0]
            lines.append(self._t(
                f'Single lens: {mm} mm, exit pupil {xpd:g} mm, "{name}"',
                f"单镜头：{mm} mm，出瞳 {xpd:g} mm，“{name}”"
            ))
        else:
            for i, (mm, name, xpd) in active:
                lines.append(self._t(
                    f'{SLOT_APERTURES[i]}: {mm} mm, exit pupil {xpd:g} mm, "{name}"',
                    f"{SLOT_APERTURES[i]}：{mm} mm，出瞳 {xpd:g} mm，“{name}”"
                ))
        prompt = self._t(
            "The project POWER 诊断固件 will be flashed with these lens settings:\n\n"
            + "\n".join(lines)
            + f"\n\nPatched image: {len(patched)} bytes\nSHA-256: {digest}\n"
            + "The bootloader accepts sequential application-image writes, so this operation rewrites the TRACE application image with the new lens block. It does not write the bootloader or TRACE log region. Each DATA packet is ACKed; no READ follows the stream.\n"
            + "Make a full 128 KiB backup first. Continue?",
            "即将把以下镜头参数写入项目 POWER 诊断固件并烧录：\n\n"
            + "\n".join(lines)
            + f"\n\n配置后镜像：{len(patched)} 字节\nSHA-256：{digest}\n"
            + "EA9 引导程序只支持连续写入应用镜像，因此本操作会将包含新镜头配置的 TRACE 应用镜像整体写入；不会写入引导区或 TRACE 日志区，每个 DATA 数据包收到 ACK 后继续，数据流结束后不再发送 READ。\n"
            + "请先完成 128 KiB 完整 Flash 备份。确认继续？"
        )
        if QMessageBox.question(self, self.windowTitle(), prompt,
                                QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return
        self._start_firmware_write(patched)

    def on_write_lens_config(self):
        if not self.device_ok or not self.seen_path or self.busy:
            return
        try:
            hw, slots = self._collect_slots()
        except (ValueError, SystemExit) as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        lines = []
        for i, (mm, name, xpd) in enumerate(slots):
            if mm:
                lines.append(
                    f'{SLOT_APERTURES[i]}: {mm} mm, exit pupil {xpd:g} mm, "{name}"'
                )
        detail = "\n".join(lines)
        prompt = self._t(
            "The updater will read the CURRENT application image from this EA9 twice, patch only its CfgAnchor lens block, and stream the application region back. "
            "The bootloader has no confirmed standalone config-write command, so the whole application region is physically rewritten; all bytes outside CfgAnchor are preserved exactly. "
            "Neither bundled nor selected custom firmware is used. Bootloader and TRACE LOG are not written. No post-write readback is performed. "
            "Make a full 128 KiB backup first. Continue?\n\n" + detail,
            "Updater 将从这台 EA9 两次读取当前应用镜像，只修改其中的 CfgAnchor 镜头配置块，再按引导程序协议连续写回应用区。"
            "由于目前没有确认可用的独立配置写入命令，物理上会重写整个应用区，但 CfgAnchor 以外的每个字节都保持原样。"
            "不会使用内置固件或自选固件；不写引导区和 TRACE 日志区；写入后不执行回读验证。"
            "请先完成 128 KiB 完整备份。确认继续？\n\n" + detail
        )
        if QMessageBox.warning(
            self, self.windowTitle(), prompt,
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Cancel
        ) != QMessageBox.Ok:
            return
        self.busy = True
        self.backup_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.write_lens_btn.setEnabled(False)
        self.write_config_only_btn.setEnabled(False)
        self.custom_select_btn.setEnabled(False)
        self.custom_write_btn.setEnabled(False)
        self.bar.setValue(0)
        self.lens_config_worker = LensConfigWorker(
            self.seen_path, hw, slots, self.declare_ver, self.zh
        )
        self.lens_config_worker.progress.connect(
            lambda pct, msg: (self.bar.setValue(pct), self.status_lbl.setText(msg))
        )
        self.lens_config_worker.finished.connect(self.on_lens_config_done)
        self.lens_config_worker.start()

    def on_lens_config_done(self, ok, msg):
        self.busy = False
        self.status_lbl.setText(msg)
        if ok:
            self.bar.setValue(100)
            self.device_ok = False
            self.backup_btn.setEnabled(False)
            self.restore_btn.setEnabled(False)
            self.write_lens_btn.setEnabled(False)
            self.write_config_only_btn.setEnabled(False)
            self._refresh_custom_controls()
            self.device_lbl.setText(self._t(
                "Lens configuration updated; unplug and reconnect the adapter.",
                "镜头配置已更新；请拔下并重新连接转接环。"
            ))
            QMessageBox.information(self, self.windowTitle(), msg)
        else:
            self.device_ok = False
            # Keep seen_path unchanged so poll_usb cannot send CHECK while
            # the bootloader may still be in DATA streaming mode.
            self.backup_btn.setEnabled(False)
            self.restore_btn.setEnabled(False)
            self.write_lens_btn.setEnabled(False)
            self.write_config_only_btn.setEnabled(False)
            self._refresh_custom_controls()
            QMessageBox.critical(self, self.windowTitle(), msg)

    def on_done(self, ok, msg):
        self.busy = False
        if self.device_ok:
            self.backup_btn.setEnabled(True)
            self.restore_btn.setEnabled(True)
            self.write_lens_btn.setEnabled(self.base_image is not None)
            self.write_config_only_btn.setEnabled(True)
        self._refresh_custom_controls()
        self.status_lbl.setText(msg)
        if ok:
            self.bar.setValue(100)
            self.device_ok = False
            self.backup_btn.setEnabled(False)
            self.restore_btn.setEnabled(False)
            self.write_lens_btn.setEnabled(False)
            self.write_config_only_btn.setEnabled(False)
            self._refresh_custom_controls()
            self.device_lbl.setText(self._t("Firmware written", "固件已写入"))
            QMessageBox.information(self, self.windowTitle(), msg)
        else:
            # Do not issue CHECK/READ after a failed DATA stream. Require a
            # physical unplug/reconnect before polling the bootloader again.
            self.device_ok = False
            self.write_config_only_btn.setEnabled(False)
            self._refresh_custom_controls()
            QMessageBox.critical(self, self.windowTitle(), msg)

    def on_restore(self):
        if not self.device_ok or not self.seen_path or self.busy:
            return
        backup_path, _ = QFileDialog.getOpenFileName(
            self, self._t("Select a verified full-flash backup", "选择已保存的完整 Flash 备份"),
            os.path.expanduser("~"),
            "EA9 full-flash backup (*.bin);;All files (*)",
        )
        if not backup_path:
            return
        try:
            with open(backup_path, "rb") as source:
                backup = source.read()
            ea9_safety.validate_backup(backup)
            with open(backup_path + ".sha256", "r", encoding="ascii") as manifest:
                digest = ea9_safety.verify_sha256_manifest(backup, manifest.read())
            app_digest = hashlib.sha256(
                backup[ea9_safety.APP_BASE:ea9_safety.APP_END]
            ).hexdigest()
        except Exception as e:
            QMessageBox.critical(self, self.windowTitle(), self._t(
                f"Backup rejected: {e}", f"备份文件校验失败，已拒绝恢复：{e}"
            ))
            return
        prompt = self._t(
            "DANGER: This will replace the EA9 application area with the exact application bytes from this backup.\n\n"
            f"Backup SHA-256: {digest}\nApplication SHA-256: {app_digest}\n"
            "Before writing, the connected bootloader will be read twice to confirm stable reads; exact backup identity is NOT verified. "
            "Proceed only if you independently know this backup came from this exact physical adapter. SHA-256 proves file integrity, not device identity; cancel if uncertain. "
            "Only 0x5000..0x15FFF is written. Bootloader 0x0000..0x4FFF and TRACE LOG from 0x16000 are excluded. "
            "Keep USB connected until the final DATA ACK arrives. No READ/CHECK follows the stream. Continue?",
            "危险操作：即将用此备份中的原始应用区字节完整替换 EA9 当前应用区。\n\n"
            f"完整备份 SHA-256：{digest}\n应用区 SHA-256：{app_digest}\n"
            "写入前会对当前 USB 引导区独立读取两次，确认读取稳定；这不构成设备身份匹配。"
            "只有你能独立确认这份备份确实来自眼前这台 EA9 时才继续。SHA-256 只能证明文件完整，不能证明设备身份；不确定就取消。"
            "本操作只写 0x5000..0x15FFF；不写引导区 0x0000..0x4FFF，也不写 0x16000 起的 TRACE 日志区。"
            "必须同时提供配套的 .sha256 校验文件。"
            "每个数据包收到 ACK 后继续；最后一个 ACK 后立即结束，不执行 READ/CHECK。确认恢复？"
        )
        if QMessageBox.warning(
            self, self.windowTitle(), prompt,
            QMessageBox.Ok | QMessageBox.Cancel,
            QMessageBox.Cancel
        ) != QMessageBox.Ok:
            return
        self.busy = True
        self.backup_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.write_lens_btn.setEnabled(False)
        self.write_config_only_btn.setEnabled(False)
        self._refresh_custom_controls()
        self.bar.setValue(0)
        self.restore_worker = RestoreWorker(
            self.seen_path, backup_path, self.declare_ver, self.zh
        )
        self.restore_worker.progress.connect(
            lambda pct, msg: (self.bar.setValue(pct), self.status_lbl.setText(msg))
        )
        self.restore_worker.finished.connect(self.on_restore_done)
        self.restore_worker.start()

    def on_restore_done(self, ok, msg):
        self.busy = False
        # Restore ends in DATA mode; never issue another command until the
        # user physically disconnects and reconnects the adapter.
        self.device_ok = False
        self.backup_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.write_lens_btn.setEnabled(False)
        self.write_config_only_btn.setEnabled(False)
        self._refresh_custom_controls()
        self.status_lbl.setText(msg)
        if ok:
            self.bar.setValue(100)
            self.device_lbl.setText(self._t(
                "Application DATA ACKs completed; no post-write readback verification was performed.",
                "应用区数据包已全部收到 ACK；未执行写后回读验证。"
            ))
            QMessageBox.information(self, self.windowTitle(), msg)
        else:
            QMessageBox.critical(self, self.windowTitle(), msg)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME_EN)
    app.setApplicationDisplayName(APP_NAME_EN)
    app.setApplicationVersion(APP_VERSION)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())