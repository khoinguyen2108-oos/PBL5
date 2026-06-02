"""
train_yolo.py - Train YOLOv8n de phat hien bien so xe Viet Nam.

THUAT TOAN (de giai thich voi giao vien):
==========================================
Transfer Learning voi YOLOv8n:
  - Dung pretrained weights tu COCO dataset (da hoc dac trung chung)
  - Fine-tune them tren dataset bien so VN (hoc dac trung rieng)
  - Nhanh hon 5-10x so voi train tu dau (scratch)

Kien truc YOLOv8n:
  - Backbone CSPDarknet: trich dac trung da tang (multi-scale features)
  - FPN/PAN Neck (C2f): ket hop dac trung tu nhieu do phan giai
  - Decoupled Head: 2 nhanh doc lap cho classification va regression
  - Anchor-free: du doan (cx, cy, w, h) truc tiep, khong can anchor boxes

Data Augmentation (tu dong boi Ultralytics):
  - Mosaic: ghep 4 anh thanh 1 -> tang da dang context
  - Random flip, scale, translate, rotate
  - HSV jitter: thay doi mau sac, do sang
  - Mixup: tron 2 anh
==========================================
"""

import os
import sys
from pathlib import Path

# Fix Windows encoding
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

# ── Cau hinh training ─────────────────────────────────────────
_HERE       = Path(__file__).resolve().parent   # absolute path de tranh path long nhau
DATA_YAML   = _HERE / "data.yaml"
OUTPUT_DIR  = _HERE / "runs"
MODEL_NAME  = "yolov8n.pt"   # Pretrained nano model (~3.2M params)
PROJECT     = str(OUTPUT_DIR)  # absolute -> YOLO khong them prefix 'detect/'
RUN_NAME    = "plate_detector"

# Hyper-parameters (toi uu cho CPU + ~380 anh)
EPOCHS      = 100    # So vong lap train
IMG_SIZE    = 640    # Kich thuoc anh dau vao (px)
BATCH_SIZE  = 8      # So anh/batch (giam xuong 4 neu RAM yeu)
PATIENCE    = 20     # Early stopping: dung neu khong cai thien sau N epochs
WORKERS     = 2      # So luong doc data (CPU)
DEVICE      = "cpu"  # "0" neu co GPU NVIDIA, "cpu" neu khong

# ── Data Augmentation ──────────────────────────────────────────
AUG_CONFIG = dict(
    hsv_h      = 0.015,
    hsv_s      = 0.7,
    hsv_v      = 0.4,
    degrees    = 5.0,
    translate  = 0.1,
    scale      = 0.5,
    shear      = 2.0,
    flipud     = 0.0,   # Khong flip doc (bien so khong lon nguoc)
    fliplr     = 0.5,   # Flip ngang 50%
    mosaic     = 1.0,
    mixup      = 0.1,
    copy_paste = 0.1,
)

def check_dataset():
    """Kiem tra dataset da duoc prepare chua."""
    import yaml
    with open(DATA_YAML, encoding='utf-8') as f:
        cfg = yaml.safe_load(f)
    base      = Path(cfg["path"])
    train_dir = base / cfg["train"]
    val_dir   = base / cfg["val"]

    if not train_dir.exists() or not any(train_dir.iterdir()):
        print("[ERROR] Chua co thu muc train! Hay chay truoc:")
        print("   python train/prepare_dataset.py")
        return False, 0, 0

    train_imgs = list(train_dir.glob("*.jpg")) + list(train_dir.glob("*.png"))
    val_imgs   = list(val_dir.glob("*.jpg"))   + list(val_dir.glob("*.png"))
    print(f"[OK] Train: {len(train_imgs)} anh | Val: {len(val_imgs)} anh")
    return True, len(train_imgs), len(val_imgs)

