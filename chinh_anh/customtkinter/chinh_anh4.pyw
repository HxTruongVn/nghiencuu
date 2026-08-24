import ctypes
import sys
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

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

if not is_admin():
    args = " ".join([f'"{arg}"' for arg in sys.argv])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, args, None, 1)
    sys.exit()

# Bổ sung các file kịch bản chạy 2 bước vào danh sách dọn dẹp
TEMP_FILES = ["worker_step1.jsx", "worker_step2.jsx", "batch_step1.jsx", "batch_step2.jsx", "backup_save.jsx", "cap.jsx"] 
BACKUP_DIR = os.path.abspath("Goc_Backup")
backup_list = []

def get_drives():
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if bitmask & (1 << i):
            drives.append(chr(65 + i) + ":/")
    return drives

def cleanup():
    for file in TEMP_FILES:
        try:
            if os.path.exists(file):
                os.remove(file)
                print(f"Đã dọn dẹp: {file}")
        except Exception as e:
            pass
            
    if os.path.exists(BACKUP_DIR):
        try:
            for filename in os.listdir(BACKUP_DIR):
                file_path = os.path.join(BACKUP_DIR, filename)
                if os.path.isfile(file_path):
                    os.remove(file_path)
            os.rmdir(BACKUP_DIR)
            print("Đã dọn dẹp sạch sẽ thư mục Goc_Backup.")
        except Exception as e:
            pass

