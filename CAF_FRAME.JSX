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
    var win = new Window("dialog", "Xếp ảnh thành phẩm — CAF và Frame");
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
    tempTxt.helpTip = "Có thể để trống để lưu thư mục RUN_... cạnh thư mục ảnh nguồn.";
    var tempBtn = tempG.add("button", undefined, "Chọn…");
    tempBtn.preferredSize = [72, -1];

    var reuseCafG = gSource.add("group");
    reuseCafG.orientation = "row";
    reuseCafG.alignChildren = ["left", "center"];
    var cbUseExistingCaf = reuseCafG.add("checkbox", undefined, "Tạo frame từ CAF có sẵn");
    cbUseExistingCaf.value = false;
    cbUseExistingCaf.helpTip = "Dùng trực tiếp PSD CAF đã có trong thư mục NGANG/DOC, không chạy lại CAF.";

    var cafReuseG = gSource.add("group");
    cafReuseG.orientation = "row";
    cafReuseG.alignChildren = ["fill", "center"];
    var cafReuseLabel = cafReuseG.add("statictext", undefined, "Thư mục CAF:");
    cafReuseLabel.preferredSize = [125, -1];
    var cafReuseTxt = cafReuseG.add("edittext", undefined, "");
    cafReuseTxt.characters = 34;
    cafReuseTxt.helpTip = "Chọn thư mục CAF có hai thư mục con NGANG và DOC.";
    var cafReuseBtn = cafReuseG.add("button", undefined, "Chọn…");
    cafReuseBtn.preferredSize = [72, -1];
    cafReuseG.enabled = false;

    cafReuseG.helpTip = "Chọn thư mục CAF có hai thư mục con NGANG và DOC.";

    // =========================================================
    // 2. KÍCH THƯỚC THÀNH PHẨM
    // =========================================================
    var gTarget = win.add("panel", undefined, "2. Kích thước ngoài của ảnh thành phẩm (cm)");
    gTarget.orientation = "column";
    gTarget.alignChildren = "fill";
    gTarget.helpTip = "Nhập kích thước ngoài cùng của thành phẩm, bao gồm cả frame.";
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
    targetG.add("statictext", undefined, "cm");

    // =========================================================
    // 3. FRAME VÀ NỀN
    // =========================================================
    var gFrame = win.add("panel", undefined, "3. Frame và nền ảnh");
    gFrame.orientation = "column";
    gFrame.alignChildren = "fill";
    gFrame.spacing = 6;

    var cbSkipFrame = gFrame.add("checkbox", undefined, "Không tạo frame (chỉ xử lý CAF và xuất ảnh nền)");
    cbSkipFrame.value = false;

    var gBorder = gFrame.add("panel", undefined, "Độ dày frame theo từng cạnh (cm)");
    gBorder.orientation = "column";
    gBorder.alignChildren = "fill";
    gBorder.spacing = 4;
    gBorder.helpTip = "Các cạnh bật Liên kết sẽ dùng chung giá trị. Tắt Liên kết để nhập riêng.";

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

    var frameEffectPanel = frameDetailsGroup.add("panel", undefined, "Viền Frame và bóng nội dung");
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
    var cbShadow = effectG.add("checkbox", undefined, "Đổ bóng nội dung ảnh");
    cbShadow.value = false;

    var frameStrokeColorG = frameEffectPanel.add("group");
    frameStrokeColorG.orientation = "row";
    frameStrokeColorG.alignChildren = ["left", "center"];
    var frameStrokeColorLabel = frameStrokeColorG.add("statictext", undefined, "Màu viền Frame HEX:");
    frameStrokeColorLabel.preferredSize = [125, -1];
    var frameStrokeColorTxt = frameStrokeColorG.add("edittext", undefined, "919191");
    frameStrokeColorTxt.characters = 8;
    frameStrokeColorTxt.helpTip = "Màu của đường viền bao quanh Frame.";

    var effectG2 = frameEffectPanel.add("group");
    effectG2.orientation = "row";
    effectG2.alignChildren = ["left", "center"];
    effectG2.add("statictext", undefined, "Độ mờ bóng nội dung:");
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
    colorCustomG.add("statictext", undefined, "Độ đậm nền (Opacity):");
    var bgOpacityTxt = colorCustomG.add("edittext", undefined, "100");
    bgOpacityTxt.characters = 5;
    colorCustomG.add("statictext", undefined, "%");

    var contentStrokePanel = frameDetailsGroup.add("panel", undefined, "Viền nội dung ảnh");
    contentStrokePanel.orientation = "column";
    contentStrokePanel.alignChildren = "fill";
    var contentStrokeG = contentStrokePanel.add("group");
    contentStrokeG.orientation = "row";
    contentStrokeG.alignChildren = ["left", "center"];
    var cbContentStroke = contentStrokeG.add("checkbox", undefined, "Tạo viền cho nội dung ảnh");
    cbContentStroke.value = false;
    contentStrokeG.add("statictext", undefined, "Độ dày:");
    var contentStrokeWidthTxt = contentStrokeG.add("edittext", undefined, "0.03");
    contentStrokeWidthTxt.characters = 6;
    contentStrokeG.add("statictext", undefined, "cm");

    var contentStrokeColorG = contentStrokePanel.add("group");
    contentStrokeColorG.orientation = "row";
    contentStrokeColorG.alignChildren = ["left", "center"];
    var contentStrokeColorLabel = contentStrokeColorG.add("statictext", undefined, "Màu viền nội dung HEX:");
    contentStrokeColorLabel.preferredSize = [90, -1];
    var contentStrokeColorTxt = contentStrokeColorG.add("edittext", undefined, "FFFFFF");
    contentStrokeColorTxt.characters = 8;
    contentStrokeColorTxt.helpTip = "Nhập mã màu HEX, ví dụ: FFFFFF hoặc 333333.";

    cbSkipFrame.onClick = function() {
        var isSkipped = cbSkipFrame.value;
        gBorder.enabled = !isSkipped;
        frameDetailsGroup.enabled = !isSkipped;
    };

    // =========================================================
    // 4. CONTENT-AWARE FILL (CAF)
    // =========================================================
    var gCaf = win.add("panel", undefined, "4. Mở rộng nền ảnh — Content-Aware Fill (CAF)");
    gCaf.orientation = "column";
    gCaf.alignChildren = "fill";
    var cbCaf = gCaf.add("checkbox", undefined, "Bật chế độ CAF nâng cao");
    cbCaf.value = true;
    cbCaf.helpTip = "Thanh trượt điều chỉnh ưu tiên giữ ảnh gốc hoặc cho phép cắt ảnh.";
    var cbSaveCaf = gCaf.add("checkbox", undefined, "Lưu PSD CAF trung gian để dùng lại");
    cbSaveCaf.value = false;
    cbSaveCaf.helpTip = "Chỉ cần bật khi chạy CAF riêng và muốn lưu PSD để kiểm tra hoặc dùng lại.";
    gCaf.helpTip = "Thanh trượt điều chỉnh ưu tiên giữ ảnh gốc hoặc cho phép cắt ảnh. Mặc định CAF không được lưu thành PSD.";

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
    cbSaveCaf.onClick = function() {
        if (cbSaveCaf.value && !cbCaf.value) cbCaf.value = true;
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
    cafReuseBtn.onClick = function() {
        var f = Folder.selectDialog("Chọn thư mục CAF có sẵn");
        if (f) cafReuseTxt.text = f.fsName;
    };
    cbUseExistingCaf.onClick = function() {
        cafReuseG.enabled = cbUseExistingCaf.value;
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

        var nudge = field.parent.add("scrollbar", undefined, 1, 0, 2);
        nudge.preferredSize = [14, 20];
        nudge.helpTip = "Lăn chuột trên thanh này để " + description + ".";
        var isNudging = false;
        nudge.onChange = function() {
            if (isNudging) return;
            isNudging = true;
            var direction = nudge.value > 1 ? 1 : -1;
            changeNumericField(field, step, minValue, maxValue, decimals, direction);
            nudge.value = 1;
            isNudging = false;
        };
    }

    bindNumericWheel(wTxt, 0.1, 0.01, null, 2, "tăng/giảm chiều rộng");
    bindNumericWheel(hTxt, 0.1, 0.01, null, 2, "tăng/giảm chiều cao");
    bindNumericWheel(leftTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh trái");
    bindNumericWheel(topTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh trên");
    bindNumericWheel(rightTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh phải");
    bindNumericWheel(bottomTxt, 0.05, 0, null, 2, "tăng/giảm độ dày cạnh dưới");
    bindNumericWheel(frameRadiusTxt, 0.05, 0, null, 2, "tăng/giảm bán kính góc frame");
    bindNumericWheel(photoRadiusTxt, 0.05, 0, null, 2, "tăng/giảm bán kính góc ảnh");
    bindNumericWheel(strokeTxt, 0.01, 0, null, 2, "tăng/giảm độ dày viền frame");
    bindNumericWheel(contentStrokeWidthTxt, 0.01, 0, null, 2, "tăng/giảm độ dày viền nội dung");
    bindNumericWheel(shadowBlurTxt, 0.01, 0, null, 2, "tăng/giảm độ mờ bóng");
    bindNumericWheel(shadowOpacityTxt, 1, 0, 100, 0, "tăng/giảm độ đậm bóng");
    bindNumericWheel(shadowOffsetTxt, 0.01, 0, null, 2, "tăng/giảm độ lệch bóng");
    bindNumericWheel(bgOpacityTxt, 1, 0, 100, 0, "tăng/giảm độ trong suốt nền");

    if (win.show() !== 1) return;

    var useExistingCaf = cbUseExistingCaf.value;
    var sourceFolder = null;
    if (srcTxt.text) {
        sourceFolder = Folder(srcTxt.text);
        if (!sourceFolder.exists) {
            alert("Không tìm thấy thư mục ảnh.");
            return;
        }
    } else if (!useExistingCaf) {
        alert("Vui lòng chọn thư mục ảnh.");
        return;
    }

    var existingCafInfo = null;
    if (useExistingCaf) {
        if (!cafReuseTxt.text) {
            alert("Vui lòng chọn thư mục CAF có sẵn.");
            return;
        }
        existingCafInfo = resolveExistingCafRoot(Folder(cafReuseTxt.text));
        if (!existingCafInfo) {
            alert("Thư mục CAF không hợp lệ. Hãy chọn thư mục có hai thư mục con NGANG và DOC.");
            return;
        }
        if (cbSkipFrame.value) {
            alert("Chế độ dùng CAF có sẵn cần bật chức năng tạo Frame. Hãy bỏ chọn ‘Không tạo frame’.");
            return;
        }
    }

    var totalW = parseFloat(wTxt.text);
    var totalH = parseFloat(hTxt.text);
    var border = {
        left: parseFloat(leftTxt.text),
        top: parseFloat(topTxt.text),
        right: parseFloat(rightTxt.text),
        bottom: parseFloat(bottomTxt.text)
    };
    var frameRadius = parseFloat(frameRadiusTxt.text);
    var photoRadius = parseFloat(photoRadiusTxt.text);
    var strokeWidth = parseFloat(strokeTxt.text);
    var shadowBlur = parseFloat(shadowBlurTxt.text);
    var shadowOpacity = parseFloat(shadowOpacityTxt.text);
    var shadowOffset = parseFloat(shadowOffsetTxt.text);
    var contentStrokeWidth = parseFloat(contentStrokeWidthTxt.text);
    var res = 300;
    var skipFrame = cbSkipFrame.value;
    var useFrameRounded = cbFrameRounded.value;
    var usePhotoRounded = cbPhotoRounded.value;
    var useStroke = cbStroke.value;
    var useShadow = cbShadow.value;
    var useContentStroke = cbContentStroke.value;
    var decorMode = contentMode.selection ? contentMode.selection.index : 0;
    var useCaf = cbCaf.value;
    var saveCafIntermediate = cbSaveCaf.value;
    var cafRatio = slider.value / 100;
    var customColor = hexToRgb(hexTxt.text);
    var frameStrokeColor = hexToRgb(frameStrokeColorTxt.text);
    var contentStrokeColor = hexToRgb(contentStrokeColorTxt.text);
    var customBgOpacity = parseFloat(bgOpacityTxt.text);
    if (isNaN(customBgOpacity)) customBgOpacity = 100;
    customBgOpacity = Math.max(0, Math.min(100, customBgOpacity));

    if (!(totalW > 0 && totalH > 0)) {
        alert("Kích thước Rộng/Cao không hợp lệ.");
        return;
    }

    var verticalSize = getFrameSize(totalW, totalH, border);
    var horizontalSize = getFrameSize(totalH, totalW, border);

    var runBaseFolder = sourceFolder || getRunBaseFromCaf(existingCafInfo.root);
    var runRoot = getOrCreateRunRoot(runBaseFolder, tempTxt.text);
    var cafRoot = null;
    var cafNgang = null;
    var cafDoc = null;
    var cafFoldersCreated = false;

    if (useExistingCaf) {
        cafRoot = existingCafInfo.root;
        cafNgang = existingCafInfo.ngang;
        cafDoc = existingCafInfo.doc;
    }

    function getCafOutputFolder(isHorizontal) {
        if (!cafRoot) {
            cafRoot = getOrCreateFolder(new Folder(runRoot.fsName + "/CAF"));
            cafNgang = getOrCreateFolder(new Folder(cafRoot.fsName + "/NGANG"));
            cafDoc = getOrCreateFolder(new Folder(cafRoot.fsName + "/DOC"));
            cafFoldersCreated = true;
        }
        return isHorizontal ? cafNgang : cafDoc;
    }

    var framedRoot = null;
    var framedNgang = null;
    var framedDoc = null;
    var framedFoldersCreated = false;

    function getFrameOutputFolder(isHorizontal) {
        if (!framedRoot) {
            framedRoot = getOrCreateFolder(runRoot);
            framedFoldersCreated = true;
        }
        if (isHorizontal) {
            if (!framedNgang) framedNgang = getOrCreateFolder(new Folder(framedRoot.fsName + "/NGANG"));
            return framedNgang;
        }
        if (!framedDoc) framedDoc = getOrCreateFolder(new Folder(framedRoot.fsName + "/DOC"));
        return framedDoc;
    }

    var files = sourceFolder ? sourceFolder.getFiles(/\.(jpg|jpeg|png|tif|tiff|psd)$/i) : [];
    if (!useExistingCaf && files.length === 0) {
        alert("Không tìm thấy ảnh hợp lệ.");
        return;
    }
    if (useExistingCaf && decorMode === 1 && files.length === 0) {
        alert("Bạn đang dùng nền làm mờ từ ảnh gốc. Hãy chọn thêm thư mục ảnh nguồn để script tìm ảnh gốc tương ứng.");
        return;
    }

    var cafCount = useExistingCaf ? (countPsdFiles(cafNgang) + countPsdFiles(cafDoc)) : files.length;
    if (useExistingCaf && cafCount === 0) {
        alert("Không tìm thấy file PSD trong hai thư mục NGANG và DOC.");
        return;
    }

    var stats = {total: cafCount, cafOk: 0, framedOk: 0, errors: []};

    // GIAI ĐOẠN 1 — CAF VÀ XỬ LÝ TRỰC TIẾP
    if (!useExistingCaf) for (var i = 0; i < files.length; i++) {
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
            stats.cafOk++;

            var cafName = padNumber(i + 1, 4) + "_" + sanitizeFileStem(files[i].name) + ".psd";
            if (skipFrame) {
                if (saveCafIntermediate) {
                    var cafFolder = getCafOutputFolder(isHorizontal);
                    saveFlattenedPsd(photoDoc, new File(cafFolder.fsName + "/" + cafName));
                }
                photoDoc.close(SaveOptions.DONOTSAVECHANGES);
                photoDoc = null;
            } else {
                if (saveCafIntermediate) {
                    var cafFolderForFrame = getCafOutputFolder(isHorizontal);
                    saveFlattenedPsd(photoDoc, new File(cafFolderForFrame.fsName + "/" + cafName));
                }
                var directFrameFolder = getFrameOutputFolder(isHorizontal);
                var directFrameFile = new File(directFrameFolder.fsName + "/" + sanitizeFileStem(cafName) + "_FRAME.png");
                createMergedFrameProductAsPNG(
                    photoDoc,
                    files[i],
                    directFrameFile,
                    isHorizontal ? horizontalSize : verticalSize,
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
                    customBgOpacity,
                    frameStrokeColor,
                    useContentStroke,
                    contentStrokeWidth,
                    contentStrokeColor
                );
                photoDoc = null;
                stats.framedOk++;
            }
        } catch (e1) {
            if (photoDoc) photoDoc.close(SaveOptions.DONOTSAVECHANGES);
            stats.errors.push("ẢNH " + files[i].name + ": " + e1.message);
        }
    }

    if (useExistingCaf) stats.cafOk = stats.total;

    // GIAI ĐOẠN 2 — TẠO FRAME TỪ CAF CÓ SẴN
    if (useExistingCaf && !skipFrame) {
        var cafGroups = [
            {source: cafNgang, size: horizontalSize, horizontal: true},
            {source: cafDoc, size: verticalSize, horizontal: false}
        ];
        for (var g = 0; g < cafGroups.length; g++) {
            var cafList = cafGroups[g].source.getFiles(/\.psd$/i);
            for (var k = 0; k < cafList.length; k++) {
                try {
                    var existingFrameFolder = getFrameOutputFolder(cafGroups[g].horizontal);
                    var framedFile = new File(
                        existingFrameFolder.fsName + "/" + sanitizeFileStem(cafList[k].name) + "_FRAME.png"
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
                        customBgOpacity,
                        frameStrokeColor,
                        useContentStroke,
                        contentStrokeWidth,
                        contentStrokeColor
                    );
                    stats.framedOk++;
                } catch (e2) {
                    stats.errors.push("FRAME " + cafList[k].name + ": " + e2.message);
                }
            }
        }
    }

    if (cafFoldersCreated) {
        removeEmptyFolder(cafNgang);
        removeEmptyFolder(cafDoc);
        removeEmptyFolder(cafRoot);
    }
    if (framedFoldersCreated) {
        removeEmptyFolder(framedNgang);
        removeEmptyFolder(framedDoc);
        removeEmptyFolder(framedRoot);
    }
    removeEmptyFolder(runRoot);

    var msg = useExistingCaf ? "Hoàn thành tạo Frame từ CAF có sẵn!" : "Hoàn thành quy trình CAF và Frame!";
    msg += "\n- Tổng ảnh: " + stats.total;
    msg += useExistingCaf ? "\n- CAF đã sử dụng: " + stats.cafOk : "\n- CAF xử lý thành công: " + stats.cafOk;
    if (!skipFrame) msg += "\n- Thành phẩm Frame PNG: " + stats.framedOk;
    else msg += saveCafIntermediate ? "\n- Đã lưu PSD CAF trung gian." : "\n- Không lưu PSD CAF trung gian.";
    if (runRoot.exists) msg += "\n- Thư mục kết quả: " + runRoot.fsName;
    else msg += "\n- Không có tệp đầu ra nên không giữ lại thư mục rỗng.";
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

function createMergedFrameProductAsPNG(cafFile, originalFile, outputFile, size, border, useFrameRounded, frameRadius, usePhotoRounded, photoRadius, decorMode, contentPath, useStroke, strokeWidth, useShadow, shadowBlur, shadowOpacity, shadowOffset, res, customColor, customBgOpacity, frameStrokeColor, useContentStroke, contentStrokeWidth, contentStrokeColor) {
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

        var sourceDoc = (cafFile instanceof File) ? open(cafFile) : cafFile;
        var photo = transferToPrint(sourceDoc, frameDoc, true);
        photo.name = "PHOTO_CAF";
        moveLayerTopLeft(photo, border.left, border.top);
        if (usePhotoRounded) {
            roundPhotoCorners(frameDoc, photo, border.left, border.top, size.contentW, size.contentH, photoRadius);
        }

        var frameGroup = frameDoc.layerSets.add();
        frameGroup.name = "FRAME";

        var contentCornerRadius = usePhotoRounded ? photoRadius : 0;
        var frameBase = makeFrameBase(frameDoc, frameGroup, size, border, useFrameRounded, frameRadius, contentCornerRadius);
        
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
                bgLayer.opacity = customBgOpacity;
                bgLayer.move(frameGroup, ElementPlacement.INSIDE);
                bgLayer.move(frameBase, ElementPlacement.PLACEBEFORE);
                frameDoc.activeLayer = bgLayer;
                applyClippingMask(bgLayer);
            }
        }
        if (!bgLayer) frameBase.opacity = customBgOpacity;

        if (useStroke) {
            var strokeLayer = makeFrameStroke(frameDoc, size, useFrameRounded, frameRadius, strokeWidth, frameStrokeColor);
            strokeLayer.name = "FRAME_STROKE";
            strokeLayer.move(frameGroup, ElementPlacement.INSIDE);
        }
        if (useContentStroke) {
            var contentStrokeLayer = makeContentStroke(frameDoc, size, border, usePhotoRounded, contentCornerRadius, contentStrokeWidth, contentStrokeColor);
            contentStrokeLayer.name = "CONTENT_STROKE";
            // Đưa viền nội dung ra ngoài group để đặt trực tiếp trên layer ảnh ở cuối hàm.
        }

        if (useShadow) {
            var shadowLayer = makeContentShadow(frameDoc, size, border, contentCornerRadius, shadowBlur, shadowOpacity, shadowOffset);
            shadowLayer.name = "CONTENT_SHADOW";
        }

        if (useContentStroke) {
            contentStrokeLayer.move(photo, ElementPlacement.PLACEBEFORE);
        }
        if (useShadow) {
            shadowLayer.move(photo, ElementPlacement.PLACEAFTER);
            frameGroup.move(shadowLayer, ElementPlacement.PLACEAFTER);
        } else {
            frameGroup.move(photo, ElementPlacement.PLACEAFTER);
        }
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

function makeFrameBase(doc, frameGroup, size, border, rounded, radius, contentRadius) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    layer.name = "FRAME_BASE_WHITE";
    doc.activeLayer = layer;
    var white = new SolidColor();
    white.rgb.red = 255; white.rgb.green = 255; white.rgb.blue = 255;
    var outerPoints = rounded ? makeRoundedRectPoints(0, 0, size.outerW, size.outerH, Math.min(radius, Math.min(size.outerW, size.outerH) / 2), 12) : [[0, 0], [size.outerW, 0], [size.outerW, size.outerH], [0, size.outerH]];
    var innerRadius = Math.min(Math.max(0, contentRadius || 0), Math.min(size.contentW, size.contentH) / 2);
    var innerPoints = innerRadius > 0 ? makeRoundedRectPoints(border.left, border.top, size.contentW, size.contentH, innerRadius, 12) : [[border.left, border.top], [border.left + size.contentW, border.top], [border.left + size.contentW, border.top + size.contentH], [border.left, border.top + size.contentH]];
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

function makeFrameStroke(doc, size, rounded, radius, strokeWidth, strokeColor) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    doc.activeLayer = layer;
    var gray = new SolidColor();
    gray.rgb.red = strokeColor.r; gray.rgb.green = strokeColor.g; gray.rgb.blue = strokeColor.b;
    var points = rounded ? makeRoundedRectPoints(0, 0, size.outerW, size.outerH, Math.min(radius, Math.min(size.outerW, size.outerH) / 2), 12) : [[0, 0], [size.outerW, 0], [size.outerW, size.outerH], [0, size.outerH]];
    doc.selection.select(cmPointsToPixels(doc, points));
    doc.selection.stroke(gray, Math.max(1, cmToPx(doc, strokeWidth)), StrokeLocation.INSIDE);
    doc.selection.deselect();
    return layer;
}

function makeContentStroke(doc, size, border, rounded, radius, strokeWidth, strokeColor) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    doc.activeLayer = layer;
    var color = new SolidColor();
    color.rgb.red = strokeColor.r;
    color.rgb.green = strokeColor.g;
    color.rgb.blue = strokeColor.b;
    var innerRadius = Math.min(Math.max(0, radius || 0), Math.min(size.contentW, size.contentH) / 2);
    var points = innerRadius > 0 ? makeRoundedRectPoints(border.left, border.top, size.contentW, size.contentH, innerRadius, 12) : [[border.left, border.top], [border.left + size.contentW, border.top], [border.left + size.contentW, border.top + size.contentH], [border.left, border.top + size.contentH]];
    doc.selection.select(cmPointsToPixels(doc, points));
    doc.selection.stroke(color, Math.max(1, cmToPx(doc, strokeWidth)), StrokeLocation.INSIDE);
    doc.selection.deselect();
    return layer;
}

