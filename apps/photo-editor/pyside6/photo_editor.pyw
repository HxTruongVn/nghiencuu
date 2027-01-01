import ctypes
import sys
import json
import shutil
import uuid
import os
import threading  
import pythoncom
import atexit 
import time
import numpy as np
from PIL import Image, ImageGrab
import mediapipe as mp
from PySide6.QtCore import Qt, QPoint, QTimer, QEvent, QObject, Signal
from PySide6.QtWidgets import (
    QApplication, QWidget, QFrame, QHBoxLayout, QVBoxLayout, QGridLayout,
    QLabel, QPushButton, QComboBox, QCheckBox, QLineEdit, QSlider,
    QFileDialog, QMessageBox, QGroupBox, QSizePolicy, QButtonGroup,
)
from string import Template
import win32com.client
import win32event
import win32api
import win32gui
import win32con
import winerror


class UiSignals(QObject):
    call = Signal(object, object)
    delayed_call = Signal(int, object, object)


from pathlib import Path
import subprocess
import traceback

APP_DIR = Path(__file__).resolve().parent
RUNTIME_DIR = APP_DIR / ".photo_master_tmp"
JSX_LIBRARY_DIR = RUNTIME_DIR / "jsx_library"
DATA_DIR = RUNTIME_DIR / "data"
LAUNCHER_DIR = RUNTIME_DIR / "launchers"
BACKUP_DIR = str(DATA_DIR)
backup_list = []


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


if not is_admin():
    params = subprocess.list2cmdline(sys.argv)
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, str(APP_DIR), 1
    )
    if result <= 32:
        raise RuntimeError("Không thể khởi động với quyền Administrator")
    sys.exit()


# Chỉ cho phép 1 cửa sổ chương trình chạy tại 1 thời điểm. Nếu đã có 1 phiên
# đang chạy, phiên mới sẽ kích hoạt lại cửa sổ cũ (đưa lên trên cùng) rồi
# tự thoát, thay vì mở thêm cửa sổ chạy song song.
_SINGLE_INSTANCE_MUTEX_NAME = "Global\\PhotoMasterPySide6SingleInstance"
_WINDOW_TITLE_FOR_ACTIVATION = "PHOTO MASTER"


def _bring_existing_window_to_front():
    try:
        hwnd = win32gui.FindWindow(None, _WINDOW_TITLE_FOR_ACTIVATION)
        if hwnd:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _ensure_single_instance():
    mutex = win32event.CreateMutex(None, False, _SINGLE_INSTANCE_MUTEX_NAME)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        _bring_existing_window_to_front()
        sys.exit(0)
    return mutex  # giữ biến này sống suốt vòng đời tiến trình để mutex không bị giải phóng sớm


_single_instance_mutex = _ensure_single_instance()


def _remove_runtime():
    shutil.rmtree(RUNTIME_DIR, ignore_errors=True)


def cleanup():
    _remove_runtime()


