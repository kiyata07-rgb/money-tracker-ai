/**
 * Money Tracker PRO - Dashboard JavaScript
 * Handles live data fetching, Chart.js visualizations, modals, and filters.
 */

let categoryChartInstance = null;
let trendChartInstance = null;

// State
const state = {
    preset: 'today',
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

// Format Currency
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

// Preset Date Calculations
function setDatePreset(preset) {
    state.preset = preset;
    const now = new Date();
    const todayStr = now.toISOString().split('T')[0];

    document.querySelectorAll('.preset-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.preset === preset);
    });

    if (preset === 'today') {
        state.startDate = todayStr;
        state.endDate = todayStr;
    } else if (preset === 'week') {
        const last7 = new Date();
        last7.setDate(now.getDate() - 6);
        state.startDate = last7.toISOString().split('T')[0];
        state.endDate = todayStr;
    } else if (preset === 'month') {
        const firstDay = new Date(now.getFullYear(), now.getMonth(), 1);
        state.startDate = firstDay.toISOString().split('T')[0];
        state.endDate = todayStr;
    } else if (preset === 'all') {
        state.startDate = '';
        state.endDate = '';
    }

    document.getElementById('startDate').value = state.startDate;
    document.getElementById('endDate').value = state.endDate;

    loadDashboardData();
}

// Fetch and Render Dashboard Data
async function loadDashboardData() {
    try {
        const params = new URLSearchParams();
        if (state.startDate) params.append('start_date', state.startDate);
        if (state.endDate) params.append('end_date', state.endDate);
        if (state.type) params.append('type', state.type);
        if (state.search) params.append('search', state.search);

        // Fetch Summary & Trend
        const summaryRes = await fetch(`/api/summary?${params.toString()}`);
        const summaryData = await summaryRes.json();

        // Fetch Transactions
        const txRes = await fetch(`/api/transactions?${params.toString()}`);
        const txData = await txRes.json();

        renderKPIs(summaryData);
        renderCharts(summaryData);
        renderTable(txData.transactions || []);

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
        kpiBalance.className = 'kpi-value text-rose';
        kpiBalanceStatus.textContent = '⚠️ รายจ่ายเกินรายรับ';
    } else {
        kpiBalance.className = 'kpi-value text-emerald';
        kpiBalanceStatus.textContent = '✅ สถานะการเงินเป็นบวก';
    }

    kpiCount.textContent = `${count} รายการ`;
    kpiDaysCount.textContent = `ช่วงเวลา ${days} วัน`;
}

// Render Charts
function renderCharts(summaryData) {
    // 1. Donut Chart - Category Breakdown
    const categoryCtx = document.getElementById('categoryChart').getContext('2d');
    const breakdown = summaryData.category_breakdown || [];

    const labels = breakdown.map(item => item.category);
    const values = breakdown.map(item => item.amount);

    const colors = [
        '#6366F1', '#EC4899', '#10B981', '#F59E0B', '#3B82F6',
        '#8B5CF6', '#14B8A6', '#F43F5E', '#A855F7', '#64748B'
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
                    backgroundColor: ['#1E293B']
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { position: 'bottom', labels: { color: '#94A3B8' } },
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
                    borderWidth: 2,
                    borderColor: '#111827'
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '70%',
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: {
                            color: '#CBD5E1',
                            font: { family: 'Prompt', size: 12 },
                            boxWidth: 14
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
    const trendCtx = document.getElementById('trendChart').getContext('2d');
    const trendData = summaryData.daily_trend || [];

    const trendLabels = trendData.map(d => d.date);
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
                    backgroundColor: 'rgba(244, 63, 94, 0.75)',
                    borderRadius: 6
                },
                {
                    label: 'รายรับ',
                    data: incomeTrend,
                    backgroundColor: 'rgba(16, 185, 129, 0.75)',
                    borderRadius: 6
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#94A3B8', font: { family: 'Prompt', size: 11 } }
                },
                y: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: {
                        color: '#94A3B8',
                        font: { family: 'Outfit', size: 11 },
                        callback: function(value) { return '฿' + value.toLocaleString(); }
                    }
                }
            },
            plugins: {
                legend: {
                    position: 'top',
                    labels: { color: '#CBD5E1', font: { family: 'Prompt', size: 12 } }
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
    txCountBadge.textContent = `${transactions.length} รายการ`;

    if (transactions.length === 0) {
        transactionList.innerHTML = `
            <tr>
                <td colspan="8" class="text-center py-4 text-muted">
                    📭 ไม่พบรายการบันทึกในช่วงเวลานี้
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
                 🧾 ดูสลิป
               </button>`
            : '<span class="source-tag">💬 แชท</span>';

        return `
            <tr>
                <td class="font-mono text-muted">${formattedDate}</td>
                <td>${typeBadge}</td>
                <td><span class="cat-pill">${tx.category}</span></td>
                <td><strong>${escapeHtml(tx.note || '-')}</strong></td>
                <td class="${amountClass} font-mono" style="font-weight: 600;">
                    ${amountSign}${formatCurrency(tx.amount)}
                </td>
                <td class="text-muted">${tx.payment_method || 'โอนเงิน'}</td>
                <td>${slipButton}</td>
                <td class="text-right">
                    <button class="action-btn btn-edit" title="เปลี่ยนหมวดหมู่" onclick="openEditCatModal(${tx.id}, '${escapeHtml(tx.category)}', '${escapeHtml(tx.note || '')}')">
                        ✏️
                    </button>
                    <button class="action-btn btn-delete" title="ลบรายการ" onclick="confirmDeleteTx(${tx.id})">
                        🗑️
                    </button>
                </td>
            </tr>
        `;
    }).join('');
}

