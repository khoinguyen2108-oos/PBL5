/**
 * app.js – Logic frontend cho hệ thống bãi giữ xe thông minh.
 *
 * Chức năng:
 *   - Truy cập webcam qua getUserMedia API
 *   - Chụp frame và gửi lên backend (POST /api/scan)
 *   - Backend tự phân biệt: xe chưa vào → Entry, xe đang trong → Exit
 *   - Animation cổng mở/đóng
 *   - Hiển thị hóa đơn khi xe ra
 *   - Lịch sử xe vào/ra realtime
 *   - Doanh thu theo từng ngày
 */

'use strict';

const API = 'http://localhost:8000';

// ── Auth ─────────────────────────────────────────
function logout() {
  if (!confirm('Bạn có chắc muốn đăng xuất?')) return;
  sessionStorage.removeItem('sp_auth');
  sessionStorage.removeItem('sp_user');
  window.location.replace('login.html');
}

// Hiển thị tên user trên header
(function() {
  const u = sessionStorage.getItem('sp_user') || 'admin';
  const el = document.getElementById('userLabel');
  if (el) el.textContent = u;
})();

// ── State ────────────────────────────────────────
let stream     = null;
let autoTimer  = null;
let isAutoScan = false;
let currentTab = 'all';   // 'all' | 'inside' | 'revenue'

// ── DOM refs ─────────────────────────────────────
const video          = document.getElementById('videoFeed');
const gateArm        = document.getElementById('gateArm');
const gateLight      = document.getElementById('gateLight');
const gateLabel      = document.getElementById('gateLabel');
const gateStateBadge = document.getElementById('gateStateBadge');

// ══════════════════════════════════════════════════
// KHỞI ĐỘNG
// ══════════════════════════════════════════════════
window.addEventListener('DOMContentLoaded', async () => {
  await startCamera();
  await checkServer();
  await refreshAll();
  setInterval(refreshAll, 5000);
  setInterval(pollGateStatus, 2000);
});

// ── Server health check ───────────────────────────
async function checkServer() {
  try {
    const res = await fetch(`${API}/`, { signal: AbortSignal.timeout(3000) });
    if (res.ok) {
      document.getElementById('serverStatus').textContent = 'Online ✓';
      document.getElementById('serverStatus').style.color = 'var(--success)';
    }
  } catch {
    document.getElementById('serverStatus').textContent = 'Offline ✗';
    document.getElementById('serverStatus').style.color = 'var(--danger)';
  }
}

// ══════════════════════════════════════════════════
// CAMERA (chỉ dùng camera, không upload ảnh)
// ══════════════════════════════════════════════════
async function startCamera() {
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: 'environment', width: { ideal: 1280 }, height: { ideal: 720 } }
    });
    video.srcObject = stream;
    document.getElementById('btnCapture').disabled = false;
    document.getElementById('cameraBadge').innerHTML = '🔴 LIVE';

    // Tự động bật Auto Scan khi camera sẵn sàng
    setTimeout(() => {
      if (!isAutoScan) _startAutoScan();
    }, 1000);

  } catch (err) {
    document.getElementById('cameraBadge').innerHTML = '⚠️ Không có camera';
    document.getElementById('cameraBadge').style.borderColor = 'var(--danger)';
    showToast('Không thể truy cập camera: ' + err.message, 'error');
  }
}

/** Chụp 1 frame từ video, trả về Blob JPEG */
function captureFrame() {
  const canvas = document.createElement('canvas');
  canvas.width  = video.videoWidth  || 640;
  canvas.height = video.videoHeight || 480;
  canvas.getContext('2d').drawImage(video, 0, 0);
  return new Promise(res => canvas.toBlob(res, 'image/jpeg', 0.92));
}

// ══════════════════════════════════════════════════
// NHẬN DIỆN & GỬI ẢNH → /api/scan
// ══════════════════════════════════════════════════
let isScanning = false;

async function captureAndSend() {
  if (!stream || isScanning) return;
  const blob = await captureFrame();
  await sendImage(blob);
}

/**
 * Gửi ảnh lên /api/scan.
 * Backend tự quyết định vào/ra dựa trên trạng thái DB.
 * vehicle_type lấy từ dropdown (mặc định motorbike).
 */
