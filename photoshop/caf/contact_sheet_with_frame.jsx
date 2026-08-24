#target photoshop
app.preferences.rulerUnits = Units.CM;

// =========================================================
// THƯ VIỆN CONTENT-AWARE FILL (CAF_Lib) - BẢN CHUẨN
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

var CAF_Lib = {
    detectBorder: function(doc) {
        var w = doc.width.as("px"), h = doc.height.as("px");
        var limit = Math.min(w, h) * 0.1;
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

    cleanOldBorder: function(doc, b) {
        if (b <= 0) return;
        var cz = b + 3;
        var w = doc.width.as("px"), h = doc.height.as("px");
        doc.selection.select([[cz,cz], [w-cz,cz], [w-cz,h-cz], [cz,h-cz]]);
        doc.selection.invert();
        var d = new ActionDescriptor();
        d.putEnumerated(charIDToTypeID("Usng"), charIDToTypeID("FlCn"), stringIDToTypeID("contentAware"));
        executeAction(charIDToTypeID("Fl  "), d, DialogModes.NO);
        doc.selection.deselect();
    },

    _runCAF: function(doc, tw, th) {
        var d = new ActionDescriptor();
        d.putUnitValue(charIDToTypeID("Wdth"), new UnitValue(tw, "px"));
        d.putUnitValue(charIDToTypeID("Hght"), new UnitValue(th, "px"));
        d.putEnumerated(charIDToTypeID("Mthd"), stringIDToTypeID("contentAwareScale"), stringIDToTypeID("default"));
        d.putUnitValue(stringIDToTypeID("amount"), 100);
        executeAction(stringIDToTypeID("بحث تحجيم المحتوى"), d, DialogModes.NO);
    },

    makeSquare: function(doc) {
        var b = this.detectBorder(doc);
        this.cleanOldBorder(doc, b);
        var side = Math.max(doc.width.as("px"), doc.height.as("px"));
        this._runCAF(doc, side, side);
        if (b > 0) this._drawStroke(doc, b);
    },

    fitTarget: function(doc, tw, th) {
        var b = this.detectBorder(doc);
        this.cleanOldBorder(doc, b);
        this._runCAF(doc, tw, th);
        if (b > 0) this._drawStroke(doc, b);
    },

    _setWorkingResolution: function(doc, dpi) {
        if (!(dpi > 0)) throw new Error("DPI phải lớn hơn 0.");
        doc.resizeImage(undefined, undefined, dpi, ResampleMethod.NONE);
    },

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
        if (sourceOrientation !== "SQUARE" && targetOrientation !== "SQUARE" && sourceOrientation !== targetOrientation) {
            doc.rotateCanvas(90);
            return 90;
        }
        return 0;
    },

    _prepareThreeLayers: function(doc) {
        if (doc.layers.length !== 1) { throw new Error("CAF cần tài liệu chỉ có 1 lớp."); }
        var bottom = doc.activeLayer;
        var work = bottom.duplicate();
        work.name = "CAF_WORK";
        work.allLocked = false;
        var top = work.duplicate();
        top.allLocked = false;
        top.name = "CAF_ORIGINAL";
        top.move(work, ElementPlacement.PLACEBEFORE);
        work.move(bottom, ElementPlacement.PLACEBEFORE);
        doc.activeLayer = work;
        return { top: top, work: work, bottom: bottom };
    },

    _mergeThreeLayers: function(doc, layers) {
        doc.activeLayer = layers.top;
        layers.top.merge();
        doc.activeLayer = doc.layers[0];
        doc.flatten();
    },

    hybridProcess: function(doc, tw, th, ratio, dpi, runtimeConfig) {
        dpi = (dpi === undefined || dpi === null) ? 300 : dpi;
        runtimeConfig = runtimeConfig || CAF_DEFAULT_CONFIG;
        this._setWorkingResolution(doc, dpi);
        var rotationApplied = this._rotateSourceToTarget(doc, tw, th);
        var layers = this._prepareThreeLayers(doc);
        doc.activeLayer = layers.work;
        var b = this.detectBorder(doc);
        this.cleanOldBorder(doc, b);
        ratio = Math.max(0, Math.min(1, ratio));
        var sw = doc.width.as("px"), sh = doc.height.as("px");
        var targetW = tw, targetH = th;
        var scaleCAF = Math.min(targetW / sw, targetH / sh);
        var scaleCrop = Math.max(targetW / sw, targetH / sh);
        var scale = scaleCAF + (scaleCrop - scaleCAF) * ratio;
        var newW = Math.max(1, Math.round(sw * scale));
        var newH = Math.max(1, Math.round(sh * scale));
        doc.resizeImage(new UnitValue(newW, "px"), new UnitValue(newH, "px"), doc.resolution, ResampleMethod.BICUBIC);
        var oldW = doc.width.as("px"), oldH = doc.height.as("px");
        var cropW = Math.min(oldW, targetW), cropH = Math.min(oldH, targetH);
        if (cropW !== oldW || cropH !== oldH) {
            doc.resizeCanvas(new UnitValue(cropW, "px"), new UnitValue(cropH, "px"), AnchorPosition.MIDDLECENTER);
        }
        var workW = doc.width.as("px"), workH = doc.height.as("px");
        var missingW = targetW - workW, missingH = targetH - workH;
        if (missingW > 0 || missingH > 0) {
            if (doc.activeLayer.isBackgroundLayer) doc.activeLayer.isBackgroundLayer = false;
            doc.resizeCanvas(new UnitValue(targetW, "px"), new UnitValue(targetH, "px"), AnchorPosition.MIDDLECENTER);
            var nW = doc.width.as("px"), nH = doc.height.as("px");
            var iL = (nW - workW) / 2, iT = (nH - workH) / 2;
            var ov = 5;
            var x1 = Math.max(0, iL + ov), y1 = Math.max(0, iT + ov);
            var x2 = Math.min(nW, nW - iL - ov), y2 = Math.min(nH, nH - iT - ov);
            if (x2 > x1 && y2 > y1) {
                doc.selection.select([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]);
                doc.selection.invert();
                var d = new ActionDescriptor();
                d.putEnumerated(charIDToTypeID("Usng"), charIDToTypeID("FlCn"), stringIDToTypeID("contentAware"));
                executeAction(charIDToTypeID("Fl  "), d, DialogModes.NO);
                doc.selection.deselect();
            }
        }
        if (b > 0) this._drawStroke(doc, b);
        this._mergeThreeLayers(doc, layers);
        if (runtimeConfig.writeRotationCsv && runtimeConfig.rotationCsv && rotationApplied !== 0) {
            appendRotationCsv(runtimeConfig.rotationCsv, runtimeConfig.rotationFilePath || doc.name, rotationApplied);
        }
        if (runtimeConfig.returnOriginalOrientation && rotationApplied !== 0) {
            doc.rotateCanvas(-rotationApplied);
        }
        return rotationApplied;
    },
    _drawStroke: function(doc, b) {
        doc.selection.selectAll();
        var color = new RGBColor(); color.red = 210; color.green = 210; color.blue = 210;
        doc.selection.stroke(color, b, StrokeLocation.INSIDE);
        doc.selection.deselect();
    }
};

