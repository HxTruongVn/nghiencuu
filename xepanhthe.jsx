#target photoshop
app.preferences.rulerUnits = Units.CM;

var CONFIG_FILE = new File(Folder.myDocuments + "/xepanhthe_config.json");

var CONFIG = {
    vungInW: 12.4,
    vungInH: 30.5,
    canvasW: 12.4,
    canvasH: 30.5,
    valF: 30.5, // Tham số F mặc định 30.5cm
    res: 300,
    gapY: 0.1974,
    marginLeft: 0,
    marginRight: 0,
    marginTop: 0,
    marginBottom: 0
};
var UI_SETTING = null;
var PAPER_DEFINITIONS = {
    "CP0": { w: 9,    h: 12.7 },
    "CP1": { w: 10, h: 15.2 },
    "CP3": { w: 12.3, h: 18.0 },
    "CP4": { w: 15.2, h: 21.0 },
    "CP5": { w: 20, h: 25.0 },
    "CP6": { w: 20, h: 30 }
};

// --- TẢI CẤU HÌNH ---
var saved = (function() {
    if (CONFIG_FILE.exists) {
        CONFIG_FILE.open('r');
        try {
            var saved = eval(CONFIG_FILE.read());
            for (var k in saved) CONFIG[k] = saved[k];
        } catch(e) {}
        CONFIG_FILE.close();
    }
    return null;
})();
if (saved) { for (var k in saved) CONFIG[k] = saved[k]; }

var MONITOR = {
    blueprints: {},
    registry: {},
    summary: { totalSteps: 0, repeats: 0, newActions: 0 },
    scanHistory: function(doc) {
        this.registry = {};
        if (!doc) return;
        for (var i = 0; i < doc.layerSets.length; i++) {
            var group = doc.layerSets[i];
            if (group.name.indexOf("Lần ") !== -1) {
                for (var j = 0; j < group.artLayers.length; j++) {
                    var lname = group.artLayers[j].name;
                    if (lname.indexOf("_G") !== -1) {
                        this.registry[lname] = group.artLayers[j];
                    }
                }
            }
        }
    },
    hasBuilt: function(id) { return this.registry[id] === true; },
    recordBuilt: function(id, layer) { this.registry[id] = true; },
    inspectLayout: function(struct, itemW, itemH, iGap) {
        this.summary.totalSteps++;
        var structStr = "";
        for (var i = 0; i < struct.length; i++) {
            var itm = struct[i];
            structStr += itm.w + "-" + itm.h + "-" + itm.ang + "-" + itm.cols + "-" + itm.split + "|";
        }
        var fingerprint = structStr + "_" + itemW + "x" + itemH + "_" + iGap;

        if (this.blueprints[fingerprint]) {
            this.summary.repeats++;
            return { status: "REPEAT", data: this.blueprints[fingerprint] };
        }

        this.summary.newActions++;
        var result = this.simulateGeometry(struct);
        this.blueprints[fingerprint] = result;
        return { status: "NEW", data: result };
    },
    simulateGeometry: function(struct) {
        var usableW = CONFIG.vungInW;
        var maxH = 0;
        var offsets = [];
        var curX = 0;
        var gapY = 0.15;

        var totalSlots = 0;
        var totalW = 0;
        for(var i=0; i<struct.length; i++) {
            var box = getBoundingBox(struct[i].w, struct[i].h, struct[i].ang);
            totalW += (box.width * struct[i].cols);
            totalSlots += struct[i].cols;
        }
        var autoGapX = (totalSlots > 1) ? (usableW - totalW) / (totalSlots - 1) : 0;
        if (autoGapX < 0) autoGapX = 0.1;

        for (var i = 0; i < struct.length; i++) {
            var itm = struct[i];
            var box = getBoundingBox(itm.w, itm.h, itm.ang);
            var colH = (box.height * itm.split) + (gapY * (itm.split - 1));
            if (colH > maxH) maxH = colH;

            for (var c = 0; c < itm.cols; c++) {
                for (var r = 0; r < itm.split; r++) {
                    offsets.push({
                        dx: curX,
                        dy: r * (box.height + gapY),
                        w: itm.w, h: itm.h, ang: itm.ang
                    });
                }
                curX += box.width + autoGapX;
            }
        }
        return { totalHeight: maxH, items: offsets };
    },
    runtime: {
        lastY: 0,
        sessionErrors: 0
    },
    updateCursor: function(heightPlusGap) {
        this.runtime.lastY += heightPlusGap;
    },
    isSafeToCopy: function(id, doc) {
        try {
            var l = doc.artLayers.getByName(id);
            return l.isValid;
        } catch(e) {
            return false;
        }
    }
};

// --- THƯ VIỆN CAF NÂNG CAO ---
var CAF_V13 = {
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
        if (w > h) return "LANDSCAPE";
        if (h > w) return "PORTRAIT";
        return "SQUARE";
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
            // Xoay TOÀN DOCUMENT trước khi duplicate để TOP/MIDDLE/BOTTOM
            // sinh ra từ cùng một hệ tọa độ.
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

    hybridProcess: function(doc, tw, th, ratio, dpi) {
        // Hybrid: 0% = CAF/Preserve All (giữ trọn ảnh gốc, CAF phần thiếu).
        //         100% = Full/Crop (lấp đầy khung, cắt phần vượt).
        // 1. DPI trước tiên.
        dpi = (dpi === undefined || dpi === null) ? 300 : dpi;
        this._setWorkingResolution(doc, dpi);

        // 2. Target đã có chiều cố định. Xác định chiều GỐC và,
        // nếu cần, xoay TOÀN DOCUMENT trước khi duplicate.
        // Ghi lại số độ đã xoay (0 hoặc 90) để có thể trả ảnh về
        // đúng chiều gốc sau khi CAF hoàn tất, nếu người dùng bật tuỳ chọn đó.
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
        // HYBRID CAF/CROP — khái niệm chuẩn "contain vs cover":
        // scaleCAF  (contain) = scale nhỏ nhất để ảnh gốc lọt trọn trong khung.
        // scaleCrop (cover)   = scale lớn nhất để ảnh gốc phủ kín khung.
        // Hybrid là nội suy TUYẾN TÍNH giữa hai scale này theo ratio.
        // ---------------------------------------------------------
        var scaleCAF = Math.min(targetW / sw, targetH / sh);
        var scaleCrop = Math.max(targetW / sw, targetH / sh);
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
        // Áp dụng cho cả Preserve All, Hybrid và Full.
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

            // GIỮ CƠ CHẾ CHUYỂN TIẾP CỦA CAF GỐC:
            // selection nằm vào trong ảnh cũ 5 px trước khi invert.
            // Như vậy CAF không có một đường cắt cứng đúng tại biên ảnh.
            var ov = 5;

            // Sau bước crop trước, iL/iT luôn không âm nên selection luôn đúng.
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
                // KHÔNG flatten ở đây.
                // CAF_WORK phải còn là lớp giữa để sau cùng gộp TOP + MIDDLE + BOTTOM.
            }
        }

        if (b > 0) this._drawStroke(doc, b);

        // Chỉ sau khi CAF_WORK hoàn tất mới gộp toàn bộ 3 lớp.
        this._mergeThreeLayers(doc, layers);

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

