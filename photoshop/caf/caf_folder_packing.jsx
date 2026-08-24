#target photoshop

/*
    CAF PACKING ENGINE UNIFIED
    --------------------------
    Một packing engine duy nhất cho cả hai chế độ:

    MODE_CAF:
        - Virtual item dùng kích thước đích targetW x targetH.
        - Khi thi công ảnh thật, gọi CAF_Lib.hybridProcess().

    MODE_ORIGINAL:
        - Virtual item dùng kích thước vật lý gốc của từng file.
        - Khi thi công ảnh thật, không gọi CAF, không crop, không fit về target.
        - Có thể xoay 90 độ nếu placement đã chọn xoay.
        - Nếu khác resolution canvas, chỉ chuẩn hóa mật độ để bảo toàn kích thước
          vật lý theo cm; không biến đổi về targetW/targetH.

    Quy trình file:
        nguồn -> Chờ xếp -> xếp thành công -> thư mục nguồn
        Chờ xếp rỗng -> tự xóa.
*/

app.preferences.rulerUnits = Units.CM;

var EPS = 0.0001;
var IMAGE_EXT_RE = /\.(jpg|jpeg|png|tif|tiff|psd)$/i;
var MODE_CAF = "CAF";
var MODE_ORIGINAL = "ORIGINAL";

/* =========================================================
   TIỆN ÍCH CƠ BẢN
   ========================================================= */

function isFiniteNumber(value) {
    return typeof value === "number" && !isNaN(value) && isFinite(value);
}

function cmToPx(cm, dpi) {
    return Math.max(1, Math.round((cm / 2.54) * dpi));
}

function nearlyEqual(a, b) {
    return Math.abs(a - b) <= EPS;
}

function orientationOf(w, h) {
    if (Math.abs(w - h) <= 0.0001) return "SQUARE";
    return w > h ? "LANDSCAPE" : "PORTRAIT";
}

function copyArray(array) {
    return array.concat();
}

function safeCloseDocument(doc) {
    if (!doc) return;
    try {
        doc.close(SaveOptions.DONOTSAVECHANGES);
    } catch (ignore) {}
}

/* =========================================================
   CONTENT-AWARE FILL — CHỈ ĐƯỢC GỌI TRONG MODE_CAF
   ========================================================= */