atexit.register(cleanup)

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
    # LUỒNG XỬ LÝ HÀNG LOẠT (BATCH WORKER)
    # ==========================================
    def _bg_batch_worker(self, ui_data):
        pythoncom.CoInitialize()
        try:
            try:
                ps_app = win32com.client.GetActiveObject("Photoshop.Application")
            except:
                try:
                    ps_app = win32com.client.Dispatch("Photoshop.Application")
                except Exception as e:
                    self.after(0, lambda: messagebox.showerror("Lỗi kết nối", f"Không thể bật Photoshop: {e}"))
                    self.after(0, self.reset_button)
                    return

            extensions = (".jpg", ".jpeg", ".png", ".tif", ".tiff")
            all_files = [f for f in os.listdir(self.batch_src_dir) if f.lower().endswith(extensions)]
            total_files = len(all_files)

            if total_files == 0:
                self.after(0, lambda: messagebox.showwarning("Thông báo", "Thư mục trống."))
                self.after(0, self.reset_button)
                return

            choice = ui_data["choice"]
            target_dpi = ui_data["target_dpi"]
            parsed = try_parse_size(choice, target_dpi)
            s = parsed if parsed else SPEC_DEFAULT.get(choice, SPEC_DEFAULT["13x18"])

            eyeY_pc = 1 - (ui_data["sld_y"] / 100)
            eyeDist_pc = ui_data["sld_dist"] / 100
            js_auto_cut = "true" if ui_data["chk_cut"] else "false"
            bg_map = {"Trắng": 0, "Xanh": 1, "Tùy chỉnh": 2}

            success_count = 0
            temp_crop_path = os.path.join(BACKUP_DIR, "temp_cropped_batch.jpg").replace("\\", "/")

            mp_face_mesh = mp.solutions.face_mesh.FaceMesh(static_image_mode=True, refine_landmarks=True)
            mp_pose = mp.solutions.pose.Pose(static_image_mode=True)

            for idx, filename in enumerate(all_files):
                file_path = os.path.join(self.batch_src_dir, filename)
                self.after(0, lambda i=idx+1: self.status.configure(text=f"Đang xử lý: {i}/{total_files} ({filename})", text_color="purple"))

                try:
                    with Image.open(file_path) as pil_img:
                        frame = np.array(pil_img.convert('RGB'))
                    
                    res_face = mp_face_mesh.process(frame)

                    if not res_face.multi_face_landmarks:
                        print(f"Bỏ qua {filename}: Không tìm thấy mặt.")
                        continue

                    land_face = res_face.multi_face_landmarks[0].landmark
                    lx, ly, rx, ry = land_face[468].x, land_face[468].y, land_face[473].x, land_face[473].y

                    ps_app.Open(os.path.abspath(file_path))
                    time.sleep(0.5)

                    # --- BƯỚC 1: CẮT, ĐỔI NỀN VÀ XUẤT FILE TẠM ---
                    config_js_step1 = f"""
var config = {{ dpi: {target_dpi}, spec: {{ w: {s['w']}, h: {s['h']} }}, eyeDist_pc: {eyeDist_pc}, eyeY_pc: {eyeY_pc}, autoCut: {js_auto_cut}, bgType: {bg_map[ui_data["bg_mode"]]}, hexColor: "{ui_data["hex_input"]}" }};
"""
                    main_js_step1 = f"""
(function main() {{
    var doc = app.activeDocument;
    doc.resizeImage(undefined, undefined, config.dpi, ResampleMethod.NONE);
    app.preferences.rulerUnits = Units.PIXELS;
    doc.colorSamplers.removeAll();
    doc.colorSamplers.add([{lx} * doc.width.value, {ly} * doc.height.value]);
    doc.colorSamplers.add([{rx} * doc.width.value, {ry} * doc.height.value]);
    var resA = lenh_A(config);
    if (!resA) return;
    if (config.autoCut === true) {{ lenh_B(resA.doc, config); }}
    saveTempCrop(resA.doc, "{temp_crop_path}");
}})();
"""
                    worker_functions = JSX_CMD_A + "\n" + JSX_CMD_B + "\n" + JSX_CMD_TEMP_SAVE
                    with open("batch_step1.jsx", "w", encoding="utf-8-sig") as f:
                        f.write("#target photoshop\n" + config_js_step1 + main_js_step1 + worker_functions)

                    ps_app.DoJavaScriptFile(os.path.abspath("batch_step1.jsx"))

                    # --- BƯỚC 2: ĐỌC FILE TẠM ĐÃ CẮT VÀ NẮN VAI ---
                    with Image.open(temp_crop_path) as temp_img:
                        frame_cropped = np.array(temp_img.convert('RGB'))

                    res_pose = mp_pose.process(frame_cropped)
                    
                    if res_pose.pose_landmarks:
                        land_pose = res_pose.pose_landmarks.landmark
                        c_h, c_w, _ = frame_cropped.shape
                        x11, y11 = land_pose[11].x * c_w, land_pose[11].y * c_h
                        x12, y12 = land_pose[12].x * c_w, land_pose[12].y * c_h
                        
                        y_mean = (y11 + y12) / 2
                        dy11, dy12 = y_mean - y11, y_mean - y12
                        
                        config_js_step2 = f"""
var config = {{ savePath: "{ui_data["save_dir"]}", reopen: false, x11: {x11}, y11: {y11}, dy11: {dy11}, x12: {x12}, y12: {y12}, dy12: {dy12} }};
"""
                        main_js_step2 = f"""
(function main() {{
    lenh_C(app.activeDocument, config);
    saveFile(app.activeDocument, config.reopen);
    app.activeDocument.close(SaveOptions.DONOTSAVECHANGES); 
}})();
"""
                        with open("batch_step2.jsx", "w", encoding="utf-8-sig") as f:
                            f.write("#target photoshop\n" + config_js_step2 + main_js_step2 + JSX_CMD_C + "\n" + JSX_CMD_SAVE)
                        
                        ps_app.DoJavaScriptFile(os.path.abspath("batch_step2.jsx"))
                    else:
                        # Nếu không thấy vai, chỉ lưu
                        ps_app.DoJavaScriptFile(os.path.abspath("batch_step2.jsx")) # Vẫn dùng step 2 nhưng nó sẽ rỗng phần C
                    
                    success_count += 1

                except Exception as ex:
                    print(f"Lỗi xử lý {filename}: {ex}")
                    try: ps_app.ActiveDocument.Close(2)
                    except: pass

            mp_face_mesh.close()
            mp_pose.close()
            self.after(0, lambda: self.status.configure(text=f"Xong! Đã xuất {success_count}/{total_files} ảnh.", text_color="green"))
            self.after(0, lambda: self.btn.configure(text="✅ HOÀN THÀNH", fg_color="#2ecc71"))
            self.after(2000, self.reset_button)

        finally:
            pythoncom.CoUninitialize()

    # ==========================================
    # LUỒNG XỬ LÝ ĐƠN LẺ (WORKER)
    # ==========================================
    def _bg_worker(self, ui_data):
        pythoncom.CoInitialize()
        try:
            try:
                ps_app = win32com.client.GetActiveObject("Photoshop.Application")
            except:
                try:
                    ps_app = win32com.client.Dispatch("Photoshop.Application")
                except Exception as e:
                    self.after(0, lambda: messagebox.showerror("Lỗi kết nối", f"Không thể kết nối PS: {e}"))
                    self.after(0, self.reset_button)
                    return
                  
            try:
                if ps_app.Documents.Count == 0:
                    user_choice, file_to_open, ui_event = [], [], threading.Event()
                    def ask_and_select_file():
                        if messagebox.askyesno("Thông báo", "Chưa có ảnh mở sẵn. Chọn ảnh từ máy tính?"):
                            user_choice.append(True)
                            fpath = filedialog.askopenfilename(title="Chọn ảnh", filetypes=[("Ảnh", "*.jpg *.jpeg *.png *.psd")])
                            if fpath: file_to_open.append(fpath)
                        else: user_choice.append(False)
                        ui_event.set()
                    self.after(0, ask_and_select_file)
                    ui_event.wait() 

                    if user_choice and user_choice[0] and file_to_open:
                        ps_app.Open(os.path.abspath(file_to_open[0]))
                        time.sleep(1.5) 
                    else:
                        self.after(0, self.reset_button)
                        self.after(0, lambda: self.status.configure(text="Đã hủy tác vụ.", text_color="gray"))
                        return
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("Lỗi", f"Lỗi kiểm tra tài liệu: {e}"))
                self.after(0, self.reset_button)
                return

            self.after(0, lambda: self.status.configure(text="Đang sao lưu và đồng bộ mặt...", text_color="blue"))

            if not os.path.exists(BACKUP_DIR): 
                os.makedirs(BACKUP_DIR)
            try: raw_name = ps_app.ActiveDocument.Name
            except: raw_name = f"Anh_{int(time.time())}.jpg"
            
            backup_file_path = os.path.join(BACKUP_DIR, raw_name).replace("\\", "/")
            
            with open("backup_save.jsx", "w", encoding="utf-8") as f_bk:
                f_bk.write(f'var doc = app.activeDocument;\n'
                           f'var bkFile = new File("{backup_file_path}"); var opt = new JPEGSaveOptions(); opt.quality = 12;\n'
                           f'doc.saveAs(bkFile, opt, true, Extension.LOWERCASE);')
            try:
                ps_app.DoJavaScriptFile(os.path.abspath("backup_save.jsx"))
                if os.path.exists("backup_save.jsx"): os.remove("backup_save.jsx")
                self.after(0, lambda: self.update_backup_ui(raw_name))
            except Exception as e: print(f"Lỗi tạo bản sao lưu: {e}")

            frame = None
            if os.path.exists(backup_file_path):
                try:
                    with Image.open(backup_file_path) as pil_img:
                        frame = np.array(pil_img.convert('RGB'))
                except Exception as ex: pass

            if frame is None:
                self.status.configure(text="Lỗi file! Kích hoạt Clipboard...", text_color="orange")
                if ctypes.windll.user32.OpenClipboard(None):
                    ctypes.windll.user32.EmptyClipboard()
                    ctypes.windll.user32.CloseClipboard()
                with open("cap.jsx", "w", encoding="utf-8") as f:
                    f.write("var d=app.activeDocument; var t=d.duplicate(); t.flatten(); t.resizeImage(UnitValue(1000,'px')); t.selection.selectAll(); t.selection.copy(); t.close(SaveOptions.DONOTSAVECHANGES);")
                try: ps_app.DoJavaScriptFile(os.path.abspath("cap.jsx"))
                except: pass
                img_grab = None
                for _ in range(15): 
                    img_grab = ImageGrab.grabclipboard()
                    if img_grab: break
                    time.sleep(0.05)
                if img_grab: frame = np.array(img_grab.convert('RGB'))
                else:
                    self.after(0, lambda: self.status.configure(text="Đệm trống hoàn toàn!", text_color="red"))
                    self.after(2000, self.reset_button)
                    return

            with mp.solutions.face_mesh.FaceMesh(static_image_mode=True, refine_landmarks=True) as det_face:
                res_face = det_face.process(frame)
                if not res_face.multi_face_landmarks:
                    self.after(0, lambda: self.status.configure(text="Không nhận diện được mặt!", text_color="red"))
                    self.after(2000, self.reset_button)
                    return
                land_face = res_face.multi_face_landmarks[0].landmark
                lx, ly, rx, ry = land_face[468].x, land_face[468].y, land_face[473].x, land_face[473].y

            choice = ui_data["choice"]
            target_dpi = ui_data["target_dpi"]
            parsed = try_parse_size(choice, target_dpi)
            s = parsed if parsed else SPEC_DEFAULT.get(choice, SPEC_DEFAULT["13x18"])

            eyeY_pc = 1 - (ui_data["sld_y"] / 100)
            eyeDist_pc = ui_data["sld_dist"] / 100
            js_auto_cut = "true" if ui_data["chk_cut"] else "false"
            bg_map = {"Trắng": 0, "Xanh": 1, "Tùy chỉnh": 2}
            
            temp_crop_path = os.path.join(BACKUP_DIR, "temp_cropped.jpg").replace("\\", "/")

            # --- GIAI ĐOẠN 1: GỬI LỆNH CẮT VÀ XUẤT FILE TẠM ---
            self.status.configure(text="Đang cắt ảnh và đổi nền (Bước 1/2)...", text_color="blue")
            config_js_step1 = f"""
var config = {{ dpi: {target_dpi}, spec: {{ w: {s['w']}, h: {s['h']} }}, eyeDist_pc: {eyeDist_pc}, eyeY_pc: {eyeY_pc}, autoCut: {js_auto_cut}, bgType: {bg_map[ui_data["bg_mode"]]}, hexColor: "{ui_data["hex_input"]}" }};
"""
            main_js_step1 = f"""
(function main() {{ 
    var doc = app.activeDocument; 
    doc.resizeImage(undefined, undefined, config.dpi, ResampleMethod.NONE); 
    app.preferences.rulerUnits = Units.PIXELS; 
    doc.colorSamplers.removeAll(); 
    doc.colorSamplers.add([{lx} * doc.width.value, {ly} * doc.height.value]); 
    doc.colorSamplers.add([{rx} * doc.width.value, {ry} * doc.height.value]); 
  
    var resA = lenh_A(config); 
    if (!resA) return; 
    if (config.autoCut === true) {{ lenh_B(resA.doc, config); }} 
    saveTempCrop(resA.doc, "{temp_crop_path}"); 
}})();
"""
            with open("worker_step1.jsx", "w", encoding="utf-8-sig") as f: 
                f.write("#target photoshop\n" + config_js_step1 + main_js_step1 + JSX_CMD_A + "\n" + JSX_CMD_B + "\n" + JSX_CMD_TEMP_SAVE)
            
            try:
                ps_app.DoJavaScriptFile(os.path.abspath("worker_step1.jsx"))
            except Exception as e:
                self.after(0, lambda: self.status.configure(text=f"Lỗi cắt ảnh: {e}", text_color="red"))
                self.after(2000, self.reset_button)
                return

            # --- GIAI ĐOẠN 2: ĐỌC LẠI FILE TẠM VÀ NẮN VAI ---
            self.status.configure(text="Đang nội suy tư thế vai (Bước 2/2)...", text_color="blue")
            with mp.solutions.pose.Pose(static_image_mode=True) as det_pose:
                with Image.open(temp_crop_path) as temp_img:
                    frame_cropped = np.array(temp_img.convert('RGB'))
                
                res_pose = det_pose.process(frame_cropped)
                
                if res_pose.pose_landmarks:
                    land_pose = res_pose.pose_landmarks.landmark
                    c_h, c_w, _ = frame_cropped.shape
                    
                    # Tọa độ pixel TRỰC TIẾP trên khung hình cuối cùng (chuẩn 100%)
                    x11, y11 = land_pose[11].x * c_w, land_pose[11].y * c_h
                    x12, y12 = land_pose[12].x * c_w, land_pose[12].y * c_h
                    
                    y_mean = (y11 + y12) / 2
                    dy11, dy12 = y_mean - y11, y_mean - y12
                    
                    config_js_step2 = f"""
var config = {{ savePath: "{ui_data["save_dir"]}", reopen: {str(ui_data["chk_reopen"]).lower()}, x11: {x11}, y11: {y11}, dy11: {dy11}, x12: {x12}, y12: {y12}, dy12: {dy12} }};
"""
                    main_js_step2 = f"""
(function main() {{ 
    lenh_C(app.activeDocument, config); 
    saveFile(app.activeDocument, config.reopen); 
}})();
"""
                    with open("worker_step2.jsx", "w", encoding="utf-8-sig") as f: 
                        f.write("#target photoshop\n" + config_js_step2 + main_js_step2 + JSX_CMD_C + "\n" + JSX_CMD_SAVE)
                    
                    try:
                        ps_app.DoJavaScriptFile(os.path.abspath("worker_step2.jsx"))
                        self.after(0, lambda: self.status.configure(text="Xong: Xoay - Cắt - Nền - Cân Vai!", text_color="green"))
                        self.after(0, lambda: self.btn.configure(text="✅ HOÀN THÀNH", fg_color="#2ecc71"))
                    except Exception as e:
                        pass
                else:
                    self.after(0, lambda: self.status.configure(text="Không tìm thấy vai để cân!", text_color="orange"))

            self.after(2000, self.reset_button)
        finally:
            pythoncom.CoUninitialize()

if __name__ == "__main__": 
    PhotoApp().mainloop()