// Adapter cho xepanhthe: target s1/s2 của công thức là cm.
// CAF_V13 làm việc theo pixel và tự chuẩn hóa DPI/orientation.
//
// plan = { mode: "NORMAL" | "SQUARE" | "EXTRACT", ratio: 0..1, returnOriginal: bool }
// ratio chỉ có ý nghĩa khi mode === "NORMAL":
//   0   = CAF / Preserve All (giữ trọn ảnh, CAF phần thiếu)
//   1   = Full / Crop (lấp đầy khung, cắt phần vượt)
//   0.5 = Hybrid mặc định (nội suy giữa 2 thái cực trên)
//
// returnOriginal: chỉ áp dụng cho mode "NORMAL" (mode duy nhất có xoay
// canvas để khớp orientation target). Khi bật, sau khi CAF xong, ảnh
// được xoay ngược lại đúng chiều gốc trước khi CAF (Square/Extract
// không xoay canvas nên không cần và không bị ảnh hưởng).
// Lưu ý: bước put() ở xepanhthe vẫn tự xoay phôi để khớp orientation
// của ô đặt ảnh cuối cùng, nên tuỳ chọn này không đổi kết quả in ra —
// nó chỉ giữ chiều vật lý của lớp phôi trung gian đúng như ảnh gốc.
CAF_V13.createPhoi = function(doc, twCm, thCm, plan, dpi) {
    dpi = (dpi === undefined || dpi === null) ? 300 : dpi;
    var tw = Math.max(1, Math.round((twCm / 2.54) * dpi));
    var th = Math.max(1, Math.round((thCm / 2.54) * dpi));

    if (plan.mode === "SQUARE") {
        this.makeSquare(doc);
    } else if (plan.mode === "EXTRACT") {
        this.extractCafOnly(doc, tw, th);
    } else {
        var ratio = (plan.ratio === undefined || plan.ratio === null) ? 0.5 : plan.ratio;
        var rotationApplied = this.hybridProcess(doc, tw, th, ratio, dpi);

        if (plan.returnOriginal && rotationApplied) {
            doc.rotateCanvas(-rotationApplied);
        }
    }
};


var KHO_PHOI = {
    data: {},
    init: function(printDoc) {
        this.data = {};
        try {
            var khoGroup = printDoc.layerSets.getByName("KHO_PHOI_GROUP");
            for (var i = 0; i < khoGroup.layers.length; i++) {
                var lyr = khoGroup.layers[i];
                if (lyr.name.indexOf("PHOI_") === 0) {
                    var key = lyr.name.substring(5); 
                    this.data[key] = lyr;
                }
            }
        } catch (e) {}
    },
    getSmartPhoi: function(srcDoc, printDoc, s1, s2, cafPlan, sourceID) {
        var tLong = Math.max(s1, s2);
        var tShort = Math.min(s1, s2);
        var ratio = (tLong / tShort).toFixed(3);

        var planTag = cafPlan.mode === "NORMAL"
            ? "NORMAL" + cafPlan.ratio.toFixed(2)
            : cafPlan.mode;
        var key = sourceID + "_M" + planTag + "_R_" + ratio;
        
        if (this.data[key]) return this.data[key];
        
        var sW = srcDoc.width.as("px"), sH = srcDoc.height.as("px");
        var sRatio = (Math.max(sW, sH) / Math.min(sW, sH)).toFixed(3);
        var phoi;
        // Extract phải chạy CAF kể cả khi tỷ lệ nguồn đã trùng target.
        // Các mode còn lại có thể dùng thẳng nguồn khi tỷ lệ đã khớp.
        if (sRatio === ratio && cafPlan.mode !== "EXTRACT") {
            phoi = this._importSource(srcDoc, printDoc, key); 
        } else { 
            phoi = taoNoiDungPhoiMoi(srcDoc, printDoc, key, tLong, tShort, cafPlan); 
        }
        this.data[key] = phoi;
        return phoi;
    },
    _importSource: function(src, prn, key) {
        var g = prn.layerSets.getByName("KHO_PHOI_GROUP");
        app.activeDocument = src;
        src.selection.selectAll(); src.selection.copy();
        app.activeDocument = prn;
        var l = prn.paste(); 
        l.name = "PHOI_" + key;
        l.move(g, ElementPlacement.PLACEATEND); l.visible = false;
        return l;
    }
};

var GuideManager = {
    getBottomY: function(doc) {
        var maxH = 0;
        if (doc.guides.length === 0) return 0;
        for (var i = 0; i < doc.guides.length; i++) {
            var g = doc.guides[i];
            if (g.direction === Direction.HORIZONTAL) {
                var val = g.coordinate.as("cm");
                if (val > maxH) maxH = val;
            }
        }
        return maxH;
    },
    refresh: function(doc, currentBottomY) {     
        var startX = CONFIG.marginLeft;
        var startY = CONFIG.marginTop;
        doc.guides.add(Direction.VERTICAL, UnitValue(startX, "cm"));
        doc.guides.add(Direction.VERTICAL, UnitValue(startX + CONFIG.vungInW, "cm"));
        doc.guides.add(Direction.VERTICAL, UnitValue(startX + CONFIG.vungInW / 2, "cm"));
        doc.guides.add(Direction.HORIZONTAL, UnitValue(startY, "cm"));
        if (currentBottomY > startY) {
            doc.guides.add(Direction.HORIZONTAL, UnitValue(currentBottomY, "cm"));
        }
    }
};