var CAF_Lib = {
    detectBorder: function(doc) {
        var w = doc.width.as("px");
        var h = doc.height.as("px");
        var limit = Math.floor(Math.min(w, h) * 0.1);
        var ref = doc.colorSamplers.add([
            new UnitValue(0.5, "px"),
            new UnitValue(0.5, "px")
        ]);
        var bgColor = ref.color;
        ref.remove();

        var border = 0;
        for (var i = 0; i < limit; i++) {
            var points = [
                [i, i], [w / 2, i], [w - 1 - i, i],
                [i, h / 2], [w - 1 - i, h / 2],
                [i, h - 1 - i], [w / 2, h - 1 - i],
                [w - 1 - i, h - 1 - i]
            ];
            var isBorder = true;

            for (var p = 0; p < points.length; p++) {
                var sampler = doc.colorSamplers.add([
                    new UnitValue(points[p][0] + 0.5, "px"),
                    new UnitValue(points[p][1] + 0.5, "px")
                ]);
                var c = sampler.color.rgb;
                if (
                    Math.abs(c.red - bgColor.rgb.red) > 10 ||
                    Math.abs(c.green - bgColor.rgb.green) > 10 ||
                    Math.abs(c.blue - bgColor.rgb.blue) > 10
                ) {
                    isBorder = false;
                }
                sampler.remove();
                if (!isBorder) break;
            }

            if (!isBorder) {
                border = i;
                break;
            }
        }

        return border;
    },

    cleanOldBorder: function(doc, border) {
        if (!(border > 0)) return;

        var cz = border + 3;
        var w = doc.width.as("px");
        var h = doc.height.as("px");

        doc.selection.select([
            [cz, cz],
            [w - cz, cz],
            [w - cz, h - cz],
            [cz, h - cz]
        ]);
        doc.selection.invert();

        var descriptor = new ActionDescriptor();
        descriptor.putEnumerated(
            charIDToTypeID("Usng"),
            charIDToTypeID("FlCn"),
            stringIDToTypeID("contentAware")
        );
        executeAction(charIDToTypeID("Fl  "), descriptor, DialogModes.NO);
        doc.selection.deselect();
    },

    _setWorkingResolution: function(doc, dpi) {
        if (!(dpi > 0)) throw new Error("DPI phải lớn hơn 0.");
        doc.resizeImage(undefined, undefined, dpi, ResampleMethod.NONE);
    },

    _rotateSourceToTarget: function(doc, targetW, targetH) {
        var sourceW = doc.width.as("px");
        var sourceH = doc.height.as("px");
        var sourceOrientation = orientationOf(sourceW, sourceH);
        var targetOrientation = orientationOf(targetW, targetH);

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
            doc.flatten();
        }

        var bottom = doc.activeLayer;
        var work = bottom.duplicate();
        work.name = "CAF_WORK";
        work.allLocked = false;

        var top = work.duplicate();
        top.name = "CAF_ORIGINAL";
        top.allLocked = false;

        top.move(work, ElementPlacement.PLACEBEFORE);
        work.move(bottom, ElementPlacement.PLACEBEFORE);
        doc.activeLayer = work;

        return {
            top: top,
            work: work,
            bottom: bottom
        };
    },

    _mergeThreeLayers: function(doc, layers) {
        doc.activeLayer = layers.top;
        layers.top.merge();
        doc.activeLayer = doc.layers[0];
        doc.flatten();
    },

    _runCAF: function(doc, targetW, targetH) {
        if (doc.activeLayer.isBackgroundLayer) {
            doc.activeLayer.isBackgroundLayer = false;
        }

        var oldW = doc.width.as("px");
        var oldH = doc.height.as("px");
        var destinationRatio = targetW / targetH;
        var sourceRatio = oldW / oldH;

        if (sourceRatio > destinationRatio) {
            doc.resizeCanvas(
                doc.width,
                new UnitValue(oldW / destinationRatio, "px"),
                AnchorPosition.MIDDLECENTER
            );
        } else {
            doc.resizeCanvas(
                new UnitValue(oldH * destinationRatio, "px"),
                doc.height,
                AnchorPosition.MIDDLECENTER
            );
        }

        var newW = doc.width.as("px");
        var newH = doc.height.as("px");
        var insetLeft = (newW - oldW) / 2;
        var insetTop = (newH - oldH) / 2;
        var overlap = 5;

        doc.selection.select([
            [insetLeft + overlap, insetTop + overlap],
            [newW - insetLeft - overlap, insetTop + overlap],
            [newW - insetLeft - overlap, newH - insetTop - overlap],
            [insetLeft + overlap, newH - insetTop - overlap]
        ]);
        doc.selection.invert();

        var descriptor = new ActionDescriptor();
        descriptor.putEnumerated(
            charIDToTypeID("Usng"),
            charIDToTypeID("FlCn"),
            stringIDToTypeID("contentAware")
        );
        executeAction(charIDToTypeID("Fl  "), descriptor, DialogModes.NO);
        doc.selection.deselect();
        doc.flatten();
    },

    hybridProcess: function(doc, targetW, targetH, ratio, dpi) {
        if (!(targetW > 0) || !(targetH > 0)) {
            throw new Error("Kích thước CAF không hợp lệ.");
        }

        this._setWorkingResolution(doc, dpi);
        var rotationApplied = this._rotateSourceToTarget(doc, targetW, targetH);
        var layers = this._prepareThreeLayers(doc);
        doc.activeLayer = layers.work;

        var border = this.detectBorder(doc);
        this.cleanOldBorder(doc, border);

        ratio = Math.max(0, Math.min(1, ratio));

        var sourceW = doc.width.as("px");
        var sourceH = doc.height.as("px");
        var scaleCAF = Math.min(targetW / sourceW, targetH / sourceH);
        var scaleCrop = Math.max(targetW / sourceW, targetH / sourceH);
        var scale = scaleCAF + (scaleCrop - scaleCAF) * ratio;

        var newW = Math.max(1, Math.round(sourceW * scale));
        var newH = Math.max(1, Math.round(sourceH * scale));
        doc.resizeImage(
            new UnitValue(newW, "px"),
            new UnitValue(newH, "px"),
            doc.resolution,
            ResampleMethod.BICUBIC
        );

        var croppedW = Math.min(newW, targetW);
        var croppedH = Math.min(newH, targetH);
        if (croppedW !== newW || croppedH !== newH) {
            doc.resizeCanvas(
                new UnitValue(croppedW, "px"),
                new UnitValue(croppedH, "px"),
                AnchorPosition.MIDDLECENTER
            );
        }

        var workingW = doc.width.as("px");
        var workingH = doc.height.as("px");
        var missingW = targetW - workingW;
        var missingH = targetH - workingH;

        if (missingW > 0 || missingH > 0) {
            if (doc.activeLayer.isBackgroundLayer) {
                doc.activeLayer.isBackgroundLayer = false;
            }

            doc.resizeCanvas(
                new UnitValue(targetW, "px"),
                new UnitValue(targetH, "px"),
                AnchorPosition.MIDDLECENTER
            );

            var canvasW = doc.width.as("px");
            var canvasH = doc.height.as("px");
            var insetLeft = (canvasW - workingW) / 2;
            var insetTop = (canvasH - workingH) / 2;
            var overlap = 5;

            var x1 = Math.max(0, insetLeft + overlap);
            var y1 = Math.max(0, insetTop + overlap);
            var x2 = Math.min(canvasW, canvasW - insetLeft - overlap);
            var y2 = Math.min(canvasH, canvasH - insetTop - overlap);

            if (x2 > x1 && y2 > y1) {
                doc.selection.select([
                    [x1, y1], [x2, y1], [x2, y2], [x1, y2]
                ]);
                doc.selection.invert();

                var fillDescriptor = new ActionDescriptor();
                fillDescriptor.putEnumerated(
                    charIDToTypeID("Usng"),
                    charIDToTypeID("FlCn"),
                    stringIDToTypeID("contentAware")
                );
                executeAction(
                    charIDToTypeID("Fl  "),
                    fillDescriptor,
                    DialogModes.NO
                );
                doc.selection.deselect();
            }
        }

        if (border > 0) {
            var color = new RGBColor();
            color.red = 210;
            color.green = 210;
            color.blue = 210;
            doc.selection.selectAll();
            doc.selection.stroke(color, border, StrokeLocation.INSIDE);
            doc.selection.deselect();
        }

        this._mergeThreeLayers(doc, layers);
        return rotationApplied;
    }
};

/* =========================================================
   FILESYSTEM / QUEUE “CHỜ XẾP”
   ========================================================= */

function getImageFiles(folder) {
    if (!folder || !folder.exists) return [];

    var entries = folder.getFiles();
    var files = [];
    for (var i = 0; i < entries.length; i++) {
        if (entries[i] instanceof File && IMAGE_EXT_RE.test(entries[i].name)) {
            files.push(entries[i]);
        }
    }
    return files;
}

