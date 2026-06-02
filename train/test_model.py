"""
test_model.py – Kiểm tra model YOLOv8 + PaddleOCR sau khi train.

Dùng sau khi train xong để:
  1. Chạy inference trên ảnh test
  2. Hiển thị kết quả detect biển số
  3. Chạy OCR và in kết quả nhận diện
  4. Lưu ảnh kết quả có vẽ bounding box
"""

import sys
import cv2
import numpy as np
from pathlib import Path

# ── Cấu hình ──────────────────────────────────────────────────
BEST_PT     = Path(r"C:\Users\PC\Desktop\PBL\train\runs\plate_detector\weights\best.pt")
OUTPUT_DIR  = Path(r"C:\Users\PC\Desktop\PBL\train\test_results")
YOLO_CONF   = 0.25
# Thư mục ảnh test (mặc định dùng val set)
TEST_IMGS   = Path(r"C:\Users\PC\Desktop\PBL\DataSet\images\val")

def load_paddle_ocr():
    """Load PaddleOCR model."""
    try:
        from paddleocr import PaddleOCR
        print("⏳ Đang load PaddleOCR...")
        ocr = PaddleOCR(
            use_angle_cls=True,
            lang="en",
            use_gpu=False,
            show_log=False,
        )
        print("✅ PaddleOCR sẵn sàng.")
        return ocr
    except ImportError:
        print("⚠️  PaddleOCR chưa cài. OCR sẽ bị bỏ qua.")
        print("   Cài bằng: pip install paddlepaddle paddleocr")
        return None

def ocr_with_paddle(ocr_engine, crop_bgr: np.ndarray) -> str:
    """Nhận diện ký tự biển số bằng PaddleOCR."""
    if ocr_engine is None:
        return ""
    try:
        result = ocr_engine.ocr(crop_bgr, cls=True)
        texts = []
        if result and result[0]:
            for line in result[0]:
                text  = line[1][0]
                conf  = line[1][1]
                if conf > 0.3:
                    texts.append(text.upper().strip())
        return " ".join(texts)
    except Exception as e:
        print(f"OCR lỗi: {e}")
        return ""

def draw_result(img, bbox, text, conf):
    """Vẽ bounding box và nhãn lên ảnh."""
    x1, y1, x2, y2 = bbox
    # Box màu xanh lá
    cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 0), 2)
    # Nền nhãn
    label = f"{text} ({conf:.2f})" if text else f"plate ({conf:.2f})"
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
    cv2.rectangle(img, (x1, y1 - th - 8), (x1 + tw + 4, y1), (0, 255, 0), -1)
    cv2.putText(img, label, (x1 + 2, y1 - 4),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
    return img

def run_test():
    print("=" * 60)
    print("  TEST MODEL YOLOv8 + PaddleOCR")
    print("=" * 60)

    # Kiểm tra model tồn tại
    if not BEST_PT.exists():
        print(f"❌ Không tìm thấy model: {BEST_PT}")
        print("   Hãy train trước: python train_yolo.py")
        sys.exit(1)

    # Load YOLO
    try:
        from ultralytics import YOLO
        print(f"⏳ Đang load model: {BEST_PT.name}")
        model = YOLO(str(BEST_PT))
        print("✅ YOLO model sẵn sàng.")
    except Exception as e:
        print(f"❌ Lỗi load YOLO: {e}")
        sys.exit(1)

    # Load PaddleOCR
    ocr = load_paddle_ocr()

    # Tìm ảnh test
    img_files = []
    if TEST_IMGS.exists():
        for ext in ["*.jpg", "*.jpeg", "*.png"]:
            img_files.extend(TEST_IMGS.glob(ext))
    img_files = img_files[:20]  # Chỉ test tối đa 20 ảnh

    if not img_files:
        print(f"❌ Không có ảnh trong: {TEST_IMGS}")
        sys.exit(1)

    print(f"\n🔍 Test trên {len(img_files)} ảnh...\n")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    total = 0
    detected = 0

    for img_path in img_files:
        img = cv2.imread(str(img_path))
        if img is None:
            continue
        total += 1

        # YOLO inference
        preds = model.predict(img, conf=YOLO_CONF, verbose=False)
        boxes = preds[0].boxes if preds else []

        if len(boxes) == 0:
            print(f"  [{img_path.name}] ❌ Không detect được biển số")
            continue

        detected += 1
        result_img = img.copy()

        for box in boxes:
            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
            conf = float(box.conf[0])

            # Crop biển số
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:
                continue

            # OCR
            plate_text = ocr_with_paddle(ocr, crop)
            print(f"  [{img_path.name}] ✅ Biển số: '{plate_text}' (conf={conf:.2f})")

            # Vẽ kết quả
            result_img = draw_result(result_img, (x1, y1, x2, y2), plate_text, conf)

        # Lưu ảnh kết quả
        out_path = OUTPUT_DIR / f"result_{img_path.name}"
        cv2.imwrite(str(out_path), result_img)

    # Tổng kết
    print(f"\n{'='*60}")
    print(f"  KẾT QUẢ:")
    print(f"  Tổng ảnh test  : {total}")
    print(f"  Detect thành công: {detected}/{total} ({detected/max(total,1)*100:.1f}%)")
    print(f"  Ảnh kết quả lưu tại: {OUTPUT_DIR}")
    print(f"{'='*60}")

if __name__ == "__main__":
    run_test()
