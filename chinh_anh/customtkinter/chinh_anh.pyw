import ctypes
import sys
import ctypes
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
import customtkinter as ctk
import win32com.client
from tkinter import messagebox, filedialog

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
        app.after(0, lambda msg=message: messagebox.showerror("Lỗi xử lý", msg))
        app.after(0, app.reset_button)
        app.after(0, lambda msg=message: app.status.configure(text=msg[:180], text_color="red"))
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
        messagebox.showerror(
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

class PhotoApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        self.title("PHOTO MASTER")
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 1)
        self.geometry("300x45")
        self.is_mini = True
        self.save_dir = "D:/ANHTHE"
        self.batch_src_dir = "" 

        self.title_bar = ctk.CTkFrame(self, fg_color="#2c3e50", corner_radius=0, height=45)
        self.title_bar.pack(fill="x", side="top")

        self.btn_main_toggle = ctk.CTkButton(self.title_bar, text="≡", width=30, fg_color="transparent",
                               hover_color="#34495e", command=self.toggle_mini_ui)
        self.btn_main_toggle.pack(side="left", padx=5)

        self.btn_mini_run = ctk.CTkButton(self.title_bar, text="▶ BẮT ĐẦU", width=80, height=30,
                                          fg_color="#d35400", font=("Arial", 12, "bold"),
                                          command=self.run_process)
        self.btn_mini_run.pack(side="left", padx=10)

        ctk.CTkButton(self.title_bar, text="✕", width=30, fg_color="transparent",
                       hover_color="#e74c3c", command=self.on_closing).pack(side="right", padx=5)

        self.title_bar.bind("<Button-1>", self.start_move)
        self.title_bar.bind("<B1-Motion>", self.do_move)

        self.main_container = ctk.CTkFrame(self, fg_color="transparent")
        
        frame_preset = ctk.CTkFrame(self.main_container, fg_color="transparent")
        frame_preset.pack(pady=10, fill="x", padx=15)
        ctk.CTkLabel(frame_preset, text="Loại ảnh:", width=95, anchor="w").pack(side="left")

        self.combo = ctk.CTkComboBox(frame_preset, values=list(SPEC_DEFAULT.keys()), command=self.sync_preset, width=150)
        self.combo.set("13x18")
        self.combo.pack(side="left", fill="x", expand=True, padx=(5, 0))

        self.chk_cut = ctk.CTkCheckBox(self.main_container, text="Tự động tách nền")
        self.chk_cut.select()
        self.chk_cut.pack(pady=5)
        
        frame_backup = ctk.CTkFrame(self.main_container, fg_color="transparent")
        frame_backup.pack(pady=5, fill="x", padx=15)
        ctk.CTkLabel(frame_backup, text="Làm lại ảnh gốc:", width=95, anchor="w").pack(side="left")
         
        self.combo_backup = ctk.CTkComboBox(frame_backup, values=["(Trống)"], command=self.reopen_backup_file, width=150)
        self.combo_backup.set("Chọn ảnh để làm lại...")
        self.combo_backup.pack(side="left", fill="x", expand=True, padx=(5, 0))

        frame_bg = ctk.CTkFrame(self.main_container, fg_color="transparent")
        frame_bg.pack(pady=5)
        self.bg_mode = ctk.CTkSegmentedButton(frame_bg, values=["Trắng", "Xanh", "Tùy chỉnh"], command=self.toggle_bg_mode)
        self.bg_mode.set("Trắng")
        self.bg_mode.pack(side="left", padx=5)
         
        self.frame_hex = ctk.CTkFrame(frame_bg, fg_color="transparent")
        self.hex_input = ctk.CTkEntry(self.frame_hex, width=80)
        self.hex_input.insert(0, "2772D0")
        self.hex_input.pack()

        self.is_adv_show = False
        self.btn_adv = ctk.CTkButton(self.main_container, text="⚙ Cài đặt nâng cao ▼", fg_color="transparent",
                                      text_color="gray", hover=False, command=self.toggle_advanced)
        self.btn_adv.pack(pady=5)

        self.adv_frame = ctk.CTkFrame(self.main_container, fg_color="transparent", border_width=1, border_color="#444444")
        container_sliders = ctk.CTkFrame(self.adv_frame, fg_color="transparent")
        container_sliders.pack(pady=10, fill="x", padx=10)
        container_sliders.grid_columnconfigure(3, weight=1)

        self.lbl_dist = ctk.CTkLabel(container_sliders, text="Tỉ lệ mặt:", width=65, anchor="w")
        self.lbl_dist.grid(row=0, column=0, sticky="w", pady=5)
         
        self.ent_dist = ctk.CTkEntry(container_sliders, width=35, height=22)
        self.ent_dist.insert(0, "20")
        self.ent_dist.grid(row=0, column=1, padx=2, pady=5)
        ctk.CTkLabel(container_sliders, text="%").grid(row=0, column=2, padx=(0, 5))

        def on_slider_dist(v):
            self.ent_dist.delete(0, "end")
            self.ent_dist.insert(0, str(int(v)))

        self.sld_dist = ctk.CTkSlider(container_sliders, from_=10, to=60, number_of_steps=50, command=on_slider_dist)
        self.sld_dist.set(20)
        self.sld_dist.grid(row=0, column=3, sticky="ew", pady=5)

        def on_entry_dist(event):
            try:
                val = int(self.ent_dist.get())
                if 10 <= val <= 60: self.sld_dist.set(val)
                else:
                    self.ent_dist.delete(0, "end")
                    self.ent_dist.insert(0, str(int(self.sld_dist.get())))
            except: pass
        self.ent_dist.bind("<Return>", on_entry_dist)
        self.ent_dist.bind("<FocusOut>", on_entry_dist)

        self.lbl_y = ctk.CTkLabel(container_sliders, text="Độ cao mặt:", width=65, anchor="w")
        self.lbl_y.grid(row=1, column=0, sticky="w", pady=5)
         
        self.ent_y = ctk.CTkEntry(container_sliders, width=35, height=22)
        self.ent_y.insert(0, "67")
        self.ent_y.grid(row=1, column=1, padx=2, pady=5)
        ctk.CTkLabel(container_sliders, text="%").grid(row=1, column=2, padx=(0, 5))

        def on_slider_y(v):
            self.ent_y.delete(0, "end")
            self.ent_y.insert(0, str(int(v)))

        self.sld_y = ctk.CTkSlider(container_sliders, from_=20, to=90, number_of_steps=70, command=on_slider_y)
        self.sld_y.set(67)
        self.sld_y.grid(row=1, column=3, sticky="ew", pady=5)

        def on_entry_y(event):
            try:
                val = int(self.ent_y.get())
                if 20 <= val <= 90: self.sld_y.set(val)
                else:
                    self.ent_y.delete(0, "end")
                    self.ent_y.insert(0, str(int(self.sld_y.get())))
            except: pass
        self.ent_y.bind("<Return>", on_entry_y)
        self.ent_y.bind("<FocusOut>", on_entry_y)

        self.lbl_alpha = ctk.CTkLabel(container_sliders, text="Độ hiện UI:", width=65, anchor="w")
        self.lbl_alpha.grid(row=2, column=0, sticky="w", pady=5)
        self.sld_alpha = ctk.CTkSlider(container_sliders, from_=20, to=100, command=self.update_alpha)
        self.sld_alpha.set(100)
        self.sld_alpha.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(5, 0), pady=5)

        f_dpi = ctk.CTkFrame(self.adv_frame, fg_color="transparent")
        f_dpi.pack(pady=5, fill="x", padx=10)
        ctk.CTkLabel(f_dpi, text="DPI mục tiêu:", width=95, anchor="w").pack(side="left")
        self.dpi_input = ctk.CTkEntry(f_dpi)
        self.dpi_input.insert(0, "300")
        self.dpi_input.pack(side="left", fill="x", expand=True)

        f_save = ctk.CTkFrame(self.adv_frame, fg_color="transparent")
        f_save.pack(pady=5, fill="x", padx=10)
        ctk.CTkLabel(f_save, text="Ổ lưu:", width=95, anchor="w").pack(side="left")
        
        drives_list = get_drives()
        drives_list.append("📁 Chọn thư mục...")
        self.drive_combo = ctk.CTkComboBox(f_save, values=drives_list, command=self.on_drive_change, width=120)
        self.drive_combo.set("D:/")
        self.drive_combo.pack(side="left", fill="x", expand=True)

        self.chk_reopen = ctk.CTkCheckBox(self.adv_frame, text="Lưu & Mở lại bản lưu")
        self.chk_reopen.select()
        self.chk_reopen.pack(pady=5)

        self.f_batch = ctk.CTkFrame(self.adv_frame, fg_color="transparent")
        self.f_batch.pack(pady=5, fill="x", padx=10)
        
        self.chk_batch = ctk.CTkCheckBox(self.f_batch, text="Xử lý ảnh hàng loạt", command=self.toggle_batch_mode)
        self.chk_batch.pack(side="left", anchor="w")
         
        self.btn_select_batch_dir = ctk.CTkButton(self.f_batch, text="Chọn Thư Mục Ảnh Gốc", width=120, height=24,
                                                   fg_color="#34495e", state="disabled", command=self.select_batch_src_dir)
        self.btn_select_batch_dir.pack(side="right", padx=(5, 0))

        self.btn = ctk.CTkButton(self.main_container, text="▶ BẮT ĐẦU",
                                 command=self.run_process, height=55, fg_color="#d35400", font=("Arial", 16, "bold"))
        self.btn.pack(pady=10)
        self.status = ctk.CTkLabel(self.main_container, text="Sẵn sàng", text_color="gray")
        self.status.pack(pady=5)

    def toggle_mini_ui(self):
        if self.is_mini:
            self.main_container.pack(fill="both", expand=True)
            self.update_idletasks()
            h = self.main_container.winfo_reqheight() + 55
            self.geometry(f"300x{h}")
            self.is_mini = False
        else:
            self.main_container.pack_forget()
            self.geometry("300x45")
            self.is_mini = True

    def toggle_advanced(self):
        if not self.is_adv_show:
            self.adv_frame.pack(after=self.btn_adv, fill="x", padx=15, pady=5)
            self.btn_adv.configure(text="⚙ Cài đặt nâng cao ▲")
            self.is_adv_show = True
        else:
            self.adv_frame.pack_forget()
            self.btn_adv.configure(text="⚙ Cài đặt nâng cao ▼")
            self.is_adv_show = False
        
        self.update_idletasks()
        h = self.main_container.winfo_reqheight() + 55
        self.geometry(f"300x{h}")

    def reset_button(self):
        self.btn.configure(text="▶ BẮT ĐẦU", fg_color="#d35400", state="normal")
        self.btn_mini_run.configure(text="▶ BẮT ĐẦU", fg_color="#d35400", state="normal")

    def start_move(self, event):
        self.x = event.x
        self.y = event.y

    def do_move(self, event):
        deltax = event.x - self.x
        deltay = event.y - self.y
        self.geometry(f"+{self.winfo_x() + deltax}+{self.winfo_y() + deltay}")

    def update_alpha(self, value):
        self.attributes("-alpha", float(value) / 100)

    def on_drive_change(self, choice):
        if "Chọn thư mục" in choice:
            folder = filedialog.askdirectory()
            if folder: 
                self.save_dir = folder.replace("\\", "/")
            self.drive_combo.set(self.save_dir)
        else: 
            self.save_dir = os.path.join(choice, "ANHTHE").replace("\\", "/")

    def on_closing(self):
        cleanup()
        self.destroy()

    def sync_preset(self, choice):
        s = SPEC_DEFAULT[choice]
        dist_val = int(s['dist'] * 100)
        y_val = int(s['y'] * 100)
        
        self.sld_dist.set(dist_val)
        self.ent_dist.delete(0, "end")
        self.ent_dist.insert(0, str(dist_val))
        
        self.sld_y.set(y_val)
        self.ent_y.delete(0, "end")
        self.ent_y.insert(0, str(y_val))

    def toggle_bg_mode(self, choice):
        if choice == "Tùy chỉnh": self.frame_hex.pack(side="left", padx=5)
        else: self.frame_hex.pack_forget()

    def toggle_batch_mode(self):
        if self.chk_batch.get():
            self.btn_select_batch_dir.configure(state="normal", fg_color="#2980b9")
            self.chk_reopen.deselect()  
            self.chk_reopen.configure(state="disabled")
        else:
            self.btn_select_batch_dir.configure(state="disabled", fg_color="#34495e")
            self.chk_reopen.configure(state="normal")
            self.chk_reopen.select()

    def select_batch_src_dir(self):
        folder = filedialog.askdirectory(title="Chọn thư mục chứa danh sách ảnh gốc cần xử lý")
        if folder:
            self.batch_src_dir = folder
            self.status.configure(text=f"Đã chọn nguồn: ...{folder[-15:]}", text_color="blue")

    def reopen_backup_file(self, choice):
        if choice in ["Chọn ảnh để làm lại...", "(Trống)"]:
            return
        target_path = os.path.join(BACKUP_DIR, choice).replace("\\", "/")
    
        if os.path.exists(target_path):
            self.status.configure(text="Đang nạp lại ảnh gốc...", text_color="blue")
            def open_in_ps():
                pythoncom.CoInitialize()
                try:
                    ps_app = win32com.client.GetActiveObject("Photoshop.Application")
                    ps_app.Open(os.path.abspath(target_path))
                    self.after(0, lambda: self.status.configure(text="Đã nạp xong ảnh gốc!", text_color="green"))
                except Exception as e:
                    self.after(0, lambda: messagebox.showerror("Lỗi", f"Không thể mở lại ảnh: {e}"))
                finally:
                    pythoncom.CoUninitialize()
            threading.Thread(target=open_in_ps, daemon=True).start()
        else:
            messagebox.showerror("Lỗi", "Bản sao ảnh gốc tạm thời không còn tồn tại.")

    def update_backup_ui(self, new_filename):
        global backup_list
        if new_filename not in backup_list:
            backup_list.append(new_filename)
            self.combo_backup.configure(values=backup_list)
        self.combo_backup.set(new_filename)

    def run_process(self):
        try:
            ui_data = {
                "choice": self.combo.get(),
                "target_dpi": int(self.dpi_input.get()),
                "sld_y": self.sld_y.get(),
                "sld_dist": self.sld_dist.get(),
                "chk_cut": self.chk_cut.get(),
                "bg_mode": self.bg_mode.get(),
                "hex_input": self.hex_input.get(),
                "save_dir": self.save_dir,
                "chk_reopen": self.chk_reopen.get()
            }
        except ValueError:
            messagebox.showerror("Lỗi dữ liệu", "Độ phân giải DPI mục tiêu phải là dạng số nguyên.")
            return

        self.btn.configure(text="⏳ ĐANG XỬ LÝ", fg_color="#f1c40f", state="disabled")
        self.btn_mini_run.configure(text="⏳ ...", fg_color="#f1c40f", state="disabled")
        
        if self.chk_batch.get():
            if not self.batch_src_dir or not os.path.exists(self.batch_src_dir):
                messagebox.showerror("Lỗi thư mục", "Vui lòng chọn thư mục chứa danh sách ảnh gốc.")
                self.reset_button()
                return
            self.status.configure(text="Khởi động chế độ hàng loạt...", text_color="purple")
            threading.Thread(target=self._bg_batch_worker, args=(ui_data,), daemon=True).start()
        else:
            self.status.configure(text="Đang kết nối hệ thống...", text_color="blue")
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
                self.after(0, lambda: messagebox.showwarning("Thông báo", "Thư mục trống."))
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
                        self.after(0, lambda i=index, n=filename: self.status.configure(
                            text=f"Đang xử lý: {i}/{total} ({n})", text_color="purple"))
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
            self.after(0, lambda: self.status.configure(text=f"Xong! Đã xuất {success}/{total} ảnh.", text_color="green"))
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
                    if messagebox.askyesno("Thông báo", "Chưa có ảnh mở sẵn. Chọn ảnh từ máy tính?"):
                        path = filedialog.askopenfilename(filetypes=[("Ảnh", "*.jpg *.jpeg *.png *.psd")])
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
            self.after(0, lambda: self.status.configure(text="Đang chạy Photoshop: crop/nền...", text_color="blue"))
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

            self.after(0, lambda: self.status.configure(text="Đang chạy Python: Pose...", text_color="blue"))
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
            self.after(0, lambda: self.status.configure(text="Đang chạy Photoshop: cân vai/lưu...", text_color="blue"))
            body2 = '''
if (config.hasShoulders === true) lenh_C(app.activeDocument, config);
saveFile(app.activeDocument, config.reopen);
'''
            run_ps_stage(ps_app, job + "_save", ["PS-SHOULDER.jsx", "PS-SAVE-OUTPUT.jsx"], shoulder, body2)
            self.after(0, lambda: self.status.configure(text="Xong: Python–Photoshop pipeline", text_color="green"))
            self.after(0, lambda: self.btn.configure(text="✅ HOÀN THÀNH", fg_color="#2ecc71"))
            self.after(2000, self.reset_button)
        except Exception as error:
            _show_worker_error(self, "Lỗi xử lý ảnh", error)
        finally:
            pythoncom.CoUninitialize()

if __name__ == "__main__":
    try:
        PhotoApp().mainloop()
    except Exception as _gui_error:
        _write_startup_error(_gui_error)
        raise