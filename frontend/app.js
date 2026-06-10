/**
 * app.js – Dashboard giám sát bãi giữ xe thông minh.
 *
 * FLOW MỚI (không dùng webcam máy tính):
 *   ESP32-CAM chụp ảnh → POST /api/scan → Server AI xử lý → JSON → ESP32 → Arduino
 *
 * Dashboard chỉ làm nhiệm vụ:
 *   - Hiển thị kết quả nhận diện mới nhất (poll lịch sử)
 *   - Thống kê xe, doanh thu realtime
 *   - Manual gate control từ web
 *   - Lịch sử xe vào/ra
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

(function() {
  const u = sessionStorage.getItem('sp_user') || 'admin';
  const el = document.getElementById('userLabel');
  if (el) el.textContent = u;
})();

// ── State ─────────────────────────────────────
let currentTab       = 'all';
let lastHistoryCount = 0;    // Theo dõi số bản ghi để phát hiện scan mới
let todayScanCount   = 0;
let _lastScanTime    = null; // Thời điểm scan cuối được hiển thị

// ══════════════════════════════════════════════════
// POLL KẾT QUẢ SCAN MỚI NHẤT (real-time, kể cả not_found)
// ══════════════════════════════════════════════════
async function pollLastScan() {
  try {
    const res  = await fetch(`${API}/api/esp32/last_scan`);
    const data = await res.json();

    // Chưa có dữ liệu nào – ESP32 chưa gửi frame lần nào
    if (!data || !data.scanned_at) {
      const box = document.getElementById('resultBox');
      if (box && !box.classList.contains('success') && !box.classList.contains('error')) {
        box.className = 'result-box';
        box.innerHTML = `
          <div style="text-align:center;padding:14px">
            <div style="font-size:32px;margin-bottom:8px;animation:pulse-dot 1.5s infinite">📡</div>
            <div style="font-size:13px;color:var(--accent);font-weight:600">Chờ ESP32-CAM kết nối...</div>
            <div style="font-size:11px;color:var(--text-3);margin-top:6px">• ESP32 tự động quét mỗi 3 giây</div>
            <div style="font-size:11px;color:var(--text-3)">• Đặt xe trước camera để nhận diện</div>
          </div>
        `;
      }
      return;
    }

    // Chỉ cập nhật nếu có scan mới (so sánh timestamp)
    if (data.scanned_at === _lastScanTime) return;
    _lastScanTime = data.scanned_at;

    const elapsedBadge = document.getElementById('elapsedBadge');
    if (elapsedBadge) {
      elapsedBadge.style.display = 'inline-flex';
      elapsedBadge.textContent   = `⚡ ${data.elapsed_ms}ms`;
    }

    // Cập nhật đồng hồ AI
    const aiEl = document.getElementById('esp32ElapsedMs');
    if (aiEl) aiEl.textContent = `${data.elapsed_ms} ms`;

    if (data.action === 'not_found') {
      const box = document.getElementById('resultBox');
      // Nếu đang hiện kết quả thành công → giữ nguyên, chỉ update badge nhỏ
      if (box && box.classList.contains('success')) {
        const elapsedBadge = document.getElementById('elapsedBadge');
        if (elapsedBadge) elapsedBadge.textContent = `🔍 ${data.elapsed_ms}ms`;
        return; // Không ghi đè kết quả thành công
      }
      // Chưa có kết quả gì → hiện trạng thái đang quét
      if (box) {
        box.className = 'result-box';
        box.innerHTML = `
          <div style="text-align:center;padding:10px">
            <div style="font-size:32px;margin-bottom:8px">🔍</div>
            <div style="font-size:13px;color:var(--text-2)">Không nhận diện được biển số</div>
            <div style="font-size:11px;color:var(--text-3);margin-top:4px">• Đặt biển số trước camera để nhận diện</div>
          </div>
        `;
      }

    } else if (data.action === 'entry' && data.plate) {
      const box = document.getElementById('resultBox');
      if (box) {
        box.className = 'result-box success';
        box.innerHTML = `
          <div style="text-align:center;padding:12px">
            <div style="font-size:36px;margin-bottom:8px">✅</div>
            <div style="font-size:22px;font-weight:800;color:var(--success);letter-spacing:2px">${data.plate}</div>
            <div style="font-size:13px;color:var(--text-2);margin-top:6px">Xe vào bãi thành công</div>
            <div style="font-size:11px;color:var(--text-3);margin-top:4px">${new Date(data.scanned_at).toLocaleTimeString('vi-VN')}</div>
          </div>
        `;
      }
      showToast(`✅ Xe ${data.plate} vào bãi thành công!`, 'success');
      const lastPlateEl = document.getElementById('esp32LastPlate');
      if (lastPlateEl) lastPlateEl.textContent = data.plate;
    } else if (data.action === 'exit' && data.plate) {
      const box = document.getElementById('resultBox');
      if (box) {
        box.className = 'result-box success';
        box.innerHTML = `
          <div style="text-align:center;padding:12px">
            <div style="font-size:36px;margin-bottom:8px">🚗</div>
            <div style="font-size:22px;font-weight:800;color:var(--success);letter-spacing:2px">${data.plate}</div>
            <div style="font-size:13px;color:var(--text-2);margin-top:6px">Xe ra bãi</div>
            <div style="font-size:15px;font-weight:700;color:var(--accent);margin-top:4px">Phí: ${fmtVND(data.fee || 0)}</div>
            <div style="font-size:11px;color:var(--text-3);margin-top:4px">${new Date(data.scanned_at).toLocaleTimeString('vi-VN')}</div>
          </div>
        `;
      }
      showToast(`🚗 Xe ${data.plate} ra bãi – ${fmtVND(data.fee || 0)}`, 'info');
      showExitNotification(data.plate, {
        fee_display:      fmtVND(data.fee || 0),
        duration_minutes: null,
      });
      const lastPlateEl = document.getElementById('esp32LastPlate');
      if (lastPlateEl) lastPlateEl.textContent = data.plate;

    }
  } catch { /* server offline */ }
}