function ensureWaitFolder(sourceFolder) {
    var waitFolder = new Folder(sourceFolder.fsName + "/Chờ xếp");
    if (!waitFolder.exists && !waitFolder.create()) {
        throw new Error("Không thể tạo thư mục 'Chờ xếp'.");
    }
    return waitFolder;
}

function moveFileTo(sourceFile, destinationFolder) {
    if (!sourceFile || !sourceFile.exists) {
        throw new Error("File nguồn không tồn tại: " + sourceFile.fsName);
    }
    if (!destinationFolder || !destinationFolder.exists) {
        throw new Error("Thư mục đích không tồn tại.");
    }

    var target = new File(destinationFolder.fsName + "/" + sourceFile.name);
    if (target.exists) {
        var dot = sourceFile.name.lastIndexOf(".");
        var base = dot >= 0 ? sourceFile.name.substring(0, dot) : sourceFile.name;
        var ext = dot >= 0 ? sourceFile.name.substring(dot) : "";
        var suffix = 1;
        do {
            target = new File(
                destinationFolder.fsName + "/" + base + "_" + suffix + ext
            );
            suffix++;
        } while (target.exists);
    }

    if (!sourceFile.copy(target)) {
        throw new Error("Không thể copy file: " + sourceFile.fsName);
    }
    if (!sourceFile.remove()) {
        throw new Error(
            "Đã copy nhưng không thể xóa file nguồn: " + sourceFile.fsName
        );
    }
    return target;
}

function prepareQueue(sourceFolder) {
    var waitFolder = ensureWaitFolder(sourceFolder);
    var sourceFiles = getImageFiles(sourceFolder);

    for (var i = 0; i < sourceFiles.length; i++) {
        moveFileTo(sourceFiles[i], waitFolder);
    }

    // Đọc lại để bao gồm cả file còn tồn từ lần chạy trước.
    var queueFiles = getImageFiles(waitFolder);
    if (queueFiles.length === 0) {
        throw new Error("Không có ảnh nào trong thư mục nguồn hoặc Chờ xếp.");
    }

    return {
        folder: waitFolder,
        files: queueFiles
    };
}

function cleanupWaitFolder(waitFolder) {
    if (!waitFolder || !waitFolder.exists) return false;
    var remainingEntries = waitFolder.getFiles();
    if (remainingEntries.length !== 0) return false;
    return waitFolder.remove();
}

/* =========================================================
   ĐỌC KÍCH THƯỚC VÀ TẠO VIRTUAL ITEMS
   ========================================================= */

function readOriginalSizeCm(file) {
    var doc = null;
    try {
        doc = open(file);
        var width = doc.width.as("cm");
        var height = doc.height.as("cm");
        var resolution = doc.resolution;
        return {
            file: file,
            w: width,
            h: height,
            resolution: resolution,
            area: width * height
        };
    } finally {
        safeCloseDocument(doc);
    }
}

function buildVirtualItems(files, options) {
    var items = [];

    for (var i = 0; i < files.length; i++) {
        if (options.mode === MODE_CAF) {
            items.push({
                id: i,
                file: files[i],
                w: options.targetW,
                h: options.targetH,
                sourceW: null,
                sourceH: null,
                sourceResolution: null,
                area: options.targetW * options.targetH,
                canRotate: options.allowRotate
            });
        } else {
            var original = readOriginalSizeCm(files[i]);
            items.push({
                id: i,
                file: files[i],
                w: original.w,
                h: original.h,
                sourceW: original.w,
                sourceH: original.h,
                sourceResolution: original.resolution,
                area: original.area,
                canRotate: options.allowRotate
            });
        }
    }

    return items;
}

/* =========================================================
   PACKING ENGINE CHUNG — FREE RECTANGLES
   ========================================================= */

function rectArea(rect) {
    return Math.max(0, rect.w) * Math.max(0, rect.h);
}

function isContainedIn(a, b) {
    return (
        a.x >= b.x - EPS &&
        a.y >= b.y - EPS &&
        a.x + a.w <= b.x + b.w + EPS &&
        a.y + a.h <= b.y + b.h + EPS
    );
}

function pruneFreeRects(rects) {
    var clean = [];

    for (var i = 0; i < rects.length; i++) {
        var candidate = rects[i];
        if (candidate.w <= EPS || candidate.h <= EPS) continue;

        var contained = false;
        for (var j = 0; j < rects.length; j++) {
            if (i === j) continue;
            if (isContainedIn(candidate, rects[j])) {
                contained = true;
                break;
            }
        }

        if (!contained) clean.push(candidate);
    }

    return clean;
}

function splitFreeRect(freeRects, used) {
    var output = [];

    for (var i = 0; i < freeRects.length; i++) {
        var rect = freeRects[i];
        var ix1 = Math.max(rect.x, used.x);
        var iy1 = Math.max(rect.y, used.y);
        var ix2 = Math.min(rect.x + rect.w, used.x + used.w);
        var iy2 = Math.min(rect.y + rect.h, used.y + used.h);

        if (ix1 >= ix2 - EPS || iy1 >= iy2 - EPS) {
            output.push(rect);
            continue;
        }

        if (ix1 > rect.x + EPS) {
            output.push({
                x: rect.x,
                y: rect.y,
                w: ix1 - rect.x,
                h: rect.h
            });
        }
        if (ix2 < rect.x + rect.w - EPS) {
            output.push({
                x: ix2,
                y: rect.y,
                w: rect.x + rect.w - ix2,
                h: rect.h
            });
        }
        if (iy1 > rect.y + EPS) {
            output.push({
                x: rect.x,
                y: rect.y,
                w: rect.w,
                h: iy1 - rect.y
            });
        }
        if (iy2 < rect.y + rect.h - EPS) {
            output.push({
                x: rect.x,
                y: iy2,
                w: rect.w,
                h: rect.y + rect.h - iy2
            });
        }
    }

    return pruneFreeRects(output);
}