async function sendImage(imageBlob) {
  if (isScanning) return;
  isScanning = true;
  setResultLoading();

  const vehicleType = document.getElementById('vehicleType')?.value || 'motorbike';
  const formData = new FormData();
  formData.append('file', imageBlob, 'plate.jpg');

  const url = `${API}/api/scan?vehicle_type=${vehicleType}`;

  try {
    const res  = await fetch(url, { method: 'POST', body: formData });
    const data = await res.json();

    if (!res.ok || !data.success) {
      setResultError(data.message || 'Không nhận diện được biển số.');
      showToast(data.message || 'Không nhận diện được biển số.', 'error');
      return;
    }

    const action = data.action; // 'entry' | 'exit'

    // Hiển thị kết quả
    setResultSuccess(data.plate, data.confidence, action, data.invoice);

    // Cập nhật cổng
    updateGate(data.gate?.state || 'open');

    // Hóa đơn nếu xe ra
    if (action === 'exit' && data.invoice) {
      showInvoice(data.plate, data.invoice);
    } else {
      showToast(`✅ Xe ${data.plate} vào bãi thành công!`, 'success');
    }

    await refreshAll();

  } catch (err) {
    setResultError('Lỗi kết nối server: ' + err.message);
  } finally {
    isScanning = false;
  }
}

// -- Auto Scan (5 giây/lần) -----------------------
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

function toggleAutoScan() {
  if (isAutoScan) _stopAutoScan(); else _startAutoScan();
}

// ══════════════════════════════════════════════════
// RESULT BOX
// ══════════════════════════════════════════════════
function setResultLoading() {
  document.getElementById('resultBox').className = 'result-box';
  document.getElementById('resultBox').innerHTML = `
    <div class="spinner"></div>
    <div style="text-align:center;color:var(--text-2);font-size:13px">Đang nhận diện biển số...</div>
  `;
  document.getElementById('confSection').style.display  = 'none';
  document.getElementById('elapsedBadge').style.display = 'none';
}

function setResultSuccess(plate, confidence, action, invoice) {
  const isEntry = action === 'entry';
  const icon    = isEntry ? '⬆️' : '⬇️';
  const label   = isEntry ? 'Xe vào' : 'Xe ra';
  const feeText = invoice ? `💰 ${invoice.fee_display}` : '';

  document.getElementById('resultBox').className = 'result-box success';
  document.getElementById('resultBox').innerHTML = `
    <div class="plate-display valid">${plate}</div>
    <div class="plate-meta">
      <span class="badge badge-green">${icon} ${label}</span>
      <span class="badge badge-blue">✓ Biển số hợp lệ</span>
      ${feeText ? `<span class="badge badge-yellow">${feeText}</span>` : ''}
    </div>
  `;

  const pct = Math.round((confidence || 0) * 100);
  document.getElementById('confSection').style.display = '';
  document.getElementById('confValue').textContent = pct + '%';
  document.getElementById('confBar').style.width = pct + '%';
  document.getElementById('confBar').style.background =
    pct > 70 ? 'linear-gradient(90deg,var(--success),var(--accent))' :
    pct > 40 ? 'linear-gradient(90deg,var(--warning),var(--accent))' :
               'var(--danger)';
}

function setResultError(msg) {
  document.getElementById('resultBox').className = 'result-box error';
  document.getElementById('resultBox').innerHTML = `
    <div style="text-align:center">
      <div style="font-size:24px;margin-bottom:8px">❌</div>
      <div style="font-size:13px;color:var(--danger)">${msg}</div>
    </div>
  `;
  document.getElementById('confSection').style.display = 'none';
}

// ══════════════════════════════════════════════════
// GATE
// ══════════════════════════════════════════════════
async function pollGateStatus() {
  try {
    const res  = await fetch(`${API}/api/gate/status`);
    const data = await res.json();
    updateGate(data.state);
  } catch { /* ignore */ }
}