function taoNoiDungPhoiMoi(srcDoc, printDoc, fullKey, tw, th, cafPlan) {
    var khoGroup = printDoc.layerSets.getByName("KHO_PHOI_GROUP");
    app.activeDocument = srcDoc;

    // CAF v13 tự xử lý DPI -> orientation -> 3 lớp -> hình học -> CAF.
    // tw/th ở xepanhthe là cm; adapter đổi sang px theo CONFIG.res.
    var tempDoc = srcDoc.duplicate();
    try {
        CAF_V13.createPhoi(tempDoc, tw, th, cafPlan, CONFIG.res);

        tempDoc.selection.selectAll();
        tempDoc.selection.copy();
    } finally {
        tempDoc.close(SaveOptions.DONOTSAVECHANGES);
    }

    app.activeDocument = printDoc;
    var layer = printDoc.paste();
    layer.name = "PHOI_" + fullKey;
    layer.move(khoGroup, ElementPlacement.PLACEATEND);
    layer.visible = false;
    return layer;
}

// --- BỘ GIẢI MÃ CÔNG THỨC ---
function CongThuc(formula) {
    var result = { 
        struct: [], 
        extras: { hasN: false, hasF: false, cp: null, mL: 0, mR: 0, mT: 0, mB: 0 }, 
        finalW: null, 
        finalH: null 
    };
    if (!formula) return result;

    var raw = formula.toUpperCase().replace(/\|/g, ";").replace(/\s+/g, ";"); 
    var segments = raw.split(";");  
    var sizeMap = {};
    var starCount = 0;
    var gMap = [0, 90, 180, 270];

    result.extras.hasN = raw.indexOf("N") !== -1;
    // Kiểm tra ký tự F đứng riêng lẻ trong các phân đoạn
    result.extras.hasF = /(^|;)F($|;)/.test(raw);

    var cpMatch = raw.match(/CP\d+/);
    if (cpMatch) result.extras.cp = cpMatch[0];
    result.extras.mL = getMarginVal(raw, "ML");
    result.extras.mR = getMarginVal(raw, "MR");
    result.extras.mT = getMarginVal(raw, "MT");
    result.extras.mB = getMarginVal(raw, "MB");

    for (var i = 0; i < segments.length; i++) {
        var p = segments[i];
        if (!p) continue;
        var vMatch = p.match(/(\d+(?:\.\d+)?)\-(\d+(?:\.\d+)?)/);
        if (vMatch) {
            result.finalW = parseFloat(vMatch[1]);
            result.finalH = parseFloat(vMatch[2]);
            continue;
        }
        var sMatch = p.match(/(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)/);
        if (sMatch && p.indexOf("C") === -1) {
            starCount++;
            sizeMap["C" + starCount] = { w: parseFloat(sMatch[1]), h: parseFloat(sMatch[2]) };
            continue;
        }
        var cMatch = p.match(/C(\d+)/);
        if (cMatch) {
            var cId = "C" + cMatch[1];
            var gM = p.match(/G(\d+)/);
            var lM = p.match(/L(\d+)/);
            var sM = p.match(/S(\d+)/);
            result.struct.push({
                cRef: cId,
                ang: gM ? (gMap[parseInt(gM[1])] || 0) : 0,
                cols: lM ? parseInt(lM[1]) : 1,
                split: sM ? parseInt(sM[1]) : 1,
                // C0 = giữ nguyên kích thước gốc của ảnh nguồn, không cần khai
                // báo "W*H" trong công thức. Kích thước thật (cm) sẽ được gán
                // bởi resolveOriginalSize() ngay khi có srcDoc (xem bên dưới).
                useOriginal: (cId === "C0")
            });
        }
    }

    for (var k = 0; k < result.struct.length; k++) {
        if (result.struct[k].useOriginal) continue; // C0: chờ resolveOriginalSize() gán w/h
        var ref = result.struct[k].cRef;
        if (sizeMap[ref]) {
            result.struct[k].w = sizeMap[ref].w;
            result.struct[k].h = sizeMap[ref].h;
        }
    }

    if (result.finalW && result.finalH) {
        if (result.extras.hasN) {
            var tmp = result.finalW;
            result.finalW = result.finalH;
            result.finalH = tmp;
        }
        // Gán chiều cao theo giá trị tùy chỉnh F (lấy từ CONFIG.valF)
        if (result.extras.hasF) result.finalH = CONFIG.valF;

        result.pureW = result.finalW;
        result.pureH = result.finalH;
        result.finalW = result.pureW + result.extras.mL + result.extras.mR;
        result.finalH = result.pureH + result.extras.mT + result.extras.mB;
    }
    return result;
}

// Gán kích thước THẬT (cm) của ảnh nguồn cho các mục dùng C0 trong công thức
// ("giữ nguyên kích thước gốc"). Phải gọi hàm này SAU CongThuc() và TRƯỚC khi
// dùng struct để mô phỏng bố cục / đặt ảnh, vì kích thước gốc chỉ xác định
// được khi đã có srcDoc.
function resolveOriginalSize(struct, srcDoc) {
    if (!struct || !srcDoc) return struct;
    var ow = srcDoc.width.as("cm");
    var oh = srcDoc.height.as("cm");
    for (var i = 0; i < struct.length; i++) {
        if (struct[i].useOriginal) {
            struct[i].w = ow;
            struct[i].h = oh;
        }
    }
    return struct;
}

function getMarginVal(str, key) {
    var m = str.match(new RegExp(key + "(\\d+(?:\\.\\d+)?)"));
    return m ? parseFloat(m[1]) : 0;
}

function getBoundingBox(w, h, angle) {
    var rad = Math.abs(angle) * Math.PI / 180;
    var boxW = w * Math.abs(Math.cos(rad)) + h * Math.abs(Math.sin(rad));
    var boxH = w * Math.abs(Math.sin(rad)) + h * Math.abs(Math.cos(rad));
    return { width: boxW, height: boxH };
}