function placementScore(rect, usedW, usedH) {
    var leftoverW = rect.w - usedW;
    var leftoverH = rect.h - usedH;
    var shortFit = Math.min(leftoverW, leftoverH);
    var longFit = Math.max(leftoverW, leftoverH);
    var areaWaste = rect.w * rect.h - usedW * usedH;

    // Ưu tiên khe vừa khít; sau đó ưu tiên ít diện tích lãng phí.
    return {
        shortFit: shortFit,
        longFit: longFit,
        areaWaste: areaWaste
    };
}

function isScoreBetter(a, b) {
    if (!b) return true;
    if (a.shortFit < b.shortFit - EPS) return true;
    if (nearlyEqual(a.shortFit, b.shortFit)) {
        if (a.longFit < b.longFit - EPS) return true;
        if (nearlyEqual(a.longFit, b.longFit)) {
            return a.areaWaste < b.areaWaste - EPS;
        }
    }
    return false;
}

function findBestPlacement(freeRects, item, allowRotate) {
    var options = [
        { w: item.w, h: item.h, rotated: false }
    ];

    var canRotate = allowRotate && item.canRotate;
    if (canRotate && Math.abs(item.w - item.h) > EPS) {
        options.push({ w: item.h, h: item.w, rotated: true });
    }

    var best = null;

    for (var i = 0; i < freeRects.length; i++) {
        var rect = freeRects[i];

        for (var j = 0; j < options.length; j++) {
            var option = options[j];
            if (option.w > rect.w + EPS || option.h > rect.h + EPS) {
                continue;
            }

            var score = placementScore(rect, option.w, option.h);
            if (!best || isScoreBetter(score, best.score)) {
                best = {
                    x: rect.x,
                    y: rect.y,
                    w: option.w,
                    h: option.h,
                    rotated: option.rotated,
                    reservedW: option.w,
                    reservedH: option.h,
                    score: score
                };
            }
        }
    }

    return best;
}

/* =========================================================
   PLANNER KHUNG ẢO HỮU HẠN — DÙNG CHUNG CHO HAI MODE
   ========================================================= */

function sumAreaOfFreeRects(freeRects) {
    var area = 0;
    for (var i = 0; i < freeRects.length; i++) {
        area += rectArea(freeRects[i]);
    }
    return area;
}

function getMinimumItemArea(items) {
    var minArea = Infinity;
    for (var i = 0; i < items.length; i++) {
        var area = items[i].area;
        if (!(area > 0)) area = items[i].w * items[i].h;
        if (area < minArea) minArea = area;
    }
    return minArea;
}

/*
    Cận trên số phần tử có thể nằm trên một canvas.

    Đây là cận diện tích, không phải kết luận placement. Nó chỉ nói rằng
    không thể có nhiều hơn N_max phần tử vì tổng diện tích của chúng sẽ vượt
    diện tích canvas. Sau đó verifyVirtualPacking() còn phải kiểm tra hình
    chữ nhật, hướng xoay và sự phân mảnh của free rectangles.
*/
function calculateAreaUpperBound(items, canvasW, canvasH) {
    if (!items || items.length === 0) return 0;

    var minArea = getMinimumItemArea(items);
    if (!(minArea > 0)) return 0;

    var canvasArea = canvasW * canvasH;
    var byArea = Math.floor((canvasArea + EPS) / minArea);
    return Math.min(items.length, Math.max(0, byArea));
}

function clonePlacements(placements) {
    var out = [];
    for (var i = 0; i < placements.length; i++) {
        var p = placements[i];
        out.push({
            item: p.item,
            x: p.x,
            y: p.y,
            w: p.w,
            h: p.h,
            rotated: p.rotated,
            reservedW: p.reservedW,
            reservedH: p.reservedH
        });
    }
    return out;
}

function cloneRects(rects) {
    var out = [];
    for (var i = 0; i < rects.length; i++) {
        out.push({
            x: rects[i].x,
            y: rects[i].y,
            w: rects[i].w,
            h: rects[i].h
        });
    }
    return out;
}

function removeItemAt(items, index) {
    var out = [];
    for (var i = 0; i < items.length; i++) {
        if (i !== index) out.push(items[i]);
    }
    return out;
}

function virtualItemSignature(item) {
    var w = Math.round(item.w * 10000) / 10000;
    var h = Math.round(item.h * 10000) / 10000;
    return w + "x" + h + ":" + (item.canRotate ? "R" : "N");
}

function uniqueRepresentativeIndices(items) {
    var indices = [];
    var seen = {};

    for (var i = 0; i < items.length; i++) {
        var key = virtualItemSignature(items[i]);
        if (!seen[key]) {
            seen[key] = true;
            indices.push(i);
        }
    }

    return indices;
}

function placementKey(placement) {
    return (
        Math.round(placement.x * 10000) + ":" +
        Math.round(placement.y * 10000) + ":" +
        Math.round(placement.w * 10000) + ":" +
        Math.round(placement.h * 10000) + ":" +
        (placement.rotated ? "R" : "N")
    );
}

