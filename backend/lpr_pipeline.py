"""
lpr_pipeline.py – Pipeline nhận diện biển số xe Việt Nam.

THUẬT TOÁN SỬ DỤNG (để giải thích với giáo viên):
=======================================================
Bước 1: Tiền xử lý ảnh (Image Preprocessing)
  - Resize ảnh về chiều rộng 800px, giữ tỉ lệ khung hình
  - Chuyển sang ảnh xám (Grayscale) khi cần

Bước 2: Phát hiện vùng biển số – YOLOv8n (Primary)
  YOLOv8n (You Only Look Once v8 nano):
    + Kiến trúc CNN một giai đoạn (single-stage detector)
    + Backbone: CSPDarknet – trích đặc trưng đa tầng (multi-scale)
    + Neck: C2f (Cross Stage Partial with Feature Pyramid)
    + Head: Decoupled head – dự đoán bbox + class độc lập
    + Anchor-free: dự đoán trực tiếp tâm bbox, không cần anchor boxes
    + Model 'nano' (~3.2M params) – cân bằng tốc độ/độ chính xác
  Ưu tiên model chuyên biển số (license_plate_detector.pt) nếu có,
  fallback sang yolov8n.pt (COCO) để lọc class 'car'/'motorcycle'.
  Phương pháp dự phòng – Contour Detection (nếu YOLO không detect):
    + Áp dụng Canny Edge Detection để tìm biên
    + Tìm contour, lọc theo diện tích và tỉ lệ khung hình

Bước 3: Tiền xử lý vùng biển số (Plate Preprocessing)
  - CLAHE (Contrast Limited Adaptive Histogram Equalization):
      Tăng độ tương phản cục bộ, không bị overexposure
  - Bilateral Filter:
      Lọc nhiễu nhưng giữ nguyên biên cạnh ký tự
  - Adaptive Thresholding (Gaussian):
      Nhị phân hóa ảnh theo ngưỡng cục bộ

Bước 4: Nhận diện ký tự – PaddleOCR (DB + CRNN)
  - Detection: DB (Differentiable Binarization) – detect vùng text
  - Angle Classifier: phân loại góc xoay (0° / 180°)
  - Recognition (CRNN): CNN + BiLSTM + CTC – nhận diện chuỗi ký tự
  - Ưu điểm hơn EasyOCR: nhanh hơn, chính xác hơn với font biển số VN

Bước 5: Chuẩn hóa biển số Việt Nam
  - Regex pattern: ^[0-9]{2}[A-Z]{1,2}[-.]?[0-9]{4,5}$
  - Sửa lỗi OCR thường gặp: O→0, I→1, Z→2, ...
  - Định dạng chuẩn: 51A-12345 hoặc 51A1-12345

Bước 6: Majority Voting (bỏ phiếu đa frame)
  - Lưu kết quả N frame gần nhất vào buffer (deque)
  - Biển số xuất hiện nhiều nhất được chọn là kết quả cuối
  - Giảm sai số do nhiễu, mờ, góc chụp
=======================================================
"""

import os
import re
import cv2
import numpy as np
import logging
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── Cấu hình ──────────────────────────────────────────────────
RESIZE_WIDTH       = 800       # px – resize trước khi detect
MIN_PLATE_AREA     = 800       # px² – diện tích tối thiểu biển số (nới lỏng)
MAX_PLATE_AREA     = 120000    # px² – diện tích tối đa
ASPECT_RATIO_MIN   = 1.2       # nới lỏng hơn
ASPECT_RATIO_MAX   = 8.0
OCR_MIN_CONFIDENCE = 0.25      # ngưỡng confidence EasyOCR (nới lỏng để bắt được nhiều hơn)
VOTE_BUFFER_SIZE   = 5
MIN_PLATE_CHARS    = 5         # nới lỏng: cho phép biển số ngắn hơn trong quá trình xử lý
YOLO_CONF          = 0.25      # ngưỡng confidence YOLO
YOLO_IOU           = 0.45      # ngưỡng IoU NMS của YOLO

# Đường dẫn model – đặt cạnh file này
_HERE = Path(__file__).parent
# Model chuyên biển số (ưu tiên dùng nếu có)
LP_MODEL_PATH = str(_HERE / "license_plate_detector.pt")
# Model COCO nano (fallback)
YOLO_NANO_PATH = str(_HERE / "yolov8n.pt")

