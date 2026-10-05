/**
 * Money Tracker PRO - Modern-Minimal Dashboard JavaScript
 * Hallmark Anti-AI-Slop Architecture:
 * - Single-flight API endpoint (/api/dashboard-data) for ultra-low latency
 * - Client-side SWR (Stale-While-Revalidate) localStorage cache for 0ms instant paint
 * - Default range set permanently to 'month' (This Month)
 * - Tabular figures & precision formatting
 */

let categoryChartInstance = null;
let trendChartInstance = null;

// State (Default to 'month')
const state = {
    preset: 'month',
    startDate: '',
    endDate: '',
    type: '',
    search: ''
};

// DOM Elements
const kpiExpense = document.getElementById('kpiExpense');
const kpiExpenseSub = document.getElementById('kpiExpenseSub');
const kpiIncome = document.getElementById('kpiIncome');
const kpiIncomeSub = document.getElementById('kpiIncomeSub');
const kpiBalance = document.getElementById('kpiBalance');
const kpiBalanceStatus = document.getElementById('kpiBalanceStatus');
const kpiCount = document.getElementById('kpiCount');
const kpiDaysCount = document.getElementById('kpiDaysCount');

const transactionList = document.getElementById('transactionList');
const txCountBadge = document.getElementById('txCountBadge');
const liveClock = document.getElementById('liveClock');

// Modals
const slipModal = document.getElementById('slipModal');
const slipModalImage = document.getElementById('slipModalImage');
const slipModalDetails = document.getElementById('slipModalDetails');
const btnCloseSlipModal = document.getElementById('btnCloseSlipModal');

const editCatModal = document.getElementById('editCatModal');
const editTxId = document.getElementById('editTxId');
const editCategorySelect = document.getElementById('editCategorySelect');
const editModalItemName = document.getElementById('editModalItemName');
const btnCloseEditCatModal = document.getElementById('btnCloseEditCatModal');
const btnCancelEditCat = document.getElementById('btnCancelEditCat');
const btnSaveEditCat = document.getElementById('btnSaveEditCat');

const toast = document.getElementById('toast');
const btnTestPush = document.getElementById('btnTestPush');

// Format Currency (Thai Baht with Tabular Figures)
function formatCurrency(amount) {
    return '฿' + Number(amount || 0).toLocaleString('th-TH', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// Show Toast
function showToast(message, duration = 3000) {
    toast.textContent = message;
    toast.classList.add('show');
    setTimeout(() => {
        toast.classList.remove('show');
    }, duration);
}

// Update Live Clock
function updateClock() {
    const now = new Date();
    liveClock.textContent = now.toLocaleTimeString('th-TH', { hour12: false }) + ' น.';
}
setInterval(updateClock, 1000);
updateClock();

// SWR Cache Helpers
function getCacheKey() {
    return `mt_cache_v2_${state.preset}_${state.startDate}_${state.endDate}_${state.type}_${state.search}`;
}

function clearAllDashboardCache() {
    try {
        Object.keys(localStorage).forEach(k => {
            if (k.startsWith('mt_cache_')) {
                localStorage.removeItem(k);
            }
        });
    } catch (e) {
        console.warn('Cache clear error:', e);
    }
}

// Preset Date Calculations (Always Default to This Month)
function setDatePreset(preset) {
    state.preset = preset;
    const now = new Date();
    const year = now.getFullYear();
    const month = String(now.getMonth() + 1).padStart(2, '0');
    const day = String(now.getDate()).padStart(2, '0');
    const todayStr = `${year}-${month}-${day}`;

    document.querySelectorAll('.preset-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.preset === preset);
    });

    if (preset === 'today') {
        state.startDate = todayStr;
        state.endDate = todayStr;
    } else if (preset === 'week') {
        const last7 = new Date();
        last7.setDate(now.getDate() - 6);
        const y7 = last7.getFullYear();
        const m7 = String(last7.getMonth() + 1).padStart(2, '0');
        const d7 = String(last7.getDate()).padStart(2, '0');
        state.startDate = `${y7}-${m7}-${d7}`;
        state.endDate = todayStr;
    } else if (preset === 'month') {
        // First day of current month to today
        state.startDate = `${year}-${month}-01`;
        state.endDate = todayStr;
    } else if (preset === 'all') {
        state.startDate = '';
        state.endDate = '';
    }

    const startInput = document.getElementById('startDate');
    const endInput = document.getElementById('endDate');
    if (startInput) startInput.value = state.startDate;
    if (endInput) endInput.value = state.endDate;

    loadDashboardData();
}

// Fast Unified Fetch + SWR Cache
async function loadDashboardData(skipCache = false) {
    const cacheKey = getCacheKey();

    // 1. Instant SWR Render from local storage (0ms perceptible delay)
    if (!skipCache) {
        try {
            const cachedStr = localStorage.getItem(cacheKey);
            if (cachedStr) {
                const cached = JSON.parse(cachedStr);
                if (cached && cached.summary) {
                    renderKPIs(cached.summary);
                    renderCharts(cached.summary);
                    renderTable(cached.transactions || []);
                }
            }
        } catch (e) {
            console.warn('SWR read error:', e);
        }
    }

    // 2. Single-flight API call
    try {
        const params = new URLSearchParams();
        if (state.startDate) params.append('start_date', state.startDate);
        if (state.endDate) params.append('end_date', state.endDate);
        if (state.type) params.append('type', state.type);
        if (state.search) params.append('search', state.search);

        const res = await fetch(`/api/dashboard-data?${params.toString()}`);
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);
        const data = await res.json();

        const summaryData = data.summary || {};
        const transactions = data.transactions || [];

        renderKPIs(summaryData);
        renderCharts(summaryData);
        renderTable(transactions);

        // Update SWR cache
        try {
            localStorage.setItem(cacheKey, JSON.stringify(data));
        } catch (e) {}

    } catch (err) {
        console.error('Failed to load dashboard data:', err);
        showToast('⚠️ ไม่สามารถโหลดข้อมูลได้ กรุณาลองใหม่อีกครั้ง');
    }
}