function drawByStructure(struct, src, prn, y, cafMode) {
    var usableW = CONFIG.vungInW; 
    var totalPhotosW = 0;
    var gapY = 0.15;
    var colData = [];

    for (var i = 0; i < struct.length; i++) {
        var itm = struct[i];
        var box = getBoundingBox(itm.w, itm.h, itm.ang);
        colData.push(box);
        totalPhotosW += (box.width * itm.cols);
    }

    var totalSlots = 0;
    for(var i=0; i<struct.length; i++) totalSlots += struct[i].cols; 
    var autoGapX = (totalSlots > 1) ? (usableW - totalPhotosW) / (totalSlots - 1) : 0;
    if (autoGapX < 0) autoGapX = 0.1;

    var curX = 0;
    var maxRowHeight = 0;
    for (var i = 0; i < struct.length; i++) {
        var itm = struct[i];
        var box = colData[i];
        var columnTotalH = (box.height * itm.split) + (gapY * (itm.split - 1));
        if (columnTotalH > maxRowHeight) maxRowHeight = columnTotalH;
        for (var c = 0; c < itm.cols; c++) {
            for (var r = 0; r < itm.split; r++) {
                var targetY = y + r * (box.height + gapY);
                put(src, prn, itm.w, itm.h, itm.ang, cafMode, curX, targetY);
            }
            curX += box.width + autoGapX;
        }
    }
    return maxRowHeight;
}

// Đo bounding box (cm) bao trọn một tập layer — dùng để tính lại chiều cao
// thật của một preset sau khi xếp/xoay, phục vụ định vị hàng preset kế tiếp.
function getLayersBounds(layers) {
    var minX = null, minY = null, maxX = null, maxY = null;
    for (var i = 0; i < layers.length; i++) {
        var b = layers[i].bounds;
        var x1 = b[0].as("cm"), y1 = b[1].as("cm");
        var x2 = b[2].as("cm"), y2 = b[3].as("cm");
        if (minX === null || x1 < minX) minX = x1;
        if (minY === null || y1 < minY) minY = y1;
        if (maxX === null || x2 > maxX) maxX = x2;
        if (maxY === null || y2 > maxY) maxY = y2;
    }
    return { minX: minX, minY: minY, maxX: maxX, maxY: maxY };
}

// Xoay CẢ CỤM layer của một preset quanh tâm chung, giữ nguyên canvas.
// Hỗ trợ 0/90/180/270 độ.
//
// TRƯỚC KHI XOAY: gộp tạm toàn bộ layer của preset vào 1 group (layerSet) để
// định vị đúng cấu trúc nội bộ (vị trí tương đối giữa các ảnh trong preset),
// rồi để Photoshop xoay cả group như MỘT khối duy nhất — chính xác hơn và an
// toàn hơn so với tự tính toán xoay từng layer riêng lẻ.
//
// SAU KHI XOAY: tách các layer ra khỏi group, trả về top-level của doc và xóa
// group tạm, để không ảnh hưởng bước gom artLayers vào "Lần N" phía sau (bước
// đó chỉ duyệt doc.artLayers ở top-level, không đi vào bên trong layerSets).
function groupRotateLayers(doc, layers, angle) {
    if (!layers || layers.length === 0) return layers;
    angle = ((angle % 360) + 360) % 360;
    if (angle === 0) return layers;

    var tempGroup = doc.layerSets.add();
    tempGroup.name = "TEMP_ROTATE_PRESET";

    for (var i = 0; i < layers.length; i++) {
        layers[i].move(tempGroup, ElementPlacement.PLACEATEND);
    }

    tempGroup.rotate(angle, AnchorPosition.MIDDLECENTER);

    var result = [];
    while (tempGroup.artLayers.length > 0) {
        var lyr = tempGroup.artLayers[0];
        lyr.move(doc, ElementPlacement.PLACEATEND);
        result.push(lyr);
    }
    try { tempGroup.remove(); } catch (e) {}

    return result;
}

function put(src, bufferDoc, mainDoc, s1, s2, angle, cafMode, targetX, targetY) {
    var sourceID = generateSourceID(src.name); 
    var identity = sourceID + "_" + s1 + "x" + s2 + "_G" + angle;
    var l = null;

    try {
        var existingLayer = bufferDoc.artLayers.getByName(identity);
        l = existingLayer.duplicate(bufferDoc, ElementPlacement.PLACEATBEGINNING);
    } catch(e) { l = null; }

    if (l === null && MONITOR.registry[identity]) {
        var oldLayer = MONITOR.registry[identity];
        app.activeDocument = mainDoc;
        l = oldLayer.duplicate(bufferDoc, ElementPlacement.PLACEATBEGINNING);
        app.activeDocument = bufferDoc; 
    }

    if (l === null) {
        $.writeln("[MONITOR] Đang tạo mới: " + identity);
        var phoiLayer = KHO_PHOI.getSmartPhoi(src, bufferDoc, s1, s2, cafMode, sourceID);
        l = phoiLayer.duplicate(bufferDoc, ElementPlacement.PLACEATBEGINNING);      
        l.name = identity; 
        l.visible = true;       

        l.translate(-l.bounds[0].as("cm"), -l.bounds[1].as("cm"));
        var curW = l.bounds[2].as("cm") - l.bounds[0].as("cm");
        var curH = l.bounds[3].as("cm") - l.bounds[1].as("cm");

        var isPhoiLandscape = curW > curH;
        var isTargetLandscape = s1 > s2;

        if (isPhoiLandscape !== isTargetLandscape) {
            l.rotate(90, AnchorPosition.MIDDLECENTER);
            l.translate(-l.bounds[0].as("cm"), -l.bounds[1].as("cm"));
            curW = l.bounds[2].as("cm") - l.bounds[0].as("cm");
            curH = l.bounds[3].as("cm") - l.bounds[1].as("cm");
        }

        l.resize((s1 / curW) * 100, (s2 / curH) * 100, AnchorPosition.TOPLEFT);

        if (UI_SETTING && UI_SETTING.chkStroke) {
            var baseSide = Math.max(s1, s2);
            var imgW_px = (baseSide * CONFIG.res) / 2.54;
            var strokePx = Math.max(1, Math.round(imgW_px * (UI_SETTING.strokeW / 100)));
            applyLayerStroke(l, strokePx, UI_SETTING.strokeColor);
        }
        
        if (angle !== 0) l.rotate(angle, AnchorPosition.MIDDLECENTER);

        MONITOR.recordBuilt(identity, l);
    }

    if (l) {
        l.translate(targetX - l.bounds[0].as("cm"), targetY - l.bounds[1].as("cm"));
    }
    return l;
}

function applyLayerStroke(layer, strokePx, hexColor) {
    app.activeDocument.activeLayer = layer;
    loadSelectionFromLayer(app.activeDocument, layer, true);
    var c = new SolidColor();
    c.rgb.red = parseInt(hexColor.substring(0,2), 16);
    c.rgb.green = parseInt(hexColor.substring(2,4), 16);
    c.rgb.blue = parseInt(hexColor.substring(4,6), 16);
    app.activeDocument.selection.stroke(c, strokePx, StrokeLocation.INSIDE);
    app.activeDocument.selection.deselect();
}