function updateGate(state) {
  const isOpen = state === 'open' || state === 'opening';
  gateArm.classList.toggle('open', isOpen);
  gateLight.classList.toggle('open', isOpen);
  gateLight.textContent = isOpen ? '🟢' : '🔴';

  const labels = { closed:'ĐÓNG', opening:'ĐANG MỞ', open:'MỞ', closing:'ĐANG ĐÓNG' };
  const colors = { closed:'badge-red', opening:'badge-yellow', open:'badge-green', closing:'badge-yellow' };
  gateLabel.textContent = labels[state] || state.toUpperCase();
  gateStateBadge.textContent = labels[state] || state.toUpperCase();
  gateStateBadge.className = 'badge ' + (colors[state] || 'badge-blue');
}

async function manualGate(action) {
  try {
    const res  = await fetch(`${API}/api/gate/${action}`, { method: 'POST' });
    const data = await res.json();
    showToast(data.message, 'success');
    setTimeout(pollGateStatus, 500);
  } catch (err) {
    showToast('Lỗi: ' + err.message, 'error');
  }
}

// ══════════════════════════════════════════════════
// INVOICE MODAL
// ══════════════════════════════════════════════════
function showInvoice(plate, invoice) {
  document.getElementById('invoicePlate').textContent    = plate;
  document.getElementById('invVehicle').textContent      = invoice.vehicle_label || 'Xe máy';
  document.getElementById('invEntry').textContent        = invoice.entry_time    || '--';
  document.getElementById('invExit').textContent         = invoice.exit_time     || '--';
  document.getElementById('invDuration').textContent     = formatDuration(invoice.duration_minutes);
  document.getElementById('invHours').textContent        = '1 lượt';
  document.getElementById('invTotal').textContent        = invoice.fee_display   || '0 ₫';
  document.getElementById('invoiceSubtitle').textContent = new Date().toLocaleDateString('vi-VN', {
    weekday:'long', year:'numeric', month:'long', day:'numeric'
  });

  const noteEl = document.getElementById('invNote');
  noteEl.style.display = 'none';

  document.getElementById('breakdownRows').innerHTML = `
    <div class="breakdown-row">
      <span>Phí gửi xe (1 lượt)</span>
      <div style="text-align:right">
        <span class="bval">${invoice.fee_display}</span>
      </div>
    </div>
  `;

  document.getElementById('invoiceModal').classList.remove('hidden');
  showToast(`🧾 Xe ${plate} ra bãi – Phí: ${invoice.fee_display}`, 'success');
}

function closeInvoice(event) {
  if (!event || event.target === document.getElementById('invoiceModal')) {
    document.getElementById('invoiceModal').classList.add('hidden');
  }
}

function printInvoice() {
  window.print();
}

// ══════════════════════════════════════════════════
// HISTORY & STATS
// ══════════════════════════════════════════════════
async function refreshAll() {
  await Promise.allSettled([ fetchHistory(), fetchStats(), fetchCapacity() ]);
}

async function fetchStats() {
  try {
    const res  = await fetch(`${API}/api/stats`);
    const data = await res.json();
    document.getElementById('statTotal').textContent   = data.total_today   || 0;
    document.getElementById('statInside').textContent  = data.inside_count  || 0;
    document.getElementById('statRevenue').textContent = fmtVND(data.revenue_today || 0);
    document.getElementById('revenueDisplay').textContent = fmtVND(data.revenue_today || 0);
    document.getElementById('insideBadge').textContent = `${data.inside_count || 0} trong bãi`;
  } catch { /* ignore */ }
}

async function fetchCapacity() {
  try {
    const res  = await fetch(`${API}/api/inside`);
    const data = await res.json();
    const vehicles = data.vehicles || [];
    const moto = vehicles.filter(v => v.vehicle_type === 'motorbike').length;
    const car  = vehicles.filter(v => v.vehicle_type === 'car').length;
    const elM = document.getElementById('capMoto');
    const elC = document.getElementById('capCar');
    if (elM) {
      elM.textContent = `${5 - moto}/5`;
      elM.style.color = moto >= 5 ? 'var(--danger)' : moto >= 4 ? 'var(--warning)' : 'var(--success)';
    }
    if (elC) {
      elC.textContent = `${5 - car}/5`;
      elC.style.color = car >= 5 ? 'var(--danger)' : car >= 4 ? 'var(--warning)' : 'var(--success)';
    }
  } catch { /* ignore */ }
}