// ── DOM refs ─────────────────────────────────────
const gateArm        = document.getElementById('gateArm');
const gateLight      = document.getElementById('gateLight');
const gateLabel      = document.getElementById('gateLabel');
const gateStateBadge = document.getElementById('gateStateBadge');

// ══════════════════════════════════════════════════
// KHỞI ĐỘNG
// ══════════════════════════════════════════════════
window.addEventListener('DOMContentLoaded', async () => {
  await checkServer();
  await refreshAll();
  await pollEsp32Stream();   // Lấy stream URL ngay khi load
  await pollLastScan();      // Lấy kết quả scan ngay

  // Đồng bộ loại xe từ server
  try {
    const res  = await fetch(`${API}/api/config/vehicle_type`);
    const data = await res.json();
    const sel  = document.getElementById('vehicleType');
    if (sel && data.vehicle_type) sel.value = data.vehicle_type;
  } catch {}

  // Khi user đổi loại xe → cập nhật server ngay
  const vehicleSel = document.getElementById('vehicleType');
  if (vehicleSel) {
    console.log('[INIT] vehicleType selector found, value:', vehicleSel.value);

    // Gửi giá trị hiện tại lên server ngay khi load (đảm bảo đồng bộ)
    try {
      await fetch(`${API}/api/config/vehicle_type`, {
        method:  'PUT',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ vehicle_type: vehicleSel.value }),
      });
    } catch {}

    vehicleSel.addEventListener('change', async () => {
      console.log('[vehicleType] changed to:', vehicleSel.value);
      try {
        const r = await fetch(`${API}/api/config/vehicle_type`, {
          method:  'PUT',
          headers: { 'Content-Type': 'application/json' },
          body:    JSON.stringify({ vehicle_type: vehicleSel.value }),
        });
        const d = await r.json();
        console.log('[vehicleType] server response:', d);
        showToast(`Loai xe: ${vehicleSel.options[vehicleSel.selectedIndex].text}`, 'info');
      } catch(e) { console.error('[vehicleType] error:', e); }
    });
  } else {
    console.warn('[INIT] vehicleType selector NOT FOUND in DOM!');
  }

  // Poll dữ liệu realtime
  setInterval(refreshAll,      3000);
  setInterval(pollGateStatus,  2000);
  setInterval(pollEsp32Stream, 5000);  // Kiểm tra ESP32 mỗi 5s
  setInterval(pollLastScan,    2000);  // Cập nhật kết quả scan mỗi 2s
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
// ESP32-CAM STREAM
// ══════════════════════════════════════════════════
let _streamConnected = false;
let _currentStreamUrl = '';