// Render KPI Cards
function renderKPIs(data) {
    const expense = data.total_expense || 0;
    const income = data.total_income || 0;
    const balance = data.balance || 0;
    const count = data.transaction_count || 0;
    const avgDaily = data.average_daily_expense || 0;
    const days = data.days || 1;

    kpiExpense.textContent = formatCurrency(expense);
    kpiExpenseSub.textContent = `เฉลี่ยต่อวัน ${formatCurrency(avgDaily)}`;

    kpiIncome.textContent = formatCurrency(income);
    kpiIncomeSub.textContent = income > 0 ? `บันทึกแล้ว ${formatCurrency(income)}` : 'ยังไม่มีรายรับในช่วงนี้';

    kpiBalance.textContent = formatCurrency(balance);
    if (balance < 0) {
        kpiBalance.className = 'kpi-value text-rose tabular-nums';
        kpiBalanceStatus.textContent = 'รายจ่ายเกินรายรับ';
    } else {
        kpiBalance.className = 'kpi-value text-emerald tabular-nums';
        kpiBalanceStatus.textContent = 'สถานะการเงินปกติ';
    }

    kpiCount.textContent = `${count.toLocaleString()} รายการ`;
    kpiDaysCount.textContent = `ช่วงเวลา ${days} วัน`;
}