# Bảng sửa lỗi OCR thường gặp
OCR_CORRECTION = {
    'O': '0', 'Q': '0', 'D': '0',
    'I': '1', 'L': '1',
    'Z': '2',
    'G': '6', 'b': '6',
    'B': '8',
    'S': '5',
}

# Regex biển số VN – hỗ trợ 3 dạng:
#   Dạng cũ  : 51A-12345   (2 số + 1-2 chữ + 4-5 số)
#   Dạng mới : 51A1-2345   (2 số + 1 chữ + 1 số series + 4 số)
#   Dạng mới : 51AB1-234   (2 số + 2 chữ + 1 số + 3-4 số)
VN_PLATE_PATTERN = re.compile(
    r'^(\d{2})'           # Tỉnh/thành (2 số)
    r'([A-HK-Z]{1,2})'   # Ký tự loại xe (1-2 chữ)
    r'(\d{1})?'          # Số series (dạng mới, tùy chọn)
    r'[-. ]?'            # Dấu phân cách (tùy chọn)
    r'(\d{3,5})$'        # Số thứ tự (3-5 số, linh hoạt hơn)
)

# COCO class IDs liên quan đến xe (dùng khi fallback sang yolov8n COCO)
VEHICLE_CLASS_IDS = {2, 3, 5, 7}   # car, motorcycle, bus, truck


# ── Data classes ───────────────────────────────────────────────
@dataclass
class PlateResult:
    plate_number:    str
    confidence:      float
    raw_ocr:         str
    is_valid_format: bool
    bbox:            Tuple[int, int, int, int]  # x, y, w, h
    method:          str   # 'yolo_lp' | 'yolo_vehicle' | 'contour'
    crop_b64:        str = ""


@dataclass
class RecognitionResult:
    found:      bool
    plates:     List[PlateResult] = field(default_factory=list)
    best:       Optional[PlateResult] = None
    elapsed_ms: float = 0.0
    image_size: Tuple[int, int] = (0, 0)  # width, height


# ── Lazy-load modules ──────────────────────────────────────────
_ocr_reader = None
_yolo_lp    = None   # model chuyên biển số
_yolo_coco  = None   # model COCO (fallback)
_yolo_mode  = None   # 'lp' | 'coco' | 'none'


def _get_ocr():
    """
    Lazy-load EasyOCR reader.
    Model CRNN: ResNet feature extractor + BiLSTM + CTC decoder.
    """
    global _ocr_reader
    if _ocr_reader is None:
        import easyocr
        logger.info("Dang tai EasyOCR...")
        _ocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
        logger.info("EasyOCR san sang.")
    return _ocr_reader

def _get_yolo():
    """
    Lazy-load YOLOv8n model.

    Ưu tiên:
      1. license_plate_detector.pt  – model chuyên biển số (class 0 = license_plate)
      2. yolov8n.pt                 – COCO model tự tải từ Ultralytics Hub
         → detect vehicle bbox, rồi crop + tìm biển số bằng contour bên trong

    Kiến trúc YOLOv8n:
      - Backbone CSPDarknet: trích đặc trưng đa tầng
      - FPN/PAN Neck (C2f): kết hợp đặc trưng nhiều scale
      - Decoupled Head: 2 nhánh riêng cho classification và regression
      - Anchor-free detection: dự đoán (cx, cy, w, h) trực tiếp
    """
    global _yolo_lp, _yolo_coco, _yolo_mode
    if _yolo_mode is not None:
        return

    try:
        from ultralytics import YOLO

        # Thử model chuyên biển số trước
        if os.path.exists(LP_MODEL_PATH):
            logger.info(f"Đang tải model biển số YOLOv8n: {LP_MODEL_PATH}")
            _yolo_lp = YOLO(LP_MODEL_PATH)
            _yolo_mode = 'lp'
            logger.info("YOLOv8n (license plate model) đã sẵn sàng.")
        else:
            # Fallback: tải yolov8n COCO (tự download ~6MB lần đầu)
            logger.info("Không tìm thấy license_plate_detector.pt. "
                        "Đang tải YOLOv8n COCO (lần đầu ~6MB)...")
            _yolo_coco = YOLO(YOLO_NANO_PATH if os.path.exists(YOLO_NANO_PATH)
                              else "yolov8n.pt")
            _yolo_mode = 'coco'
            logger.info("YOLOv8n COCO đã sẵn sàng (sẽ dùng contour trong ROI xe).")

    except Exception as exc:
        logger.warning(f"Không load được YOLO: {exc}. Sẽ dùng contour thuần.")
        _yolo_mode = 'none'