async function pollEsp32Stream() {
  try {
    const res  = await fetch(`${API}/api/esp32/info`);
    const data = await res.json();

    const imgEl       = document.getElementById('esp32Stream');
    const placeholder = document.getElementById('streamPlaceholder');
    const liveBadge   = document.getElementById('streamLiveBadge');
    const statusText  = document.getElementById('streamStatusText');
    const esp32Badge  = document.getElementById('esp32Badge');

    // Ưu tiên load trực tiếp từ ESP32 IP – không qua proxy – nhanh hơn rất nhiều
    const esp32Ip  = data.ip || '192.168.1.17';
    const directUrl = `http://${esp32Ip}:81/stream`;

    if (_currentStreamUrl !== directUrl) {
      _currentStreamUrl = directUrl;
      imgEl.src = directUrl;
      imgEl.style.display = 'block';

      imgEl.onload = () => {
        placeholder.style.display = 'none';
        liveBadge.style.display   = 'block';
        _streamConnected          = true;
        if (statusText) statusText.textContent = 'ESP32-CAM đang phát';
      };

      imgEl.onerror = () => {
        // Direct thất bại – không hiện stream, chỉ hiện placeholder
        imgEl.style.display       = 'none';
        placeholder.style.display = 'flex';
        liveBadge.style.display   = 'none';
        if (statusText) statusText.textContent = 'Không kết nối được ESP32-CAM';
        _streamConnected  = false;
        _currentStreamUrl = '';  // reset để thử lại lần sau
      };
    }

    // Cập nhật badge trạng thái
    const diff = data.last_seen
      ? Date.now() - new Date(data.last_seen).getTime()
      : Infinity;

    if (esp32Badge) {
      if (_streamConnected) {
        esp32Badge.className   = 'badge badge-green';
        esp32Badge.textContent = '🟢 Online';
      } else if (diff < 30000) {
        esp32Badge.className   = 'badge badge-green';
        esp32Badge.textContent = '🟢 Online';
      } else {
        esp32Badge.className   = 'badge badge-blue';
        esp32Badge.textContent = '⏳ Đang kết nối...';
      }
    }
  } catch {
    const statusText = document.getElementById('streamStatusText');
    if (statusText) statusText.textContent = 'Lỗi kết nối server';
  }
}  // ← đóng pollEsp32Stream