function generateSourceID(fileName) {
    var name = fileName.split(".")[0].replace(/\s+/g, ""); 
    var len = name.length;
    var res = "";

    if (len >= 5) {
        var p = Math.floor(len / 4);
        res = name.charAt(0) + name.charAt(p) + name.charAt(p * 2) + name.charAt(p * 3) + name.charAt(len - 1);
    } else if (len === 4) {
        res = name + name.charAt(len - 1);
    } else if (len === 3) {
        res = name.charAt(0) + name + name.charAt(len - 1);
    } else {
        res = name;
        while (res.length < 5) { res += name.charAt(name.length - 1); }
    }
    return res.toUpperCase();
}

var RAW_PRESETS = {
    "p46D":   { label: "4x6 3Dọc",        		formula: "4*6 | C1L3" },
	"p46":    { label: "4x6 2Ngang ",         		formula: "4*6 | C1G1; C1G3" },
    "p46D34": { label: "4x6 2Dọc + 3x4 2Ngang", 	formula: "4*6; 3*4 | C1L2; C2G3S2" },
	"p4634D": { label: "4x6 1Ngang  + 3x4 2Dọc",   formula: "4*6; 3*4 | C1G1; C2L2" },
    "p3423D": { label: "3x4 2Ngang  + 2x3 2Dọc",   formula: "3*4; 2*3 | C1G1; C2L2; C1G3" },
	"p34D":   { label: "3x4 4Dọc",           	formula: "3*4 | C1L4" },
    "p34":    { label: "3x4 3Ngang",         		formula: "3*4 | C1G1L2; C1G3" },
	"p23":    { label: "2x3 4Ngang ",         		formula: "2*3 | C1G1L2; C1G3L2" },
	"p23D":   { label: "2x3 6Dọc",           	formula: "2*3 | C1L6" }, 
    "pGoc":   { label: "Giữ nguyên kích thước gốc", formula: "C0" },
    "custom": { label: "Tùy chỉnh",             formula: "" } 
};