def train():
    print("=" * 60)
    print("  TRAIN YOLOv8n - BIEN SO XE VIET NAM")
    print("=" * 60)

    ok, n_train, n_val = check_dataset()
    if not ok:
        sys.exit(1)

    # Import Ultralytics
    try:
        from ultralytics import YOLO
    except ImportError:
        print("[ERROR] Chua cai ultralytics! Chay: pip install ultralytics")
        sys.exit(1)

    print(f"\n[CONFIG]")
    print(f"   Model    : {MODEL_NAME}")
    print(f"   Epochs   : {EPOCHS}")
    print(f"   Batch    : {BATCH_SIZE}")
    print(f"   Img size : {IMG_SIZE}px")
    print(f"   Device   : {DEVICE}")
    print(f"   Output   : {OUTPUT_DIR / RUN_NAME}")
    print(f"\n[START] Bat dau train (CPU ~30-60 phut voi {n_train} anh)...\n")

    # Load model pretrained
    model = YOLO(MODEL_NAME)

    # Train
    results = model.train(
        data       = str(DATA_YAML),
        epochs     = EPOCHS,
        imgsz      = IMG_SIZE,
        batch      = BATCH_SIZE,
        patience   = PATIENCE,
        workers    = WORKERS,
        device     = DEVICE,
        project    = PROJECT,
        name       = RUN_NAME,
        exist_ok   = True,
        pretrained = True,
        optimizer  = "AdamW",
        lr0        = 0.001,
        lrf        = 0.01,
        warmup_epochs = 3,
        val        = True,
        save       = True,
        save_period = 10,
        plots      = True,
        verbose    = True,
        **AUG_CONFIG,
    )

    # ── Lay duong dan thuc te ma YOLO luu ──────────────────────
    # model.trainer.save_dir la thu muc chinh xac, tranh doan sai
    try:
        save_dir = Path(model.trainer.save_dir)
    except Exception:
        # Fallback: thu tim best.pt trong cay thu muc runs
        found = list(OUTPUT_DIR.rglob("best.pt"))
        save_dir = found[0].parent.parent if found else Path(PROJECT) / RUN_NAME

    best_pt = save_dir / "weights" / "best.pt"

    print("\n" + "=" * 60)
    print("  KET QUA TRAIN")
    print("=" * 60)
    print(f"\n[SAVE DIR] {save_dir}")

    if best_pt.exists():
        print(f"[BEST] Model tot nhat: {best_pt}")

        # In metrics
        print(f"\n[METRICS]")
        try:
            metrics = results.results_dict
            print(f"   mAP50    : {metrics.get('metrics/mAP50(B)', 0):.4f}")
            print(f"   mAP50-95 : {metrics.get('metrics/mAP50-95(B)', 0):.4f}")
            print(f"   Precision: {metrics.get('metrics/precision(B)', 0):.4f}")
            print(f"   Recall   : {metrics.get('metrics/recall(B)', 0):.4f}")
        except Exception:
            pass

        # ── Tu dong copy best.pt vao backend ────────────────────
        import shutil
        backend_dir  = _HERE.parent / "backend"
        dest_pt      = backend_dir / "license_plate_detector.pt"
        try:
            shutil.copy2(best_pt, dest_pt)
            print(f"\n[DEPLOY] Da copy best.pt -> {dest_pt}")
            print(f"[OK] Backend se tu dong dung model moi khi khoi dong lai.")
        except Exception as e:
            print(f"\n[WARN] Copy that bai: {e}")
            print(f"   Copy thu cong: {best_pt}")
            print(f"   --> {dest_pt}")

        print(f"\n[NEXT] Khoi dong lai backend de ap dung model moi:")
        print(f"   cd ../backend && python main.py")
    else:
        # Tim tat ca best.pt trong thu muc train de bao loi ro hon
        found = list(_HERE.rglob("best.pt"))
        if found:
            print(f"[INFO] Tim thay best.pt o vi tri khac:")
            for f in found:
                print(f"   {f}")
            # Copy file tim thay dau tien
            import shutil
            backend_dir = _HERE.parent / "backend"
            dest_pt     = backend_dir / "license_plate_detector.pt"
            shutil.copy2(found[0], dest_pt)
            print(f"[DEPLOY] Da copy {found[0]} -> {dest_pt}")
        else:
            print("[WARN] Khong tim thay best.pt anywhere trong thu muc train.")
            print(f"   Thu muc tim kiem: {_HERE}")

if __name__ == "__main__":
    train()