function makeContentShadow(doc, size, border, contentRadius, blurCm, opacity, offsetCm) {
    activateDocument(doc);
    var layer = doc.artLayers.add();
    doc.activeLayer = layer;
    var black = new SolidColor();
    black.rgb.red = 0; black.rgb.green = 0; black.rgb.blue = 0;
    var innerRadius = Math.min(Math.max(0, contentRadius || 0), Math.min(size.contentW, size.contentH) / 2);
    var innerPoints = innerRadius > 0 ? makeRoundedRectPoints(border.left, border.top, size.contentW, size.contentH, innerRadius, 12) : [[border.left, border.top], [border.left + size.contentW, border.top], [border.left + size.contentW, border.top + size.contentH], [border.left, border.top + size.contentH]];
    doc.selection.select(cmPointsToPixels(doc, innerPoints));
    doc.selection.fill(black);
    doc.selection.deselect();
    try { layer.applyGaussianBlur(Math.max(0.1, cmToPx(doc, blurCm))); } catch (ignoreBlur) {}
    layer.opacity = opacity;
    layer.translate(new UnitValue(offsetCm, "cm"), new UnitValue(offsetCm, "cm"));
    return layer;
}

function roundPhotoCorners(doc, photo, x, y, w, h, radius) {
    activateDocument(doc);
    doc.activeLayer = photo;
    var r = Math.min(radius, Math.min(w, h) / 2);
    doc.selection.select(cmPointsToPixels(doc, makeRoundedRectPoints(x, y, w, h, r, 12)));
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

function activateDocument(doc) {
    if (!doc) return;
    app.activeDocument = doc;
    try { doc.activate(); } catch (ignore) {}
}

function getOrCreateRunRoot(sourceFolder, requestedPath) {
    var base = requestedPath ? Folder(requestedPath) : sourceFolder;
    getOrCreateFolder(base);
    var run = new Folder(base.fsName + "/RUN_" + makeTimeTag());
    return getOrCreateFolder(run);
}

function getRunBaseFromCaf(cafRoot) {
    if (cafRoot && cafRoot.parent && cafRoot.parent.parent) return cafRoot.parent.parent;
    if (cafRoot && cafRoot.parent) return cafRoot.parent;
    return cafRoot;
}

function resolveExistingCafRoot(selectedFolder) {
    if (!selectedFolder || !selectedFolder.exists) return null;

    var root = selectedFolder;
    var ngang = new Folder(root.fsName + "/NGANG");
    var doc = new Folder(root.fsName + "/DOC");

    // Cho phép chọn trực tiếp thư mục CAF hoặc chọn một trong hai thư mục con.
    if (!(ngang.exists && doc.exists) && (String(root.name).toUpperCase() === "NGANG" || String(root.name).toUpperCase() === "DOC")) {
        root = root.parent;
        ngang = new Folder(root.fsName + "/NGANG");
        doc = new Folder(root.fsName + "/DOC");
    }

    if (!(ngang.exists && doc.exists)) return null;
    return {root: root, ngang: ngang, doc: doc};
}

function countPsdFiles(folder) {
    if (!folder || !folder.exists) return 0;
    return folder.getFiles(/\.psd$/i).length;
}

function getOrCreateFolder(folder) {
    if (!folder.exists && !folder.create()) {
        throw new Error("Không thể tạo thư mục: " + folder.fsName);
    }
    return folder;
}

function removeEmptyFolder(folder) {
    if (!folder || !folder.exists) return;
    var items = folder.getFiles();
    if (items.length === 0) {
        try { folder.remove(); } catch (ignoreRemove) {}
    }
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