// ══════════════════════════════════════════════════
// ESP32 MONITOR – Đọc kết quả mới nhất từ lịch sử
// ══════════════════════════════════════════════════
function updateEsp32Panel(history) {
  if (!history || !history.length) return;

  const latest    = history[0];
  const esp32Badge = document.getElementById('esp32Badge');
  const lastPlate  = document.getElementById('esp32LastPlate');
  const lastTime   = document.getElementById('esp32LastTime');
  const scanCount  = document.getElementById('esp32ScanCount');
  const elapsedEl  = document.getElementById('esp32ElapsedMs');

  // Biển số cuối
  if (lastPlate) {
    lastPlate.textContent = latest.plate || '---';
    lastPlate.style.fontSize = (latest.plate && latest.plate.length > 8) ? '13px' : '15px';
  }

  // Thời gian scan cuối
  if (lastTime && latest.entry_time) {
    const d = new Date(latest.entry_time);
    lastTime.textContent = d.toLocaleTimeString('vi-VN',
      { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  // Số lượt scan hôm nay
  const today = new Date().toISOString().slice(0, 10);
  todayScanCount = history.filter(v => (v.entry_time || '').startsWith(today)).length;
  if (scanCount) scanCount.textContent = todayScanCount;

  // Badge trạng thái
  if (esp32Badge) {
    const diff = Date.now() - new Date(latest.entry_time).getTime();
    if (diff < 10000) {
      esp32Badge.className = 'badge badge-green';
      esp32Badge.textContent = '🟢 Vừa quet';
    } else if (diff < 60000) {
      esp32Badge.className = 'badge badge-blue';
      esp32Badge.textContent = '🔵 Hoat dong';
    } else {
      esp32Badge.className = 'badge badge-blue';
      esp32Badge.textContent = '⏳ Cho du lieu...';
    }
  }

  // Phát hiện scan mới → cập nhật result box
  if (history.length > lastHistoryCount && lastHistoryCount > 0) {
    showNewScanResult(latest);
  }
  lastHistoryCount = history.length;
}

function showNewScanResult(record) {
  const isInside = record.status === 'inside';
  const action   = isInside ? 'entry' : 'exit';
  const feeText  = record.fee != null ? fmtVND(record.fee) : '';

  setResultSuccess(record.plate, null, action, record.fee ? { fee_display: fmtVND(record.fee) } : null);

  if (!isInside && record.fee != null) {
    showExitNotification(record.plate, {
      fee_display:      fmtVND(record.fee),
      duration_minutes: record.duration_min,
    });
  } else {
    showToast(`✅ Xe ${record.plate} vào bãi thành công!`, 'success');
  }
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

  if (confidence != null) {
    const pct = Math.round(confidence * 100);
    document.getElementById('confSection').style.display = '';
    document.getElementById('confValue').textContent = pct + '%';
    document.getElementById('confBar').style.width = pct + '%';
    document.getElementById('confBar').style.background =
      pct > 70 ? 'linear-gradient(90deg,var(--success),var(--accent))' :
      pct > 40 ? 'linear-gradient(90deg,var(--warning),var(--accent))' :
                 'var(--danger)';
  } else {
    document.getElementById('confSection').style.display = 'none';
  }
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
    showToast(data.msg || `Gate ${action}`, 'success');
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

  document.getElementById('invNote').style.display = 'none';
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
  if (currentTab === 'revenue') return;
  try {
    let items;
    if (currentTab === 'inside') {
      const res = await fetch(`${API}/api/inside`);
      items = (await res.json()).vehicles || [];
    } else {
      const res = await fetch(`${API}/api/history?limit=100`);
      items = (await res.json()).history || [];
    }

    // Cập nhật ESP32 panel từ lịch sử mới nhất
    if (currentTab === 'all' && items.length > 0) {
      updateEsp32Panel(items);
    }

    renderHistory(items);
  } catch { /* ignore */ }
}

function switchTab(tab) {
  currentTab = tab;
  document.getElementById('tabAll').classList.toggle('active',     tab === 'all');
  document.getElementById('tabInside').classList.toggle('active',  tab === 'inside');
  document.getElementById('tabRevenue').classList.toggle('active', tab === 'revenue');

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

// ── Xóa lịch sử ──────────────────────────────────
async function clearHistory() {
  if (!confirm('Xác nhận xóa TOÀN BỘ lịch sử xe?\nHành động này không thể hoàn tác!')) return;
  try {
    const res  = await fetch(`${API}/api/history`, { method: 'DELETE' });
    const data = await res.json();
    if (data.success) {
      showToast(`Đã xóa ${data.deleted} bản ghi lịch sử.`, 'success');
      lastHistoryCount = 0;
      document.getElementById('esp32LastPlate').textContent = '---';
      document.getElementById('esp32LastTime').textContent  = '---';
      document.getElementById('esp32ScanCount').textContent = '0';
      document.getElementById('resultBox').innerHTML = `
        <div class="result-placeholder"><span>📷</span>Đang chờ quét biển số từ ESP32...</div>`;
      document.getElementById('confSection').style.display = 'none';
      await refreshAll();
    }
  } catch (e) {
    showToast('Lỗi khi xóa lịch sử: ' + e.message, 'error');
  }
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

  const maxRev   = Math.max(...items.map(d => d.revenue || 0), 1);
  const totalAll = items.reduce((s, d) => s + (d.revenue || 0), 0);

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
    const rev   = d.revenue || 0;
    const count = d.count_exit || 0;
    const pct   = Math.round((rev / maxRev) * 100);

    let dateLabel = d.date || '';
    let dayOfWeek = '';
    try {
      const [y, m, day] = (d.date || '').split('-').map(Number);
      const dateObj = new Date(y, m - 1, day);
      dateLabel = `${String(day).padStart(2,'0')}/${String(m).padStart(2,'0')}/${y}`;
      const days = ['CN','T2','T3','T4','T5','T6','T7'];
      dayOfWeek = days[dateObj.getDay()];
    } catch {}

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

// ══════════════════════════════════════════════════
// THÔNG BÁO XE RA
// ══════════════════════════════════════════════════
function showExitNotification(plate, invoice) {
  const container = document.getElementById('toastContainer');
  const feeText   = invoice.fee_display || fmtVND(invoice.fee_vnd || invoice.fee || 0);
  const dur       = invoice.duration_minutes != null ? formatDuration(invoice.duration_minutes) : '';

  const el = document.createElement('div');
  el.className = 'toast exit-notify';
  el.innerHTML = `
    <div class="exit-notify-header">
      <span style="font-size:22px">⬇️</span>
      <span>XE RA BÃI</span>
    </div>
    <div class="exit-notify-plate">${plate}</div>
    <div class="exit-notify-rows">
      ${dur ? `<div class="exit-notify-row"><span>⏱ Thời gian</span><span>${dur}</span></div>` : ''}
      <div class="exit-notify-row fee"><span>💰 Phí</span><span>${feeText}</span></div>
    </div>
  `;
  container.appendChild(el);
  setTimeout(() => {
    el.style.animation = 'toast-out .4s ease forwards';
    setTimeout(() => el.remove(), 400);
  }, 6000);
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
    return d.toLocaleString('vi-VN', {
      hour:'2-digit', minute:'2-digit', day:'2-digit', month:'2-digit', year:'numeric'
    });
  } catch { return isoStr; }
}