/*
    Sinh toàn bộ placement hình chữ nhật khả thi cho một item trong state
    hiện tại. Không chọn một vị trí duy nhất như greedy findBestPlacement();
    hàm này trả ra mọi ứng viên khác nhau để bộ tìm kiếm có thể quay lui.
*/
function enumerateVirtualPlacements(freeRects, item, allowRotate) {
    var orientations = [
        { w: item.w, h: item.h, rotated: false }
    ];

    if (
        allowRotate &&
        item.canRotate &&
        Math.abs(item.w - item.h) > EPS
    ) {
        orientations.push({
            w: item.h,
            h: item.w,
            rotated: true
        });
    }

    var candidates = [];
    var seen = {};

    for (var i = 0; i < freeRects.length; i++) {
        var rect = freeRects[i];

        for (var j = 0; j < orientations.length; j++) {
            var o = orientations[j];
            if (o.w > rect.w + EPS || o.h > rect.h + EPS) continue;

            var candidate = {
                x: rect.x,
                y: rect.y,
                w: o.w,
                h: o.h,
                rotated: o.rotated,
                reservedW: o.w,
                reservedH: o.h
            };
            var key = placementKey(candidate);

            if (!seen[key]) {
                seen[key] = true;
                candidate.score = placementScore(rect, o.w, o.h);
                candidates.push(candidate);
            }
        }
    }

    // Duyệt candidate tốt trước để nhanh chóng có nghiệm làm mốc cắt nhánh.
    candidates.sort(function(a, b) {
        if (isScoreBetter(a.score, b.score)) return -1;
        if (isScoreBetter(b.score, a.score)) return 1;
        return 0;
    });

    return candidates;
}

function isVirtualPlanBetter(candidate, best) {
    if (!best) return true;

    var a = canvasPlanMetrics(candidate, candidate.canvasW, candidate.canvasH);
    var b = canvasPlanMetrics(best, best.canvasW, best.canvasH);

    if (a.count !== b.count) return a.count > b.count;
    if (!nearlyEqual(a.waste, b.waste)) return a.waste < b.waste;
    if (a.fragmentation !== b.fragmentation) {
        return a.fragmentation < b.fragmentation;
    }
    if (!nearlyEqual(a.largestFreeArea, b.largestFreeArea)) {
        return a.largestFreeArea > b.largestFreeArea;
    }
    return false;
}

function searchVirtualPacking(state, targetCount, context) {
    context.nodes++;
    if (context.nodes > context.maxNodes) {
        context.aborted = true;
        return;
    }

    if (state.placements.length === targetCount) {
        var solved = {
            placements: clonePlacements(state.placements),
            remaining: state.remaining.concat(),
            freeRects: cloneRects(state.freeRects),
            canvasW: context.canvasW,
            canvasH: context.canvasH
        };
        if (isVirtualPlanBetter(solved, context.best)) {
            context.best = solved;
        }
        return;
    }

    if (state.remaining.length === 0) return;
    if (state.placements.length + state.remaining.length < targetCount) return;

    // Cắt nhánh bằng diện tích còn trống. Tổng free rectangle có thể là
    // cận trên hơi rộng khi có chồng lấn, nên phép cắt này không loại nhầm
    // nghiệm hợp lệ.
    var minArea = getMinimumItemArea(state.remaining);
    if (minArea > 0) {
        var possibleByArea = Math.floor(
            (sumAreaOfFreeRects(state.freeRects) + EPS) / minArea
        );
        var upper = state.placements.length + Math.min(
            state.remaining.length,
            possibleByArea
        );
        if (upper < targetCount) return;
    }

    // Các item cùng kích thước có cùng không gian hình học. Chỉ cần lấy một
    // đại diện mỗi nhóm để tránh lặp lại hàng nghìn nhánh giống hệt nhau;
    // file cụ thể vẫn được giữ trong item được chọn và sẽ được paste thật.
    var representatives = uniqueRepresentativeIndices(state.remaining);

    for (var ri = 0; ri < representatives.length; ri++) {
        var itemIndex = representatives[ri];
        var item = state.remaining[itemIndex];
        var candidates = enumerateVirtualPlacements(
            state.freeRects,
            item,
            context.allowRotate
        );

        if (candidates.length === 0) continue;

        for (var ci = 0; ci < candidates.length; ci++) {
            var candidate = candidates[ci];
            var nextPlacements = clonePlacements(state.placements);
            nextPlacements.push({
                item: item,
                x: candidate.x,
                y: candidate.y,
                w: candidate.w,
                h: candidate.h,
                rotated: candidate.rotated,
                reservedW: candidate.reservedW,
                reservedH: candidate.reservedH
            });

            var nextState = {
                placements: nextPlacements,
                remaining: removeItemAt(state.remaining, itemIndex),
                freeRects: splitFreeRect(state.freeRects, {
                    x: candidate.x,
                    y: candidate.y,
                    w: candidate.reservedW,
                    h: candidate.reservedH
                })
            };

            searchVirtualPacking(nextState, targetCount, context);
        }
    }
}

/*
    Kiểm tra một targetCount cụ thể bằng khung ảo.

    Hàm này không mở file Photoshop và không gọi CAF. Nó chỉ dùng w/h của
    virtual item, thử hướng gốc + xoay 90 độ, cắt free rectangles sau mỗi
    placement và quay lui khi một lựa chọn làm phân mảnh canvas.
*/
function verifyVirtualPacking(items, canvasW, canvasH, allowRotate, targetCount) {
    if (!items || items.length === 0 || targetCount <= 0) {
        return null;
    }

    var context = {
        canvasW: canvasW,
        canvasH: canvasH,
        allowRotate: allowRotate,
        best: null,
        nodes: 0,
        maxNodes: 250000,
        aborted: false
    };

    searchVirtualPacking({
        placements: [],
        remaining: items.concat(),
        freeRects: [{ x: 0, y: 0, w: canvasW, h: canvasH }]
    }, targetCount, context);

    // maxNodes chỉ là van an toàn cho danh sách cực lớn. Nếu đã có nghiệm
    // đúng targetCount thì vẫn trả nghiệm đó; nếu chưa có nghiệm, planner sẽ
    // thử candidate/order khác trước khi kết luận.
    return context.best;
}