// Render Charts
function renderCharts(summaryData) {
    // 1. Donut Chart - Category Breakdown
    const categoryCanvas = document.getElementById('categoryChart');
    if (!categoryCanvas) return;
    const categoryCtx = categoryCanvas.getContext('2d');
    const breakdown = summaryData.category_breakdown || [];

    const labels = breakdown.map(item => item.category);
    const values = breakdown.map(item => item.amount);

    // High-precision curated palette (Hallmark Cobalt modern-minimal)
    const colors = [
        '#3B82F6', '#10B981', '#F43F5E', '#F59E0B', '#8B5CF6',
        '#06B6D4', '#EC4899', '#6366F1', '#14B8A6', '#64748B'
    ];

    if (categoryChartInstance) {
        categoryChartInstance.destroy();
    }

    if (values.length === 0) {
        categoryChartInstance = new Chart(categoryCtx, {
            type: 'doughnut',
            data: {
                labels: ['ยังไม่มีข้อมูล'],
                datasets: [{
                    data: [1],
                    backgroundColor: ['#1A2234']
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { position: 'bottom', labels: { color: '#64748B', font: { family: 'Prompt', size: 12 } } },
                    tooltip: { enabled: false }
                }
            }
        });
    } else {
        categoryChartInstance = new Chart(categoryCtx, {
            type: 'doughnut',
            data: {
                labels: labels,
                datasets: [{
                    data: values,
                    backgroundColor: colors.slice(0, values.length),
                    borderWidth: 1.5,
                    borderColor: '#131926'
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '72%',
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: {
                            color: '#94A3B8',
                            font: { family: 'Prompt', size: 12 },
                            boxWidth: 12,
                            padding: 12
                        }
                    },
                    tooltip: {
                        callbacks: {
                            label: function(context) {
                                const val = context.raw || 0;
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const pct = total > 0 ? ((val / total) * 100).toFixed(1) : 0;
                                return ` ${context.label}: ${formatCurrency(val)} (${pct}%)`;
                            }
                        }
                    }
                }
            }
        });
    }

    // 2. Trend Chart - Daily Spending
    const trendCanvas = document.getElementById('trendChart');
    if (!trendCanvas) return;
    const trendCtx = trendCanvas.getContext('2d');
    const trendData = summaryData.daily_trend || [];

    const trendLabels = trendData.map(d => {
        const parts = d.date.split('-');
        if (parts.length === 3) return `${parts[2]}/${parts[1]}`;
        return d.date;
    });
    const expenseTrend = trendData.map(d => d.expense);
    const incomeTrend = trendData.map(d => d.income);

    if (trendChartInstance) {
        trendChartInstance.destroy();
    }

    trendChartInstance = new Chart(trendCtx, {
        type: 'bar',
        data: {
            labels: trendLabels,
            datasets: [
                {
                    label: 'รายจ่าย',
                    data: expenseTrend,
                    backgroundColor: 'rgba(244, 63, 94, 0.85)',
                    borderRadius: 4
                },
                {
                    label: 'รายรับ',
                    data: incomeTrend,
                    backgroundColor: 'rgba(16, 185, 129, 0.85)',
                    borderRadius: 4
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#64748B', font: { family: 'Space Grotesk', size: 11 } }
                },
                y: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: {
                        color: '#64748B',
                        font: { family: 'Space Grotesk', size: 11 },
                        callback: function(value) { return '฿' + value.toLocaleString(); }
                    }
                }
            },
            plugins: {
                legend: {
                    position: 'top',
                    labels: { color: '#94A3B8', font: { family: 'Prompt', size: 12 }, boxWidth: 12 }
                },
                tooltip: {
                    callbacks: {
                        label: function(context) {
                            return ` ${context.dataset.label}: ${formatCurrency(context.raw)}`;
                        }
                    }
                }
            }
        }
    });
}

// Render Transactions Table
function renderTable(transactions) {
    txCountBadge.textContent = `${transactions.length.toLocaleString()} รายการ`;

    if (transactions.length === 0) {
        transactionList.innerHTML = `
            <tr>
                <td colspan="8" class="text-center py-4 text-muted">
                    ไม่พบรายการบันทึกในช่วงเวลานี้
                </td>
            </tr>
        `;
        return;
    }

    transactionList.innerHTML = transactions.map(tx => {
        const isIncome = tx.type === 'income';
        const typeBadge = isIncome
            ? '<span class="type-badge type-income">รายรับ</span>'
            : '<span class="type-badge type-expense">รายจ่าย</span>';

        const amountClass = isIncome ? 'text-emerald' : 'text-rose';
        const amountSign = isIncome ? '+' : '-';

        const formattedDate = new Date(tx.transaction_datetime).toLocaleDateString('th-TH', {
            day: '2-digit', month: 'short', year: 'numeric',
            hour: '2-digit', minute: '2-digit'
        });

        const slipButton = tx.slip_url
            ? `<button class="slip-thumb-btn" onclick="openSlipModal('${tx.slip_url}', '${encodeURIComponent(tx.note || '')}', '${tx.amount}', '${tx.slip_ref || ''}')">
                 <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"></path></svg>
                 <span>สลิป</span>
               </button>`
            : '<span class="source-tag">แชท LINE</span>';

        return `
            <tr>
                <td class="tabular-nums text-muted">${formattedDate}</td>
                <td>${typeBadge}</td>
                <td><span class="cat-pill">${escapeHtml(tx.category)}</span></td>
                <td><span class="tx-note-text">${escapeHtml(tx.note || '-')}</span></td>
                <td class="${amountClass} tabular-nums" style="font-weight: 600;">
                    ${amountSign}${formatCurrency(tx.amount)}
                </td>
                <td class="text-muted">${escapeHtml(tx.payment_method || 'โอนเงิน')}</td>
                <td>${slipButton}</td>
                <td class="text-right">
                    <button class="action-btn btn-edit" title="เปลี่ยนหมวดหมู่" onclick="openEditCatModal(${tx.id}, '${escapeHtml(tx.category)}', '${escapeHtml(tx.note || '')}')" aria-label="เปลี่ยนหมวดหมู่">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>
                    </button>
                    <button class="action-btn btn-delete" title="ลบรายการ" onclick="confirmDeleteTx(${tx.id})" aria-label="ลบรายการ">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
                    </button>
                </td>
            </tr>
        `;
    }).join('');
}

