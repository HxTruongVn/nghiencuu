#target photoshop

// =========================================================
// CAF RUNTIME CONFIGURATION
// =========================================================
var CAF_DEFAULT_CONFIG = {
    returnOriginalOrientation: false,
    writeRotationCsv: false,
    rotationCsv: null
};

function csvQuote(value) {
    return '"' + String(value).replace(/"/g, '""') + '"';
}

function appendRotationCsv(csvFile, filePath, rotation) {
    if (!csvFile || rotation === 0) return;
    var isNew = !csvFile.exists;
    csvFile.encoding = "UTF-8";
    if (!csvFile.open("a")) return;
    if (isNew) csvFile.writeln("file,rotation");
    csvFile.writeln(csvQuote(filePath) + "," + rotation);
    csvFile.close();
}

function sourceOrientation(doc) {
    var w = doc.width.as("px");
    var h = doc.height.as("px");
    if (w > h) return "LANDSCAPE";
    if (h > w) return "PORTRAIT";
    return "SQUARE";
}

var CAF_Lib = {
    // --- CÔNG CỤ QUÉT VIỀN 10% (DÙNG CHUNG) ---
    detectBorder: function(doc) {
        var w = doc.width.as("px"), h = doc.height.as("px");
        var limit = Math.min(w, h) * 0.1; // Chỉ quét 10% biên ngoài
        var ref = doc.colorSamplers.add([new UnitValue(0.5, "px"), new UnitValue(0.5, "px")]);
        var bgColor = ref.color; ref.remove();
        var b = 0;
        for (var i = 0; i < limit; i++) {
            var points = [[i,i], [w/2,i], [w-1-i,i], [i,h/2], [w-1-i,h/2], [i,h-1-i], [w/2,h-1-i], [w-1-i,h-1-i]];
            var isB = true;
            for (var p=0; p<points.length; p++) {
                var s = doc.colorSamplers.add([new UnitValue(points[p][0]+0.5, "px"), new UnitValue(points[p][1]+0.5, "px")]);
                if (Math.abs(s.color.rgb.red-bgColor.rgb.red)>10) isB = false;
                s.remove(); if (!isB) break;
            }
            if (!isB) { b = i; break; }
        }
        return b;
    },

    // --- CÔNG CỤ TẨY VIỀN TRƯỚC KHI CAF ---
    cleanOldBorder: function(doc, b) {
        if (b <= 0) return;
        var cz = b + 3; // Lấn 3px xóa cho sạch
        var w = doc.width.as("px"), h = doc.height.as("px");
        doc.selection.select([[cz,cz], [w-cz,cz], [w-cz,h-cz], [cz,h-cz]]);
        doc.selection.invert();
        var d = new ActionDescriptor();
        d.putEnumerated(charIDToTypeID("Usng"), charIDToTypeID("FlCn"), stringIDToTypeID("contentAware"));
        executeAction(charIDToTypeID("Fl  "), d, DialogModes.NO);
        doc.selection.deselect();
    },

    // ==========================================
    // CHẾ ĐỘ 1: SQUARE (HÌNH VUÔNG)
    // ==========================================
    makeSquare: function(doc) {
        var b = this.detectBorder(doc); 
        this.cleanOldBorder(doc, b);
        
        var side = Math.max(doc.width.as("px"), doc.height.as("px"));
        this._runCAF(doc, side, side); // Nới thành vuông
        
        if (b > 0) this._drawStroke(doc, b); // Trả lại viền
    },

    // ==========================================
    // CHẾ ĐỘ 2: FIT TARGET (KHỚP KÍCH THƯỚC)
    // ==========================================
    fitTarget: function(doc, tw, th) {
        var b = this.detectBorder(doc);
        this.cleanOldBorder(doc, b);
        
        this._runCAF(doc, tw, th); // Nới theo cm nhập vào
        
        if (b > 0) this._drawStroke(doc, b);
    },

    // ==========================================
    // CHẾ ĐỘ 3: HYBRID / FIT LONG -> FIT SHORT
    //
    // ratio = 0%  : Fit Long
    // ratio = 100%: Fit Short
    //
    // Với target vuông, Fit Long/Short vẫn có ý nghĩa:
    // - Fit Long  : cạnh dài của ảnh -> cạnh vuông, giữ toàn bộ nội dung,
    //               phần thiếu được CAF bù.
    // - Fit Short : cạnh ngắn của ảnh -> cạnh vuông, phần vượt bị crop,
    //               CAF không chạy.
    //
    // Không dùng 50% cố định. ratio là tham số liên tục 0..1.
    // ==========================================
    // =========================================================
    // 3-LAYER PRESERVATION
    //
    // TOP    : bản sao nguyên trạng, không xử lý
    // MIDDLE : bản sao làm việc, chỉ lớp này chạy chu trình CAF
    // BOTTOM : bản gốc, khóa lại, không xử lý
    //
    // Lý do có 3 lớp:
    // Photoshop có thể tác động/điều chỉnh tới lớp dưới cùng nếu
    // nó không được tách riêng và khóa. Vì vậy lớp BOTTOM là bản
    // gốc bất biến để bảo toàn tuyệt đối.
    // =========================================================
    _setWorkingResolution: function(doc, dpi) {
        if (!(dpi > 0)) throw new Error("DPI phải lớn hơn 0.");

        // Chỉ đổi resolution, không resample pixel.
        // Đây là bước đầu chu trình, trước khi nhân bản layer.
        doc.resizeImage(
            undefined,
            undefined,
            dpi,
            ResampleMethod.NONE
        );
    },

    // ---------------------------------------------------------
    // Xác định orientation của hình học.
    // TARGET là chuẩn cố định; chỉ GỐC được kiểm tra để quyết định xoay.
    // ---------------------------------------------------------
    _orientation: function(w, h) {
        if (Math.abs(w - h) <= 1) return "SQUARE";
        if (w > h) return "LANDSCAPE";
        return "PORTRAIT";
    },

    _rotateSourceToTarget: function(doc, targetW, targetH) {
        var w = doc.width.as("px");
        var h = doc.height.as("px");
        var sourceOrientation = this._orientation(w, h);
        var targetOrientation = this._orientation(targetW, targetH);

        // Hình vuông là orientation trung tính. Chỉ xoay khi cả hai
        // đều là hình chữ nhật và orientation của chúng trái nhau.
        if (
            sourceOrientation !== "SQUARE" &&
            targetOrientation !== "SQUARE" &&
            sourceOrientation !== targetOrientation
        ) {
            doc.rotateCanvas(90);
            return 90;
        }

        return 0;
    },

    _prepareThreeLayers: function(doc) {
        if (doc.layers.length !== 1) {
            throw new Error("CAF cần một tài liệu chỉ có một lớp nguồn ở bước này.");
        }

        // Ghi nhớ chính xác trạng thái layer nguồn.
        // Tuyệt đối không đổi tên, không đổi lock, không xử lý layer này.
        var bottom = doc.activeLayer;
        var bottomName = bottom.name;
        var bottomLocked = bottom.allLocked;

        // Duplicate lần 1 -> lớp làm việc.
        var work = bottom.duplicate();
        work.name = "CAF_WORK";

        // Bản copy làm việc phải có thể chỉnh sửa.
        // Nếu layer cuối của Photoshop đang khóa, bản copy có thể kế thừa khóa.
        // Chỉ mở khóa bản COPY; tuyệt đối không thay đổi bottom.
        work.allLocked = false;

        // Duplicate lần 2 -> lớp bảo toàn phía trên.
        var top = work.duplicate();
        top.allLocked = false;
        top.name = "CAF_ORIGINAL";

        // Sắp xếp TOP / MIDDLE / BOTTOM.
        top.move(work, ElementPlacement.PLACEBEFORE);
        work.move(bottom, ElementPlacement.PLACEBEFORE);

        // Không đổi tên hoặc trạng thái khóa của BOTTOM.
        // Các biến bottomName/bottomLocked chỉ là mốc kiểm tra, không dùng
        // để can thiệp vào layer cuối.
        doc.activeLayer = work;

        return {
            top: top,
            work: work,
            bottom: bottom
        };
    },

    // Gộp cả 3 lớp sau khi lớp giữa đã hoàn tất.
    _mergeThreeLayers: function(doc, layers) {
        doc.activeLayer = layers.top;
        layers.top.merge();
        // merge() của Photoshop gộp layer đang active với layer ngay dưới.
        // Sau bước này, phần original ở trên và phần CAF ở giữa được hợp nhất.
        // Lớp backup phía dưới vẫn được giữ cho tới khi merge cuối.
        doc.activeLayer = doc.layers[0];
        doc.flatten();
    },

    // =========================================================
    // GEOMETRY: KHÔNG BAO GIỜ COI W/H LÀ LONG/SHORT CỐ ĐỊNH
    // Hàm này truy ra cạnh dài/ngắn từ hình học hiện tại.
    // =========================================================
    _edgeGeometry: function(w, h) {
        if (w > h) {
            return {
                orientation: "LANDSCAPE",
                longAxis: "width",
                shortAxis: "height",
                longEdge: w,
                shortEdge: h
            };
        }

        if (h > w) {
            return {
                orientation: "PORTRAIT",
                longAxis: "height",
                shortAxis: "width",
                longEdge: h,
                shortEdge: w
            };
        }

        return {
            orientation: "SQUARE",
            longAxis: "equal",
            shortAxis: "equal",
            longEdge: w,
            shortEdge: h
        };
    },

    _fitScales: function(sourceW, sourceH, targetW, targetH) {
        var src = this._edgeGeometry(sourceW, sourceH);
        var dst = this._edgeGeometry(targetW, targetH);

        return {
            source: src,
            target: dst,

            // Fit Long = cạnh dài của GỐC -> cạnh dài của TARGET.
            longScale: dst.longEdge / src.longEdge,

            // Fit Short = cạnh ngắn của GỐC -> cạnh ngắn của TARGET.
            shortScale: dst.shortEdge / src.shortEdge
        };
    },

    hybridProcess: function(doc, tw, th, ratio, dpi, runtimeConfig) {
        // Hybrid: 0% = CAF/Preserve All, 100% = Full/Crop.
        // Orientation đã được chuẩn hóa trước khi tính scale.
        // 1. DPI trước tiên.
        dpi = (dpi === undefined || dpi === null) ? 300 : dpi;
        runtimeConfig = runtimeConfig || CAF_DEFAULT_CONFIG;
        this._setWorkingResolution(doc, dpi);

        // 2. Target đã có chiều cố định. Xác định chiều GỐC và,
        // nếu cần, xoay TOÀN DOCUMENT trước khi duplicate.
        var rotationApplied = this._rotateSourceToTarget(doc, tw, th);

        // 3. Chỉ sau khi hình học đã chuẩn hóa mới nhân bản 3 lớp.
        var layers = this._prepareThreeLayers(doc);

        // Từ đây trở đi CHỈ xử lý CAF_WORK.
        // CAF_ORIGINAL và CAF_BACKUP tuyệt đối không tham gia chu trình.
        doc.activeLayer = layers.work;

        var b = this.detectBorder(doc);
        this.cleanOldBorder(doc, b);

        ratio = Math.max(0, Math.min(1, ratio));

        var sw = doc.width.as("px");
        var sh = doc.height.as("px");

        var targetW = tw;
        var targetH = th;

        // ---------------------------------------------------------
        // HYBRID CAF/CROP
        // 0%   = Preserve All: giữ toàn bộ nội dung, CAF phần thiếu.
        // 100% = Full: lấp đầy khung, crop phần vượt.
        // ---------------------------------------------------------
        var scaleCAF = Math.min(targetW / sw, targetH / sh);
        var scaleCrop = Math.max(targetW / sw, targetH / sh);
        ratio = Math.max(0, Math.min(1, ratio));
        var scale = scaleCAF + (scaleCrop - scaleCAF) * ratio;

        var newW = Math.max(1, Math.round(sw * scale));
        var newH = Math.max(1, Math.round(sh * scale));

        // Giữ resolution hiện tại của document.
        doc.resizeImage(
            new UnitValue(newW, "px"),
            new UnitValue(newH, "px"),
            doc.resolution,
            ResampleMethod.BICUBIC
        );

        var oldW = doc.width.as("px");
        var oldH = doc.height.as("px");

        // BƯỚC 1: crop trước các chiều đang vượt target.
        // Điều này áp dụng cho cả Preserve All, Hybrid và Full:
        var cropW = Math.min(oldW, targetW);
        var cropH = Math.min(oldH, targetH);

        if (cropW !== oldW || cropH !== oldH) {
            doc.resizeCanvas(
                new UnitValue(cropW, "px"),
                new UnitValue(cropH, "px"),
                AnchorPosition.MIDDLECENTER
            );
        }

        // BƯỚC 2: chỉ mở rộng các chiều còn thiếu và CAF phần ngoài ảnh.
        var workW = doc.width.as("px");
        var workH = doc.height.as("px");
        var missingW = targetW - workW;
        var missingH = targetH - workH;

        if (missingW > 0 || missingH > 0) {
            if (doc.activeLayer.isBackgroundLayer) {
                doc.activeLayer.isBackgroundLayer = false;
            }

            doc.resizeCanvas(
                new UnitValue(targetW, "px"),
                new UnitValue(targetH, "px"),
                AnchorPosition.MIDDLECENTER
            );

            var nW = doc.width.as("px");
            var nH = doc.height.as("px");
            var iL = (nW - workW) / 2;
            var iT = (nH - workH) / 2;
            var ov = 5;

            // Sau bước crop trước, iL/iT luôn không âm. Vì vậy selection
            // luôn đúng và CAF chỉ chạy ở vùng canvas mới mở rộng.
            var x1 = Math.max(0, iL + ov);
            var y1 = Math.max(0, iT + ov);
            var x2 = Math.min(nW, nW - iL - ov);
            var y2 = Math.min(nH, nH - iT - ov);

            if (x2 > x1 && y2 > y1) {
                doc.selection.select([
                    [x1, y1],
                    [x2, y1],
                    [x2, y2],
                    [x1, y2]
                ]);
                doc.selection.invert();

                var d = new ActionDescriptor();
                d.putEnumerated(
                    charIDToTypeID("Usng"),
                    charIDToTypeID("FlCn"),
                    stringIDToTypeID("contentAware")
                );
                executeAction(charIDToTypeID("Fl  "), d, DialogModes.NO);
                doc.selection.deselect();
            }
        }

        if (b > 0) this._drawStroke(doc, b);

        // Chỉ sau khi CAF_WORK hoàn tất mới gộp toàn bộ 3 lớp.
        this._mergeThreeLayers(doc, layers);

        // Chỉ ghi trạng thái khi thật sự có xoay.
        if (runtimeConfig.writeRotationCsv && runtimeConfig.rotationCsv && rotationApplied !== 0) {
            appendRotationCsv(
                runtimeConfig.rotationCsv,
                runtimeConfig.rotationFilePath || doc.name,
                rotationApplied
            );
        }

        // Mặc định false. Chỉ hoàn nguyên khi người dùng bật tùy chọn.
        if (runtimeConfig.returnOriginalOrientation && rotationApplied !== 0) {
            doc.rotateCanvas(-rotationApplied);
        }

        return rotationApplied;
    },

    // ==========================================
    // CHẾ ĐỘ 4: EXTRACT (CHỈ LẤY BIÊN)
    // ==========================================
    extractCafOnly: function(doc, tw, th) {
        var b = this.detectBorder(doc);
        this.cleanOldBorder(doc, b);
        
        var oldW = doc.width.as("px"), oldH = doc.height.as("px");
        this._runCAF(doc, tw, th);
        
        // Đục thủng lỗ ở giữa
        var nW = doc.width.as("px"), nH = doc.height.as("px");
        var iL = (nW - oldW)/2, iT = (nH - oldH)/2;
        doc.selection.select([[iL, iT], [nW-iL, iT], [nW-iL, nH-iT], [iL, nH-iT]]);
        doc.selection.clear();
        doc.selection.deselect();
    },

    // --- HÀM HỖ TRỢ CHẠY CAF CHUNG ---
    _runCAF: function(doc, tw, th) {
        if (doc.activeLayer.isBackgroundLayer) doc.activeLayer.isBackgroundLayer = false;
        var oldW = doc.width.as("px"), oldH = doc.height.as("px");
        var rDst = tw / th, rSrc = oldW / oldH;
        
        // Resize Canvas
        if (rSrc > rDst) doc.resizeCanvas(doc.width, new UnitValue(oldW/rDst, "px"), AnchorPosition.MIDDLECENTER);
        else doc.resizeCanvas(new UnitValue(oldH*rDst, "px"), doc.height, AnchorPosition.MIDDLECENTER);
        
        var nW = doc.width.as("px"), nH = doc.height.as("px");
        var iL = (nW-oldW)/2, iT = (nH-oldH)/2;
        var ov = 5;
        doc.selection.select([[iL+ov, iT+ov], [nW-iL-ov, iT+ov], [nW-iL-ov, nH-iT-ov], [iL+ov, nH-iT-ov]]);
        doc.selection.invert();
        
        var d = new ActionDescriptor();
        d.putEnumerated(charIDToTypeID("Usng"), charIDToTypeID("FlCn"), stringIDToTypeID("contentAware"));
        executeAction(charIDToTypeID("Fl  "), d, DialogModes.NO);
        doc.selection.deselect();
        doc.flatten();
    },

    _drawStroke: function(doc, b) {
        doc.selection.selectAll();
        var color = new RGBColor(); color.red = 210; color.green = 210; color.blue = 210;
        doc.selection.stroke(color, b, StrokeLocation.INSIDE);
        doc.selection.deselect();
    }
};

// --- GIAO DIỆN TEST / INPUT ---
function targetCmToPx(cm, doc) {
    // Target vật lý được quy đổi theo resolution của document.
    // Không mặc định 300 DPI.
    var dpi = doc ? doc.resolution : 300;
    return Math.max(1, Math.round((cm / 2.54) * dpi));
}

function getInputSource() {
    if (app.documents.length > 0) {
        return { mode: "document", docs: [app.activeDocument] };
    }

    return null;
}

function chooseFiles() {
    var f = File.openDialog(
        "Chọn file ảnh",
        "Images:*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.psd",
        true
    );
    if (!f) return null;
    if (!(f instanceof Array)) f = [f];
    return { mode: "file", files: f };
}

function chooseFolder() {
    var folder = Folder.selectDialog("Chọn thư mục ảnh");
    if (!folder) return null;

    var files = folder.getFiles(function(item) {
        return item instanceof File &&
            /\.(jpg|jpeg|png|tif|tiff|psd)$/i.test(item.name);
    });

    if (!files || files.length === 0) {
        alert("Không tìm thấy ảnh trong thư mục.");
        return null;
    }

    return { mode: "folder", files: files };
}

function processDocument(
    doc,
    targetCmW,
    targetCmH,
    ratio,
    extractMode,
    dpi,
    runtimeConfig
) {
    dpi = (dpi === undefined || dpi === null) ? 300 : dpi;
    runtimeConfig = runtimeConfig || CAF_DEFAULT_CONFIG;

    // Target cm -> px theo DPI của chu trình.
    var tw = Math.max(1, Math.round((targetCmW / 2.54) * dpi));
    var th = Math.max(1, Math.round((targetCmH / 2.54) * dpi));

    if (extractMode) {
        var extractRotation = CAF_Lib._rotateSourceToTarget(doc, tw, th);
        CAF_Lib.extractCafOnly(doc, tw, th);

        if (runtimeConfig.writeRotationCsv && runtimeConfig.rotationCsv && extractRotation !== 0) {
            appendRotationCsv(
                runtimeConfig.rotationCsv,
                runtimeConfig.rotationFilePath || doc.name,
                extractRotation
            );
        }
        if (runtimeConfig.returnOriginalOrientation && extractRotation !== 0) {
            doc.rotateCanvas(-extractRotation);
        }
        return extractRotation;
    }

    return CAF_Lib.hybridProcess(
        doc,
        tw,
        th,
        ratio,
        dpi,
        runtimeConfig
    );
}

function processFile(
    file,
    targetCmW,
    targetCmH,
    ratio,
    extractMode,
    dpi,
    outputFormat,
    runtimeConfig
) {
    var doc = app.open(file);
    try {
        runtimeConfig = runtimeConfig || CAF_DEFAULT_CONFIG;
        runtimeConfig.rotationFilePath = file.fsName;
        processDocument(
            doc,
            targetCmW,
            targetCmH,
            ratio,
            extractMode,
            dpi,
            runtimeConfig
        );

        var base = file.name.replace(/\.[^.]+$/, "");
        var ext = outputFormat.toLowerCase();
        var outFile = new File(file.path + "/" + base + "_CAF." + ext);

        if (outputFormat === "PSD") {
            var psdOpts = new PhotoshopSaveOptions();
            psdOpts.layers = true;
            doc.saveAs(outFile, psdOpts, true, Extension.LOWERCASE);
        } else if (outputFormat === "JPG") {
            var jpgOpts = new JPEGSaveOptions();
            jpgOpts.quality = 12;
            doc.saveAs(outFile, jpgOpts, true, Extension.LOWERCASE);
        } else if (outputFormat === "PNG") {
            var pngOpts = new PNGSaveOptions();
            doc.saveAs(outFile, pngOpts, true, Extension.LOWERCASE);
        } else if (outputFormat === "TIFF") {
            var tifOpts = new TiffSaveOptions();
            tifOpts.imageCompression = TIFFEncoding.TIFFLZW;
            doc.saveAs(outFile, tifOpts, true, Extension.LOWERCASE);
        }
    } finally {
        doc.close(SaveOptions.DONOTSAVECHANGES);
    }
}


function mainUI() {
    var win = new Window("dialog", "CAF — Preserve All → Full");
    win.alignChildren = "fill";

    var modePanel = win.add("panel", undefined, "Căn khung");
    modePanel.alignChildren = "fill";

    var labels = modePanel.add("group");
    labels.alignment = "fill";
    labels.add("statictext", undefined, "CAF / Preserve All");
    var right = labels.add("statictext", undefined, "Full / Crop");
    right.alignment = "right";

    var slider = modePanel.add("slider", undefined, 0, 0, 100);
    slider.value = 0;
    slider.preferredSize.width = 340;

    var valueText = modePanel.add("statictext", undefined, "0% — CAF / Preserve All");
    valueText.alignment = "center";

    slider.onChanging = function() {
        var v = Math.round(slider.value);
        if (v === 0) {
            valueText.text = "0% — CAF / Preserve All";
        } else if (v === 100) {
            valueText.text = "100% — Full / Crop";
        } else {
            valueText.text = v + "% — Hybrid CAF/Crop";
        }
    };

    var size = win.add("panel", undefined, "Khung mục tiêu");
    size.alignChildren = "left";

    var row = size.add("group");
    row.add("statictext", undefined, "Rộng (cm):");
    var ew = row.add("edittext", undefined, "10");
    ew.characters = 6;

    row.add("statictext", undefined, "Cao (cm):");
    var eh = row.add("edittext", undefined, "15");
    eh.characters = 6;

    var square = size.add(
        "checkbox",
        undefined,
        "Vuông (dùng giá trị Rộng cho cả hai cạnh)"
    );
    square.value = false;

    var dpiPanel = win.add("panel", undefined, "Resolution");
    dpiPanel.alignChildren = "left";

    var dpiRow = dpiPanel.add("group");
    dpiRow.add("statictext", undefined, "DPI:");
    var dpiField = dpiRow.add("edittext", undefined, "300");
    dpiField.characters = 7;

    var dpiCustom = dpiPanel.add(
        "checkbox",
        undefined,
        "Tùy chỉnh DPI"
    );
    dpiCustom.value = false;
    dpiField.enabled = false;

    dpiCustom.onClick = function() {
        dpiField.enabled = dpiCustom.value;
        if (!dpiCustom.value) dpiField.text = "300";
    };

    var sourcePanel = win.add("panel", undefined, "Nguồn xử lý");
    sourcePanel.alignChildren = "fill";

    var sourceText = sourcePanel.add(
        "statictext",
        undefined,
        app.documents.length > 0
            ? "Đang chọn: Document Photoshop hiện tại"
            : "Chưa chọn nguồn — chọn File hoặc Thư mục"
    );

    var sourceButtons = sourcePanel.add("group");
    sourceButtons.alignment = "center";

    var fileBtn = sourceButtons.add("button", undefined, "Chọn File");
    var folderBtn = sourceButtons.add("button", undefined, "Chọn Thư mục");

    var selectedSource = app.documents.length > 0
        ? { mode: "document", docs: [app.activeDocument] }
        : null;

    fileBtn.onClick = function() {
        var s = chooseFiles();
        if (!s) return;
        selectedSource = s;
        sourceText.text = "Đã chọn " + s.files.length + " file";
    };

    folderBtn.onClick = function() {
        var s = chooseFolder();
        if (!s) return;
        selectedSource = s;
        sourceText.text = "Đã chọn thư mục — " + s.files.length + " file";
    };

    var outputPanel = win.add("panel", undefined, "Định dạng Output");
    outputPanel.alignChildren = "left";

    var outputRow = outputPanel.add("group");
    outputRow.add("statictext", undefined, "Format:");

    var outputFormatField = outputRow.add("dropdownlist", undefined, [
        "PSD",
        "JPG",
        "PNG",
        "TIFF"
    ]);
    outputFormatField.selection = 0;

    var extract = win.add(
        "checkbox",
        undefined,
        "Extract CAF — chỉ giữ phần CAF mở rộng"
    );
    extract.value = false;

    var returnOriginal = win.add(
        "checkbox",
        undefined,
        "Trả ảnh đã xoay về chiều gốc sau khi xử lý"
    );
    returnOriginal.value = false;

    var buttons = win.add("group");
    buttons.alignment = "right";
    buttons.add("button", undefined, "Hủy", {name: "cancel"});
    var run = buttons.add("button", undefined, "BẮT ĐẦU", {name: "ok"});

    run.onClick = function() {
        var targetCmW = parseFloat(ew.text);
        var targetCmH = square.value ? targetCmW : parseFloat(eh.text);

        if (!(targetCmW > 0 && targetCmH > 0)) {
            alert("Kích thước Target phải lớn hơn 0.");
            return;
        }

        var ratio = Math.max(0, Math.min(1, slider.value / 100));

        var dpi = dpiCustom.value ? parseFloat(dpiField.text) : 300;
        if (!(dpi > 0)) {
            alert("DPI phải lớn hơn 0.");
            return;
        }

        var outputFormat = outputFormatField.selection
            ? outputFormatField.selection.text
            : "PSD";

        var input = selectedSource;

        if (!input) {
            alert("Hãy chọn File hoặc Thư mục để xử lý.");
            return;
        }

        var runtimeConfig = {
            returnOriginalOrientation: returnOriginal.value,
            // CSV chỉ cần khi người dùng bật hoàn nguyên.
            writeRotationCsv: returnOriginal.value,
            rotationCsv: returnOriginal.value
                ? new File(
                    Folder.temp.fsName + "/CAF_rotation_" +
                    (new Date().getTime()) + ".csv"
                  )
                : null
        };

        if (input.mode === "document") {
            runtimeConfig.rotationFilePath = input.docs[0].name;
            processDocument(
                input.docs[0],
                targetCmW,
                targetCmH,
                ratio,
                extract.value,
                dpi,
                runtimeConfig
            );
            if (runtimeConfig.rotationCsv && runtimeConfig.rotationCsv.exists) {
                try { runtimeConfig.rotationCsv.remove(); } catch (cleanupError) {}
            }
            win.close();
            return;
        }

        var hadError = false;
        for (var i = 0; i < input.files.length; i++) {
            try {
                processFile(
                    input.files[i],
                    targetCmW,
                    targetCmH,
                    ratio,
                    extract.value,
                    dpi,
                    outputFormat,
                    runtimeConfig
                );
            } catch (e) {
                hadError = true;
                alert(
                    "Không thể xử lý:\n" +
                    input.files[i].name +
                    "\n\n" + e
                );
            }
        }

        if (!hadError && runtimeConfig.rotationCsv && runtimeConfig.rotationCsv.exists) {
            try { runtimeConfig.rotationCsv.remove(); } catch (cleanupError) {}
        }

        win.close();
    };

    win.show();
}

mainUI();