function compareByArea(a, b) {
    return b.area - a.area || a.id - b.id;
}

function compareByLongSide(a, b) {
    return Math.max(b.w, b.h) - Math.max(a.w, a.h) || a.id - b.id;
}

function compareByShortSide(a, b) {
    return Math.min(b.w, b.h) - Math.min(a.w, a.h) || a.id - b.id;
}

function compareByPerimeter(a, b) {
    return (b.w + b.h) - (a.w + a.h) || a.id - b.id;
}

function compareByWidth(a, b) {
    return b.w - a.w || a.id - b.id;
}

function compareByHeight(a, b) {
    return b.h - a.h || a.id - b.id;
}

function compareNatural(a, b) {
    return a.id - b.id;
}

function getPackingStrategies() {
    return [
        compareNatural,
        compareByArea,
        compareByLongSide,
        compareByShortSide,
        compareByPerimeter,
        compareByWidth,
        compareByHeight
    ];
}

function canvasPlanMetrics(plan, canvasW, canvasH) {
    var usedArea = 0;
    var largestFreeArea = 0;

    for (var i = 0; i < plan.placements.length; i++) {
        usedArea += plan.placements[i].w * plan.placements[i].h;
    }
    for (var j = 0; j < plan.freeRects.length; j++) {
        largestFreeArea = Math.max(
            largestFreeArea,
            rectArea(plan.freeRects[j])
        );
    }

    return {
        count: plan.placements.length,
        waste: canvasW * canvasH - usedArea,
        fragmentation: plan.freeRects.length,
        largestFreeArea: largestFreeArea
    };
}

function isCanvasPlanBetter(candidate, best) {
    if (!best) return true;

    if (candidate.metrics.count !== best.metrics.count) {
        return candidate.metrics.count > best.metrics.count;
    }
    if (!nearlyEqual(candidate.metrics.waste, best.metrics.waste)) {
        return candidate.metrics.waste < best.metrics.waste;
    }
    if (candidate.metrics.fragmentation !== best.metrics.fragmentation) {
        return candidate.metrics.fragmentation < best.metrics.fragmentation;
    }
    return candidate.metrics.largestFreeArea > best.metrics.largestFreeArea + EPS;
}

/*
    Chọn lộ trình cho một canvas.

    Quy trình:
        1. Tính N_max bằng cận diện tích.
        2. Xét targetCount từ N_max xuống 1.
        3. Với mỗi targetCount, thử các thứ tự ưu tiên làm thứ tự khám phá.
        4. verifyVirtualPacking() duyệt placement hình học và quay lui.
        5. Nhận targetCount lớn nhất; trong cùng targetCount chọn waste nhỏ nhất.
*/
function chooseBestCanvasPlan(items, canvasW, canvasH, allowRotate) {
    if (!items || items.length === 0) {
        return {
            placements: [],
            remaining: [],
            freeRects: [{ x: 0, y: 0, w: canvasW, h: canvasH }],
            metrics: canvasPlanMetrics(
                { placements: [], freeRects: [{ x: 0, y: 0, w: canvasW, h: canvasH }] },
                canvasW,
                canvasH
            ),
            nMax: 0
        };
    }

    var nMax = calculateAreaUpperBound(items, canvasW, canvasH);
    var strategies = getPackingStrategies();

    for (var targetCount = nMax; targetCount >= 1; targetCount--) {
        var bestForCount = null;

        for (var s = 0; s < strategies.length; s++) {
            var ordered = copyArray(items);
            ordered.sort(strategies[s]);

            var candidate = verifyVirtualPacking(
                ordered,
                canvasW,
                canvasH,
                allowRotate,
                targetCount
            );

            if (!candidate) continue;
            candidate.nMax = nMax;
            candidate.targetCount = targetCount;
            candidate.strategyIndex = s;
            candidate.metrics = canvasPlanMetrics(
                candidate,
                canvasW,
                canvasH
            );

            if (isCanvasPlanBetter(candidate, bestForCount)) {
                bestForCount = candidate;
            }
        }

        // Vì đang xét từ lớn xuống nhỏ, nghiệm đầu tiên tìm được đã đạt
        // số phần tử tối đa theo hình học; không xét tiếp targetCount thấp hơn.
        if (bestForCount && bestForCount.placements.length === targetCount) {
            bestForCount.metrics = canvasPlanMetrics(
                bestForCount,
                canvasW,
                canvasH
            );
            return bestForCount;
        }
    }

    return {
        placements: [],
        remaining: items.concat(),
        freeRects: [{ x: 0, y: 0, w: canvasW, h: canvasH }],
        metrics: canvasPlanMetrics(
            { placements: [], freeRects: [{ x: 0, y: 0, w: canvasW, h: canvasH }] },
            canvasW,
            canvasH
        ),
        nMax: nMax,
        targetCount: 0
    };
}

function planAllCanvases(items, canvasW, canvasH, allowRotate) {
    var pages = [];
    var remaining = copyArray(items);
    var pageIndex = 0;

    while (remaining.length > 0) {
        var best = chooseBestCanvasPlan(
            remaining,
            canvasW,
            canvasH,
            allowRotate
        );

        if (!best || best.placements.length === 0) break;

        best.page = pageIndex;
        pages.push(best);
        remaining = best.remaining;
        pageIndex++;
    }

    return {
        pages: pages,
        unplaced: remaining
    };
}

/* =========================================================
   PHOTOSHOP EXECUTOR CHUNG
   ========================================================= */