// --- GIAO DIỆN (UI) CẬP NHẬT ---
function showUI(suggestedName) {
    var bigFont = ScriptUI.newFont("Tahoma", "BOLD", 22);
    var midFont = ScriptUI.newFont("Tahoma", "REGULAR", 20);
    var dlg = new Window("dialog", "photo Ánh Hồng");
    dlg.preferredSize.width = 650;
    var tabs = dlg.add("tabbedpanel");
    tabs.preferredSize = [620, 620];
    var tabSet = tabs.add("tab", undefined, "LỀ & CÀI ĐẶT");
    var tabLayout = tabs.add("tab", undefined, "BỐ CỤC");
    tabLayout.alignChildren = "fill";

    var openDocs = ["-- Tạo File Mới (FX_...) --"];
    var goiYAppend = [];
    for (var i = 0; i < app.documents.length; i++) {
        var d = app.documents[i];
        openDocs.push(d.name);
        try { d.layerSets.getByName("KHO_PHOI_GROUP"); goiYAppend.push(d.name); } catch(e){}
    }
    var gTarget = tabLayout.add("group");
    gTarget.add("statictext", undefined, "Nơi xếp ảnh:").preferredSize.width = 120;
    var drpTarget = gTarget.add("dropdownlist", undefined, openDocs);
    drpTarget.preferredSize = [350, 30];
    drpTarget.selection = 0;
    var uiElements = {};

    function addRowWithButtons(parent, label, key) {
        var g = parent.add("group");
        g.alignment = "left"; g.spacing = 10;
        
        var cb = g.add("checkbox", undefined, " " + label);
        cb.graphics.font = midFont; cb.preferredSize.width = 280;
        
        var et = g.add("edittext", undefined, "0");
        et.preferredSize = [60, 35]; et.graphics.font = bigFont; et.enabled = false;
        
        var btnRow = g.add("group"); btnRow.spacing = 3;
        var bP = btnRow.add("button", undefined, "+"); bP.preferredSize = [35, 35];
        var bM = btnRow.add("button", undefined, "-"); bM.preferredSize = [35, 35];
        
        bP.onClick = function() { cb.value = true; et.enabled = true; et.text = (parseInt(et.text) + 1).toString(); };
        bM.onClick = function() { 
            var v = parseInt(et.text); 
            if (v > 0) et.text = (v - 1).toString(); 
            if (et.text == "0") { cb.value = false; et.enabled = false; } 
        };
        cb.onClick = function() { et.enabled = cb.value; if (cb.value && et.text == "0") et.text = "1"; };

        // Xoay kết quả của RIÊNG preset này (0/90/180/270°) sau khi preset xếp
        // xong. Canvas không đổi kích thước, chỉ xoay cụm ảnh đã xếp quanh tâm
        // của nó (xem groupRotateLayers()). Dùng dropdown để luôn thẳng cột,
        // không phụ thuộc độ dài tên preset.
        var gRotate = g.add("group"); gRotate.spacing = 4;
        gRotate.add("statictext", undefined, "Xoay:");
        var drpRotate = gRotate.add("dropdownlist", undefined, ["0°", "90°", "180°", "270°"]);
        drpRotate.preferredSize = [80, 30];
        drpRotate.selection = 0;

        return { cb: cb, et: et, drpRotate: drpRotate };
    }

    // Đọc góc xoay đã chọn (0/90/180/270) từ 1 hàng preset.
    function getRotateAngle(row) {
        var angles = [0, 90, 180, 270];
        return angles[row.drpRotate.selection.index];
    }

    for (var key in RAW_PRESETS) {
        var row = addRowWithButtons(tabLayout, RAW_PRESETS[key].label, key);
        uiElements[key] = row;

        if (key === "custom") {
            var gFormula = tabLayout.add("group");
            gFormula.alignment = "left";
            gFormula.margins.left = 30; 
            gFormula.add("statictext", undefined, "↳ Nhập mã:");
            var txtFormula = gFormula.add("edittext", undefined, "|10-16.3;N;F;mL1|4*6;3*4;2*3|C2L3;C1S2");
            txtFormula.preferredSize = [600, 35];
            txtFormula.graphics.font = midFont;
            uiElements[key].formulaInput = txtFormula;

            txtFormula.onChanging = function() {
                if (this.text !== "") {
                    uiElements["custom"].cb.value = true;
                    uiElements["custom"].et.enabled = true;
                    if (uiElements["custom"].et.text == "0") uiElements["custom"].et.text = "1";
                }
            };

            txtFormula.onFocus = function() {
                uiElements["custom"].cb.value = true;
                uiElements["custom"].et.enabled = true;
                if (uiElements["custom"].et.text == "0") uiElements["custom"].et.text = "1";
                this.active = false;
                this.active = true;
            };
        }
    }

    tabLayout.add("statictext", undefined, "Xử lý phôi (CAF):").graphics.font = midFont;

    var gCaf = tabLayout.add("group");
    gCaf.spacing = 12;

    var drpCafMode = gCaf.add("dropdownlist", undefined, [
        "Hybrid (kéo thanh trượt)", "Square", "Extract"
    ]);
    drpCafMode.preferredSize = [300, 30];
    drpCafMode.graphics.font = midFont;
    drpCafMode.selection = 0;

    // Thanh trượt liên tục 0-100%: 0% = CAF/Preserve All (Fit Long cũ),
    // 100% = Full/Crop (Fit Short cũ). Mặc định 0% (Hybrid) nhưng chỉnh được.
    var gCafSlider = tabLayout.add("group");
    gCafSlider.alignChildren = "center";
    gCafSlider.add("statictext", undefined, "CAF / Giữ trọn");
    var sldCafRatio = gCafSlider.add("slider", undefined, 0, 0, 100);
    sldCafRatio.preferredSize.width = 300;
    gCafSlider.add("statictext", undefined, "Full / Cắt");

    var lblCafRatio = tabLayout.add("statictext", undefined, "0% CAF / Giữ trọn");
    lblCafRatio.justify = "center";
    lblCafRatio.graphics.font = midFont;

    function updateCafRatioLabel() {
        var v = Math.round(sldCafRatio.value);
        var tag = (v === 0) ? "CAF / Giữ trọn" : (v === 100 ? "Full / Cắt" : "Hybrid");
        lblCafRatio.text = v + "% — " + tag;
    }
    sldCafRatio.onChanging = updateCafRatioLabel;

    var chkReturnOriginal = tabLayout.add(
        "checkbox", undefined,
        "Chiều gốc sau khi CAF"
    );
    chkReturnOriginal.graphics.font = midFont;
    chkReturnOriginal.value = true;

    function toggleCafSlider() {
        var enabled = (drpCafMode.selection.index === 0); // 0 = Hybrid
        sldCafRatio.enabled = enabled;
        lblCafRatio.enabled = enabled;
        chkReturnOriginal.enabled = enabled;
    }
    drpCafMode.onChange = toggleCafSlider;

    var strokeGroup = tabLayout.add("group");
    strokeGroup.alignment = "left";
    var chkStroke = strokeGroup.add("checkbox", undefined, "Tạo viền:");
    chkStroke.graphics.font = midFont; chkStroke.value = true; 
    var txtStrokeW = strokeGroup.add("edittext", undefined, "0.85"); txtStrokeW.preferredSize = [40, 25];
    strokeGroup.add("statictext", undefined, "% | Màu:");
    var txtStrokeColor = strokeGroup.add("edittext", undefined, "686868"); txtStrokeColor.preferredSize = [80, 25];

    var chkAppend = tabLayout.add("checkbox", undefined, "Xếp tiếp (file FX đã có)");
    chkAppend.value = (goiYAppend.length > 0);
    chkAppend.graphics.font = midFont;

    // Xoay TOÀN BỘ kết quả của lần bấm BẮT ĐẦU này (gộp mọi preset đã chọn)
    // 90° quanh tâm của cả cụm. Canvas của file in không đổi kích thước.
    var chkRotateAll = tabLayout.add("checkbox", undefined, "Xoay toàn bộ kết quả lần xếp này 90° (canvas giữ nguyên)");
    chkRotateAll.value = false;
    chkRotateAll.graphics.font = midFont;
    
    // --- TAB LỀ & CÀI ĐẶT ---
    var pnlNewFile = tabSet.add("panel", undefined, "Cấu hình file mới");
    pnlNewFile.alignment = "fill"; pnlNewFile.alignChildren = "right";

    function addSet(parent, label, val) {
        var g = parent.add("group"); g.alignment = "fill";
        var lbl = g.add("statictext", undefined, label); lbl.preferredSize.width = 200;
        var et = g.add("edittext", undefined, val); et.preferredSize = [150, 30];
        return et;
    }

    var sName = addSet(pnlNewFile, "Tên file (Tiền tố):", "FX_" + suggestedName);
    var sW = addSet(pnlNewFile, "Rộng vùng in:", CONFIG.vungInW);
    var sH = addSet(pnlNewFile, "Cao vùng in:", CONFIG.vungInH);
    // THÊM TÙY CHỈNH THAM SỐ F TRÊN UI
    var sF = addSet(pnlNewFile, "Chiều cao mã F (cm):", CONFIG.valF); 
    var sLeft   = addSet(pnlNewFile, "Lề trái:", CONFIG.marginLeft);
    var sRight  = addSet(pnlNewFile, "Lề phải:", CONFIG.marginRight);
    var sTop    = addSet(pnlNewFile, "Lề trên:", CONFIG.marginTop);
    var sBottom = addSet(pnlNewFile, "Lề dưới:", CONFIG.marginBottom);
    var sG = addSet(tabSet, "Khoảng cách dòng:", CONFIG.gapY);

    var btnGroup = dlg.add("group");
    var btnSave = btnGroup.add("button", undefined, "LƯU CẤU HÌNH");
    var btnOk = btnGroup.add("button", undefined, "BẮT ĐẦU", { name: "ok" });

    btnSave.onClick = function() {
        var cfg = {
            vungInW: parseFloat(sW.text),
            vungInH: parseFloat(sH.text),
            valF: parseFloat(sF.text), // Lưu lại giá trị F
            marginLeft: parseFloat(sLeft.text),
            marginRight: parseFloat(sRight.text),
            marginTop: parseFloat(sTop.text),
            marginBottom: parseFloat(sBottom.text),
            gapY: parseFloat(sG.text),
            res: CONFIG.res
        };
        if (!CONFIG_FILE.open('w')) return;
        CONFIG_FILE.write(cfg.toSource());
        CONFIG_FILE.close();
    };

    if (dlg.show() != 1) return null;

    var selectedCaf;
    var cafIndex = drpCafMode.selection.index; // 0=Hybrid, 1=Square, 2=Extract
    if (cafIndex === 1) {
        selectedCaf = { mode: "SQUARE", ratio: 0, returnOriginal: false };
    } else if (cafIndex === 2) {
        selectedCaf = { mode: "EXTRACT", ratio: 0, returnOriginal: false };
    } else {
        selectedCaf = {
            mode: "NORMAL",
            ratio: Math.max(0, Math.min(1, sldCafRatio.value / 100)),
            returnOriginal: chkReturnOriginal.value
        };
    }

    var result = {
        targetIndex: drpTarget.selection.index,
        isAppend: chkAppend.value,
        rotateAll90: chkRotateAll.value,
        targetName: sName.text,
        vungInW: parseFloat(sW.text), 
        vungInH: parseFloat(sH.text),
        valF: parseFloat(sF.text), // Trả về kết quả nhập F từ UI
        marginLeft: parseFloat(sLeft.text),
        marginRight: parseFloat(sRight.text),
        marginTop: parseFloat(sTop.text),
        marginBottom: parseFloat(sBottom.text),
        gapY: parseFloat(sG.text),
        chkStroke: chkStroke.value, 
        strokeW: Number(txtStrokeW.text), 
        cafMode: selectedCaf,
        strokeColor: txtStrokeColor.text,
        presets: {} 
    };

    for (var key in uiElements) {
        var countVal = parseInt(uiElements[key].et.text);
        var formulaVal = (key === "custom") ? uiElements[key].formulaInput.text : RAW_PRESETS[key].formula;
        result.presets[key] = {
            count: countVal,
            formula: formulaVal,
            rotateAngle: getRotateAngle(uiElements[key])
        };
    }
    return result;
}