function hexToRgb(hex) {
    hex = String(hex).replace(/^#/, "");
    if (hex.length === 3) {
        hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    }
    var num = parseInt(hex, 16);
    if (isNaN(num)) return {r: 245, g: 245, b: 245};
    return {
        r: (num >> 16) & 255,
        g: (num >> 8) & 255,
        b: num & 255
    };
}

function applyClippingMask(layer) {
    try {
        layer.grouped = true;
    } catch (e) {}
}

// =========================================================
// QUY TRÌNH CHÍNH
// =========================================================
function main() {
    var win = new Window("dialog", "Xếp ảnh thành phẩm — CAF, Frame và Dàn trang");
    win.orientation = "column";
    win.alignChildren = "fill";
    win.spacing = 8;
    win.margins = 12;
    win.minimumSize = [560, 0];

    // =========================================================
    // 1. NGUỒN ẢNH
    // =========================================================
    var gSource = win.add("panel", undefined, "1. Nguồn ảnh và thư mục lưu tạm");
    gSource.orientation = "column";
    gSource.alignChildren = "fill";
    gSource.spacing = 6;

    var srcG = gSource.add("group");
    srcG.orientation = "row";
    srcG.alignChildren = ["fill", "center"];
    var srcLabel = srcG.add("statictext", undefined, "Thư mục ảnh nguồn:");
    srcLabel.preferredSize = [125, -1];
    var srcTxt = srcG.add("edittext", undefined, "");
    srcTxt.characters = 34;
    srcTxt.helpTip = "Chọn thư mục chứa các ảnh cần xử lý.";
    var srcBtn = srcG.add("button", undefined, "Chọn…");
    srcBtn.preferredSize = [72, -1];

    var tempG = gSource.add("group");
    tempG.orientation = "row";
    tempG.alignChildren = ["fill", "center"];
    var tempLabel = tempG.add("statictext", undefined, "Thư mục lưu tạm:");
    tempLabel.preferredSize = [125, -1];
    var tempTxt = tempG.add("edittext", undefined, "");
    tempTxt.characters = 34;
    tempTxt.helpTip = "Có thể để trống để dùng thư mục mặc định FRAME_RUN.";
    var tempBtn = tempG.add("button", undefined, "Chọn…");
    tempBtn.preferredSize = [72, -1];

    // =========================================================
    // 2. KÍCH THƯỚC SẢN PHẨM VÀ BIÊN FRAME
    // =========================================================
    var gTarget = win.add("panel", undefined, "2. Kích thước ngoài của ảnh thành phẩm (cm)");
    gTarget.orientation = "column";
    gTarget.alignChildren = "fill";
    var targetNote = gTarget.add("statictext", undefined, "Nhập kích thước thành phẩm sau cùng, bao gồm cả phần frame.");
    targetNote.alignment = "left";
    var targetG = gTarget.add("group");
    targetG.orientation = "row";
    targetG.alignChildren = ["left", "center"];
    var targetWLabel = targetG.add("statictext", undefined, "Rộng:");
    targetWLabel.preferredSize = [48, -1];
    var wTxt = targetG.add("edittext", undefined, "6");
    wTxt.characters = 6;
    targetG.add("statictext", undefined, "Cao:");
    var hTxt = targetG.add("edittext", undefined, "9");
    hTxt.characters = 6;
    targetG.add("statictext", undefined, "Khoảng cách dọc:");
    var gyTxt = targetG.add("edittext", undefined, "0.2");
    gyTxt.characters = 6;
    targetG.add("statictext", undefined, "cm");

    // =========================================================
    // 3. KHỔ TỜ DÀN TRANG
    // =========================================================
    var gCanvas = win.add("panel", undefined, "3. Kích thước tờ dàn trang (cm)");
    gCanvas.orientation = "column";
    gCanvas.alignChildren = "fill";
    var canvasNote = gCanvas.add("statictext", undefined, "Kích thước tờ dùng để xếp các ảnh thành phẩm.");
    canvasNote.alignment = "left";
    var canvasG = gCanvas.add("group");
    canvasG.orientation = "row";
    canvasG.alignChildren = ["left", "center"];
    var canvasWLabel = canvasG.add("statictext", undefined, "Rộng tờ:");
    canvasWLabel.preferredSize = [65, -1];
    var cwTxt = canvasG.add("edittext", undefined, "12.3");
    cwTxt.characters = 6;
    canvasG.add("statictext", undefined, "Cao tờ:");
    var chTxt = canvasG.add("edittext", undefined, "29.1");
    chTxt.characters = 6;
    canvasG.add("statictext", undefined, "cm");

    var gNormOption = win.add("panel", undefined, "4. Tùy chọn dàn trang");
    gNormOption.orientation = "column";
    gNormOption.alignChildren = "fill";
    var cbNormalizeSheet = gNormOption.add("checkbox", undefined, "Đồng bộ chiều ảnh trước khi dàn trang");
    cbNormalizeSheet.value = true;
    var normalizeNote = gNormOption.add("statictext", undefined, "Giúp các ảnh được sắp xếp nhất quán theo cùng một chiều mục tiêu.");
    normalizeNote.alignment = "left";

    // =========================================================
    // 5. FRAME VÀ NỀN
    // =========================================================
    var gFrame = win.add("panel", undefined, "5. Frame và nền ảnh");
    gFrame.orientation = "column";
    gFrame.alignChildren = "fill";
    gFrame.spacing = 6;

    var cbSkipFrame = gFrame.add("checkbox", undefined, "Không tạo frame (chỉ xử lý CAF và dàn trang)");
    cbSkipFrame.value = false;

    var gBorder = gFrame.add("panel", undefined, "Độ dày frame theo từng cạnh (cm)");
    gBorder.orientation = "column";
    gBorder.alignChildren = "fill";
    gBorder.spacing = 4;
    var borderNote = gBorder.add("statictext", undefined, "Các cạnh đang bật “Liên kết” sẽ dùng chung một giá trị. Tắt Liên kết để nhập riêng cạnh đó.");
    borderNote.alignment = "left";

    var b1 = gBorder.add("group");
    b1.orientation = "row";
    b1.alignChildren = ["left", "center"];
    var leftLabel = b1.add("statictext", undefined, "Trái:");
    leftLabel.preferredSize = [48, -1];
    var leftTxt = b1.add("edittext", undefined, "0.3");
    leftTxt.characters = 6;
    var leftLink = b1.add("checkbox", undefined, "Liên kết");
    leftLink.value = true;
    b1.add("statictext", undefined, "cm");

    var b2 = gBorder.add("group");
    b2.orientation = "row";
    b2.alignChildren = ["left", "center"];
    var topLabel = b2.add("statictext", undefined, "Trên:");
    topLabel.preferredSize = [48, -1];
    var topTxt = b2.add("edittext", undefined, "0.3");
    topTxt.characters = 6;
    var topLink = b2.add("checkbox", undefined, "Liên kết");
    topLink.value = true;
    b2.add("statictext", undefined, "cm");

    var b3 = gBorder.add("group");
    b3.orientation = "row";
    b3.alignChildren = ["left", "center"];
    var rightLabel = b3.add("statictext", undefined, "Phải:");
    rightLabel.preferredSize = [48, -1];
    var rightTxt = b3.add("edittext", undefined, "0.3");
    rightTxt.characters = 6;
    var rightLink = b3.add("checkbox", undefined, "Liên kết");
    rightLink.value = true;
    b3.add("statictext", undefined, "cm");

    var b4 = gBorder.add("group");
    b4.orientation = "row";
    b4.alignChildren = ["left", "center"];
    var bottomLabel = b4.add("statictext", undefined, "Dưới:");
    bottomLabel.preferredSize = [48, -1];
    var bottomTxt = b4.add("edittext", undefined, "0.3");
    bottomTxt.characters = 6;
    var bottomLink = b4.add("checkbox", undefined, "Liên kết");
    bottomLink.value = true;
    b4.add("statictext", undefined, "cm");

    var edgeFields = [
        {field: leftTxt, link: leftLink},
        {field: topTxt, link: topLink},
        {field: rightTxt, link: rightLink},
        {field: bottomTxt, link: bottomLink}
    ];
    var isSyncingEdges = false;

    function getLinkedEdgeValue(excludedField) {
        for (var e = 0; e < edgeFields.length; e++) {
            if (edgeFields[e].field !== excludedField && edgeFields[e].link.value) {
                return edgeFields[e].field.text;
            }
        }
        return excludedField.text;
    }

    function syncLinkedEdges(sourceField) {
        if (isSyncingEdges) return;
        isSyncingEdges = true;
        for (var e = 0; e < edgeFields.length; e++) {
            if (edgeFields[e].field !== sourceField && edgeFields[e].link.value) {
                edgeFields[e].field.text = sourceField.text;
            }
        }
        isSyncingEdges = false;
    }

    function bindEdgeLink(field, link) {
        field.onChanging = function() {
            if (link.value) syncLinkedEdges(field);
        };
        link.onClick = function() {
            if (link.value) {
                isSyncingEdges = true;
                field.text = getLinkedEdgeValue(field);
                isSyncingEdges = false;
            }
        };
    }

    bindEdgeLink(leftTxt, leftLink);
    bindEdgeLink(topTxt, topLink);
    bindEdgeLink(rightTxt, rightLink);
    bindEdgeLink(bottomTxt, bottomLink);

    var frameDetailsGroup = gFrame.add("group");
    frameDetailsGroup.orientation = "column";
    frameDetailsGroup.alignChildren = "fill";
    frameDetailsGroup.spacing = 5;

    var frameShapePanel = frameDetailsGroup.add("panel", undefined, "Bo góc nội dung");
    frameShapePanel.orientation = "column";
    frameShapePanel.alignChildren = "fill";
    var frameRoundG = frameShapePanel.add("group");
    frameRoundG.orientation = "row";
    frameRoundG.alignChildren = ["left", "center"];
    var cbFrameRounded = frameRoundG.add("checkbox", undefined, "Bo tròn góc frame");
    cbFrameRounded.value = false;
    frameRoundG.add("statictext", undefined, "Bán kính:");
    var frameRadiusTxt = frameRoundG.add("edittext", undefined, "0.45");
    frameRadiusTxt.characters = 6;
    frameRoundG.add("statictext", undefined, "cm");

    var photoRoundG = frameShapePanel.add("group");
    photoRoundG.orientation = "row";
    photoRoundG.alignChildren = ["left", "center"];
    var cbPhotoRounded = photoRoundG.add("checkbox", undefined, "Bo tròn góc nội dung ảnh");
    cbPhotoRounded.value = false;
    photoRoundG.add("statictext", undefined, "Bán kính:");
    var photoRadiusTxt = photoRoundG.add("edittext", undefined, "0.45");
    photoRadiusTxt.characters = 6;
    photoRoundG.add("statictext", undefined, "cm");

    var frameEffectPanel = frameDetailsGroup.add("panel", undefined, "Viền và đổ bóng");
    frameEffectPanel.orientation = "column";
    frameEffectPanel.alignChildren = "fill";
    var effectG = frameEffectPanel.add("group");
    effectG.orientation = "row";
    effectG.alignChildren = ["left", "center"];
    var cbStroke = effectG.add("checkbox", undefined, "Tạo viền frame");
    cbStroke.value = true;
    effectG.add("statictext", undefined, "Độ dày:");
    var strokeTxt = effectG.add("edittext", undefined, "0.03");
    strokeTxt.characters = 6;
    effectG.add("statictext", undefined, "cm");
    var cbShadow = effectG.add("checkbox", undefined, "Đổ bóng");
    cbShadow.value = false;

    var effectG2 = frameEffectPanel.add("group");
    effectG2.orientation = "row";
    effectG2.alignChildren = ["left", "center"];
    effectG2.add("statictext", undefined, "Độ mờ bóng:");
    var shadowBlurTxt = effectG2.add("edittext", undefined, "0.08");
    shadowBlurTxt.characters = 6;
    effectG2.add("statictext", undefined, "cm");
    effectG2.add("statictext", undefined, "Độ đậm:");
    var shadowOpacityTxt = effectG2.add("edittext", undefined, "35");
    shadowOpacityTxt.characters = 5;
    effectG2.add("statictext", undefined, "%");
    effectG2.add("statictext", undefined, "Độ lệch:");
    var shadowOffsetTxt = effectG2.add("edittext", undefined, "0.06");
    shadowOffsetTxt.characters = 6;
    effectG2.add("statictext", undefined, "cm");

    var frameBackgroundPanel = frameDetailsGroup.add("panel", undefined, "Kiểu nền frame");
    frameBackgroundPanel.orientation = "column";
    frameBackgroundPanel.alignChildren = "fill";
    var contentModeG = frameBackgroundPanel.add("group");
    contentModeG.orientation = "row";
    contentModeG.alignChildren = ["left", "center"];
    var contentModeLabel = contentModeG.add("statictext", undefined, "Cách tạo nền:");
    contentModeLabel.preferredSize = [90, -1];
    var contentMode = contentModeG.add("dropdownlist", undefined, [
        "1. Nền trắng, không dùng ảnh nền",
        "2. Phóng to và làm mờ ảnh gốc",
        "3. Dùng file trang trí",
        "4. Dùng màu HEX và độ trong suốt"
    ]);
    contentMode.preferredSize = [360, -1];
    contentMode.selection = 0;

    var subGroup = frameBackgroundPanel.add("group");
    subGroup.orientation = "row";
    subGroup.alignChildren = ["fill", "center"];
    var decorLabel = subGroup.add("statictext", undefined, "File trang trí:");
    decorLabel.preferredSize = [90, -1];
    var contentTxt = subGroup.add("edittext", undefined, "");
    contentTxt.characters = 22;
    var contentBtn = subGroup.add("button", undefined, "Chọn…");
    contentBtn.preferredSize = [72, -1];

    var colorCustomG = frameBackgroundPanel.add("group");
    colorCustomG.orientation = "row";
    colorCustomG.alignChildren = ["left", "center"];
    var colorLabel = colorCustomG.add("statictext", undefined, "Màu nền HEX:");
    colorLabel.preferredSize = [90, -1];
    var hexTxt = colorCustomG.add("edittext", undefined, "F5F5F5");
    hexTxt.characters = 8;
    colorCustomG.add("statictext", undefined, "Độ trong suốt:");
    var bgOpacityTxt = colorCustomG.add("edittext", undefined, "100");
    bgOpacityTxt.characters = 5;
    colorCustomG.add("statictext", undefined, "%");

    cbSkipFrame.onClick = function() {
        var isSkipped = cbSkipFrame.value;
        frameDetailsGroup.enabled = !isSkipped;
        gBorder.enabled = !isSkipped;
    };

    // =========================================================
    // 6. CONTENT-AWARE FILL (CAF)
    // =========================================================
    var gCaf = win.add("panel", undefined, "6. Mở rộng nền ảnh — Content-Aware Fill (CAF)");
    gCaf.orientation = "column";
    gCaf.alignChildren = "fill";
    var cbCaf = gCaf.add("checkbox", undefined, "Bật chế độ CAF nâng cao");
    cbCaf.value = true;
    var cafNote = gCaf.add("statictext", undefined, "Thanh trượt quyết định mức ưu tiên giữ ảnh gốc hay cho phép cắt ảnh.");
    cafNote.alignment = "left";

    var cafGroupDetails = gCaf.add("group");
    cafGroupDetails.orientation = "column";
    cafGroupDetails.alignChildren = "fill";
    var sliderG = cafGroupDetails.add("group");
    sliderG.orientation = "row";
    sliderG.alignChildren = ["left", "center"];
    sliderG.add("statictext", undefined, "Giữ ảnh gốc nhiều");
    var slider = sliderG.add("slider", undefined, 0, 0, 100);
    slider.preferredSize = [300, -1];
    slider.value = 0;
    sliderG.add("statictext", undefined, "Cho phép cắt nhiều");
    var lblRatio = cafGroupDetails.add("statictext", undefined, "0% — Ưu tiên giữ nguyên ảnh");

    slider.onChanging = function() {
        var v = Math.round(slider.value);
        if (v === 0) lblRatio.text = "0% — Ưu tiên giữ nguyên ảnh";
        else if (v === 100) lblRatio.text = "100% — Ưu tiên lấp đầy / cắt ảnh";
        else lblRatio.text = v + "% — Chế độ cân bằng";
    };

    cbCaf.onClick = function() {
        cafGroupDetails.enabled = cbCaf.value;
    };

    var btnG = win.add("group");
    btnG.orientation = "row";
    btnG.alignment = "center";
    var startBtn = btnG.add("button", undefined, "Chạy xử lý", {name: "ok"});
    startBtn.preferredSize = [110, 28];
    var cancelBtn = btnG.add("button", undefined, "Hủy", {name: "cancel"});
    cancelBtn.preferredSize = [90, 28];

    srcBtn.onClick = function() {
        var f = Folder.selectDialog("Chọn thư mục ảnh");
        if (f) srcTxt.text = f.fsName;
    };
    tempBtn.onClick = function() {
        var f = Folder.selectDialog("Chọn thư mục tạm");
        if (f) tempTxt.text = f.fsName;
    };
    contentBtn.onClick = function() {
        var f = File.openDialog("Chọn file trang trí PNG/PSD", "*.png;*.jpg;*.jpeg;*.psd;*.tif;*.tiff");
        if (f) {
            contentTxt.text = f.fsName;
            contentMode.selection = 2;
        }
    };

    function formatNumericValue(value, decimals) {
        var factor = Math.pow(10, decimals);
        var rounded = Math.round(value * factor) / factor;
        return String(rounded);
    }

    function changeNumericField(field, step, minValue, maxValue, decimals, direction) {
        var current = parseFloat(field.text);
        if (isNaN(current)) current = minValue;
        var next = current + direction * step;
        if (typeof minValue === "number" && next < minValue) next = minValue;
        if (typeof maxValue === "number" && next > maxValue) next = maxValue;
        field.text = formatNumericValue(next, decimals);
        if (typeof field.onChanging === "function") field.onChanging();
    }

    function bindNumericWheel(field, step, minValue, maxValue, decimals, description) {
        field.helpTip = "Dùng phím ↑/↓ để " + description + ". Lăn chuột trên thanh ↕ bên cạnh ô số để thay đổi; giữ Shift để thay đổi nhanh hơn.";

        field.addEventListener("keydown", function(event) {
            var direction = 0;
            if (event.keyName === "Up") direction = 1;
            else if (event.keyName === "Down") direction = -1;
            if (direction !== 0) {
                var actualStep = event.shiftKey ? step * 10 : step;
                changeNumericField(field, actualStep, minValue, maxValue, decimals, direction);
                event.preventDefault();
            }
        });

        // ScriptUI của Photoshop không phát sinh sự kiện wheel trực tiếp trên edittext.
        // Thanh scrollbar nhỏ này nhận lăn chuột và chuyển thành bước tăng/giảm số.
        var nudge = field.parent.add("scrollbar", undefined, 1, 0, 2);
        nudge.preferredSize = [14, 20];
        nudge.helpTip = "Lăn chuột trên thanh này để " + description + ".";
        var isNudging = false;
        nudge.onChange = function() {
            if (isNudging) return;
            isNudging = true;
            var direction = nudge.value > 1 ? 1 : -1;
            var actualStep = step;
            changeNumericField(field, actualStep, minValue, maxValue, decimals, direction);
            nudge.value = 1;
            isNudging = false;
        };
    }

    bindNumericWheel(wTxt, 0.1, 0.01, null, 2, "tăng/giảm chiều rộng");
    bindNumericWheel(hTxt, 0.1, 0.01, null, 2, "tăng/giảm chiều cao");
    bindNumericWheel(gyTxt, 0.05, 0, null, 2, "tăng/giảm khoảng cách dọc");
    bindNumericWheel(leftTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh trái");
    bindNumericWheel(topTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh trên");
    bindNumericWheel(rightTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh phải");
    bindNumericWheel(bottomTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh dưới");
    bindNumericWheel(cwTxt, 0.1, 0.01, null, 2, "tăng/giảm chiều rộng tờ");
    bindNumericWheel(chTxt, 0.1, 0.01, null, 2, "tăng/giảm chiều cao tờ");
    bindNumericWheel(frameRadiusTxt, 0.05, 0, null, 2, "tăng/giảm bán kính góc frame");
    bindNumericWheel(photoRadiusTxt, 0.05, 0, null, 2, "tăng/giảm bán kính góc ảnh");
    bindNumericWheel(strokeTxt, 0.01, 0, null, 2, "tăng/giảm độ dày viền");
    bindNumericWheel(shadowBlurTxt, 0.01, 0, null, 2, "tăng/giảm độ mờ bóng");
    bindNumericWheel(shadowOpacityTxt, 1, 0, 100, 0, "tăng/giảm độ đậm bóng");
    bindNumericWheel(shadowOffsetTxt, 0.01, 0, null, 2, "tăng/giảm độ lệch bóng");
    bindNumericWheel(bgOpacityTxt, 1, 0, 100, 0, "tăng/giảm độ trong suốt nền");

    if (win.show() !== 1) return;
    if (!srcTxt.text) {
        alert("Vui lòng chọn thư mục ảnh.");
        return;
    }

    var sourceFolder = Folder(srcTxt.text);
    if (!sourceFolder.exists) {
        alert("Không tìm thấy thư mục ảnh.");
        return;
    }

    var totalW = parseFloat(wTxt.text);
    var totalH = parseFloat(hTxt.text);
    var gapY = parseFloat(gyTxt.text);
    var border = {
        left: parseFloat(leftTxt.text),
        top: parseFloat(topTxt.text),
        right: parseFloat(rightTxt.text),
        bottom: parseFloat(bottomTxt.text)
    };
    var sheetW = parseFloat(cwTxt.text);
    var sheetH = parseFloat(chTxt.text);
    var frameRadius = parseFloat(frameRadiusTxt.text);
    var photoRadius = parseFloat(photoRadiusTxt.text);
    var strokeWidth = parseFloat(strokeTxt.text);
    var shadowBlur = parseFloat(shadowBlurTxt.text);
    var shadowOpacity = parseFloat(shadowOpacityTxt.text);
    var shadowOffset = parseFloat(shadowOffsetTxt.text);
    var res = 300;
    var skipFrame = cbSkipFrame.value;
    var useFrameRounded = cbFrameRounded.value;
    var usePhotoRounded = cbPhotoRounded.value;
    var useStroke = cbStroke.value;
    var useShadow = cbShadow.value;
    var decorMode = contentMode.selection ? contentMode.selection.index : 0;
    var useCaf = cbCaf.value;
    var cafRatio = slider.value / 100;
    var doNormalizeSheet = cbNormalizeSheet.value;
    var customColor = hexToRgb(hexTxt.text);
    var customBgOpacity = parseFloat(bgOpacityTxt.text);
    if (isNaN(customBgOpacity)) customBgOpacity = 100;

    if (!(totalW > 0 && totalH > 0 && sheetW > 0 && sheetH > 0)) {
        alert("Kích thước W/H không hợp lệ.");
        return;
    }

    var verticalSize = getFrameSize(totalW, totalH, border);
    var horizontalSize = getFrameSize(totalH, totalW, border);

    var runRoot = getOrCreateRunRoot(sourceFolder, tempTxt.text);
    var cafRoot = getOrCreateFolder(new Folder(runRoot.fsName + "/CAF"));
    var cafNgang = getOrCreateFolder(new Folder(cafRoot.fsName + "/NGANG"));
    var cafDoc = getOrCreateFolder(new Folder(cafRoot.fsName + "/DOC"));
    
    var framedRoot = getOrCreateFolder(new Folder(runRoot.fsName + "/THANH_PHAM_FRAME_PNG"));
    var framedNgang = getOrCreateFolder(new Folder(framedRoot.fsName + "/NGANG"));
    var framedDoc = getOrCreateFolder(new Folder(framedRoot.fsName + "/DOC"));
    
    var unifiedFramedRoot = getOrCreateFolder(new Folder(runRoot.fsName + "/THANH_PHAM_CHUNG"));
    var outputRoot = getOrCreateFolder(new Folder(runRoot.fsName + "/FRAME_OUTPUT"));
    
    var files = sourceFolder.getFiles(/\.(jpg|jpeg|png|tif|tiff|psd)$/i);
    if (files.length === 0) {
        alert("Không tìm thấy ảnh hợp lệ.");
        return;
    }

    var stats = {total: files.length, cafOk: 0, framedOk: 0, placed: 0, errors: []};

    // GIAI ĐOẠN 1 — CAF
    for (var i = 0; i < files.length; i++) {
        var photoDoc = null;
        try {
            photoDoc = open(files[i]);
            var isHorizontal = getDocumentOrientation(photoDoc) === "H";
            var size = skipFrame ? { contentW: isHorizontal ? totalH : totalW, contentH: isHorizontal ? totalW : totalH } : (isHorizontal ? horizontalSize : verticalSize);
            var targetWpx = Math.max(1, Math.round(size.contentW / 2.54 * res));
            var targetHpx = Math.max(1, Math.round(size.contentH / 2.54 * res));

            if (useCaf) {
                CAF_Lib.hybridProcess(photoDoc, targetWpx, targetHpx, cafRatio, res);
            } else {
                normalizeDocumentOrientation(photoDoc, isHorizontal ? "H" : "V");
                resizePhotoToTarget(photoDoc, targetWpx, targetHpx, res);
            }

            var cafFolder = isHorizontal ? cafNgang : cafDoc;
            var cafName = padNumber(i + 1, 4) + "_" + sanitizeFileStem(files[i].name) + ".psd";
            saveFlattenedPsd(photoDoc, new File(cafFolder.fsName + "/" + cafName));
            photoDoc.close(SaveOptions.DONOTSAVECHANGES);
            photoDoc = null;
            stats.cafOk++;
        } catch (e1) {
            if (photoDoc) photoDoc.close(SaveOptions.DONOTSAVECHANGES);
            stats.errors.push("CAF " + files[i].name + ": " + e1.message);
        }
    }

    // GIAI ĐOẠN 2 — TẠO FRAME & XUẤT PNG THÀNH PHẨM (NẾU KHÔNG BỎ QUA)
    if (!skipFrame) {
        var cafGroups = [
            {source: cafNgang, target: framedNgang, size: horizontalSize},
            {source: cafDoc, target: framedDoc, size: verticalSize}
        ];
        for (var g = 0; g < cafGroups.length; g++) {
            var cafList = cafGroups[g].source.getFiles(/\.psd$/i);
            for (var k = 0; k < cafList.length; k++) {
                try {
                    var framedFile = new File(
                        cafGroups[g].target.fsName + "/" + sanitizeFileStem(cafList[k].name) + "_FRAME.png"
                    );
                    var originalForFrame = findOriginalForCafFile(cafList[k].name, files);
                    createMergedFrameProductAsPNG(
                        cafList[k],
                        originalForFrame,
                        framedFile,
                        cafGroups[g].size,
                        border,
                        useFrameRounded,
                        frameRadius,
                        usePhotoRounded,
                        photoRadius,
                        decorMode,
                        contentTxt.text,
                        useStroke,
                        strokeWidth,
                        useShadow,
                        shadowBlur,
                        shadowOpacity,
                        shadowOffset,
                        res,
                        customColor,
                        customBgOpacity
                    );
                    stats.framedOk++;
                } catch (e2) {
                    stats.errors.push("FRAME " + cafList[k].name + ": " + e2.message);
                }
            }
        }
    }

    // GIAI ĐOẠN 3 — DÀN TRANG
    var allFinishedFiles = [];
    if (skipFrame) {
        var sourceNgangFiles = cafNgang.getFiles(/\.psd$/i);
        var sourceDocFiles = cafDoc.getFiles(/\.psd$/i);
        allFinishedFiles = sourceNgangFiles.concat(sourceDocFiles);
    } else {
        var sourceNgangFiles = framedNgang.getFiles(/\.png$/i);
        var sourceDocFiles = framedDoc.getFiles(/\.png$/i);
        allFinishedFiles = sourceNgangFiles.concat(sourceDocFiles);
    }

    var timeTag = makeTimeTag();
    var itemSizeObj = skipFrame ? { outerW: totalW, outerH: totalH } : { outerW: totalW, outerH: totalH };

    var sheetResult = buildFinishedSheetsDirect(
        allFinishedFiles,
        "CHUNG",
        itemSizeObj,
        sheetW,
        sheetH,
        gapY,
        res,
        doNormalizeSheet,
        totalW,
        totalH
    );

    var outputCount = 0;
    for (var s = 0; s < sheetResult.docs.length; s++) {
        var outputFile = new File(
            outputRoot.fsName + "/DAN_TRANG_" + (skipFrame ? "CAF_" : "FRAME_") + timeTag + "_" + padNumber(s + 1, 2) + ".psd"
        );
        saveResultPsd(sheetResult.docs[s], outputFile);
        outputCount++;
        stats.placed += sheetResult.counts[s];
    }

    var msg = "Hoàn thành quy trình thành công!";
    msg += "\n- Tổng ảnh: " + stats.total;
    if (!skipFrame) msg += "\n- Thành phẩm frame PNG: " + stats.framedOk;
    else msg += "\n- Trạng thái: Đã bỏ qua tạo Frame, chuyển thẳng CAF sang dàn trang.";
    msg += "\n- Xếp vào " + outputCount + " tờ in (" + stats.placed + " ảnh).";
    msg += "\n- Thư mục kết quả: " + outputRoot.fsName;
    if (stats.errors.length > 0) msg += "\n\nLỗi:\n- " + stats.errors.join("\n- ");
    alert(msg);
}

function findOriginalForCafFile(cafName, sourceFiles) {
    var match = String(cafName).match(/^(\d+)_/);
    if (match) {
        var index = parseInt(match[1], 10) - 1;
        if (index >= 0 && index < sourceFiles.length) return sourceFiles[index];
    }
    var stem = String(cafName).replace(/^\d+_/, "").replace(/\.psd$/i, "");
    for (var i = 0; i < sourceFiles.length; i++) {
        if (sanitizeFileStem(sourceFiles[i].name) === stem) return sourceFiles[i];
    }
    return null;
}

function getFrameSize(totalW, totalH, border) {
    return {
        outerW: totalW,
        outerH: totalH,
        contentW: totalW - border.left - border.right,
        contentH: totalH - border.top - border.bottom
    };
}

function createMergedFrameProductAsPNG(cafFile, originalFile, outputFile, size, border, useFrameRounded, frameRadius, usePhotoRounded, photoRadius, decorMode, contentPath, useStroke, strokeWidth, useShadow, shadowBlur, shadowOpacity, shadowOffset, res, customColor, customBgOpacity) {
    var frameDoc = null;
    try {
        frameDoc = app.documents.add(
            UnitValue(size.outerW, "cm"),
            UnitValue(size.outerH, "cm"),
            res,
            "FRAME_PRODUCT",
            NewDocumentMode.RGB,
            DocumentFill.TRANSPARENT
        );
        activateDocument(frameDoc);

        var sourceDoc = open(cafFile);
        var photo = transferToPrint(sourceDoc, frameDoc, true);
        photo.name = "PHOTO_CAF";
        moveLayerTopLeft(photo, border.left, border.top);
        if (usePhotoRounded) {
            roundPhotoCorners(frameDoc, photo, border.left, border.top, size.contentW, size.contentH, photoRadius);
        }

        var frameGroup = frameDoc.layerSets.add();
        frameGroup.name = "FRAME";

        var frameBase = makeFrameBase(frameDoc, frameGroup, size, border, useFrameRounded, frameRadius);
        
        if (decorMode > 0) {
            var bgLayer = null;
            if (decorMode === 1 && originalFile && originalFile.exists) {
                var origDoc = open(originalFile);
                bgLayer = transferToPrint(origDoc, frameDoc, true);
                bgLayer.name = "BLUR_BG_ORIGINAL";
                resizeAndCoverBackground(bgLayer, size.outerW, size.outerH, res);
                try { bgLayer.applyGaussianBlur(cmToPx(frameDoc, 0.5)); } catch (e) {}
            } else if (decorMode === 2 && contentPath) {
                bgLayer = pasteArtworkFile(File(contentPath), frameDoc, size.outerW, size.outerH);
                bgLayer.name = "FRAME_DECOR";
            } else if (decorMode === 3) {
                bgLayer = makeCustomColorBackground(frameDoc, size, customColor, customBgOpacity);
                bgLayer.name = "FRAME_CUSTOM_COLOR_BG";
            }

            if (bgLayer) {
                bgLayer.move(frameGroup, ElementPlacement.INSIDE);
                bgLayer.move(frameBase, ElementPlacement.PLACEBEFORE);
                frameDoc.activeLayer = bgLayer;
                applyClippingMask(bgLayer);
            }
        }

        if (useStroke) {
            var strokeLayer = makeFrameStroke(frameDoc, size, useFrameRounded, frameRadius, strokeWidth);
            strokeLayer.name = "FRAME_STROKE";
            strokeLayer.move(frameGroup, ElementPlacement.INSIDE);
        }
        if (useShadow) {
            var shadowLayer = makeFrameShadow(frameDoc, size, border, useFrameRounded, frameRadius, shadowBlur, shadowOpacity, shadowOffset);
            shadowLayer.name = "FRAME_SHADOW";
            shadowLayer.move(frameGroup, ElementPlacement.INSIDE);
            shadowLayer.move(frameBase, ElementPlacement.PLACEAFTER);
        }

        frameGroup.move(photo, ElementPlacement.PLACEBEFORE);
        savePngFile(frameDoc, outputFile);
    } finally {
        if (frameDoc) frameDoc.close(SaveOptions.DONOTSAVECHANGES);
    }
}

function savePngFile(doc, file) {
    activateDocument(doc);
    var options = new PNGSaveOptions();
    options.compression = 9;
    options.interlaced = false;
    doc.saveAs(file, options, true, Extension.LOWERCASE);
}

function makeFrameBase(doc, frameGroup, size, border, rounded, radius) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    layer.name = "FRAME_BASE_WHITE";
    doc.activeLayer = layer;
    var white = new SolidColor();
    white.rgb.red = 255; white.rgb.green = 255; white.rgb.blue = 255;
    var outerPoints = rounded ? makeRoundedRectPoints(0, 0, size.outerW, size.outerH, Math.min(radius, Math.min(size.outerW, size.outerH) / 2), 12) : [[0, 0], [size.outerW, 0], [size.outerW, size.outerH], [0, size.outerH]];
    var innerRadius = rounded ? Math.max(0, radius - Math.min(border.left, border.top, border.right, border.bottom)) : 0;
    var innerPoints = rounded ? makeRoundedRectPoints(border.left, border.top, size.contentW, size.contentH, Math.min(innerRadius, Math.min(size.contentW, size.contentH) / 2), 12) : [[border.left, border.top], [border.left + size.contentW, border.top], [border.left + size.contentW, border.top + size.contentH], [border.left, border.top + size.contentH]];
    doc.selection.select(cmPointsToPixels(doc, outerPoints));
    doc.selection.fill(white);
    doc.selection.deselect();
    doc.selection.select(cmPointsToPixels(doc, innerPoints));
    doc.selection.clear();
    doc.selection.deselect();
    layer.move(frameGroup, ElementPlacement.INSIDE);
    return layer;
}

function makeCustomColorBackground(doc, size, customColor, opacityVal) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    doc.activeLayer = layer;
    var col = new SolidColor();
    col.rgb.red = customColor.r; col.rgb.green = customColor.g; col.rgb.blue = customColor.b;
    doc.selection.selectAll();
    doc.selection.fill(col);
    doc.selection.deselect();
    layer.opacity = opacityVal;
    return layer;
}

function resizeAndCoverBackground(layer, targetWcm, targetHcm, res) {
    var curW = layer.bounds[2].as("cm") - layer.bounds[0].as("cm");
    var curH = layer.bounds[3].as("cm") - layer.bounds[1].as("cm");
    if (curW <= 0 || curH <= 0) return;
    var scaleW = targetWcm / curW;
    var scaleH = targetHcm / curH;
    var scale = Math.max(scaleW, scaleH) * 100;
    layer.resize(scale, scale, AnchorPosition.MIDDLECENTER);
    moveLayerTopLeft(layer, 0, 0);
}

function makeFrameStroke(doc, size, rounded, radius, strokeWidth) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    doc.activeLayer = layer;
    var gray = new SolidColor();
    gray.rgb.red = 145; gray.rgb.green = 145; gray.rgb.blue = 145;
    var points = rounded ? makeRoundedRectPoints(0, 0, size.outerW, size.outerH, Math.min(radius, Math.min(size.outerW, size.outerH) / 2), 12) : [[0, 0], [size.outerW, 0], [size.outerW, size.outerH], [0, size.outerH]];
    doc.selection.select(cmPointsToPixels(doc, points));
    doc.selection.stroke(gray, Math.max(1, cmToPx(doc, strokeWidth)), StrokeLocation.INSIDE);
    doc.selection.deselect();
    return layer;
}

function makeFrameShadow(doc, size, border, rounded, radius, blurCm, opacity, offsetCm) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    doc.activeLayer = layer;
    var black = new SolidColor();
    black.rgb.red = 0; black.rgb.green = 0; black.rgb.blue = 0;
    var outerPoints = rounded ? makeRoundedRectPoints(0, 0, size.outerW, size.outerH, Math.min(radius, Math.min(size.outerW, size.outerH) / 2), 12) : [[0, 0], [size.outerW, 0], [size.outerW, size.outerH], [0, size.outerH]];
    var innerRadius = rounded ? Math.max(0, radius - Math.min(border.left, border.top, border.right, border.bottom)) : 0;
    var innerPoints = rounded ? makeRoundedRectPoints(border.left, border.top, size.contentW, size.contentH, Math.min(innerRadius, Math.min(size.contentW, size.contentH) / 2), 12) : [[border.left, border.top], [border.left + size.contentW, border.top], [border.left + size.contentW, border.top + size.contentH], [border.left, border.top + size.contentH]];
    doc.selection.select(cmPointsToPixels(doc, outerPoints));
    doc.selection.fill(black);
    doc.selection.deselect();
    doc.selection.select(cmPointsToPixels(doc, innerPoints));
    doc.selection.clear();
    doc.selection.deselect();
    try { layer.applyGaussianBlur(Math.max(0.1, cmToPx(doc, blurCm))); } catch (ignoreBlur) {}
    layer.opacity = opacity;
    layer.translate(new UnitValue(offsetCm, "cm"), new UnitValue(offsetCm, "cm"));
    return layer;
}

function buildFinishedSheetsDirect(files, orientationName, size, sheetW, sheetH, gapY, res, doNormalizeSheet, targetW, targetH) {
    var docs = [];
    var counts = [];
    var sheetIndex = 1;
    var sheet = createPrintSheet(sheetW, sheetH, res, orientationName, sheetIndex);
    docs.push(sheet);
    counts.push(0);
    var curX = 0;
    var curY = 0;
    var rowHeight = 0;
    var rowItems = [];
    var eps = 0.01;

    for (var i = 0; i < files.length; i++) {
        var docToProc = open(files[i]);
        activateDocument(docToProc);

        if (doNormalizeSheet) {
            var curW = docToProc.width.as("cm");
            var curH = docToProc.height.as("cm");
            if (Math.abs(curW - targetH) < 0.1 && Math.abs(curH - targetW) < 0.1) {
                docToProc.rotateCanvas(90);
            }
        }

        var itemW = docToProc.width.as("cm");
        var itemH = docToProc.height.as("cm");

        if (curX > 0 && curX + itemW > sheetW + eps) {
            justifyFrameRow(rowItems, sheetW, sheet);
            curX = 0;
            curY += rowHeight + gapY;
            rowHeight = 0;
            rowItems = [];
        }
        if (curX + itemW > sheetW + eps || curY + itemH > sheetH + eps) {
            justifyFrameRow(rowItems, sheetW, sheet);
            sheetIndex++;
            sheet = createPrintSheet(sheetW, sheetH, res, orientationName, sheetIndex);
            docs.push(sheet);
            counts.push(0);
            curX = 0;
            curY = 0;
            rowHeight = 0;
            rowItems = [];
        }

        var layer = transferToPrint(docToProc, sheet, false);
        layer.name = "ITEM_" + padNumber(i + 1, 4);
        moveLayerTopLeft(layer, curX, curY);
        rowItems.push({group: layer, width: itemW, height: itemH});
        curX += itemW;
        if (itemH > rowHeight) rowHeight = itemH;
        counts[counts.length - 1]++;
    }
    justifyFrameRow(rowItems, sheetW, sheet);
    return {docs: docs, counts: counts};
}

function createPrintSheet(sheetW, sheetH, res, orientationName, index) {
    var doc = app.documents.add(
        UnitValue(sheetW, "cm"),
        UnitValue(sheetH, "cm"),
        res,
        "DAN_TRANG_" + orientationName + "_" + index
    );
    activateDocument(doc);
    return doc;
}

function roundPhotoCorners(doc, photo, x, y, w, h, radius) {
    activateDocument(doc);
    doc.activeLayer = photo;
    var r = Math.min(radius, Math.min(w, h) / 2);
    doc.selection.select(cmPointsToPixels(doc, makeRoundedRectPoints(x, y, w, h, r, 10)));
    doc.selection.invert();
    doc.selection.clear();
    doc.selection.deselect();
}

function makeRoundedRectPoints(x, y, w, h, r, segments) {
    if (r <= 0) return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
    var points = [];
    addArc(points, x + r, y + r, r, 180, 270, segments);
    addArc(points, x + w - r, y + r, r, 270, 360, segments);
    addArc(points, x + w - r, y + h - r, r, 0, 90, segments);
    addArc(points, x + r, y + h - r, r, 90, 180, segments);
    return points;
}

function addArc(points, cx, cy, r, startDeg, endDeg, segments) {
    for (var i = 0; i <= segments; i++) {
        var deg = startDeg + (endDeg - startDeg) * i / segments;
        var rad = deg * Math.PI / 180;
        points.push([cx + r * Math.cos(rad), cy + r * Math.sin(rad)]);
    }
}

function cmToPx(doc, cm) { return (cm / 2.54) * doc.resolution; }
function cmPointsToPixels(doc, points) {
    var result = [];
    for (var i = 0; i < points.length; i++) {
        result.push([cmToPx(doc, points[i][0]), cmToPx(doc, points[i][1])]);
    }
    return result;
}

function pasteArtworkFile(file, printDoc, outerW, outerH) {
    if (!file.exists) throw new Error("Không tìm thấy file: " + file.fsName);
    var artDoc = open(file);
    try {
        activateDocument(artDoc);
        if (artDoc.layers.length > 1) artDoc.flatten();
        artDoc.selection.selectAll();
        artDoc.selection.copy();
        activateDocument(printDoc);
        var layer = printDoc.paste();
        var currentW = layer.bounds[2].as("cm") - layer.bounds[0].as("cm");
        var currentH = layer.bounds[3].as("cm") - layer.bounds[1].as("cm");
        if (currentW > 0 && currentH > 0) {
            layer.resize(outerW / currentW * 100, outerH / currentH * 100, AnchorPosition.MIDDLECENTER);
        }
        moveLayerTopLeft(layer, 0, 0);
        return layer;
    } finally {
        artDoc.close(SaveOptions.DONOTSAVECHANGES);
    }
}

function transferToPrint(sourceDoc, targetDoc, copyMerged) {
    activateDocument(sourceDoc);
    if (copyMerged === true && sourceDoc.layers.length > 1) sourceDoc.flatten();
    sourceDoc.selection.selectAll();
    sourceDoc.selection.copy();
    sourceDoc.close(SaveOptions.DONOTSAVECHANGES);
    activateDocument(targetDoc);
    return targetDoc.paste();
}

function moveLayerTopLeft(layer, x, y) {
    var left = layer.bounds[0].as("cm");
    var top = layer.bounds[1].as("cm");
    layer.translate(new UnitValue(x - left, "cm"), new UnitValue(y - top, "cm"));
}

function justifyFrameRow(items, totalW, sheetDoc) {
    if (!items || items.length <= 1) return;
    activateDocument(sheetDoc);
    var sumW = 0;
    for (var i = 0; i < items.length; i++) sumW += items[i].width;
    var gap = (totalW - sumW) / (items.length - 1);
    var x = 0;
    for (var j = 0; j < items.length; j++) {
        var currentLeft = items[j].group.bounds[0].as("cm");
        items[j].group.translate(new UnitValue(x - currentLeft, "cm"), new UnitValue(0, "cm"));
        x += items[j].width + gap;
    }
}

function normalizeDocumentOrientation(doc, expected) {
    if (getDocumentOrientation(doc) !== expected) doc.rotateCanvas(90);
}

function getDocumentOrientation(doc) {
    return doc.width.as("px") >= doc.height.as("px") ? "H" : "V";
}

function resizePhotoToTarget(doc, targetWpx, targetHpx, res) {
    var sw = doc.width.as("px");
    var sh = doc.height.as("px");
    var sourceRatio = sw / sh;
    var targetRatio = targetWpx / targetHpx;
    if (Math.abs(sourceRatio - targetRatio) > 0.0001) {
        if (sourceRatio > targetRatio) {
            doc.resizeCanvas(new UnitValue(sw, "px"), new UnitValue(sw / targetRatio, "px"), AnchorPosition.MIDDLECENTER);
        } else {
            doc.resizeCanvas(new UnitValue(sh * targetRatio, "px"), new UnitValue(sh, "px"), AnchorPosition.MIDDLECENTER);
        }
    }
    doc.resizeImage(new UnitValue(targetWpx, "px"), new UnitValue(targetHpx, "px"), res, ResampleMethod.BICUBIC);
}

function saveFlattenedPsd(doc, file) {
    activateDocument(doc);
    var options = new PhotoshopSaveOptions();
    options.layers = false;
    options.embedColorProfile = true;
    doc.saveAs(file, options, true, Extension.LOWERCASE);
}

function saveResultPsd(doc, file) {
    activateDocument(doc);
    var options = new PhotoshopSaveOptions();
    options.layers = true;
    options.embedColorProfile = true;
    doc.saveAs(file, options, true, Extension.LOWERCASE);
}

function activateDocument(doc) {
    if (!doc) return;
    app.activeDocument = doc;
    try { doc.activate(); } catch (ignore) {}
}

function getOrCreateRunRoot(sourceFolder, requestedPath) {
    var base = requestedPath ? Folder(requestedPath) : new Folder(sourceFolder.fsName + "/FRAME_RUN");
    getOrCreateFolder(base);
    var run = new Folder(base.fsName + "/RUN_" + makeTimeTag());
    return getOrCreateFolder(run);
}

function getOrCreateFolder(folder) {
    if (!folder.exists && !folder.create()) {
        throw new Error("Không thể tạo thư mục: " + folder.fsName);
    }
    return folder;
}

function sanitizeFileStem(name) {
    var stem = String(name).replace(/\.[^\.]+$/, "");
    return stem.replace(/[\/\:\*\?\"\<\>\|]/g, "_");
}

function padNumber(n, width) {
    var s = String(n);
    while (s.length < width) s = "0" + s;
    return s;
}

function makeTimeTag() {
    var d = new Date();
    return d.getFullYear() + "_" + padNumber(d.getMonth() + 1, 2) + "_" +
        padNumber(d.getDate(), 2) + "_" + padNumber(d.getHours(), 2) +
        padNumber(d.getMinutes(), 2) + padNumber(d.getSeconds(), 2);
}

main();