function escapeHtml(str) {
    return String(str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// Modal Handlers
window.openSlipModal = function(url, encodedNote, amount, ref) {
    slipModalImage.src = url;
    const note = decodeURIComponent(encodedNote);
    slipModalDetails.innerHTML = `
        <p><strong>รายการ:</strong> ${note || '-'}</p>
        <p><strong>ยอดเงิน:</strong> ${formatCurrency(amount)}</p>
        ${ref ? `<p class="text-muted"><small>รหัสอ้างอิง: ${ref}</small></p>` : ''}
    `;
    slipModal.classList.add('show');
};

if (btnCloseSlipModal) btnCloseSlipModal.onclick = () => slipModal.classList.remove('show');
if (slipModal) slipModal.onclick = (e) => { if (e.target === slipModal) slipModal.classList.remove('show'); };

// Edit Category Modal
window.openEditCatModal = function(id, currentCat, note) {
    editTxId.value = id;
    editModalItemName.textContent = `รายการ: "${note || '-'}"`;
    editCategorySelect.value = currentCat;
    editCatModal.classList.add('show');
};

if (btnCloseEditCatModal) btnCloseEditCatModal.onclick = () => editCatModal.classList.remove('show');
if (btnCancelEditCat) btnCancelEditCat.onclick = () => editCatModal.classList.remove('show');

if (btnSaveEditCat) {
    btnSaveEditCat.onclick = async () => {
        const id = editTxId.value;
        const newCat = editCategorySelect.value;
        try {
            btnSaveEditCat.disabled = true;
            btnSaveEditCat.textContent = 'กำลังบันทึก...';
            const res = await fetch(`/api/transactions/${id}/category`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ category: newCat })
            });
            if (res.ok) {
                editCatModal.classList.remove('show');
                showToast('✅ เปลี่ยนหมวดหมู่เรียบร้อยแล้ว');
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast('⚠️ ไม่สามารถแก้ไขได้');
            }
        } catch (err) {
            showToast('⚠️ เกิดข้อผิดพลาด');
        } finally {
            btnSaveEditCat.disabled = false;
            btnSaveEditCat.textContent = 'บันทึกการเปลี่ยนแปลง';
        }
    };
}

// Delete Transaction
window.confirmDeleteTx = async function(id) {
    if (!confirm(`คุณต้องการลบรายการรหัส #${id} ใช่หรือไม่?`)) return;
    try {
        const res = await fetch(`/api/transactions/${id}`, { method: 'DELETE' });
        if (res.ok) {
            showToast('ลบรายการเรียบร้อยแล้ว');
            clearAllDashboardCache();
            loadDashboardData(true);
        } else {
            showToast('⚠️ ไม่สามารถลบรายการได้');
        }
    } catch (err) {
        showToast('⚠️ เกิดข้อผิดพลาดในการลบ');
    }
};

// Event Listeners for Filters
document.querySelectorAll('.preset-btn').forEach(btn => {
    btn.addEventListener('click', () => setDatePreset(btn.dataset.preset));
});

const btnApplyDate = document.getElementById('btnApplyDate');
if (btnApplyDate) {
    btnApplyDate.addEventListener('click', () => {
        state.startDate = document.getElementById('startDate').value;
        state.endDate = document.getElementById('endDate').value;
        document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active'));
        loadDashboardData(true);
    });
}

const filterType = document.getElementById('filterType');
if (filterType) {
    filterType.addEventListener('change', (e) => {
        state.type = e.target.value;
        loadDashboardData();
    });
}

let debounceTimer = null;
const searchInput = document.getElementById('searchInput');
if (searchInput) {
    searchInput.addEventListener('input', (e) => {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => {
            state.search = e.target.value;
            loadDashboardData();
        }, 300);
    });
}