function escapeHtml(str) {
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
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

btnCloseSlipModal.onclick = () => slipModal.classList.remove('show');
slipModal.onclick = (e) => { if (e.target === slipModal) slipModal.classList.remove('show'); };

// Edit Category Modal
window.openEditCatModal = function(id, currentCat, note) {
    editTxId.value = id;
    editModalItemName.textContent = `รายการ: "${note || '-'}"`;
    editCategorySelect.value = currentCat;
    editCatModal.classList.add('show');
};

btnCloseEditCatModal.onclick = () => editCatModal.classList.remove('show');
btnCancelEditCat.onclick = () => editCatModal.classList.remove('show');

btnSaveEditCat.onclick = async () => {
    const id = editTxId.value;
    const newCat = editCategorySelect.value;
    try {
        const res = await fetch(`/api/transactions/${id}/category`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ category: newCat })
        });
        if (res.ok) {
            editCatModal.classList.remove('show');
            showToast('✅ เปลี่ยนหมวดหมู่เรียบร้อยแล้ว');
            loadDashboardData();
        } else {
            showToast('⚠️ ไม่สามารถแก้ไขได้');
        }
    } catch (err) {
        showToast('⚠️ เกิดข้อผิดพลาด');
    }
};

// Delete Transaction
window.confirmDeleteTx = async function(id) {
    if (!confirm(`คุณต้องการลบรายการรหัส #${id} ใช่หรือไม่?`)) return;
    try {
        const res = await fetch(`/api/transactions/${id}`, { method: 'DELETE' });
        if (res.ok) {
            showToast('🗑️ ลบรายการเรียบร้อยแล้ว');
            loadDashboardData();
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

document.getElementById('btnApplyDate').addEventListener('click', () => {
    state.startDate = document.getElementById('startDate').value;
    state.endDate = document.getElementById('endDate').value;
    document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active'));
    loadDashboardData();
});

document.getElementById('filterType').addEventListener('change', (e) => {
    state.type = e.target.value;
    loadDashboardData();
});

let debounceTimer = null;
document.getElementById('searchInput').addEventListener('input', (e) => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
        state.search = e.target.value;
        loadDashboardData();
    }, 400);
});

// Test Weekly Push Button
btnTestPush.addEventListener('click', async () => {
    if (!confirm('ต้องการทดสอบยิง Flex Message สรุปการใช้จ่ายเข้า LINE ของคุณทันทีหรือไม่?')) return;
    try {
        btnTestPush.disabled = true;
        btnTestPush.innerHTML = '<span>⏳ กำลังส่ง...</span>';
        const res = await fetch('/api/test-weekly-push', { method: 'POST' });
        const data = await res.json();
        if (res.ok && data.success) {
            showToast('🚀 ส่ง Flex Message สรุปเข้า LINE สำเร็จแล้ว! ตรวจสอบที่ห้องแชทได้เลยครับ');
        } else {
            showToast('⚠️ ส่งไม่สำเร็จ: ' + (data.detail || data.error || 'โปรดตรวจสอบ Channel Token'));
        }
    } catch (err) {
        showToast('⚠️ เกิดข้อผิดพลาดในการส่งข้อความ');
    } finally {
        btnTestPush.disabled = false;
        btnTestPush.innerHTML = '<span>🔔 ทดสอบ Push LINE</span>';
    }
});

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
                showToast('✅ บันทึกรายการสำเร็จเรียบร้อย');
                loadDashboardData();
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

// Initial Load
document.addEventListener('DOMContentLoaded', () => {
    setDatePreset('today');
});