async function fetchHistory() {
  if (currentTab === 'revenue') return; // tab doanh thu xử lý riêng
  try {
    let items;
    if (currentTab === 'inside') {
      const res = await fetch(`${API}/api/inside`);
      items = (await res.json()).vehicles || [];
    } else {
      const res = await fetch(`${API}/api/history?limit=100`);
      items = (await res.json()).history || [];
    }
    renderHistory(items);
  } catch { /* ignore */ }
}

function switchTab(tab) {
  currentTab = tab;
  document.getElementById('tabAll').classList.toggle('active',     tab === 'all');
  document.getElementById('tabInside').classList.toggle('active',  tab === 'inside');
  document.getElementById('tabRevenue').classList.toggle('active', tab === 'revenue');

  // Nút xóa lịch sử chỉ hiện ở tab "Tất Cả"
  const clearBtn = document.getElementById('clearHistoryBtn');
  if (clearBtn) clearBtn.style.display = tab === 'all' ? 'block' : 'none';

  if (tab === 'revenue') {
    fetchDailyRevenue();
  } else {
    fetchHistory();
  }
}

function renderHistory(items) {
  const list = document.getElementById('historyList');
  if (!items || !items.length) {
    list.innerHTML = `<div class="history-empty"><span>📭</span>Chưa có xe nào...</div>`;
    return;
  }

  list.innerHTML = items.map(v => {
    const entryTime = formatDateTime(v.entry_time);
    const isInside  = v.status === 'inside';
    const typeIcon  = v.vehicle_type === 'car' ? '🚗' : '🏍️';
    const fee       = v.fee != null ? fmtVND(v.fee) : (isInside ? '—' : '0 ₫');
    const dur       = v.duration_min != null ? formatDuration(v.duration_min) : (isInside ? 'Đang gửi' : '—');

    return `
      <div class="history-item ${v.status}">
        <div>
          <div class="hi-plate">${typeIcon} ${v.plate}</div>
          <div class="hi-time">⬆️ ${entryTime}</div>
          ${!isInside && v.exit_time ? `<div class="hi-time">⬇️ ${formatDateTime(v.exit_time)}</div>` : ''}
          <div class="hi-type">${v.vehicle_type === 'car' ? 'Ô tô' : 'Xe máy'} • ${isInside ? '🟢 Trong bãi' : '✅ Đã ra'}</div>
        </div>
        <div>
          <div class="hi-fee">${fee}</div>
          <div class="hi-duration">${dur}</div>
        </div>
      </div>
    `;
  }).join('');
}

// ══════════════════════════════════════════════════
// DOANH THU THEO TỪNG NGÀY
// ══════════════════════════════════════════════════
async function fetchDailyRevenue() {
  const list = document.getElementById('historyList');
  list.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text-2)">Đang tải...</div>';
  try {
    const res  = await fetch(`${API}/api/revenue/daily?days=90`);
    const data = await res.json();
    renderDailyRevenue(data.daily_revenue || []);
  } catch {
    list.innerHTML = '<div class="history-empty"><span>⚠️</span>Lỗi tải dữ liệu.</div>';
  }
}