// Test Weekly Push Button
if (btnTestPush) {
    btnTestPush.addEventListener('click', async () => {
        if (!confirm('ต้องการทดสอบยิง Flex Message สรุปการใช้จ่ายเข้า LINE ของคุณทันทีหรือไม่?')) return;
        try {
            btnTestPush.disabled = true;
            btnTestPush.innerHTML = '<span>กำลังส่ง...</span>';
            const res = await fetch('/api/test-weekly-push', { method: 'POST' });
            const data = await res.json();
            if (res.ok && data.success) {
                showToast('ส่ง Flex Message สรุปเข้า LINE สำเร็จแล้ว! ตรวจสอบที่ห้องแชทได้เลยครับ');
            } else {
                showToast('⚠️ ส่งไม่สำเร็จ: ' + (data.detail || data.error || 'โปรดตรวจสอบ Channel Token'));
            }
        } catch (err) {
            showToast('⚠️ เกิดข้อผิดพลาดในการส่งข้อความ');
        } finally {
            btnTestPush.disabled = false;
            btnTestPush.innerHTML = `
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"></path><path d="M13.73 21a2 2 0 0 1-3.46 0"></path></svg>
                <span>ทดสอบ Push LINE</span>
            `;
        }
    });
}

// Add Transaction / Initial Balance Modal Logic
const createTxModal = document.getElementById('createTxModal');
const btnAddTransaction = document.getElementById('btnAddTransaction');
const btnCloseCreateTxModal = document.getElementById('btnCloseCreateTxModal');
const btnCancelCreateTx = document.getElementById('btnCancelCreateTx');
const btnSubmitCreateTx = document.getElementById('btnSubmitCreateTx');
const btnTypeIncome = document.getElementById('btnTypeIncome');
const btnTypeExpense = document.getElementById('btnTypeExpense');
const createAmount = document.getElementById('createAmount');
const createCategory = document.getElementById('createCategory');
const createNote = document.getElementById('createNote');

let newTxType = 'income';

if (btnTypeIncome && btnTypeExpense) {
    btnTypeIncome.onclick = () => {
        newTxType = 'income';
        btnTypeIncome.classList.add('active');
        btnTypeExpense.classList.remove('active');
        createCategory.value = 'ยอดยกมา/เงินตั้งต้น';
    };
    btnTypeExpense.onclick = () => {
        newTxType = 'expense';
        btnTypeExpense.classList.add('active');
        btnTypeIncome.classList.remove('active');
        createCategory.value = 'อาหารและเครื่องดื่ม';
    };
}

if (btnAddTransaction) {
    btnAddTransaction.onclick = () => {
        createAmount.value = '';
        createNote.value = '';
        createTxModal.classList.add('show');
    };
}

if (btnCloseCreateTxModal) btnCloseCreateTxModal.onclick = () => createTxModal.classList.remove('show');
if (btnCancelCreateTx) btnCancelCreateTx.onclick = () => createTxModal.classList.remove('show');

if (btnSubmitCreateTx) {
    btnSubmitCreateTx.onclick = async () => {
        const amt = parseFloat(createAmount.value);
        if (!amt || amt <= 0) {
            alert('กรุณากรอกจำนวนเงินให้ถูกต้อง');
            return;
        }
        const cat = createCategory.value;
        const note = createNote.value.trim() || (cat === 'ยอดยกมา/เงินตั้งต้น' ? 'ยอดยกมาเริ่มต้น' : '');

        try {
            btnSubmitCreateTx.disabled = true;
            btnSubmitCreateTx.textContent = 'กำลังบันทึก...';
            const res = await fetch('/api/transactions', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    type: newTxType,
                    amount: amt,
                    category: cat,
                    note: note,
                    payment_method: 'โอนเงิน'
                })
            });
            if (res.ok) {
                createTxModal.classList.remove('show');
                showToast('บันทึกรายการสำเร็จเรียบร้อย');
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast('⚠️ ไม่สามารถบันทึกรายการได้');
            }
        } catch (e) {
            showToast('⚠️ เกิดข้อผิดพลาด');
        } finally {
            btnSubmitCreateTx.disabled = false;
            btnSubmitCreateTx.textContent = 'บันทึกลงระบบ';
        }
    };
}

// Initial Load - Set default to "This Month" (เดือนนี้)
document.addEventListener('DOMContentLoaded', () => {
    setDatePreset('month');
});