function createPrintPage(canvasW, canvasH, resolution, pageNumber) {
    var name = "DAN_TRANG_CAF_" + (pageNumber < 10 ? "0" : "") + pageNumber;
    return app.documents.add(
        UnitValue(canvasW, "cm"),
        UnitValue(canvasH, "cm"),
        resolution,
        name
    );
}

function processWithCaf(doc, placement, options) {
    // Placement đã quyết định hướng. Vì vậy targetW/targetH được lấy trực tiếp
    // từ placement, không tự suy đoán lại trong executor.
    var targetWpx = cmToPx(placement.w, options.resolution);
    var targetHpx = cmToPx(placement.h, options.resolution);

    CAF_Lib.hybridProcess(
        doc,
        targetWpx,
        targetHpx,
        options.cafRatio,
        options.resolution
    );
}

function processOriginal(doc, placement, options) {
    if (placement.rotated) {
        doc.rotateCanvas(90);
    }

    /*
        Không gọi CAF.
        Không crop.
        Không mở rộng canvas.
        Không fit về targetW/targetH.

        Nếu nguồn có resolution khác canvas, việc chuẩn hóa dưới đây giữ nguyên
        kích thước vật lý placement.w x placement.h theo cm. Đây không phải CAF
        và không thay đổi kích thước hình học gốc; nó chỉ đưa mật độ điểm về
        resolution của canvas để paste theo cm không bị lệch.
    */
    if (Math.abs(doc.resolution - options.resolution) > 0.01) {
        doc.resizeImage(
            UnitValue(placement.w, "cm"),
            UnitValue(placement.h, "cm"),
            options.resolution,
            ResampleMethod.BICUBIC
        );
    }
}

function transferToPrint(sourceDoc, printDoc) {
    sourceDoc.selection.selectAll();
    // copy(true) lấy composite nhìn thấy, tránh chỉ copy active layer của PSD.
    sourceDoc.selection.copy(true);
    sourceDoc.close(SaveOptions.DONOTSAVECHANGES);

    app.activeDocument = printDoc;
    var layer = printDoc.paste();
    return layer;
}

function placeLayer(layer, x, y) {
    var left = layer.bounds[0].as("cm");
    var top = layer.bounds[1].as("cm");
    layer.translate(x - left, y - top);
}

function executeLayout(plan, options, sourceFolder) {
    var placed = 0;
    var openedPages = [];

    for (var p = 0; p < plan.pages.length; p++) {
        var page = plan.pages[p];
        var printDoc = createPrintPage(
            options.canvasW,
            options.canvasH,
            options.resolution,
            p + 1
        );
        openedPages.push(printDoc);

        for (var i = 0; i < page.placements.length; i++) {
            var placement = page.placements[i];
            var sourceDoc = null;

            try {
                sourceDoc = open(placement.item.file);

                if (options.mode === MODE_CAF) {
                    processWithCaf(sourceDoc, placement, options);
                } else {
                    processOriginal(sourceDoc, placement, options);
                }

                var layer = transferToPrint(sourceDoc, printDoc);
                sourceDoc = null;
                placeLayer(layer, placement.x, placement.y);

                // Chỉ trả file sau khi paste và đặt layer thành công.
                moveFileTo(placement.item.file, sourceFolder);
                placed++;
            } catch (error) {
                safeCloseDocument(sourceDoc);
                throw new Error(
                    "Lỗi khi xử lý '" + placement.item.file.name + "': " + error.message
                );
            }
        }
    }

    return {
        placed: placed,
        pages: plan.pages.length,
        openedPages: openedPages
    };
}

/* =========================================================
   VALIDATE / UI
   ========================================================= */

function parsePositive(text, label) {
    var value = parseFloat(text);
    if (!isFiniteNumber(value) || value <= 0) {
        throw new Error(label + " phải là số lớn hơn 0.");
    }
    return value;
}

function parseNonNegative(text, label) {
    var value = parseFloat(text);
    if (!isFiniteNumber(value) || value < 0) {
        throw new Error(label + " phải là số không âm.");
    }
    return value;
}

function makeLabeledField(parent, label, defaultValue, chars) {
    var group = parent.add("group");
    group.add("statictext", undefined, label);
    var field = group.add("edittext", undefined, defaultValue);
    field.characters = chars || 6;
    return field;
}