function loadSelectionFromLayer(doc, lyr, isFirst) {
    var desc = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putProperty(charIDToTypeID("Chnl"), charIDToTypeID("fsel"));
    desc.putReference(charIDToTypeID("null"), ref);
    var ref2 = new ActionReference();
    ref2.putEnumerated(charIDToTypeID("Chnl"), charIDToTypeID("Chnl"), charIDToTypeID("Trsp"));
    desc.putReference(charIDToTypeID("T   "), ref2);
    executeAction(isFirst ? charIDToTypeID("setd") : charIDToTypeID("Add "), desc, DialogModes.NO);
}

function main() {
    var srcDoc = null;

    if (app.documents.length > 0) {
        srcDoc = app.activeDocument;
        if (srcDoc.name.indexOf("FX_") === 0) {
            for (var i = 0; i < app.documents.length; i++) {
                if (app.documents[i].name.indexOf("FX_") === -1) { 
                    srcDoc = app.documents[i]; 
                    app.activeDocument = srcDoc; 
                    break; 
                }
            }
        }
    }

    if (!srcDoc || srcDoc.name.indexOf("FX_") === 0) {
        var fileRef = File.openDialog("Chọn ảnh thẻ gốc để bắt đầu xếp:", "*.jpg;*.jpeg;*.png;*.tif;*.psd");
        if (!fileRef) return;
        srcDoc = app.open(fileRef);
    }

    var suggestedName = srcDoc.name.split('.')[0];
    var ui = showUI(suggestedName);
    if (!ui) return;
    UI_SETTING = ui;

    var firstPreset = null;
    for (var k in ui.presets) {
        if (ui.presets[k].count > 0 && ui.presets[k].formula !== "") {
            firstPreset = ui.presets[k];
            break;
        }
    }

    CONFIG.vungInW = ui.vungInW;
    CONFIG.vungInH = ui.vungInH;
    CONFIG.valF = ui.valF; // Cập nhật F vào CONFIG dùng cho hàm CongThuc()
    CONFIG.marginLeft = ui.marginLeft;
    CONFIG.marginRight = ui.marginRight;
    CONFIG.marginTop = ui.marginTop;
    CONFIG.marginBottom = ui.marginBottom;
    CONFIG.gapY = ui.gapY;

    var currentExtras = {}; 
    if (firstPreset) {
        var ct = CongThuc(firstPreset.formula);
        
        CONFIG.vungInW = ct.pureW || ui.vungInW;
        CONFIG.vungInH = ct.pureH || ui.vungInH;

        var ex = ct.extras;
        CONFIG.marginLeft   = ex.mL || ui.marginLeft;
        CONFIG.marginRight  = ex.mR || ui.marginRight;
        CONFIG.marginTop    = ex.mT || ui.marginTop;
        CONFIG.marginBottom = ex.mB || ui.marginBottom;
        
        CONFIG.canvasW = CONFIG.vungInW + CONFIG.marginLeft + CONFIG.marginRight;
        CONFIG.canvasH = CONFIG.vungInH + CONFIG.marginTop + CONFIG.marginBottom;
    }

    CONFIG.canvasW = CONFIG.vungInW + CONFIG.marginLeft + CONFIG.marginRight;
    CONFIG.canvasH = CONFIG.vungInH + CONFIG.marginTop + CONFIG.marginBottom;

    var printDoc = null;
    
    if (UI_SETTING.isAppend) {
        for (var i = 0; i < app.documents.length; i++) {
            var docName = app.documents[i].name;
            if (docName.toUpperCase().indexOf("FX_") !== -1) {
                printDoc = app.documents[i];
                app.activeDocument = printDoc;
                break;
            }
        }
    }

    if (printDoc === null) {
        var newName = "FX_" + generateSourceID(srcDoc.name);
        printDoc = app.documents.add(
            UnitValue(CONFIG.canvasW, "cm"),
            UnitValue(CONFIG.canvasH, "cm"),
            CONFIG.res,
            newName
        );
        MONITOR.runtime.lastY = 0;
    } else {
        try {
            if (printDoc.layers.length > 1 || !printDoc.activeLayer.isBackgroundLayer) {
                MONITOR.runtime.lastY = printDoc.activeLayer.parent.bounds[3].as("cm");
            } else {
                MONITOR.runtime.lastY = 0;
            }
        } catch(e) {
            MONITOR.runtime.lastY = 0;
        }
    }

    app.activeDocument = printDoc;

    var khoGroupPrint;
    try { khoGroupPrint = printDoc.layerSets.getByName("KHO_PHOI_GROUP"); } 
    catch (e) { khoGroupPrint = printDoc.layerSets.add(); khoGroupPrint.name = "KHO_PHOI_GROUP"; khoGroupPrint.visible = false; }

    var topY = GuideManager.getBottomY(printDoc);
    var bufferDoc = app.documents.add(UnitValue(CONFIG.canvasW, "cm"), UnitValue(CONFIG.canvasH, "cm"), CONFIG.res, "Buffer_Temp");

    app.activeDocument = printDoc;
    MONITOR.scanHistory(printDoc);
    khoGroupPrint.duplicate(bufferDoc, ElementPlacement.PLACEATEND);
    app.activeDocument = bufferDoc;
    KHO_PHOI.init(bufferDoc); 
    MONITOR.registry = {};

    var simCount = 0, repeatCount = 0;
    for (var pKey in ui.presets) {
        var item = ui.presets[pKey];
        if (item.count > 0 && item.formula !== "") {
            var ct = CongThuc(item.formula);
            resolveOriginalSize(ct.struct, srcDoc);
            if (ct.struct && ct.struct.length > 0) { 
                for (var r = 0; r < item.count; r++) {
                    var report = MONITOR.inspectLayout(ct.struct, ct.struct[0].w, ct.struct[0].h, CONFIG.gapY);
                    if (report.status === "REPEAT") repeatCount++;
                    simCount++;
                }
            }
        }
    }
    $.writeln("BÁO CÁO : Quét " + simCount + " cụm. Phát hiện lặp: " + repeatCount);

    for (var pKey in ui.presets) {
        var item = ui.presets[pKey];
        if (item.count > 0 && item.formula !== "") {
            var ct = CongThuc(item.formula);
            resolveOriginalSize(ct.struct, srcDoc);
            if (ct.struct && ct.struct.length > 0) {
                var presetLayers = [];
                // Y bắt đầu của cả khối preset này (trước khi xoay/định vị lại).
                var blockStartY = MONITOR.runtime.lastY;

                for (var r = 0; r < item.count; r++) {
                    var plan = MONITOR.inspectLayout(ct.struct, ct.struct[0].w, ct.struct[0].h, CONFIG.gapY);
                    
                    for (var k = 0; k < plan.data.items.length; k++) {
                        var o = plan.data.items[k];
                        var placed = put(srcDoc, bufferDoc, printDoc, o.w, o.h, o.ang, ui.cafMode, o.dx, MONITOR.runtime.lastY + o.dy);
                        if (placed) presetLayers.push(placed);
                    }
                    MONITOR.updateCursor(plan.data.totalHeight + CONFIG.gapY);
                }

                // --- XOAY THEO GÓC ĐÃ CHỌN (0/90/180/270) ---
                // Trước khi xoay: gộp tạm toàn bộ layer của preset vào 1 group để
                // định vị đúng cấu trúc nội bộ, xoay cả khối bằng Photoshop, rồi
                // tách layer trả về top-level (xem groupRotateLayers()).
                if (item.rotateAngle && presetLayers.length > 0) {
                    presetLayers = groupRotateLayers(bufferDoc, presetLayers, item.rotateAngle);
                }

                // --- TÍNH LẠI CHIỀU CAO THẬT CỦA PRESET SAU KHI XOAY ---
                // Xoay 90°/270° có thể hoán đổi bề rộng/bề cao của cả khối, nên
                // phải đo lại bounding box thật rồi neo khối lại đúng vị trí để
                // hàng preset kế tiếp xếp sát ngay bên dưới, không chồng/hở.
                if (presetLayers.length > 0) {
                    var bb = getLayersBounds(presetLayers);
                    var blockW = bb.maxX - bb.minX;

                    // Preset có xoay (khác 0°): canh GIỮA khối theo đường dọc thứ 2
                    // (đường tâm vùng in, X = vungInW/2 — xem GuideManager.setup()).
                    // Preset không xoay: canh trái (X = 0) như trước giờ.
                    var targetX = item.rotateAngle
                        ? (CONFIG.vungInW / 2 - blockW / 2)
                        : 0;

                    for (var mi = 0; mi < presetLayers.length; mi++) {
                        presetLayers[mi].translate(
                            UnitValue(targetX - bb.minX, "cm"),
                            UnitValue(blockStartY - bb.minY, "cm")
                        );
                    }
                    MONITOR.runtime.lastY = blockStartY + (bb.maxY - bb.minY) + CONFIG.gapY;
                }
            }
        }
    }
    var bufferY = MONITOR.runtime.lastY;

    var batchCount = 0;
    for (var i = 0; i < printDoc.layerSets.length; i++) {
        if (printDoc.layerSets[i].name.indexOf("Lần ") !== -1) batchCount++;
    }
    var groupXep = bufferDoc.layerSets.add();
    groupXep.name = "Lần " + (batchCount + 1);
    while (bufferDoc.artLayers.length > 0) {
        var lyr = bufferDoc.artLayers[0];
        if (!lyr.isBackgroundLayer) lyr.move(groupXep, ElementPlacement.PLACEATEND);
        else break;
    }
    var updatedKho = bufferDoc.layerSets.getByName("KHO_PHOI_GROUP");
    updatedKho.duplicate(printDoc, ElementPlacement.PLACEATEND);
    var finalGroup = groupXep.duplicate(printDoc, ElementPlacement.PLACEATBEGINNING);
    bufferDoc.close(SaveOptions.DONOTSAVECHANGES);
    app.activeDocument = printDoc;

    try { khoGroupPrint.remove(); } catch(e){}
    printDoc.layerSets.getByName("KHO_PHOI_GROUP").visible = false;

    // Xoay TOÀN BỘ kết quả của lần xếp này 90° quanh tâm của chính nó.
    // Canvas của file in (printDoc) không bị đổi kích thước.
    if (finalGroup && ui.rotateAll90) {
        finalGroup.rotate(90, AnchorPosition.MIDDLECENTER);
    }

    if (finalGroup) {
        var curX = finalGroup.bounds[0].as("cm");
        var curY = finalGroup.bounds[1].as("cm");
        finalGroup.translate(UnitValue(-curX, "cm"), UnitValue(-curY, "cm"));

        var targetX = CONFIG.marginLeft;
        var targetY = topY + (currentExtras.hasPlus ? 0 : CONFIG.marginTop);

        finalGroup.translate(
            UnitValue(targetX, "cm"),
            UnitValue(targetY, "cm")
        );
    }
    GuideManager.refresh(printDoc, topY + bufferY);
}
main();