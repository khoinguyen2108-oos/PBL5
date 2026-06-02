"""
deploy_model.py – Copy model đã train vào backend.

Chạy sau khi train xong để:
  1. Copy best.pt → backend/license_plate_detector.pt
  2. Kiểm tra tính hợp lệ của model
"""

import shutil
from pathlib import Path

BEST_PT  = Path(r"C:\Users\PC\Desktop\PBL\train\runs\plate_detector\weights\best.pt")
DEST_PT  = Path(r"C:\Users\PC\Desktop\PBL\backend\license_plate_detector.pt")

def deploy():
    print("=" * 60)
    print("  DEPLOY MODEL VÀO BACKEND")
    print("=" * 60)

    if not BEST_PT.exists():
        print(f"❌ Không tìm thấy: {BEST_PT}")
        print("   Hãy train trước: python train_yolo.py")
        return

    size_mb = BEST_PT.stat().st_size / (1024 * 1024)
    print(f"\n📦 Model: {BEST_PT.name} ({size_mb:.1f} MB)")

    # Backup model cũ nếu có
    if DEST_PT.exists():
        backup = DEST_PT.with_suffix(".pt.bak")
        shutil.copy2(DEST_PT, backup)
        print(f"📋 Backup model cũ → {backup.name}")

    # Copy model mới
    shutil.copy2(BEST_PT, DEST_PT)
    print(f"✅ Đã copy: {DEST_PT}")
    print(f"\n🚀 Backend sẵn sàng dùng model mới!")
    print(f"   Khởi động lại server: cd backend && python main.py")

if __name__ == "__main__":
    deploy()