function buildDialog() {
    var win = new Window("dialog", "DÀN TRANG — PACKING ENGINE CHUNG");
    win.orientation = "column";
    win.alignChildren = "fill";

    var sourcePanel = win.add("panel", undefined, "Thư mục nguồn");
    var sourceGroup = sourcePanel.add("group");
    sourceGroup.add("statictext", undefined, "Thư mục:");
    var sourceField = sourceGroup.add("edittext", undefined, "");
    sourceField.characters = 34;
    var sourceButton = sourceGroup.add("button", undefined, "...");
    sourceButton.onClick = function() {
        var folder = Folder.selectDialog("Chọn thư mục chứa ảnh");
        if (folder) sourceField.text = folder.fsName;
    };

    var canvasPanel = win.add("panel", undefined, "Canvas in (cm)");
    var canvasGroup = canvasPanel.add("group");
    var canvasWField = makeLabeledField(canvasGroup, "W:", "12.3", 6);
    var canvasHField = makeLabeledField(canvasGroup, "H:", "29.1", 6);
    var resolutionField = makeLabeledField(canvasGroup, "DPI:", "300", 5);

    var modePanel = win.add("panel", undefined, "Phương thức xử lý ảnh");
    modePanel.orientation = "column";
    modePanel.alignChildren = "left";

    var cafRadio = modePanel.add(
        "radiobutton",
        undefined,
        "MODE_CAF — xử lý CAF theo kích thước đích"
    );
    var originalRadio = modePanel.add(
        "radiobutton",
        undefined,
        "MODE_ORIGINAL — giữ kích thước vật lý gốc, không CAF"
    );
    cafRadio.value = true;

    var targetPanel = win.add("panel", undefined, "Kích thước đích CAF (cm)");
    var targetGroup = targetPanel.add("group");
    var targetWField = makeLabeledField(targetGroup, "W:", "4", 5);
    var targetHField = makeLabeledField(targetGroup, "H:", "6", 5);
    var cafRatioField = makeLabeledField(targetGroup, "CAF/Crop %:", "0", 5);

    var packingPanel = win.add("panel", undefined, "Packing chung");
    var packingGroup = packingPanel.add("group");
    var allowRotate = packingGroup.add(
        "checkbox",
        undefined,
        "Cho phép xoay từng phần tử 90°"
    );
    allowRotate.value = true;

    var note = win.add(
        "statictext",
        undefined,
        "Planner dựng khung ảo, thử nhiều thứ tự và mở thêm canvas khi còn file."
    );
    note.alignment = "center";

    function updateModeControls() {
        var cafEnabled = cafRadio.value;
        targetWField.enabled = cafEnabled;
        targetHField.enabled = cafEnabled;
        cafRatioField.enabled = cafEnabled;
    }

    cafRadio.onClick = updateModeControls;
    originalRadio.onClick = updateModeControls;
    updateModeControls();

    var buttons = win.add("group");
    buttons.alignment = "center";
    buttons.add("button", undefined, "BẮT ĐẦU", { name: "ok" });
    buttons.add("button", undefined, "HỦY", { name: "cancel" });

    return {
        win: win,
        sourceField: sourceField,
        canvasWField: canvasWField,
        canvasHField: canvasHField,
        resolutionField: resolutionField,
        targetWField: targetWField,
        targetHField: targetHField,
        cafRatioField: cafRatioField,
        cafRadio: cafRadio,
        originalRadio: originalRadio,
        allowRotate: allowRotate
    };
}

function collectOptions(ui) {
    var sourcePath = ui.sourceField.text;
    if (!sourcePath) throw new Error("Vui lòng chọn thư mục nguồn.");

    var sourceFolder = new Folder(sourcePath);
    if (!sourceFolder.exists) {
        throw new Error("Thư mục nguồn không tồn tại.");
    }

    var mode = ui.cafRadio.value ? MODE_CAF : MODE_ORIGINAL;
    var options = {
        mode: mode,
        sourceFolder: sourceFolder,
        canvasW: parsePositive(ui.canvasWField.text, "Canvas W"),
        canvasH: parsePositive(ui.canvasHField.text, "Canvas H"),
        resolution: parsePositive(ui.resolutionField.text, "DPI"),
        allowRotate: ui.allowRotate.value,
        targetW: null,
        targetH: null,
        cafRatio: 0
    };

    if (mode === MODE_CAF) {
        options.targetW = parsePositive(ui.targetWField.text, "Target W");
        options.targetH = parsePositive(ui.targetHField.text, "Target H");
        var ratioPercent = parseNonNegative(
            ui.cafRatioField.text,
            "CAF/Crop %"
        );
        if (ratioPercent > 100) {
            throw new Error("CAF/Crop % phải nằm trong khoảng 0 đến 100.");
        }
        options.cafRatio = ratioPercent / 100;
    }

    return options;
}

/* =========================================================
   CHƯƠNG TRÌNH CHÍNH
   ========================================================= */

function main() {
    var ui = buildDialog();
    if (ui.win.show() !== 1) return;

    var options;
    var queue = null;
    var plan = null;

    try {
        options = collectOptions(ui);
        queue = prepareQueue(options.sourceFolder);

        // Chỉ dựng virtual item; chưa mở ảnh để thử placement.
        var items = buildVirtualItems(queue.files, options);

        // Một planner duy nhất cho cả MODE_CAF và MODE_ORIGINAL.
        plan = planAllCanvases(
            items,
            options.canvasW,
            options.canvasH,
            options.allowRotate
        );

        var impossibleCount = plan.unplaced.length;
        var execution = executeLayout(
            plan,
            options,
            options.sourceFolder
        );

        var waitEntriesBeforeCleanup = queue.folder.exists
            ? queue.folder.getFiles()
            : [];
        var queueEmpty = waitEntriesBeforeCleanup.length === 0;
        var queueDeleted = false;
        if (queueEmpty) {
            queueDeleted = cleanupWaitFolder(queue.folder);
        }

        var message = "Hoàn thành.\n" +
            "Đã xếp: " + execution.placed + " ảnh.\n" +
            "Số canvas: " + execution.pages + ".";

        if (impossibleCount > 0) {
            message += "\nCòn lại: " + impossibleCount +
                " ảnh trong 'Chờ xếp' vì không vừa canvas.";
        } else if (queueDeleted) {
            message += "\nThư mục 'Chờ xếp' đã được xóa vì đã rỗng.";
        } else if (queue.folder.exists) {
            message += "\nThư mục 'Chờ xếp' vẫn còn tồn tại.";
        }

        alert(message);
    } catch (error) {
        var left = 0;
        if (queue && queue.folder && queue.folder.exists) {
            left = getImageFiles(queue.folder).length;
        }

        var errorMessage = "Đã dừng xử lý.\n" + error.message;
        if (left > 0) {
            errorMessage += "\n\n" + left +
                " file vẫn được giữ trong 'Chờ xếp' để không mất dữ liệu.";
        }
        alert(errorMessage);
    }
}

main();