function renderDailyRevenue(items) {
  const list = document.getElementById('historyList');
  if (!items || !items.length) {
    list.innerHTML = '<div class="history-empty"><span>📅</span>Chưa có dữ liệu doanh thu.</div>';
    return;
  }

  // Tính tổng doanh thu tất cả ngày để vẽ thanh tỷ lệ
  const maxRev = Math.max(...items.map(d => d.revenue || 0), 1);
  const totalAll = items.reduce((s, d) => s + (d.revenue || 0), 0);

  // Header tổng
  const headerHtml = `
    <div style="
      background:linear-gradient(135deg,rgba(0,212,255,0.12),rgba(99,102,241,0.12));
      border:1px solid rgba(0,212,255,0.2);
      border-radius:12px; padding:12px 14px; margin-bottom:10px;
      display:flex; justify-content:space-between; align-items:center;
    ">
      <div>
        <div style="font-size:11px;color:var(--text-2);margin-bottom:2px">📊 Tổng doanh thu (${items.length} ngày)</div>
        <div style="font-size:16px;font-weight:700;color:var(--accent)">${fmtVND(totalAll)}</div>
      </div>
      <div style="text-align:right">
        <div style="font-size:11px;color:var(--text-2);margin-bottom:2px">Tổng lượt xe ra</div>
        <div style="font-size:16px;font-weight:700;color:var(--success)">${items.reduce((s,d) => s + (d.count_exit||0), 0)} lượt</div>
      </div>
    </div>
  `;

  const rowsHtml = items.map(d => {
    const rev      = d.revenue || 0;
    const count    = d.count_exit || 0;
    const dateStr  = d.date || '';
    const pct      = Math.round((rev / maxRev) * 100);

    // Format date: YYYY-MM-DD → dd/MM/yyyy (Thứ X)
    let dateLabel = dateStr;
    let dayOfWeek = '';
    try {
      const [y, m, day] = dateStr.split('-').map(Number);
      const dateObj = new Date(y, m - 1, day);
      dateLabel = `${String(day).padStart(2,'0')}/${String(m).padStart(2,'0')}/${y}`;
      const days = ['CN','T2','T3','T4','T5','T6','T7'];
      dayOfWeek = days[dateObj.getDay()];
    } catch {}

    // Màu bar tùy doanh thu
    const barColor = pct >= 80
      ? 'linear-gradient(90deg,var(--success),var(--accent))'
      : pct >= 40
        ? 'linear-gradient(90deg,var(--warning),var(--accent))'
        : 'linear-gradient(90deg,rgba(0,212,255,0.6),var(--accent))';

    return `
      <div class="history-item" style="border-left:3px solid var(--accent); flex-direction:column; gap:8px;">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <div>
            <div class="hi-plate" style="font-size:14px">
              <span style="
                background:rgba(0,212,255,0.1); border:1px solid rgba(0,212,255,0.25);
                border-radius:6px; padding:2px 8px; font-size:11px; margin-right:6px; color:var(--accent);
              ">${dayOfWeek}</span>
              📅 ${dateLabel}
            </div>
            <div class="hi-time">${count} lượt xe ra</div>
          </div>
          <div class="hi-fee" style="font-size:15px">${fmtVND(rev)}</div>
        </div>
        <div style="background:var(--bg-card-2); border-radius:4px; height:5px; overflow:hidden;">
          <div style="height:100%; width:${pct}%; background:${barColor}; border-radius:4px; transition:width .6s;"></div>
        </div>
      </div>
    `;
  }).join('');

  list.innerHTML = headerHtml + rowsHtml;
}

// ── Xóa toàn bộ lịch sử ──────────────────────────
async function clearHistory() {
  if (!confirm('Xác nhận xóa TOÀN BỘ lịch sử xe?\nHành động này không thể hoàn tác!')) return;
  try {
    const res  = await fetch(`${API}/api/history`, { method: 'DELETE' });
    const data = await res.json();
    if (data.success) {
      showToast(`Đã xóa ${data.deleted} bản ghi lịch sử.`, 'success');
      await refreshAll();
    }
  } catch (e) {
    showToast('Lỗi khi xóa lịch sử: ' + e.message, 'error');
  }
}

// ══════════════════════════════════════════════════
// TOAST
// ══════════════════════════════════════════════════
function showToast(msg, type = 'info') {
  const container = document.getElementById('toastContainer');
  const icon = type === 'success' ? '✅' : type === 'error' ? '❌' : 'ℹ️';
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `<span>${icon}</span><span>${msg}</span>`;
  container.appendChild(el);
  setTimeout(() => {
    el.style.animation = 'toast-out .3s ease forwards';
    setTimeout(() => el.remove(), 300);
  }, 4000);
}

// ══════════════════════════════════════════════════
// UTILS
// ══════════════════════════════════════════════════
function fmtVND(amount) {
  if (amount == null) return '—';
  return new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND' }).format(amount);
}

function formatDuration(minutes) {
  if (!minutes && minutes !== 0) return '—';
  if (minutes < 60) return `${minutes} phút`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} giờ ${m} phút` : `${h} giờ`;
}

function formatDateTime(isoStr) {
  if (!isoStr) return '—';
  try {
    const d = new Date(isoStr);
    return d.toLocaleString('vi-VN', { hour:'2-digit', minute:'2-digit', day:'2-digit', month:'2-digit', year:'numeric' });
  } catch { return isoStr; }
}