# ═══════════════════════════════════════════════════════════════
# BƯỚC 1: Load + Resize ảnh
# ═══════════════════════════════════════════════════════════════
def load_image(source) -> np.ndarray:
    """Nạp ảnh từ: bytes, numpy array, hoặc file path. Trả về BGR array."""
    if isinstance(source, np.ndarray):
        return source.copy()
    if isinstance(source, bytes):
        arr = np.frombuffer(source, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Không thể giải mã dữ liệu ảnh.")
        return img
    if isinstance(source, str):
        img = cv2.imread(source)
        if img is None:
            raise ValueError(f"Không tìm thấy file: {source}")
        return img
    raise TypeError(f"Loại dữ liệu không hỗ trợ: {type(source)}")


def resize_for_detection(img: np.ndarray) -> Tuple[np.ndarray, float]:
    """Resize ảnh về RESIZE_WIDTH px, giữ tỉ lệ. Trả về (ảnh, scale)."""
    h, w = img.shape[:2]
    if w <= RESIZE_WIDTH:
        return img, 1.0
    scale = RESIZE_WIDTH / w
    new_h = int(h * scale)
    resized = cv2.resize(img, (RESIZE_WIDTH, new_h), interpolation=cv2.INTER_AREA)
    return resized, scale


# ═══════════════════════════════════════════════════════════════
# BƯỚC 2A: Phát hiện biển số bằng YOLOv8n
# ═══════════════════════════════════════════════════════════════
def detect_plates_yolo(img_bgr: np.ndarray) -> List[Tuple[Tuple[int,int,int,int], float, str]]:
    """
    Phát hiện vùng biển số bằng YOLOv8n.

    Trả về list[(bbox_xywh, confidence, method_tag)].

    Chế độ 'lp'   : model chuyên biển số → detect thẳng bbox biển số.
    Chế độ 'coco' : detect xe → crop ROI → tìm biển số bằng contour trong ROI.
    """
    _get_yolo()
    results_out = []

    # ── Chế độ 1: Model chuyên biển số ──────────────────────
    if _yolo_mode == 'lp' and _yolo_lp is not None:
        try:
            preds = _yolo_lp.predict(
                img_bgr,
                conf=YOLO_CONF,
                iou=YOLO_IOU,
                verbose=False,
            )
            for r in preds:
                for box in r.boxes:
                    x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                    conf = float(box.conf[0])
                    w = x2 - x1
                    h = y2 - y1
                    if w > 0 and h > 0:
                        results_out.append(((x1, y1, w, h), conf, 'yolo_lp'))
        except Exception as exc:
            logger.warning(f"YOLO LP predict lỗi: {exc}")

    # ── Chế độ 2: COCO model – detect xe → contour trong ROI ─
    elif _yolo_mode == 'coco' and _yolo_coco is not None:
        try:
            preds = _yolo_coco.predict(
                img_bgr,
                conf=YOLO_CONF,
                iou=YOLO_IOU,
                classes=list(VEHICLE_CLASS_IDS),
                verbose=False,
            )
            for r in preds:
                for box in r.boxes:
                    cls_id = int(box.cls[0])
                    if cls_id not in VEHICLE_CLASS_IDS:
                        continue
                    x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                    # Expand một chút để không cắt sát
                    pad_x = int((x2 - x1) * 0.05)
                    pad_y = int((y2 - y1) * 0.05)
                    x1 = max(0, x1 - pad_x)
                    y1 = max(0, y1 - pad_y)
                    x2 = min(img_bgr.shape[1], x2 + pad_x)
                    y2 = min(img_bgr.shape[0], y2 + pad_y)

                    roi = img_bgr[y1:y2, x1:x2]
                    if roi.size == 0:
                        continue

                    # Tìm biển số trong ROI xe bằng contour
                    roi_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                    inner = detect_plates_contour(roi_gray)
                    for (ix, iy, iw, ih) in inner:
                        # Chuyển tọa độ về frame gốc
                        abs_bbox = (x1 + ix, y1 + iy, iw, ih)
                        results_out.append((abs_bbox, 0.65, 'yolo_vehicle'))
        except Exception as exc:
            logger.warning(f"YOLO COCO predict lỗi: {exc}")

    return results_out


# ═══════════════════════════════════════════════════════════════
# BƯỚC 2B: Phát hiện biển số bằng Contour (dự phòng)
# ═══════════════════════════════════════════════════════════════
def detect_plates_contour(gray: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """
    Contour Detection – phương pháp dự phòng khi YOLO không detect được.

    Thuật toán:
      1. Bilateral filter – giữ cạnh, giảm noise
      2. Canny edge detection – tìm biên
      3. Morphological closing – nối biên bị đứt
      4. findContours – tìm tất cả contour
      5. Lọc theo: diện tích, aspect ratio, solidity
    """
    bilateral = cv2.bilateralFilter(gray, 11, 17, 17)
    edges = cv2.Canny(bilateral, 20, 180)   # ngưỡng Canny nới lỏng hơn
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    plates = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if not (MIN_PLATE_AREA < area < MAX_PLATE_AREA):
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        aspect = w / max(h, 1)
        if not (ASPECT_RATIO_MIN <= aspect <= ASPECT_RATIO_MAX):
            continue
        hull = cv2.convexHull(cnt)
        hull_area = cv2.contourArea(hull)
        solidity = area / max(hull_area, 1)
        if solidity < 0.50:   # nới lỏng từ 0.60
            continue
        plates.append((x, y, w, h))
    return plates


# ═══════════════════════════════════════════════════════════════
# BƯỚC 3: Tiền xử lý vùng biển số
# ═══════════════════════════════════════════════════════════════
def preprocess_plate(plate_crop: np.ndarray) -> np.ndarray:
    """
    Tiền xử lý ảnh biển số để tối ưu OCR.

    Chuỗi xử lý:
      Gray → Resize (chiều cao 80px) → CLAHE → Sharpen → Bilateral → AdaptiveThreshold
    """
    if len(plate_crop.shape) == 3:
        gray = cv2.cvtColor(plate_crop, cv2.COLOR_BGR2GRAY)
    else:
        gray = plate_crop.copy()

    target_h = 80
    h, w = gray.shape
    scale = target_h / max(h, 1)
    resized = cv2.resize(gray, (int(w * scale), target_h), interpolation=cv2.INTER_CUBIC)

    # CLAHE: tăng tương phản cục bộ
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(resized)

    # Unsharp Masking – làm nét cạnh ký tự
    sharpen_kernel = np.array([[-1, -1, -1],
                               [-1,  9, -1],
                               [-1, -1, -1]], dtype=np.float32)
    sharpened = cv2.filter2D(enhanced, -1, sharpen_kernel)
    sharpened = np.clip(sharpened, 0, 255).astype(np.uint8)

    # Bilateral Filter: loại nhiễu, giữ biên
    denoised = cv2.bilateralFilter(sharpened, 9, 75, 75)

    # Adaptive Threshold (Gaussian):
    binary = cv2.adaptiveThreshold(
        denoised, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        blockSize=15, C=8,
    )
    return binary


# ═══════════════════════════════════════════════════════════════
# BƯỚC 4: OCR với PaddleOCR (DB + CRNN)
# ═══════════════════════════════════════════════════════════════
def ocr_plate(plate_img):
    """Nhan dien ky tu bien so dung EasyOCR (CRNN).
    Tra ve list[(text, confidence)].
    """
    reader = _get_ocr()
    if reader is None:
        return []
    allowlist = "ABCDEFGHKLMNPRSTUVXYZ0123456789-."
    if len(plate_img.shape) == 2:
        img_in = cv2.cvtColor(plate_img, cv2.COLOR_GRAY2BGR)
    else:
        img_in = plate_img
    try:
        res = reader.readtext(img_in, allowlist=allowlist, detail=1,
                              paragraph=False, min_size=10)
        return [(t.upper().strip(), c) for (_, t, c) in res
                if c >= OCR_MIN_CONFIDENCE and t.strip()]
    except Exception as exc:
        logger.warning("EasyOCR error: %s", exc)
        return []


# ═══════════════════════════════════════════════════════════════
# BƯỚC 5: Chuẩn hóa biển số Việt Nam
# ═══════════════════════════════════════════════════════════════
def normalize_vn_plate(raw: str) -> Tuple[str, bool]:
    """
    Chuẩn hóa biển số VN từ kết quả OCR thô.

    Bước:
      1. Loại bỏ ký tự đặc biệt, chỉ giữ chữ và số
      2. Sửa lỗi OCR nhầm ký tự (bảng OCR_CORRECTION)
      3. Định dạng lại: XX[A-Z]-XXXXX
      4. Kiểm tra regex VN_PLATE_PATTERN
    """
    cleaned = re.sub(r'[^A-Z0-9.\-]', '', raw.upper())
    if len(cleaned) < 5:
        return cleaned, False

    # Loại bỏ dấu gạch ngang/chấm để xử lý
    no_sep = re.sub(r'[-.]', '', cleaned)

    # Sửa lỗi OCR ở 2 ký tự đầu (phải là số)
    if len(no_sep) >= 2:
        fixed_prefix = "".join(OCR_CORRECTION.get(ch, ch) for ch in no_sep[:2])
        no_sep = fixed_prefix + no_sep[2:]

    # Thử khớp cấu trúc biển số VN từ chuỗi đã làm sạch:
    #   m = 2 số + 1-2 chữ + (1 số series tùy chọn) + 3-5 số
    m = re.match(
        r'^(\d{2})'         # 2 số tỉnh
        r'([A-HK-Z]{1,2})'  # 1-2 chữ loại xe
        r'(\d{1})?'         # 1 số series (dạng mới, tùy chọn)
        r'(\d{3,5})$',      # 3-5 số thứ tự
        no_sep
    )

    if m:
        tinh   = m.group(1)               # vd: 99
        loai   = m.group(2)               # vd: E
        series = m.group(3) or ''         # vd: 1  (có hoặc không)
        stt    = m.group(4)               # vd: 2268
        # Định dạng chuẩn: 99E1-2268 hoặc 51A-12345
        if series:
            normalized = f"{tinh}{loai}{series}-{stt}"
        else:
            normalized = f"{tinh}{loai}-{stt}"
        return normalized, True

    # Không khớp cấu trúc chuẩn → trả về chuỗi đã làm sạch + is_valid=False
    normalized = re.sub(r'[-. ]+', '-', cleaned)
    return normalized, False


# ═══════════════════════════════════════════════════════════════
# BƯỚC 6: Majority Voting trên nhiều frame
# ═══════════════════════════════════════════════════════════════
class PlateVoter:
    """
    Buffer bỏ phiếu (majority voting) trên N frame liên tiếp.

    Thuật toán:
      - Lưu kết quả N frame gần nhất trong deque
      - Đếm tần suất bằng Counter
      - Biển số nhiều phiếu nhất là kết quả → giảm nhiễu
    """
    def __init__(self, buffer_size: int = VOTE_BUFFER_SIZE):
        self.buffer: deque = deque(maxlen=buffer_size)
        self.buffer_size = buffer_size

    def vote(self, plate: Optional[str]) -> Optional[str]:
        if plate:
            self.buffer.append(plate)
        if not self.buffer:
            return None
        counter = Counter(self.buffer)
        best, count = counter.most_common(1)[0]
        if count >= max(2, self.buffer_size // 2):
            return best
        return None

    def reset(self):
        self.buffer.clear()


def _ocr_full_image(img_bgr: np.ndarray) -> List[Tuple[str, float]]:
    """
    Chạy PaddleOCR trực tiếp trên toàn bộ ảnh (fallback cuối cùng).
    Dùng khi YOLO và Contour đều không tìm ra vùng biển số.
    Lọc kết quả theo pattern biển số VN.
    """
    reader = _get_ocr()
    if reader is None:
        return []

    try:
        # ── PaddleOCR toàn ảnh ────────────────────────────────
        result = reader.ocr(img_bgr, cls=True)
        hits = []
        if result and result[0]:
            for line in result[0]:
                text = line[1][0].upper().strip()
                conf = float(line[1][1])
                if conf < OCR_MIN_CONFIDENCE or not text:
                    continue
                filtered = re.sub(r'[^A-Z0-9.\-]', '', text)
                if len(re.sub(r'[^A-Z0-9]', '', filtered)) >= 5:
                    hits.append((filtered, conf))
        return hits
    except AttributeError:
        # ── EasyOCR fallback ───────────────────────────────────
        allowlist = "ABCDEFGHKLMNPRSTUVXYZ0123456789-."
        try:
            results = reader.readtext(
                img_bgr,
                allowlist=allowlist,
                detail=1,
                paragraph=False,
                min_size=8,
            )
        except Exception as exc:
            logger.warning(f"EasyOCR toàn ảnh lỗi: {exc}")
            return []
        hits = []
        for (bbox_pts, text, conf) in results:
            text = text.upper().strip()
            if conf < OCR_MIN_CONFIDENCE or not text:
                continue
            if len(re.sub(r'[^A-Z0-9]', '', text)) >= 5:
                hits.append((text, conf))
        return hits
    except Exception as exc:
        logger.warning(f"OCR toàn ảnh lỗi: {exc}")
        return []


# ═══════════════════════════════════════════════════════════════
# Pipeline tổng hợp
# ═══════════════════════════════════════════════════════════════
def recognize(source, cascade_path: str = "") -> RecognitionResult:
    """
    Chạy toàn bộ pipeline nhận diện biển số.

    source: bytes | np.ndarray | str (file path)

    Luồng xử lý (3 tầng fallback):
      Tầng 1: YOLOv8n detect → crop → preprocess → EasyOCR
      Tầng 2: Contour detect → crop → preprocess → EasyOCR
      Tầng 3: EasyOCR trực tiếp trên TOÀN ẢNH (fallback cuối)
    """
    import time
    t0 = time.time()

    # Bước 1: Load ảnh
    img = load_image(source)
    h_orig, w_orig = img.shape[:2]

    # Bước 2: Resize
    img_small, scale = resize_for_detection(img)
    gray = cv2.cvtColor(img_small, cv2.COLOR_BGR2GRAY)

    # ── Tầng 1: YOLOv8n detect ───────────────────────────────
    plate_regions = detect_plates_yolo(img_small)
    logger.debug(f"YOLO detect: {len(plate_regions)} vùng")

    # ── Tầng 2: Contour dự phòng ─────────────────────────────
    if not plate_regions:
        contour_bboxes = detect_plates_contour(gray)
        for bbox in contour_bboxes:
            plate_regions.append((bbox, 0.55, 'contour'))
        logger.debug(f"Contour detect: {len(contour_bboxes)} vùng")

    # Bước 3, 4, 5: Crop → Preprocess → OCR → Normalize
    results: List[PlateResult] = []

    for (x, y, w, h), det_conf, method in plate_regions:
        crop = img_small[y:y+h, x:x+w]
        if crop.size == 0:
            continue

        processed = preprocess_plate(crop)
        ocr_hits  = ocr_plate(processed)

        if not ocr_hits:
            # Thử thêm: OCR trực tiếp trên crop gốc (không preprocess)
            ocr_hits = ocr_plate(crop)

        if not ocr_hits:
            continue

        raw_text = " ".join(t for t, _ in ocr_hits)
        avg_conf = sum(c for _, c in ocr_hits) / len(ocr_hits)
        plate_num, is_valid = normalize_vn_plate(raw_text)

        if not plate_num or len(re.sub(r'[^A-Z0-9]', '', plate_num)) < MIN_PLATE_CHARS:
            continue

        sx = 1 / scale
        bbox_orig = (int(x*sx), int(y*sx), int(w*sx), int(h*sx))

        results.append(PlateResult(
            plate_number    = plate_num,
            confidence      = round(avg_conf * det_conf, 4),
            raw_ocr         = raw_text,
            is_valid_format = is_valid,
            bbox            = bbox_orig,
            method          = method,
        ))

    # ── Tầng 3: Fallback OCR toàn ảnh ────────────────────────
    # Kích hoạt khi không có vùng detect được HOẶC vùng detect không cho ra kết quả
    if not results:
        logger.info("Không detect được vùng biển số → fallback OCR toàn ảnh...")
        full_hits = _ocr_full_image(img_small)
        logger.info(f"OCR toàn ảnh: {full_hits}")

        if full_hits:
            raw_text = " ".join(t for t, _ in full_hits)
            avg_conf = sum(c for _, c in full_hits) / len(full_hits)
            plate_num, is_valid = normalize_vn_plate(raw_text)

            if plate_num and len(re.sub(r'[^A-Z0-9]', '', plate_num)) >= MIN_PLATE_CHARS:
                results.append(PlateResult(
                    plate_number    = plate_num,
                    confidence      = round(avg_conf * 0.5, 4),  # confidence nhân 0.5 vì không có detect vùng
                    raw_ocr         = raw_text,
                    is_valid_format = is_valid,
                    bbox            = (0, 0, w_orig, h_orig),
                    method          = 'full_image_ocr',
                ))

    # Sắp xếp: ưu tiên is_valid và confidence cao
    results.sort(key=lambda p: (p.is_valid_format, p.confidence), reverse=True)

    elapsed = (time.time() - t0) * 1000
    logger.info(f"Pipeline xong: {len(results)} biển số, {elapsed:.0f}ms")

    if not results:
        return RecognitionResult(
            found=False, elapsed_ms=elapsed,
            image_size=(w_orig, h_orig)
        )

    return RecognitionResult(
        found      = True,
        plates     = results,
        best       = results[0],
        elapsed_ms = elapsed,
        image_size = (w_orig, h_orig),
    )