def _write_utf8(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def _js_string(value):
    return json.dumps(str(value).replace("\\\\", "/"), ensure_ascii=False)


def get_drives():
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for index in range(26):
        if bitmask & (1 << index):
            drives.append(chr(65 + index) + ":/")
    return drives


def _wait_file(path, timeout=20.0):
    path = Path(path)
    deadline = time.time() + timeout
    old_size = -1
    stable = 0
    while time.time() < deadline:
        if path.exists():
            try:
                size = path.stat().st_size
                if size > 0 and size == old_size:
                    stable += 1
                    if stable >= 3:
                        return
                else:
                    stable = 0
                old_size = size
            except OSError:
                pass
        time.sleep(0.15)
    raise TimeoutError(f"Photoshop không tạo file đúng hạn: {path}")


def prepare_runtime():
    _remove_runtime()
    for directory in (JSX_LIBRARY_DIR, DATA_DIR, LAUNCHER_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    static_modules = {
        "PS-TRANSFORM-CROP.jsx": JSX_CMD_A,
        "PS-BACKGROUND.jsx": JSX_CMD_B,
        "PS-SHOULDER.jsx": JSX_CMD_C,
        "PS-SAVE-TEMP.jsx": JSX_CMD_TEMP_SAVE,
        "PS-SAVE-OUTPUT.jsx": JSX_CMD_SAVE,
        "PS-BACKUP.jsx": r'''function saveBackup(config) {
    var doc = app.activeDocument;
    var file = new File(config.backupPath);
    var options = new JPEGSaveOptions();
    options.quality = 12;
    doc.saveAs(file, options, true, Extension.LOWERCASE);
}
''',
        "PS-CAPTURE.jsx": r'''function captureDocument(config) {
    var doc = app.activeDocument;
    var temp = doc.duplicate();
    temp.flatten();
    temp.resizeImage(UnitValue(1000, "px"));
    var file = new File(config.capturePath);
    var options = new JPEGSaveOptions();
    options.quality = 12;
    temp.saveAs(file, options, true, Extension.LOWERCASE);
    temp.close(SaveOptions.DONOTSAVECHANGES);
}
''',
        "PS-CLIPBOARD.jsx": r'''function captureClipboard() {
    var doc = app.activeDocument;
    var temp = doc.duplicate();
    temp.flatten();
    temp.resizeImage(UnitValue(1000, "px"));
    temp.selection.selectAll();
    temp.selection.copy();
    temp.close(SaveOptions.DONOTSAVECHANGES);
}
''',
    }
    for name, content in static_modules.items():
        _write_utf8(JSX_LIBRARY_DIR / name, content)
    _write_utf8(JSX_LIBRARY_DIR / "registry.json", json.dumps({
        "PS-001-BACKUP": ["PS-BACKUP.jsx"],
        "PS-002-CROP-BACKGROUND": ["PS-TRANSFORM-CROP.jsx", "PS-BACKGROUND.jsx", "PS-SAVE-TEMP.jsx"],
        "PS-003-SHOULDER-SAVE": ["PS-SHOULDER.jsx", "PS-SAVE-OUTPUT.jsx"],
        "PS-004-CAPTURE": ["PS-CAPTURE.jsx"],
        "PS-005-CLIPBOARD": ["PS-CLIPBOARD.jsx"],
    }, ensure_ascii=False, indent=2))


def _clear_clipboard():
    try:
        if ctypes.windll.user32.OpenClipboard(None):
            ctypes.windll.user32.EmptyClipboard()
            ctypes.windll.user32.CloseClipboard()
    except Exception:
        pass


def run_ps_clipboard(ps_app, job_id):
    _clear_clipboard()
    run_ps_stage(ps_app, job_id, ["PS-CLIPBOARD.jsx"], {}, "captureClipboard();")


def _read_clipboard_frame(timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            image = ImageGrab.grabclipboard()
            if image is not None and hasattr(image, "convert"):
                return np.array(image.convert("RGB"))
        except Exception:
            pass
        time.sleep(0.15)
    raise TimeoutError("Photoshop không cung cấp được ảnh qua Clipboard")


def run_ps_stage(ps_app, job_id, module_names, config, body):
    launcher = LAUNCHER_DIR / f"{job_id}_{uuid.uuid4().hex[:8]}.jsx"
    module_lines = []
    for module_name in module_names:
        module_lines.append(
            "$.evalFile(new File(" + _js_string((JSX_LIBRARY_DIR / module_name).as_posix()) + "));"
        )
    launcher_source = (
        "#target photoshop\n"
        "var config = " + json.dumps(config, ensure_ascii=False, separators=(",", ":")) + ";\n"
        + "\n".join(module_lines) + "\n"
        + "(function(){\n" + body + "\n})();\n"
    )
    _write_utf8(launcher, launcher_source)
    ps_app.DoJavaScriptFile(str(launcher))


def _connect_photoshop():
    try:
        return win32com.client.GetActiveObject("Photoshop.Application")
    except Exception:
        return win32com.client.Dispatch("Photoshop.Application")


def _show_worker_error(app, title, error):
    message = f"{title}: {error}"
    print(message)
    try:
        app.after(0, lambda msg=message: QMessageBox.critical(app, "Lỗi xử lý", msg))
        app.after(0, app.reset_button)
        app.after(0, lambda msg=message: app.set_status(msg[:180], "red"))
    except Exception:
        pass


# ======================
# CÁC MODULE JSX ĐỘC LẬP (GIỮ NGUYÊN TÊN VÀ LOGIC CỦA BẠN)
# ======================
JSX_CMD_A = r"""
function lenh_A(config) {
    var doc = app.activeDocument;
    if (doc.colorSamplers.length < 2) return null;
    var s = config.spec;
    var oldUnits = app.preferences.rulerUnits;
    app.preferences.rulerUnits = Units.PIXELS;
    var p1 = doc.colorSamplers[0].position;
    var p2 = doc.colorSamplers[1].position;
    var x1 = p1[0].value;
    var y1 = p1[1].value;
    var x2 = p2[0].value; var y2 = p2[1].value;
    var Mx = (x1 + x2) / 2;
    var My = (y1 + y2) / 2;
    var curDist = Math.sqrt(Math.pow(x2 - x1, 2) + Math.pow(y2 - y1, 2));
    var angle = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI;

    var targetDist = Math.round(s.w * config.eyeDist_pc);
    var targetMx = s.w / 2;
    var targetMy = Math.round(s.h * config.eyeY_pc);
    var scale = (targetDist / curDist) * 100;
    if (doc.activeLayer.isBackgroundLayer) doc.activeLayer.name = "Layer 0";

    var idTrnf = charIDToTypeID("Trnf");
    var desc = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putEnumerated(charIDToTypeID("Lyr "), charIDToTypeID("Ordn"), charIDToTypeID("Trgt"));
    desc.putReference(charIDToTypeID("null"), ref);
    var idFTcs = charIDToTypeID("FTcs");
    desc.putEnumerated(idFTcs, idFTcs, charIDToTypeID("Qcsa"));
    
    var posDesc = new ActionDescriptor();
    posDesc.putUnitDouble(charIDToTypeID("Hrzn"), charIDToTypeID("#Pxl"), Mx);
    posDesc.putUnitDouble(charIDToTypeID("Vrtc"), charIDToTypeID("#Pxl"), My);
    desc.putObject(charIDToTypeID("Pstn"), charIDToTypeID("Pnt "), posDesc);

    desc.putUnitDouble(charIDToTypeID("Wdth"), charIDToTypeID("#Prc"), scale);
    desc.putUnitDouble(charIDToTypeID("Hght"), charIDToTypeID("#Prc"), scale);
    desc.putUnitDouble(charIDToTypeID("Angl"), charIDToTypeID("#Ang"), -angle);
    var offsetDesc = new ActionDescriptor();
    offsetDesc.putUnitDouble(charIDToTypeID("Hrzn"), charIDToTypeID("#Pxl"), targetMx - Mx);
    offsetDesc.putUnitDouble(charIDToTypeID("Vrtc"), charIDToTypeID("#Pxl"), targetMy - My);
    desc.putObject(charIDToTypeID("Ofst"), charIDToTypeID("Ofst"), offsetDesc);
    executeAction(idTrnf, desc, DialogModes.NO);
    
    doc.crop([0, 0, s.w, s.h]);
    try {
        doc.selection.selectAll();
        executeAction(stringIDToTypeID("contentAwareFill"), undefined, DialogModes.NO);
        doc.selection.deselect();
    } catch(e) {}

    doc.flatten();
    doc.colorSamplers.removeAll();
    app.preferences.rulerUnits = oldUnits;
    return { doc: doc };
}
"""

JSX_CMD_B = r"""
function lenh_B(targetDoc, config) {
    if (!targetDoc) return;
    var doc = targetDoc;
    if (doc.activeLayer.isBackgroundLayer) doc.activeLayer.name = "Layer 0";
    var layerGoc = doc.activeLayer;

    var layerBackground = doc.artLayers.add();
    layerBackground.name = "Nen_Moi";
    layerBackground.move(doc.layers[doc.layers.length - 1], ElementPlacement.PLACEAFTER);

    var colorObj = new SolidColor();
    var rgbTarget = new RGBColor();
    if (config.bgType === 0) {
        rgbTarget.red = 255; rgbTarget.green = 255;
        rgbTarget.blue = 255;
    } else {
        var hex = config.hexColor.replace("#", "");
        var r = parseInt(hex.substring(0, 2), 16);
        var g = parseInt(hex.substring(2, 4), 16);
        var b = parseInt(hex.substring(4, 6), 16);
        rgbTarget.red = isNaN(r) ? 39 : r;
        rgbTarget.green = isNaN(g) ? 114 : g;
        rgbTarget.blue = isNaN(b) ? 208 : b;
    }
    colorObj.rgb = rgbTarget;   
    doc.activeLayer = layerBackground;
    doc.selection.selectAll(); doc.selection.fill(colorObj); doc.selection.deselect();
    doc.activeLayer = layerGoc;
    try {
        executeAction(stringIDToTypeID("removeBackground"), undefined, DialogModes.NO);
    } catch (e) {
        try { 
            executeAction(stringIDToTypeID("autoCutout"), undefined, DialogModes.NO);
            doc.selection.invert(); doc.selection.clear(); doc.selection.deselect();
        } catch(err){}
    }
    doc.flatten();
}
"""

# Hàm nắn vai chạy trực tiếp trên file đã crop (Sản phẩm thô)
JSX_CMD_C = r"""
function lenh_C(targetDoc, config) {
    if (!targetDoc) return;
    var doc = targetDoc;
    app.preferences.rulerUnits = Units.PIXELS;

    if (doc.activeLayer.isBackgroundLayer) doc.activeLayer.name = "Layer 0";

    var anchor_x = (config.x11 + config.x12) / 2;
    var anchor_y = (config.y11 + config.y12) / 2 + 80; 

    var idpuppetWarp = stringIDToTypeID("puppetWarp");
    var desc = new ActionDescriptor();
    desc.putInteger(stringIDToTypeID("meshRigidity"), 2);
    
    var listPins = new ActionList();
    
    var pinAnchor = new ActionDescriptor();
    pinAnchor.putDouble(stringIDToTypeID("x"), anchor_x);
    pinAnchor.putDouble(stringIDToTypeID("y"), anchor_y);
    pinAnchor.putBoolean(stringIDToTypeID("selected"), false);
    listPins.putObject(stringIDToTypeID("pin"), pinAnchor);
    
    var pin11 = new ActionDescriptor();
    pin11.putDouble(stringIDToTypeID("x"), config.x11);
    pin11.putDouble(stringIDToTypeID("y"), config.y11);
    pin11.putDouble(stringIDToTypeID("destinationX"), config.x11);
    pin11.putDouble(stringIDToTypeID("destinationY"), config.y11 + config.dy11); 
    pin11.putBoolean(stringIDToTypeID("selected"), true);
    listPins.putObject(stringIDToTypeID("pin"), pin11);
    
    var pin12 = new ActionDescriptor();
    pin12.putDouble(stringIDToTypeID("x"), config.x12);
    pin12.putDouble(stringIDToTypeID("y"), config.y12);
    pin12.putDouble(stringIDToTypeID("destinationX"), config.x12);
    pin12.putDouble(stringIDToTypeID("destinationY"), config.y12 + config.dy12);
    pin12.putBoolean(stringIDToTypeID("selected"), true);
    listPins.putObject(stringIDToTypeID("pin"), pin12);
    
    desc.putList(stringIDToTypeID("pins"), listPins);
    
    try {
        executeAction(idpuppetWarp, desc, DialogModes.NO);
    } catch(e) {
    }
}
"""

# Thêm hàm phụ để nhả ảnh thô cho Python quét (Bước chuyển tiếp)
JSX_CMD_TEMP_SAVE = r"""
function saveTempCrop(targetDoc, tempPath) {
    var f = new File(tempPath);
    var opt = new JPEGSaveOptions(); opt.quality = 12;
    targetDoc.saveAs(f, opt, true, Extension.LOWERCASE);
}
"""

JSX_CMD_SAVE = r"""
function saveFile(targetDoc, reopen) {
    var now = new Date();
    var dd = ("0" + now.getDate()).slice(-2);
    var mm = ("0" + (now.getMonth()+1)).slice(-2);
    var yyyy = now.getFullYear();
    var timeStr = now.getHours() + "h" + now.getMinutes() + "m" + now.getSeconds();
    var basePath = config.savePath;
    var folderPath = basePath + "/" + yyyy + "/thang " + mm;
    var f = new Folder(folderPath);
    if (!f.exists) f.create();
    var sFile = new File(folderPath + "/" + dd + "-" + timeStr + ".jpg");
    var opt = new JPEGSaveOptions(); opt.quality = 12;
    try {
        targetDoc.saveAs(sFile, opt, true, Extension.LOWERCASE);
        if (reopen) {
            targetDoc.close(SaveOptions.DONOTSAVECHANGES);
            app.open(sFile);
        }
    } catch(e) {}
}
"""

STARTUP_LOG = APP_DIR / "chinh_anh_startup_error.log"


def _write_startup_error(error):
    try:
        STARTUP_LOG.write_text(traceback.format_exc(), encoding="utf-8")
    except Exception:
        pass
    try:
        QMessageBox.critical(
            None,
            "Lỗi khởi động",
            "Không thể khởi động Photo Master.\n\n"
            + str(error)
            + "\n\nChi tiết đã ghi vào:\n"
            + str(STARTUP_LOG),
        )
    except Exception:
        pass


try:
    prepare_runtime()
    atexit.register(_remove_runtime)
except Exception as _startup_error:
    _write_startup_error(_startup_error)
    raise

SPEC_DEFAULT = {  
    "13x18":             { "w": 1500, "h": 2126, "dist": 0.20, "y": 0.67 },
    "(4x6)phổ thông ":   { "w": 472,  "h": 709,  "dist": 0.20, "y": 0.67 },
    "VN Passport (4x6)": { "w": 1200, "h": 1800, "dist": 0.25, "y": 0.62 },
    "MỸ (5x5)":          { "w": 1200, "h": 1200, "dist": 0.25, "y": 0.48 },
    "CHÂU ÂU (3.5x4.5)": { "w": 1050, "h": 1350, "dist": 0.25, "y": 0.55 },
    "China Visa":        { "w": 990,  "h": 1440, "dist": 0.25, "y": 0.60 },
    "Korea Visa":        { "w": 1050, "h": 1350, "dist": 0.25, "y": 0.58 },
    "Taiwan Visa":       { "w": 1050, "h": 1350, "dist": 0.25, "y": 0.65 },
    "ẤN ĐỘ  Visa (5x5)": { "w": 1500, "h": 1500, "dist": 0.25, "y": 0.50 },
    "Canada Visa (5x7)": { "w": 1500, "h": 2100, "dist": 0.25, "y": 0.58 }
}

def try_parse_size(text, dpi):
    try:
        text = text.lower().strip()
        if "x" in text:
            w, h = text.split("x")
            w = float(w)
            h = float(h)
            w_px = int((w / 2.54) * dpi)
            h_px = int((h / 2.54) * dpi)
            return {"w": w_px, "h": h_px}
    except:
        pass
    return None

# Template QSS dùng biến $ten_bien - áp dụng cho mọi theme bên dưới.
QSS_TEMPLATE = Template("""
QWidget {
    background-color: $bg;
    color: $text;
    font-family: Arial;
    font-size: 10pt;
}

QFrame#titleBar {
    background-color: $titlebar;
    border: none;
}

QPushButton {
    background-color: $accent;
    color: $btn_text;
    border: none;
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 24px;
}

QPushButton:hover {
    background-color: $accent_hover;
}

QPushButton:pressed {
    background-color: $accent_press;
}

QPushButton:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
}

QPushButton#runButton {
    background-color: #d35400;
    color: #ffffff;
    font-weight: bold;
    font-size: 12pt;
    border-radius: 6px;
}

QPushButton#runButton:hover {
    background-color: #e67e22;
}

QPushButton#runButton:disabled {
    background-color: #80652d;
    color: #e7dfc7;
}

QPushButton#closeButton,
QPushButton#toggleButton {
    background-color: transparent;
    color: $btn_text_soft;
    border-radius: 5px;
    padding: 0px;
}

QPushButton#closeButton:hover {
    background-color: #e74c3c;
    color: #ffffff;
}

QPushButton#toggleButton:hover {
    background-color: $titlebar_hover;
}

QPushButton#segBtn {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 5px;
    padding: 5px 12px;
    min-height: 18px;
    font-weight: normal;
}

QPushButton#segBtn:hover {
    border: 1px solid $accent_hover;
}

QPushButton#segBtn:checked {
    background-color: $accent;
    color: #ffffff;
    border: 1px solid $accent;
    font-weight: bold;
}

QComboBox,
QLineEdit {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 5px;
    padding: 5px 7px;
    min-height: 20px;
    selection-background-color: $accent;
}

QComboBox:hover,
QLineEdit:hover {
    border: 1px solid $accent_hover;
}

QComboBox:focus,
QLineEdit:focus {
    border: 1px solid $accent_hover;
}

QComboBox::drop-down {
    width: 24px;
    border: none;
    background-color: $accent_hover;
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
}

QComboBox::down-arrow {
    width: 0px;
    height: 0px;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #ffffff;
}

QComboBox QAbstractItemView {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border;
    selection-background-color: $accent;
    selection-color: #ffffff;
    padding: 3px;
}

QCheckBox {
    spacing: 7px;
    color: $text;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1px solid $border;
    background-color: $input_bg;
}

QCheckBox::indicator:hover {
    border: 1px solid $accent_hover;
}

QCheckBox::indicator:checked {
    background-color: $accent;
    border: 1px solid $accent_hover;
}

QSlider::groove:horizontal {
    height: 5px;
    background-color: $border;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background-color: $accent;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    width: 14px;
    margin: -5px 0px;
    background-color: $accent_hover;
    border-radius: 7px;
}

QGroupBox {
    background-color: $bg;
    border: 1px solid $border;
    border-radius: 6px;
    margin-top: 8px;
    padding: 10px;
    padding-top: 14px;
}

QLabel {
    background-color: transparent;
}

QScrollBar:vertical {
    background-color: $bg;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background-color: $border;
    min-height: 20px;
    border-radius: 5px;
}
""")

# Danh sách theme có sẵn - mỗi theme chỉ là 1 bộ màu, muốn thêm theme mới
# chỉ cần thêm 1 dict vào đây, không cần sửa QSS_TEMPLATE.
THEMES = {
    "Sáng": dict(
        bg="#f4f5f7", text="#2b2b2b", titlebar="#e3e7ec", titlebar_hover="#d3d9e0",
        accent="#1f6aa5", accent_hover="#3a7ebf", accent_press="#144870",
        btn_text="#ffffff", btn_text_soft="#2b2b2b",
        disabled_bg="#d5d8dc", disabled_text="#9a9a9a",
        input_bg="#ffffff", border="#c7ccd1",
    ),
    "Tối": dict(
        bg="#2b2b2b", text="#dce4ee", titlebar="#2c3e50", titlebar_hover="#34495e",
        accent="#1f6aa5", accent_hover="#3a7ebf", accent_press="#103958",
        btn_text="#ffffff", btn_text_soft="#ffffff",
        disabled_bg="#555555", disabled_text="#9a9a9a",
        input_bg="#343638", border="#565b5e",
    ),
    "Xanh dương": dict(
        bg="#16232f", text="#dcebf7", titlebar="#0e3352", titlebar_hover="#154870",
        accent="#1e88e5", accent_hover="#42a5f5", accent_press="#1565c0",
        btn_text="#ffffff", btn_text_soft="#ffffff",
        disabled_bg="#33465a", disabled_text="#87a2b8",
        input_bg="#1e3348", border="#2f4c68",
    ),
    "Xanh lá": dict(
        bg="#182b1c", text="#dcf3e1", titlebar="#173d1e", titlebar_hover="#215229",
        accent="#2e8b57", accent_hover="#3fae70", accent_press="#25714a",
        btn_text="#ffffff", btn_text_soft="#ffffff",
        disabled_bg="#33473a", disabled_text="#89ac93",
        input_bg="#1f3624", border="#2f4d35",
    ),
}


def build_theme_qss(theme_name):
    colors = THEMES.get(theme_name, THEMES["Sáng"])
    return QSS_TEMPLATE.substitute(**colors)

class SegmentedButtonGroup(QWidget):
    """Dãy nút bấm loại trừ lẫn nhau (giống CTkSegmentedButton), thay cho QComboBox.
    Giữ interface currentText()/setCurrentText()/currentTextChanged giống QComboBox
    để phần code xử lý phía dưới không cần đổi."""
    currentTextChanged = Signal(str)

    def __init__(self, values, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons = {}
        for value in values:
            btn = QPushButton(value)
            btn.setObjectName("segBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda checked, v=value: self._on_click(v))
            layout.addWidget(btn)
            self._group.addButton(btn)
            self._buttons[value] = btn
        self._current = values[0]
        self._buttons[values[0]].setChecked(True)

    def _on_click(self, value):
        if self._current != value:
            self._current = value
            self.currentTextChanged.emit(value)

    def currentText(self):
        return self._current

    def setCurrentText(self, value):
        if value in self._buttons and not self._buttons[value].isChecked():
            self._buttons[value].setChecked(True)
            self._current = value


class PhotoApp(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PHOTO MASTER")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowOpacity(1.0)
        self.resize(320, 48)
        self.is_mini = True
        self.is_adv_show = False
        self.current_theme = "Sáng"
        self.save_dir = "D:/ANHTHE"
        self.batch_src_dir = ""
        self._drag_offset = QPoint()
        self.ui_signals = UiSignals()
        self.ui_signals.call.connect(self._dispatch_call)
        self.ui_signals.delayed_call.connect(self._dispatch_delayed_call)
        self._build_ui()
        self._move_to_top_right()

    def _build_ui(self):
        self.setStyleSheet(build_theme_qss(self.current_theme))

        self.title_bar = QFrame(self)
        self.title_bar.setObjectName("titleBar")
        title_layout = QHBoxLayout(self.title_bar)
        title_layout.setContentsMargins(4, 2, 4, 2)
        self.btn_main_toggle = QPushButton("≡")
        self.btn_main_toggle.setObjectName("toggleButton")
        self.btn_main_toggle.setFixedSize(32, 34)
        self.btn_main_toggle.clicked.connect(self.toggle_mini_ui)
        title_layout.addWidget(self.btn_main_toggle)
        self.btn_mini_run = QPushButton("▶ BẮT ĐẦU")
        self.btn_mini_run.setObjectName("runButton")
        self.btn_mini_run.clicked.connect(self.run_process)
        title_layout.addWidget(self.btn_mini_run)
        title_layout.addStretch(1)
        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("closeButton")
        self.btn_close.setFixedSize(34, 34)
        self.btn_close.clicked.connect(self.on_closing)
        title_layout.addWidget(self.btn_close)
        self.title_bar.installEventFilter(self)

        self.main_container = QWidget(self)
        main_layout = QVBoxLayout(self.main_container)
        main_layout.setContentsMargins(14, 8, 14, 8)
        main_layout.setSpacing(6)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Loại ảnh:"))
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        self.combo.addItems(list(SPEC_DEFAULT.keys()))
        self.combo.setCurrentText("13x18")
        self.combo.lineEdit().setPlaceholderText("Nhập tùy chọn, ví dụ 5x7")
        self.combo.lineEdit().setClearButtonEnabled(True)
        self.combo.currentTextChanged.connect(self.sync_preset)
        preset_row.addWidget(self.combo, 1)
        main_layout.addLayout(preset_row)

        self.chk_cut = QCheckBox("Tự động tách nền")
        self.chk_cut.setChecked(True)
        main_layout.addWidget(self.chk_cut)

        backup_row = QHBoxLayout()
        backup_row.addWidget(QLabel("Làm lại ảnh gốc:"))
        self.combo_backup = QComboBox()
        self.combo_backup.addItem("(Trống)")
        self.combo_backup.setCurrentText("Chọn ảnh để làm lại...")
        self.combo_backup.currentTextChanged.connect(self.reopen_backup_file)
        backup_row.addWidget(self.combo_backup, 1)
        main_layout.addLayout(backup_row)

        # Cả khối chọn màu nền chỉ hiện khi "Tự động tách nền" đang bật -
        # bọc trong 1 QWidget riêng để có thể setVisible() toàn bộ khối.
        self.frame_bg_row = QWidget()
        bg_row = QHBoxLayout(self.frame_bg_row)
        bg_row.setContentsMargins(0, 0, 0, 0)
        self.bg_mode = SegmentedButtonGroup(["Trắng", "Xanh", "Tùy chỉnh"])
        self.bg_mode.currentTextChanged.connect(self.toggle_bg_mode)
        bg_row.addWidget(self.bg_mode)
        self.frame_hex = QFrame(self)
        hex_layout = QHBoxLayout(self.frame_hex)
        hex_layout.setContentsMargins(0, 0, 0, 0)
        self.hex_input = QLineEdit("2772D0")
        self.hex_input.setFixedWidth(90)
        hex_layout.addWidget(self.hex_input)
        self.frame_hex.setVisible(False)
        bg_row.addWidget(self.frame_hex)
        bg_row.addStretch(1)
        main_layout.addWidget(self.frame_bg_row)
        self.frame_bg_row.setVisible(self.chk_cut.isChecked())
        self.chk_cut.toggled.connect(self.frame_bg_row.setVisible)

        self.btn_adv = QPushButton("⚙ Cài đặt nâng cao ▼")
        self.btn_adv.setStyleSheet("QPushButton { color: #aaaaaa; background: transparent; text-align: left; }")
        self.btn_adv.clicked.connect(self.toggle_advanced)
        main_layout.addWidget(self.btn_adv)

        self.adv_frame = QGroupBox()
        adv_layout = QVBoxLayout(self.adv_frame)

        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("Giao diện:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.setCurrentText(self.current_theme)
        self.theme_combo.currentTextChanged.connect(self.change_theme)
        theme_row.addWidget(self.theme_combo, 1)
        adv_layout.addLayout(theme_row)

        grid = QGridLayout()
        adv_layout.addLayout(grid)
        grid.addWidget(QLabel("Tỉ lệ mặt:"), 0, 0)
        self.ent_dist = QLineEdit("20")
        self.ent_dist.setFixedWidth(45)
        grid.addWidget(self.ent_dist, 0, 1)
        grid.addWidget(QLabel("%"), 0, 2)
        self.sld_dist = QSlider(Qt.Horizontal)
        self.sld_dist.setRange(10, 60)
        self.sld_dist.setValue(20)
        self.sld_dist.valueChanged.connect(lambda value: self.ent_dist.setText(str(int(value))))
        grid.addWidget(self.sld_dist, 0, 3)
        self.ent_dist.editingFinished.connect(self._sync_dist_entry)

        grid.addWidget(QLabel("Độ cao mặt:"), 1, 0)
        self.ent_y = QLineEdit("67")
        self.ent_y.setFixedWidth(45)
        grid.addWidget(self.ent_y, 1, 1)
        grid.addWidget(QLabel("%"), 1, 2)
        self.sld_y = QSlider(Qt.Horizontal)
        self.sld_y.setRange(20, 90)
        self.sld_y.setValue(67)
        self.sld_y.valueChanged.connect(lambda value: self.ent_y.setText(str(int(value))))
        grid.addWidget(self.sld_y, 1, 3)
        self.ent_y.editingFinished.connect(self._sync_y_entry)

        grid.addWidget(QLabel("Độ hiện UI:"), 2, 0)
        self.sld_alpha = QSlider(Qt.Horizontal)
        self.sld_alpha.setRange(20, 100)
        self.sld_alpha.setValue(100)
        self.sld_alpha.valueChanged.connect(self.update_alpha)
        grid.addWidget(self.sld_alpha, 2, 1, 1, 3)

        dpi_row = QHBoxLayout()
        dpi_row.addWidget(QLabel("DPI mục tiêu:"))
        self.dpi_input = QLineEdit("300")
        dpi_row.addWidget(self.dpi_input, 1)
        adv_layout.addLayout(dpi_row)

        save_row = QHBoxLayout()
        save_row.addWidget(QLabel("Ổ lưu:"))
        self.drive_combo = QComboBox()
        self.drive_combo.addItems(get_drives() + ["📁 Chọn thư mục..."])
        self.drive_combo.setCurrentText("D:/")
        self.drive_combo.currentTextChanged.connect(self.on_drive_change)
        save_row.addWidget(self.drive_combo, 1)
        adv_layout.addLayout(save_row)

        self.chk_reopen = QCheckBox("Lưu & Mở lại bản lưu")
        self.chk_reopen.setChecked(True)
        adv_layout.addWidget(self.chk_reopen)

        batch_row = QHBoxLayout()
        self.chk_batch = QCheckBox("Xử lý ảnh hàng loạt")
        self.chk_batch.stateChanged.connect(self.toggle_batch_mode)
        batch_row.addWidget(self.chk_batch)
        self.btn_select_batch_dir = QPushButton("Chọn Thư Mục Ảnh Gốc")
        self.btn_select_batch_dir.setEnabled(False)
        self.btn_select_batch_dir.clicked.connect(self.select_batch_src_dir)
        batch_row.addWidget(self.btn_select_batch_dir)
        adv_layout.addLayout(batch_row)
        self.adv_frame.setVisible(False)
        main_layout.addWidget(self.adv_frame)

        self.btn = QPushButton("▶ BẮT ĐẦU")
        self.btn.setObjectName("runButton")
        self.btn.setMinimumHeight(52)
        self.btn.clicked.connect(self.run_process)
        main_layout.addWidget(self.btn)
        self.status = QLabel("Sẵn sàng")
        self.status.setStyleSheet("color: #aaaaaa;")
        from shortcut_mode import ShortcutMode
        self.shortcut_mode = ShortcutMode(self)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.shortcut_mode.label)
        main_layout.addLayout(status_row)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.title_bar)
        root.addWidget(self.main_container)
        self.main_container.setVisible(False)

    def eventFilter(self, watched, event):
        if watched is self.title_bar:
            if event.type() == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
                self.cycle_display_state()
                return True
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
            if event.type() == QEvent.MouseMove and event.buttons() & Qt.LeftButton:
                self.move(event.globalPosition().toPoint() - self._drag_offset)
                return True
        return super().eventFilter(watched, event)

    def after(self, milliseconds, callback, *args):
        # Worker Python thread không có Qt event loop riêng. Chuyển callback
        # qua signal để callback luôn chạy trong GUI thread.
        if milliseconds <= 0:
            self.ui_signals.call.emit(callback, args)
        else:
            self.ui_signals.delayed_call.emit(milliseconds, callback, args)

    def _dispatch_call(self, callback, args):
        callback(*args)

    def _dispatch_delayed_call(self, milliseconds, callback, args):
        QTimer.singleShot(milliseconds, lambda: callback(*args))

    def set_status(self, text, color="gray"):
        colors = {"gray": "#aaaaaa", "blue": "#3498db", "purple": "#9b59b6", "green": "#2ecc71", "red": "#e74c3c", "orange": "#f39c12"}
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {colors.get(color, color)};")

    def _set_run_button(self, text, color, enabled):
        self.btn.setText(text)
        self.btn.setEnabled(enabled)
        self.btn.setStyleSheet(f"QPushButton#runButton {{ background: {color}; color: white; font-weight: bold; }}")
        self.btn_mini_run.setText(text if enabled else "⏳ ...")
        self.btn_mini_run.setEnabled(enabled)
        self.btn_mini_run.setStyleSheet(f"QPushButton#runButton {{ background: {color}; color: white; font-weight: bold; }}")

    def _move_to_top_right(self, margin_x=150, margin_y=0):
        # Đặt vị trí cửa sổ ở góc trên bên phải màn hình khi khởi động,
        # tính theo availableGeometry để không đè lên taskbar Windows.
        # margin_x lớn hơn margin_y để chừa chỗ cho nút thu nhỏ/đóng
        # của các cửa sổ khác đang mở, tránh che mất khi cửa sổ khác
        # đang ở chế độ toàn màn hình.
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        x = available.right() - self.width() - margin_x
        y = available.top() + margin_y
        self.move(x, y)

    def cycle_display_state(self):
        # Double-click thanh tiêu đề: xoay vòng mini -> lớn -> lớn + nâng cao -> mini
        if self.is_mini:
            self.is_mini = False
            self.main_container.setVisible(True)
            self.adjustSize()
            self.resize(360, self.sizeHint().height())
        elif not self.is_adv_show:
            self.is_adv_show = True
            self.adv_frame.setVisible(True)
            self.btn_adv.setText("⚙ Cài đặt nâng cao ▲")
            self.adjustSize()
            self.resize(360, self.sizeHint().height())
        else:
            self.is_adv_show = False
            self.adv_frame.setVisible(False)
            self.btn_adv.setText("⚙ Cài đặt nâng cao ▼")
            self.is_mini = True
            self.main_container.setVisible(False)
            self.adjustSize()
            self.resize(320, 48)

    def toggle_mini_ui(self):
        self.is_mini = not self.is_mini
        self.main_container.setVisible(not self.is_mini)
        self.adjustSize()
        if self.is_mini:
            self.resize(320, 48)
        else:
            self.resize(360, self.sizeHint().height())

    def toggle_advanced(self):
        self.is_adv_show = not self.is_adv_show
        self.adv_frame.setVisible(self.is_adv_show)
        self.btn_adv.setText("⚙ Cài đặt nâng cao ▲" if self.is_adv_show else "⚙ Cài đặt nâng cao ▼")
        self.adjustSize()

    def reset_button(self):
        self._set_run_button("▶ BẮT ĐẦU", "#d35400", True)

    def update_alpha(self, value):
        self.setWindowOpacity(float(value) / 100.0)

    def change_theme(self, theme_name):
        if theme_name not in THEMES:
            return
        self.current_theme = theme_name
        self.setStyleSheet(build_theme_qss(theme_name))

    def _sync_dist_entry(self):
        try:
            value = int(self.ent_dist.text())
            self.sld_dist.setValue(max(10, min(60, value)))
        except ValueError:
            self.ent_dist.setText(str(self.sld_dist.value()))

    def _sync_y_entry(self):
        try:
            value = int(self.ent_y.text())
            self.sld_y.setValue(max(20, min(90, value)))
        except ValueError:
            self.ent_y.setText(str(self.sld_y.value()))

    def on_drive_change(self, choice):
        if "Chọn thư mục" in choice:
            folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu")
            if folder:
                self.save_dir = folder.replace("\\", "/")
            self.drive_combo.blockSignals(True)
            self.drive_combo.setCurrentText(self.save_dir)
            self.drive_combo.blockSignals(False)
        else:
            self.save_dir = os.path.join(choice, "ANHTHE").replace("\\", "/")

    def on_closing(self):
        cleanup()
        self.close()

    def closeEvent(self, event):
        cleanup()
        event.accept()

    def sync_preset(self, choice):
        # Giữ nguyên khả năng nhập tự do của CTkComboBox gốc.
        # Nếu là preset thì đồng bộ slider; nếu là dạng "rộng x cao"
        # do người dùng nhập, backend try_parse_size() sẽ xử lý theo DPI.
        s = SPEC_DEFAULT.get(choice)
        if not s:
            return
        self.sld_dist.setValue(int(s['dist'] * 100))
        self.sld_y.setValue(int(s['y'] * 100))
        self.ent_dist.setText(str(self.sld_dist.value()))
        self.ent_y.setText(str(self.sld_y.value()))

    def toggle_bg_mode(self, choice):
        self.frame_hex.setVisible(choice == "Tùy chỉnh")

    def toggle_batch_mode(self):
        checked = self.chk_batch.isChecked()
        self.btn_select_batch_dir.setEnabled(checked)
        self.chk_reopen.setEnabled(not checked)
        if checked:
            self.chk_reopen.setChecked(False)
        else:
            self.chk_reopen.setChecked(True)

    def select_batch_src_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục chứa danh sách ảnh gốc cần xử lý")
        if folder:
            self.batch_src_dir = folder
            self.set_status(f"Đã chọn nguồn: ...{folder[-15:]}", "blue")

    def reopen_backup_file(self, choice):
        if choice in ["Chọn ảnh để làm lại...", "(Trống)", ""]:
            return
        target_path = os.path.join(BACKUP_DIR, choice).replace("\\", "/")
        if os.path.exists(target_path):
            self.set_status("Đang nạp lại ảnh gốc...", "blue")
            def open_in_ps():
                pythoncom.CoInitialize()
                try:
                    ps_app = win32com.client.GetActiveObject("Photoshop.Application")
                    ps_app.Open(os.path.abspath(target_path))
                    self.after(0, lambda: self.set_status("Đã nạp xong ảnh gốc!", "green"))
                except Exception as error:
                    self.after(0, lambda e=error: QMessageBox.critical(self, "Lỗi", f"Không thể mở lại ảnh: {e}"))
                finally:
                    pythoncom.CoUninitialize()
            threading.Thread(target=open_in_ps, daemon=True).start()
        else:
            QMessageBox.critical(self, "Lỗi", "Bản sao ảnh gốc tạm thời không còn tồn tại.")

    def update_backup_ui(self, new_filename):
        global backup_list
        if new_filename not in backup_list:
            backup_list.append(new_filename)
            self.combo_backup.addItem(new_filename)
        self.combo_backup.blockSignals(True)
        self.combo_backup.setCurrentText(new_filename)
        self.combo_backup.blockSignals(False)

    def run_process(self):
        try:
            ui_data = {
                "choice": self.combo.currentText(),
                "target_dpi": int(self.dpi_input.text()),
                "sld_y": self.sld_y.value(),
                "sld_dist": self.sld_dist.value(),
                "chk_cut": self.chk_cut.isChecked(),
                "bg_mode": self.bg_mode.currentText(),
                "hex_input": self.hex_input.text(),
                "save_dir": self.save_dir,
                "chk_reopen": self.chk_reopen.isChecked(),
            }
        except ValueError:
            QMessageBox.critical(self, "Lỗi dữ liệu", "Độ phân giải DPI mục tiêu phải là dạng số nguyên.")
            return

        self._set_run_button("⏳ ĐANG XỬ LÝ", "#f1c40f", False)
        if self.chk_batch.isChecked():
            if not self.batch_src_dir or not os.path.exists(self.batch_src_dir):
                QMessageBox.critical(self, "Lỗi thư mục", "Vui lòng chọn thư mục chứa danh sách ảnh gốc.")
                self.reset_button()
                return
            self.set_status("Khởi động chế độ hàng loạt...", "purple")
            threading.Thread(target=self._bg_batch_worker, args=(ui_data,), daemon=True).start()
        else:
            self.set_status("Đang kết nối hệ thống...", "blue")
            threading.Thread(target=self._bg_worker, args=(ui_data,), daemon=True).start()

    # ==========================================
    # ORCHESTRATOR PYTHON–PHOTOSHOP
    # ==========================================
    def _bg_batch_worker(self, ui_data):
        pythoncom.CoInitialize()
        ps_app = None
        try:
            ps_app = _connect_photoshop()
            extensions = (".jpg", ".jpeg", ".png", ".tif", ".tiff")
            all_files = [f for f in os.listdir(self.batch_src_dir) if f.lower().endswith(extensions)]
            total = len(all_files)
            if not total:
                self.after(0, lambda: QMessageBox.warning(self, "Thông báo", "Thư mục trống."))
                return

            choice = ui_data["choice"]
            dpi = ui_data["target_dpi"]
            parsed = try_parse_size(choice, dpi)
            spec = parsed if parsed else SPEC_DEFAULT.get(choice, SPEC_DEFAULT["13x18"])
            bg_map = {"Trắng": 0, "Xanh": 1, "Tùy chỉnh": 2}
            eye_y = 1 - ui_data["sld_y"] / 100
            eye_dist = ui_data["sld_dist"] / 100
            success = 0

            with mp.solutions.face_mesh.FaceMesh(static_image_mode=True, refine_landmarks=True) as face_detector, \
                 mp.solutions.pose.Pose(static_image_mode=True) as pose_detector:
                for index, filename in enumerate(all_files, 1):
                    try:
                        self.after(0, lambda i=index, n=filename: self.set_status(
                            f"Đang xử lý: {i}/{total} ({n})", "purple"))
                        file_path = os.path.join(self.batch_src_dir, filename)
                        with Image.open(file_path) as image:
                            frame = np.array(image.convert("RGB"))
                        face_result = face_detector.process(frame)
                        if not face_result.multi_face_landmarks:
                            continue
                        lm = face_result.multi_face_landmarks[0].landmark
                        lx, ly = lm[468].x, lm[468].y
                        rx, ry = lm[473].x, lm[473].y

                        ps_app.Open(os.path.abspath(file_path))
                        time.sleep(0.5)
                        job = f"batch_{index}_{uuid.uuid4().hex[:8]}"
                        crop_path = DATA_DIR / (job + "_crop.jpg")
                        crop_config = {
                            "dpi": dpi, "spec": {"w": spec["w"], "h": spec["h"]},
                            "eyeDist_pc": eye_dist, "eyeY_pc": eye_y,
                            "autoCut": bool(ui_data["chk_cut"]),
                            "bgType": bg_map[ui_data["bg_mode"]],
                            "hexColor": ui_data["hex_input"],
                            "leftEyeX": lx, "leftEyeY": ly,
                            "rightEyeX": rx, "rightEyeY": ry,
                            "tempPath": crop_path.as_posix(),
                        }
                        body = '''
var doc = app.activeDocument;
doc.resizeImage(undefined, undefined, config.dpi, ResampleMethod.NONE);
app.preferences.rulerUnits = Units.PIXELS;
doc.colorSamplers.removeAll();
doc.colorSamplers.add([config.leftEyeX * doc.width.value, config.leftEyeY * doc.height.value]);
doc.colorSamplers.add([config.rightEyeX * doc.width.value, config.rightEyeY * doc.height.value]);
var result = lenh_A(config);
if (!result) throw new Error("lenh_A không tạo kết quả");
if (config.autoCut === true) lenh_B(result.doc, config);
saveTempCrop(result.doc, config.tempPath);
'''
                        try:
                            run_ps_stage(ps_app, job + "_crop", ["PS-TRANSFORM-CROP.jsx", "PS-BACKGROUND.jsx", "PS-SAVE-TEMP.jsx"], crop_config, body)
                            _wait_file(crop_path)
                            with Image.open(crop_path) as image:
                                crop_frame = np.array(image.convert("RGB"))
                        except Exception as file_error:
                            print(f"Crop file thất bại, chuyển Clipboard: {file_error}")
                            run_ps_clipboard(ps_app, job + "_crop_clipboard")
                            crop_frame = _read_clipboard_frame()
                        pose_result = pose_detector.process(crop_frame)
                        shoulder = {"hasShoulders": False}
                        if pose_result.pose_landmarks:
                            plm = pose_result.pose_landmarks.landmark
                            h, w, _ = crop_frame.shape
                            x11, y11 = plm[11].x * w, plm[11].y * h
                            x12, y12 = plm[12].x * w, plm[12].y * h
                            mean_y = (y11 + y12) / 2
                            shoulder = {
                                "hasShoulders": True, "x11": x11, "y11": y11, "dy11": mean_y - y11,
                                "x12": x12, "y12": y12, "dy12": mean_y - y12,
                            }
                        shoulder.update({"savePath": ui_data["save_dir"], "reopen": False})
                        body2 = '''
if (config.hasShoulders === true) lenh_C(app.activeDocument, config);
saveFile(app.activeDocument, config.reopen);
try { app.activeDocument.close(SaveOptions.DONOTSAVECHANGES); } catch (ignoreClose) {}
'''
                        run_ps_stage(ps_app, job + "_save", ["PS-SHOULDER.jsx", "PS-SAVE-OUTPUT.jsx"], shoulder, body2)
                        success += 1
                    except Exception as error:
                        print(f"Lỗi xử lý {filename}: {error}")
                        try: ps_app.ActiveDocument.Close(2)
                        except Exception: pass
            self.after(0, lambda: self.set_status(f"Xong! Đã xuất {success}/{total} ảnh.", "green"))
            self.after(2000, self.reset_button)
        except Exception as error:
            _show_worker_error(self, "Lỗi batch", error)
        finally:
            pythoncom.CoUninitialize()

    def _bg_worker(self, ui_data):
        pythoncom.CoInitialize()
        ps_app = None
        try:
            ps_app = _connect_photoshop()
            if ps_app.Documents.Count == 0:
                choice, selected, event = [], [], threading.Event()
                def choose_file():
                    if QMessageBox.question(self, "Thông báo", "Chưa có ảnh mở sẵn. Chọn ảnh từ máy tính?", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
                        path, _ = QFileDialog.getOpenFileName(self, "Chọn ảnh", "", "Ảnh (*.jpg *.jpeg *.png *.psd)")
                        if path: selected.append(path)
                    choice.append(bool(selected))
                    event.set()
                self.after(0, choose_file)
                event.wait()
                if not selected:
                    self.after(0, self.reset_button)
                    return
                ps_app.Open(os.path.abspath(selected[0]))
                time.sleep(1.0)

            raw_name = getattr(ps_app.ActiveDocument, "Name", "image.jpg")
            job = "single_" + uuid.uuid4().hex[:12]
            backup_path = DATA_DIR / (job + "_backup.jpg")
            try:
                run_ps_stage(ps_app, job + "_backup", ["PS-BACKUP.jsx"], {"backupPath": backup_path.as_posix()}, "saveBackup(config);")
                _wait_file(backup_path)
                with Image.open(backup_path) as image:
                    frame = np.array(image.convert("RGB"))
            except Exception as backup_error:
                print(f"Backup file thất bại, chuyển Clipboard: {backup_error}")
                run_ps_clipboard(ps_app, job + "_backup_clipboard")
                frame = _read_clipboard_frame()
            self.after(0, lambda: self.update_backup_ui(raw_name))

            with mp.solutions.face_mesh.FaceMesh(static_image_mode=True, refine_landmarks=True) as face_detector:
                face_result = face_detector.process(frame)
            if not face_result.multi_face_landmarks:
                raise ValueError("Không nhận diện được khuôn mặt")
            lm = face_result.multi_face_landmarks[0].landmark
            lx, ly = lm[468].x, lm[468].y
            rx, ry = lm[473].x, lm[473].y

            choice = ui_data["choice"]
            dpi = ui_data["target_dpi"]
            parsed = try_parse_size(choice, dpi)
            spec = parsed if parsed else SPEC_DEFAULT.get(choice, SPEC_DEFAULT["13x18"])
            bg_map = {"Trắng": 0, "Xanh": 1, "Tùy chỉnh": 2}
            crop_path = DATA_DIR / (job + "_crop.jpg")
            crop_config = {
                "dpi": dpi, "spec": {"w": spec["w"], "h": spec["h"]},
                "eyeDist_pc": ui_data["sld_dist"] / 100,
                "eyeY_pc": 1 - ui_data["sld_y"] / 100,
                "autoCut": bool(ui_data["chk_cut"]),
                "bgType": bg_map[ui_data["bg_mode"]], "hexColor": ui_data["hex_input"],
                "leftEyeX": lx, "leftEyeY": ly, "rightEyeX": rx, "rightEyeY": ry,
                "tempPath": crop_path.as_posix(),
            }
            self.after(0, lambda: self.set_status("Đang chạy Photoshop: crop/nền...", "blue"))
            body = '''
var doc = app.activeDocument;
doc.resizeImage(undefined, undefined, config.dpi, ResampleMethod.NONE);
app.preferences.rulerUnits = Units.PIXELS;
doc.colorSamplers.removeAll();
doc.colorSamplers.add([config.leftEyeX * doc.width.value, config.leftEyeY * doc.height.value]);
doc.colorSamplers.add([config.rightEyeX * doc.width.value, config.rightEyeY * doc.height.value]);
var result = lenh_A(config);
if (!result) throw new Error("lenh_A không tạo kết quả");
if (config.autoCut === true) lenh_B(result.doc, config);
saveTempCrop(result.doc, config.tempPath);
'''
            try:
                run_ps_stage(ps_app, job + "_crop", ["PS-TRANSFORM-CROP.jsx", "PS-BACKGROUND.jsx", "PS-SAVE-TEMP.jsx"], crop_config, body)
                _wait_file(crop_path)
                with Image.open(crop_path) as image:
                    crop_frame = np.array(image.convert("RGB"))
            except Exception as crop_error:
                print(f"Crop file thất bại, chuyển Clipboard: {crop_error}")
                run_ps_clipboard(ps_app, job + "_crop_clipboard")
                crop_frame = _read_clipboard_frame()

            self.after(0, lambda: self.set_status("Đang chạy Python: Pose...", "blue"))
            with mp.solutions.pose.Pose(static_image_mode=True) as pose_detector:
                pose_result = pose_detector.process(crop_frame)
            shoulder = {"hasShoulders": False}
            if pose_result.pose_landmarks:
                plm = pose_result.pose_landmarks.landmark
                h, w, _ = crop_frame.shape
                x11, y11 = plm[11].x * w, plm[11].y * h
                x12, y12 = plm[12].x * w, plm[12].y * h
                mean_y = (y11 + y12) / 2
                shoulder = {
                    "hasShoulders": True, "x11": x11, "y11": y11, "dy11": mean_y - y11,
                    "x12": x12, "y12": y12, "dy12": mean_y - y12,
                }
            shoulder.update({"savePath": ui_data["save_dir"], "reopen": bool(ui_data["chk_reopen"])})
            self.after(0, lambda: self.set_status("Đang chạy Photoshop: cân vai/lưu...", "blue"))
            body2 = '''
if (config.hasShoulders === true) lenh_C(app.activeDocument, config);
saveFile(app.activeDocument, config.reopen);
'''
            run_ps_stage(ps_app, job + "_save", ["PS-SHOULDER.jsx", "PS-SAVE-OUTPUT.jsx"], shoulder, body2)
            self.after(0, lambda: self.set_status("Xong: Python–Photoshop pipeline", "green"))
            self.after(0, lambda: self._set_run_button("✅ HOÀN THÀNH", "#2ecc71", True))
            self.after(2000, self.reset_button)
        except Exception as error:
            _show_worker_error(self, "Lỗi xử lý ảnh", error)
        finally:
            pythoncom.CoUninitialize()

if __name__ == "__main__":
    try:
        app = QApplication(sys.argv)
        window = PhotoApp()
        window.show()
        sys.exit(app.exec())
    except Exception as _gui_error:
        _write_startup_error(_gui_error)
        raise
