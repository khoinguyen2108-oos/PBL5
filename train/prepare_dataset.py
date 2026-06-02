"""
prepare_dataset.py - Chuan bi dataset truoc khi train YOLOv8.

Chuc nang:
  1. Kiem tra tinh hop le cua tat ca file label (YOLO format)
  2. Dong bo anh voi label (bo qua anh khong co label)
  3. Chia tap train/val theo ti le 80/20 (co shuffle)
  4. Copy anh + label vao dung thu muc cau truc YOLO
  5. In bao cao tong ket

Cau truc dau ra:
  DataSet/
  |- images/
  |  |- train/   <- 80% anh
  |  +- val/     <- 20% anh
  +- labels/
     |- train/   <- label tuong ung
     +- val/
"""

import os
import shutil
import random
import sys
from pathlib import Path

# Fix encoding tren Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

# ── Cau hinh ──────────────────────────────────────────────────
DATASET_DIR = Path(r"C:\Users\PC\Desktop\PBL\DataSet")
IMG_SRC     = DATASET_DIR / "images"
LBL_SRC     = DATASET_DIR / "labels"
VAL_RATIO   = 0.2
RANDOM_SEED = 42
IMG_EXTS    = {".jpg", ".jpeg", ".png", ".bmp"}


def validate_label(label_path: Path) -> bool:
    """Kiem tra file label co dung YOLO format khong."""
    try:
        with open(label_path, "r") as f:
            lines = [l.strip() for l in f if l.strip()]
        if not lines:
            return False
        for line in lines:
            parts = line.split()
            if len(parts) != 5:
                return False
            int(parts[0])
            vals = [float(v) for v in parts[1:]]
            if not all(0.0 <= v <= 1.0 for v in vals):
                return False
        return True
    except Exception:
        return False


def prepare():
    print("=" * 60)
    print("  CHUAN BI DATASET YOLO")
    print("=" * 60)

    valid_pairs      = []
    skipped_no_label = []
    skipped_bad      = []

    for img_path in sorted(IMG_SRC.iterdir()):
        if img_path.suffix.lower() not in IMG_EXTS:
            continue
        # Bo qua thu muc train/val (neu da ton tai)
        if img_path.is_dir():
            continue
        lbl_path = LBL_SRC / (img_path.stem + ".txt")
        if not lbl_path.exists():
            skipped_no_label.append(img_path.name)
            continue
        if not validate_label(lbl_path):
            skipped_bad.append(img_path.name)
            continue
        valid_pairs.append((img_path, lbl_path))

    print(f"\n[OK]  Cap anh-label hop le : {len(valid_pairs)}")
    print(f"[!!]  Khong co label       : {len(skipped_no_label)}")
    print(f"[XX]  Label loi format     : {len(skipped_bad)}")

    if len(valid_pairs) < 10:
        print("\n[ERROR] Qua it du lieu! Can it nhat 10 cap anh-label.")
        return False

    # Shuffle & chia
    random.seed(RANDOM_SEED)
    random.shuffle(valid_pairs)
    val_count   = max(1, int(len(valid_pairs) * VAL_RATIO))
    train_count = len(valid_pairs) - val_count
    train_pairs = valid_pairs[val_count:]
    val_pairs   = valid_pairs[:val_count]

    print(f"\n[SPLIT] Phan chia:")
    print(f"   Train : {train_count} anh ({100 - int(VAL_RATIO * 100)}%)")
    print(f"   Val   : {val_count}   anh ({int(VAL_RATIO * 100)}%)")

    # Tao thu muc
    for split in ["train", "val"]:
        (IMG_SRC / split).mkdir(parents=True, exist_ok=True)
        (LBL_SRC / split).mkdir(parents=True, exist_ok=True)

    def copy_pairs(pairs, split):
        for img_path, lbl_path in pairs:
            shutil.copy2(img_path, IMG_SRC / split / img_path.name)
            shutil.copy2(lbl_path, LBL_SRC / split / lbl_path.name)

    print("\n[COPY] Dang copy files...")
    copy_pairs(train_pairs, "train")
    copy_pairs(val_pairs,   "val")

    print(f"\n[DONE] Dataset san sang:")
    print(f"   images/train : {train_count} anh")
    print(f"   images/val   : {val_count} anh")
    print("\n>> Tiep theo: chay   python train/train_yolo.py")
    return True


if __name__ == "__main__":
    prepare()
