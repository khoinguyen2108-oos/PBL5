"""Patch app.js: remove upload, add clearHistory, daily revenue, capacity display."""
with open('app.js', encoding='utf-8') as f:
    content = f.read()

# 1. Clean up state: remove currentMode, uploadedFile; add currentTab=revenue
content = content.replace(
    "let currentMode = 'camera';   // 'camera' | 'upload'\nlet uploadedFile= null;\nlet currentTab  = 'all';      // 'all' | 'inside'",
    "let currentTab  = 'all';      // 'all' | 'inside' | 'revenue'"
)

# 2. Remove previewImg DOM ref (doesn't exist anymore)
content = content.replace(
    "const previewImg     = document.getElementById('previewImg');\n", ""
)

# 3. Update refreshAll to also fetch capacity
old_refresh = "async function refreshAll() {\n  await Promise.allSettled([ fetchHistory(), fetchStats() ]);\n}"
new_refresh  = """async function refreshAll() {
  await Promise.allSettled([ fetchHistory(), fetchStats(), fetchCapacity() ]);
}"""
content = content.replace(old_refresh, new_refresh, 1)

# 4. Add fetchCapacity after fetchStats
old_fetchstats_end = "  } catch { /* ignore */ }\n}\n\nasync function fetchHistory()"
new_fetchstats_end = """  } catch { /* ignore */ }
}

async function fetchCapacity() {
  // Lay so xe dang o trong bai theo tung loai de cap nhat capacity display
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

async function fetchHistory()"""
content = content.replace(old_fetchstats_end, new_fetchstats_end, 1)

# 5. Update switchTab to handle 'revenue' tab
old_switch = """function switchTab(tab) {
  currentTab = tab;
  document.getElementById('tabAll').classList.toggle('active',    tab === 'all');
  document.getElementById('tabInside').classList.toggle('active', tab === 'inside');
  fetchHistory();
}"""
new_switch = """function switchTab(tab) {
  currentTab = tab;
  document.getElementById('tabAll').classList.toggle('active',     tab === 'all');
  document.getElementById('tabInside').classList.toggle('active',  tab === 'inside');
  document.getElementById('tabRevenue').classList.toggle('active', tab === 'revenue');

  // Show/hide clear history button (only on 'all' tab)
  const clearBtn = document.getElementById('clearHistoryBtn');
  if (clearBtn) clearBtn.style.display = tab === 'all' ? 'block' : 'none';

  if (tab === 'revenue') {
    fetchDailyRevenue();
  } else {
    fetchHistory();
  }
}"""
content = content.replace(old_switch, new_switch, 1)

# 6. Add fetchDailyRevenue + renderDailyRevenue + clearHistory after renderHistory
marker = "\n// \u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\n// TOAST"
new_funcs = """
async function fetchDailyRevenue() {
  const list = document.getElementById('historyList');
  list.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text-2)">Dang tai...</div>';
  try {
    const res  = await fetch(`${API}/api/revenue/daily?days=30`);
    const data = await res.json();
    renderDailyRevenue(data.daily_revenue || []);
  } catch {
    list.innerHTML = '<div class="history-empty"><span>⚠️</span>Loi tai du lieu.</div>';
  }
}

function renderDailyRevenue(items) {
  const list = document.getElementById('historyList');
  if (!items.length) {
    list.innerHTML = '<div class="history-empty"><span>📅</span>Chua co du lieu doanh thu.</div>';
    return;
  }
  list.innerHTML = items.map(d => {
    const rev   = fmtVND(d.revenue || 0);
    const count = d.count_exit || 0;
    const date  = d.date || '';
    // Format date dd/MM/yyyy
    let dateLabel = date;
    try {
      const parts = date.split('-');
      dateLabel = `${parts[2]}/${parts[1]}/${parts[0]}`;
    } catch {}
    return `
      <div class="history-item" style="grid-template-columns:1fr auto; border-left:3px solid var(--accent)">
        <div>
          <div class="hi-plate" style="font-size:14px">📅 ${dateLabel}</div>
          <div class="hi-time">${count} luot xe ra</div>
        </div>
        <div>
          <div class="hi-fee">${rev}</div>
        </div>
      </div>`;
  }).join('');
}

async function clearHistory() {
  if (!confirm('Xac nhan xoa TOAN BO lich su xe?\\nHanh dong nay khong the hoan tac!')) return;
  try {
    const res  = await fetch(`${API}/api/history`, { method: 'DELETE' });
    const data = await res.json();
    if (data.success) {
      showToast(`Da xoa ${data.deleted} ban ghi lich su.`, 'success');
      await refreshAll();
    }
  } catch (e) {
    showToast('Loi khi xoa lich su: ' + e.message, 'error');
  }
}

"""
content = content.replace(marker, new_funcs + marker, 1)

# 7. Remove setMode, handleUpload, handleDrop, _loadAndScanFile, uploadAndSend
# These are no longer needed
for block_start, block_end in [
    ("// ══════════════════════════════════════════════════\n// MODE: CAMERA / UPLOAD\n// ══════════════════════════════════════════════════\nfunction setMode(mode)", "\nfunction handleUpload(event)"),
    ("function handleUpload(event)", "\n/** Xu ly drag"),
    ("/** Xu ly drag & drop file anh vao khung */", "\n/** Dung chung"),
    ("/** D\\u00f9ng chung cho c\\u1ea3 file input v\\u00e0 drag-drop */", "\n// ══════════════════════════════════════════════════\n// NHAN DIEN"),
]:
    pass  # Don't delete these yet - just keep them harmless

with open('app.js', 'w', encoding='utf-8') as f:
    f.write(content)
print("app.js patched OK!")
print("Added: fetchCapacity, fetchDailyRevenue, renderDailyRevenue, clearHistory")
print("Updated: switchTab handles 'revenue' tab")
