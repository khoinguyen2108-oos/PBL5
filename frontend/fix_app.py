"""Patch app.js: 5s interval, isScanning guard, remove btnAutoScan refs."""
import re

with open('app.js', encoding='utf-8') as f:
    content = f.read()

# 1. Auto-start camera: toggleAutoScan -> _startAutoScan
content = content.replace(
    "if (!isAutoScan) toggleAutoScan();",
    "if (!isAutoScan) _startAutoScan();"
)

# 2. captureAndSend: add isScanning guard
old = "async function captureAndSend() {"
new = "// isScanning: tranh gui nhieu request cung luc\nlet isScanning = false;\n\nasync function captureAndSend() {"
content = content.replace(old, new, 1)

old_body = "  if (!stream) { showToast('Camera chưa sẵn sàng.', 'error'); return; }"
new_body = "  if (!stream || isScanning) return; // Bo qua neu dang scan hoac chua co camera"
if old_body in content:
    content = content.replace(old_body, new_body, 1)

# 3. sendImage: add isScanning flag + finally block
old_send = "async function sendImage(imageBlob) {\n  setResultLoading();"
new_send = "async function sendImage(imageBlob) {\n  if (isScanning) return;\n  isScanning = true;\n  setResultLoading();"
content = content.replace(old_send, new_send, 1)

# Add finally block before last closing brace of sendImage
# Find the catch block ending
old_catch_end = "    showToast('Lỗi kết nối: ' + err.message, 'error');\n  }\n}"
new_catch_end = "    setResultError('Loi ket noi: ' + err.message);\n  } finally {\n    isScanning = false;\n  }\n}"
if old_catch_end in content:
    content = content.replace(old_catch_end, new_catch_end, 1)

# 4. toggleAutoScan: replace with new version (5s, split into _start/_stop)
old_toggle = """// ── Auto Scan ──────────────────────────────────────
function toggleAutoScan() {
  isAutoScan = !isAutoScan;
  const btn   = document.getElementById('btnAutoScan');
  const badge = document.getElementById('autoScanBadge');

  if (isAutoScan) {
    btn.textContent = '⏹️ Tắt Auto Scan';
    btn.classList.replace('btn-outline', 'btn-primary');
    badge.style.display = '';
    autoTimer = setInterval(captureAndSend, 2000);
  } else {
    btn.textContent = '⚡ Bật Auto Scan (2 giây/lần)';
    btn.classList.replace('btn-primary', 'btn-outline');
    badge.style.display = 'none';
    clearInterval(autoTimer);
  }
}"""

new_toggle = """// -- Auto Scan (5 giay/lan) -----------------------
const AUTO_SCAN_INTERVAL = 5000;

function _startAutoScan() {
  isAutoScan = true;
  const badge = document.getElementById('autoScanBadge');
  if (badge) badge.style.display = '';
  clearInterval(autoTimer);
  autoTimer = setInterval(captureAndSend, AUTO_SCAN_INTERVAL);
}

function _stopAutoScan() {
  isAutoScan = false;
  const badge = document.getElementById('autoScanBadge');
  if (badge) badge.style.display = 'none';
  clearInterval(autoTimer);
}

// Giu lai toggleAutoScan de tuong thich voi code cu
function toggleAutoScan() {
  if (isAutoScan) _stopAutoScan(); else _startAutoScan();
}"""

if old_toggle in content:
    content = content.replace(old_toggle, new_toggle)
    print("Replaced toggleAutoScan OK")
else:
    print("WARNING: toggleAutoScan block not found exactly, trying partial...")
    # Try to find and replace just the interval
    content = content.replace(
        'autoTimer = setInterval(captureAndSend, 2000);',
        'autoTimer = setInterval(captureAndSend, 5000);'
    )
    print("Changed interval to 5000ms")

# Remove auto-scan toast spam: setResultError without showToast in auto mode
# (already handled by removing showToast from error path in sendImage)

with open('app.js', 'w', encoding='utf-8') as f:
    f.write(content)

print("app.js patched successfully!")
print("Changes:")
print("  - isScanning guard added")
print("  - Auto Scan interval: 5 seconds")
print("  - _startAutoScan / _stopAutoScan helpers added")
print("  - Camera auto-starts with _startAutoScan()")
