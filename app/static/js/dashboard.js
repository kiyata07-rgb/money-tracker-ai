/**
 * Money Tracker PRO - Modern-Minimal Dashboard JavaScript
 * Hallmark Anti-AI-Slop Architecture:
 * - Single-flight API endpoint (/api/dashboard-data) for ultra-low latency
 * - Client-side SWR (Stale-While-Revalidate) localStorage cache for 0ms instant paint
 * - Default range set permanently to 'month' (This Month)
 * - Tabular figures & precision formatting
 */

// ========================================================
// Multi-User Authentication & Token Management
// ========================================================

// 1. Intercept URL Magic Token (e.g., from LINE Flex message /dashboard?token=...)
(function initUrlToken() {
    try {
        const urlParams = new URLSearchParams(window.location.search);
        const urlToken = urlParams.get('token');
        if (urlToken && urlToken.trim()) {
            localStorage.setItem('mt_token', urlToken.trim());
            urlParams.delete('token');
            const cleanQuery = urlParams.toString();
            const cleanUrl = window.location.pathname + (cleanQuery ? '?' + cleanQuery : '') + window.location.hash;
            window.history.replaceState({}, document.title, cleanUrl);
        }
    } catch (e) {
        console.warn('URL token parse error:', e);
    }
})();

// 2. Global fetch interceptor to attach Authorization and x-dashboard-token headers
const _originalFetch = window.fetch;
window.fetch = async function (resource, init = {}) {
    init = init || {};
    init.headers = init.headers || {};
    const token = localStorage.getItem('mt_token');
    if (token) {
        if (init.headers instanceof Headers) {
            if (!init.headers.has('Authorization')) init.headers.set('Authorization', `Bearer ${token}`);
            if (!init.headers.has('x-dashboard-token')) init.headers.set('x-dashboard-token', token);
        } else if (Array.isArray(init.headers)) {
            init.headers.push(['Authorization', `Bearer ${token}`]);
            init.headers.push(['x-dashboard-token', token]);
        } else {
            if (!init.headers['Authorization']) init.headers['Authorization'] = `Bearer ${token}`;
            if (!init.headers['x-dashboard-token']) init.headers['x-dashboard-token'] = token;
        }
    }
    return _originalFetch(resource, init);
};

let currentUser = null;

// Check user profile & authentication state
async function checkAuthStatus() {
    try {
        const res = await fetch('/api/auth/me');
        if (res.ok) {
            const data = await res.json();
            if (data.authenticated && data.user) {
                currentUser = data.user;
                renderUserProfile(currentUser);
                return true;
            }
        }
    } catch (e) {
        console.warn('Failed to verify auth:', e);
    }
    currentUser = null;
    renderUserProfile(null);
    return false;
}

function renderUserProfile(user) {
    const userProfileWidget = document.getElementById('userProfileWidget');
    const btnLoginHeader = document.getElementById('btnLoginHeader');
    const userNameLabel = document.getElementById('userNameLabel');
    const userRoleBadge = document.getElementById('userRoleBadge');
    const userAvatarImg = document.getElementById('userAvatarImg');
    const userAvatarPlaceholder = document.getElementById('userAvatarPlaceholder');

    // Admin-only elements to restrict for normal users
    const tabBtnBotHealth = document.getElementById('tabBtnBotHealth');
    const btnSetupRichMenu = document.getElementById('btnSetupRichMenu');
    const btnTestPush = document.getElementById('btnTestPush');
    const btnHeaderBotHealth = document.getElementById('btnHeaderBotHealth');

    if (user) {
        if (userProfileWidget) userProfileWidget.style.display = 'inline-flex';
        if (btnLoginHeader) btnLoginHeader.style.display = 'none';

        if (userNameLabel) userNameLabel.textContent = user.display_name || 'ผู้ใช้งาน';
        if (userRoleBadge) {
            if (user.role === 'admin' || user.is_admin) {
                userRoleBadge.textContent = 'ผู้ดูแลระบบ';
                userRoleBadge.className = 'user-role-badge admin';
            } else {
                userRoleBadge.textContent = 'บัญชีส่วนตัว';
                userRoleBadge.className = 'user-role-badge';
            }
        }

        if (user.picture_url && userAvatarImg && userAvatarPlaceholder) {
            userAvatarImg.src = user.picture_url;
            userAvatarImg.style.display = 'block';
            userAvatarPlaceholder.style.display = 'none';
        } else if (userAvatarPlaceholder && userAvatarImg) {
            userAvatarImg.style.display = 'none';
            userAvatarPlaceholder.style.display = 'flex';
        }

        const isAdmin = Boolean(user.role === 'admin' || user.is_admin);
        if (tabBtnBotHealth) tabBtnBotHealth.style.display = isAdmin ? 'inline-flex' : 'none';
        if (btnSetupRichMenu) btnSetupRichMenu.style.display = isAdmin ? 'inline-flex' : 'none';
        if (btnTestPush) btnTestPush.style.display = isAdmin ? 'inline-flex' : 'none';
        if (btnHeaderBotHealth) btnHeaderBotHealth.style.display = isAdmin ? 'inline-flex' : 'none';

        // Close login modal if open
        const pcLoginModal = document.getElementById('pcLoginModal');
        if (pcLoginModal) pcLoginModal.classList.remove('show');
    } else {
        if (userProfileWidget) userProfileWidget.style.display = 'none';
        if (btnLoginHeader) btnLoginHeader.style.display = 'inline-flex';

        if (tabBtnBotHealth) tabBtnBotHealth.style.display = 'none';
        if (btnSetupRichMenu) btnSetupRichMenu.style.display = 'none';
        if (btnTestPush) btnTestPush.style.display = 'none';
        if (btnHeaderBotHealth) btnHeaderBotHealth.style.display = 'none';

        resetLockedDashboardUI();

        // Prompt login modal on PC
        const pcLoginModal = document.getElementById('pcLoginModal');
        if (pcLoginModal) pcLoginModal.classList.add('show');
    }
}

function resetLockedDashboardUI() {
    window.transactionMap = {};
    rawTransactions = [];
    if (kpiExpense) kpiExpense.textContent = formatCurrency(0);
    if (kpiExpenseSub) kpiExpenseSub.textContent = 'กรุณาเข้าสู่ระบบเพื่อดูข้อมูล';
    if (kpiIncome) kpiIncome.textContent = formatCurrency(0);
    if (kpiIncomeSub) kpiIncomeSub.textContent = 'ต้องยืนยันตัวตนก่อนดูข้อมูล';
    if (kpiBalance) {
        kpiBalance.textContent = formatCurrency(0);
        kpiBalance.className = 'kpi-value text-emerald tabular-nums';
    }
    if (kpiBalanceStatus) kpiBalanceStatus.textContent = 'ล็อกข้อมูลเพื่อความปลอดภัย';
    if (kpiNoSpend) kpiNoSpend.textContent = '0 วัน';
    if (kpiNoSpendSub) kpiNoSpendSub.textContent = 'Streak ติดต่อกัน 0 วัน';
    if (kpiCount) kpiCount.textContent = '0 รายการ';
    if (kpiDaysCount) kpiDaysCount.textContent = 'ช่วงเวลา -- วัน';
    const kpiCashBalance = document.getElementById('kpiCashBalance');
    const kpiBankBalance = document.getElementById('kpiBankBalance');
    if (kpiCashBalance) kpiCashBalance.textContent = formatCurrency(0);
    if (kpiBankBalance) kpiBankBalance.textContent = formatCurrency(0);
    if (txCountBadge) txCountBadge.textContent = '0 รายการ';
    if (transactionList) {
        transactionList.innerHTML = `
            <tr>
                <td colspan="8">
                    <div class="empty-state-wrap">
                        <div class="empty-state-title">กรุณาเข้าสู่ระบบเพื่อดูรายการธุรกรรม</div>
                        <div class="empty-state-desc">พิมพ์ "รหัส pc" ใน LINE OA หรือกรอก Admin Passcode เพื่อเข้าถึงข้อมูล</div>
                    </div>
                </td>
            </tr>
        `;
    }
    const goalsList = document.getElementById('savingsGoalsList');
    if (goalsList) goalsList.innerHTML = '<div class="text-muted text-center py-3">กรุณาเข้าสู่ระบบเพื่อดูเป้าหมายเงินออม</div>';
    const billsList = document.getElementById('recurringBillsList');
    if (billsList) billsList.innerHTML = '<div class="text-muted text-center py-3">กรุณาเข้าสู่ระบบเพื่อดูบิลประจำ</div>';
}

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
const kpiNoSpend = document.getElementById('kpiNoSpend');
const kpiNoSpendSub = document.getElementById('kpiNoSpendSub');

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
const editExistingSlipUrl = document.getElementById('editExistingSlipUrl');
const origIdBadge = document.getElementById('origIdBadge');
const origAmountText = document.getElementById('origAmountText');
const origTypeBadge = document.getElementById('origTypeBadge');
const origCategoryBadge = document.getElementById('origCategoryBadge');
const origPaymentBadge = document.getElementById('origPaymentBadge');
const origDatetimeText = document.getElementById('origDatetimeText');
const origNoteText = document.getElementById('origNoteText');
const editTypeSelect = document.getElementById('editTypeSelect');
const editAmountInput = document.getElementById('editAmountInput');
const editDatetimeInput = document.getElementById('editDatetimeInput');
const editPaymentMethodSelect = document.getElementById('editPaymentMethodSelect');
const editCustomPaymentMethodInput = document.getElementById('editCustomPaymentMethodInput');
const editCategorySelect = document.getElementById('editCategorySelect');
const editCustomCatInput = document.getElementById('editCustomCatInput');
const editNoteInput = document.getElementById('editNoteInput');
const editModalItemName = document.getElementById('editModalItemName');
const editSlipFileInput = document.getElementById('editSlipFileInput');
const editSlipPreviewContainer = document.getElementById('editSlipPreviewContainer');
const editSlipPreviewImg = document.getElementById('editSlipPreviewImg');
const editSlipFileName = document.getElementById('editSlipFileName');
const editSlipFileHint = document.getElementById('editSlipFileHint');
const editSlipStatusText = document.getElementById('editSlipStatusText');
const btnChooseEditSlip = document.getElementById('btnChooseEditSlip');
const btnChooseEditSlipLabel = document.getElementById('btnChooseEditSlipLabel');
const btnRemoveEditSlip = document.getElementById('btnRemoveEditSlip');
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
    const uid = currentUser && currentUser.id ? currentUser.id : 'anon';
    return `mt_cache_v3_${uid}_${state.preset}_${state.startDate}_${state.endDate}_${state.type}_${state.search}`;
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

// Billing / Salary Cycle Calculation
function getLastBusinessDay(year, monthIdx) {
    // monthIdx: 0-based (0=Jan, 9=Oct, 10=Nov)
    const lastDay = new Date(year, monthIdx + 1, 0).getDate();
    const lastDate = new Date(year, monthIdx, lastDay);
    const dayOfWeek = lastDate.getDay(); // 0=Sun, 6=Sat
    if (dayOfWeek === 6) return lastDay - 1; // เสาร์ -> เลื่อนเป็นศุกร์
    if (dayOfWeek === 0) return lastDay - 2; // อาทิตย์ -> เลื่อนเป็นศุกร์
    return lastDay;
}

function calculateBillingCycleRange(dateObj = new Date(), cycleDay = (window.currentBillingCycle?.cycle_day || 'last_day')) {
    const y = dateObj.getFullYear();
    const m = dateObj.getMonth(); // 0-based
    const d = dateObj.getDate();
    const pad = (n) => String(n).padStart(2, '0');
    const getLastDay = (year, monthIdx) => new Date(year, monthIdx + 1, 0).getDate();

    const strCycle = String(cycleDay).trim().toLowerCase();
    if (strCycle === 'last_day' || strCycle === 'last' || strCycle === 'end' || strCycle === 'last_working_day' || strCycle === 'last_business_day') {
        const paydayThisMonth = getLastBusinessDay(y, m);
        let startY, startM, startD;
        let endY, endM, endD;

        if (d >= paydayThisMonth) {
            // ถึงหรือเลยวันทำการสุดท้ายของเดือนนี้แล้ว -> เริ่มต้นรอบของเดือนถัดไป (เงินเดือนงวดใหม่เข้า)
            startY = y;
            startM = m;
            startD = paydayThisMonth;

            const nextM = (m + 1) % 12;
            const nextY = m === 11 ? y + 1 : y;
            const paydayNextMonth = getLastBusinessDay(nextY, nextM);
            endY = nextY;
            endM = nextM;
            endD = paydayNextMonth - 1;
        } else {
            // อยู่ในรอบปัจจุบัน: เริ่มตั้งแต่วันทำการสุดท้ายของเดือนก่อนหน้า
            const prevM = m === 0 ? 11 : m - 1;
            const prevY = m === 0 ? y - 1 : y;
            startY = prevY;
            startM = prevM;
            startD = getLastBusinessDay(prevY, prevM);

            endY = y;
            endM = m;
            endD = paydayThisMonth - 1;
        }
        return {
            startDate: `${startY}-${pad(startM + 1)}-${pad(startD)}`,
            endDate: `${endY}-${pad(endM + 1)}-${pad(endD)}`
        };
    }

    const dayNum = parseInt(strCycle, 10) || 1;
    if (dayNum <= 1) {
        return {
            startDate: `${y}-${pad(m + 1)}-01`,
            endDate: `${y}-${pad(m + 1)}-${pad(getLastDay(y, m))}`
        };
    }

    if (d >= dayNum) {
        const nextM = (m + 1) % 12;
        const nextY = m === 11 ? y + 1 : y;
        const actualStart = Math.min(dayNum, getLastDay(y, m));
        const actualEnd = Math.min(dayNum, getLastDay(nextY, nextM)) - 1;
        return {
            startDate: `${y}-${pad(m + 1)}-${pad(actualStart)}`,
            endDate: `${nextY}-${pad(nextM + 1)}-${pad(actualEnd)}`
        };
    } else {
        const prevM = m === 0 ? 11 : m - 1;
        const prevY = m === 0 ? y - 1 : y;
        const actualStart = Math.min(dayNum, getLastDay(prevY, prevM));
        const actualEnd = Math.min(dayNum, getLastDay(y, m)) - 1;
        return {
            startDate: `${prevY}-${pad(prevM + 1)}-${pad(actualStart)}`,
            endDate: `${y}-${pad(m + 1)}-${pad(actualEnd)}`
        };
    }
}

// Preset Date Calculations (Always Default to Current Billing Cycle)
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
        // รอบบัญชีเงินเดือนปัจจุบัน
        const cycle = calculateBillingCycleRange(now);
        state.startDate = cycle.startDate;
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

// Skeleton Loader State Helper
function showSkeletonLoading() {
    if (kpiExpense && !kpiExpense.querySelector('.skeleton')) {
        kpiExpense.innerHTML = '<span class="skeleton skeleton-val"></span>';
        if (kpiExpenseSub) kpiExpenseSub.innerHTML = 'เฉลี่ยต่อวัน <span class="skeleton skeleton-text" style="width:40px;"></span>';
    }
    if (kpiIncome && !kpiIncome.querySelector('.skeleton')) {
        kpiIncome.innerHTML = '<span class="skeleton skeleton-val"></span>';
    }
    if (kpiBalance && !kpiBalance.querySelector('.skeleton')) {
        kpiBalance.innerHTML = '<span class="skeleton skeleton-val"></span>';
    }
    if (kpiNoSpend && !kpiNoSpend.querySelector('.skeleton')) {
        kpiNoSpend.innerHTML = '<span class="skeleton skeleton-val"></span>';
    }
    if (kpiCount && !kpiCount.querySelector('.skeleton')) {
        kpiCount.innerHTML = '<span class="skeleton skeleton-val"></span>';
    }
    if (transactionList && !transactionList.querySelector('.skeleton-row')) {
        transactionList.innerHTML = `
            <tr class="skeleton-row">
                <td><span class="skeleton skeleton-text" style="width: 80px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 50px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 90px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 140px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 70px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 60px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 50px;"></span></td>
                <td class="text-right"><span class="skeleton skeleton-text" style="width: 40px;"></span></td>
            </tr>
            <tr class="skeleton-row">
                <td><span class="skeleton skeleton-text" style="width: 80px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 50px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 90px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 140px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 70px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 60px;"></span></td>
                <td><span class="skeleton skeleton-text" style="width: 50px;"></span></td>
                <td class="text-right"><span class="skeleton skeleton-text" style="width: 40px;"></span></td>
            </tr>
        `;
    }
}

// Fast Unified Fetch + SWR Cache
let lastManualRefreshAt = 0;

async function loadDashboardData(skipCache = false) {
    if (!currentUser) {
        resetLockedDashboardUI();
        return;
    }
    if (skipCache) {
        lastManualRefreshAt = Date.now();
    }

    const cacheKey = getCacheKey();
    let hasRenderedCache = false;

    // 1. Instant SWR Render from local storage (0ms perceptible delay)
    if (!skipCache) {
        try {
            const cachedStr = localStorage.getItem(cacheKey);
            if (cachedStr) {
                const cached = JSON.parse(cachedStr);
                if (cached && cached.summary) {
                    renderAllModules(cached);
                    hasRenderedCache = true;
                }
            }
        } catch (e) {
            console.warn('SWR read error:', e);
        }
    }

    if (!hasRenderedCache) {
        showSkeletonLoading();
    }

    // 2. Single-flight API call
    try {
        const params = new URLSearchParams();
        if (state.startDate) params.append('start_date', state.startDate);
        if (state.endDate) params.append('end_date', state.endDate);
        if (state.type) params.append('type', state.type);
        if (state.search) params.append('search', state.search);

        const res = await fetch(`/api/dashboard-data?${params.toString()}`);
        if (res.status === 401) {
            localStorage.removeItem('mt_token');
            clearAllDashboardCache();
            currentUser = null;
            closeRealtimeUpdates();
            renderUserProfile(null);
            return;
        }
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);
        const data = await res.json();
        if (data.billing_cycle) {
            window.currentBillingCycle = data.billing_cycle;
        }

        renderAllModules(data);

        // Update SWR cache
        try {
            localStorage.setItem(cacheKey, JSON.stringify(data));
        } catch (e) { }

    } catch (err) {
        console.error('Failed to load dashboard data:', err);
        showToast('⚠️ ไม่สามารถโหลดข้อมูลได้ กรุณาลองใหม่อีกครั้ง');
    }
}

// Master Render Function
function renderAllModules(data) {
    if (!data) return;
    const summaryData = data.summary || {};
    const transactions = data.transactions || [];
    renderKPIs(summaryData, data.no_spend_stats, data.wallets);
    renderCharts(summaryData);
    renderTable(transactions);
    renderAICoach(data.ai_advice || []);
    renderBudget(data.budget || {}, data.weekly_budget || {});
    renderSavingsGoals(data.savings_goals || []);
    renderRecurringBills(data.recurring_bills || []);
}

// Render KPI Cards
function renderKPIs(data, noSpendStats, walletStats) {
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

    const wallets = walletStats || data.wallets || {};
    const hasWalletTotal = wallets && wallets.total_balance !== undefined && wallets.total_balance !== null;
    const displayNetBalance = hasWalletTotal ? Number(wallets.total_balance) : balance;

    kpiBalance.textContent = formatCurrency(displayNetBalance);
    const periodSign = balance >= 0 ? '+' : '-';
    const periodText = `สุทธิช่วงที่เลือก ${periodSign}${formatCurrency(Math.abs(balance))}`;
    if (displayNetBalance < 0) {
        kpiBalance.className = 'kpi-value text-rose tabular-nums';
        kpiBalanceStatus.textContent = `ยอดคงเหลือติดลบ (${periodText})`;
    } else {
        kpiBalance.className = 'kpi-value text-emerald tabular-nums';
        kpiBalanceStatus.textContent = Math.abs(displayNetBalance - balance) < 0.01
            ? 'สถานะการเงินปกติ'
            : periodText;
    }

    // Wallets Balance (Cash & Bank)
    const kpiCashBalance = document.getElementById('kpiCashBalance');
    const kpiBankBalance = document.getElementById('kpiBankBalance');
    if (kpiCashBalance && kpiBankBalance) {
        const cBal = wallets.cash_balance !== undefined ? wallets.cash_balance : 0;
        const bBal = wallets.bank_balance !== undefined ? wallets.bank_balance : balance;
        kpiCashBalance.textContent = formatCurrency(cBal);
        kpiBankBalance.textContent = formatCurrency(bBal);
    }

    if (kpiNoSpend) {
        const noSpendDays = noSpendStats ? (noSpendStats.no_spend_days || 0) : 0;
        const currentStreak = noSpendStats ? (noSpendStats.current_streak || 0) : 0;
        kpiNoSpend.textContent = `${noSpendDays} วัน`;
        if (kpiNoSpendSub) {
            kpiNoSpendSub.textContent = `Streak ติดต่อกัน ${currentStreak} วัน`;
        }
    }

    kpiCount.textContent = `${count.toLocaleString()} รายการ`;
    kpiDaysCount.textContent = `ช่วงเวลา ${days} วัน`;
}

// Render AI Financial Coach Callout
function renderAICoach(adviceList) {
    const container = document.getElementById('aiAdviceList');
    if (!container) return;
    if (!adviceList || adviceList.length === 0) {
        container.innerHTML = `<li class="ai-advice-item">พฤติกรรมการเงินอยู่ในเกณฑ์ปกติ บันทึกรายจ่ายสม่ำเสมอเพื่อสุขภาพทางการเงินที่ดีครับ</li>`;
        return;
    }
    container.innerHTML = adviceList.map(item => {
        const cleanHtml = escapeHtml(item).replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
        return `<li class="ai-advice-item">${cleanHtml}</li>`;
    }).join('');
}

// Budget State & Switching (Monthly & Weekly)
let currentMonthlyBudget = null;
let currentWeeklyBudget = null;
let currentBudgetView = 'monthly'; // 'monthly' | 'weekly'
let currentBudgetAmount = 30000;
let currentWeeklyBudgetAmount = 7500;

function renderBudget(monthlyBudget, weeklyBudget) {
    currentMonthlyBudget = monthlyBudget || {};
    currentWeeklyBudget = weeklyBudget || {};
    currentBudgetAmount = currentMonthlyBudget.budget_amount || 30000;
    currentWeeklyBudgetAmount = currentWeeklyBudget.weekly_budget_amount || Math.round(currentBudgetAmount / 4);
    updateBudgetDisplay();
}

function updateBudgetDisplay() {
    const title = document.getElementById('budgetCardTitle');
    const subtitle = document.getElementById('budgetSubtitle');
    const bar = document.getElementById('budgetProgressBar');
    const spentText = document.getElementById('budgetSpentText');
    const pctText = document.getElementById('budgetPctText');
    const remText = document.getElementById('budgetRemainingText');
    const subStats = document.getElementById('budgetSubStatsText');
    const alertTag = document.getElementById('budgetAlertTag');
    const tabMonthly = document.getElementById('tabMonthlyBudget');
    const tabWeekly = document.getElementById('tabWeeklyBudget');

    if (!bar) return;

    if (tabMonthly) tabMonthly.classList.toggle('active', currentBudgetView === 'monthly');
    if (tabWeekly) tabWeekly.classList.toggle('active', currentBudgetView === 'weekly');

    if (currentBudgetView === 'monthly') {
        if (title) title.textContent = 'งบประมาณประจำเดือน (Monthly Budget)';
        const b = currentMonthlyBudget || {};
        const amt = b.budget_amount || currentBudgetAmount || 30000;
        const pct = b.percentage_used || 0;
        const actual = b.actual_expense || 0;
        const rem = b.remaining_amount || 0;
        const cycleText = b.cycle_period ? ` (รอบ ${b.cycle_period})` : '';

        if (subtitle) subtitle.textContent = `งบประมาณเดือนนี้: ${formatCurrency(amt)}${cycleText}`;
        if (spentText) spentText.textContent = formatCurrency(actual);
        if (pctText) pctText.textContent = `${pct}%`;
        if (remText) remText.textContent = formatCurrency(rem);
        if (subStats) subStats.style.display = 'none';

        bar.style.width = `${Math.min(100, pct)}%`;
        updateBudgetAlertBadge(alertTag, bar, pct);
    } else {
        if (title) title.textContent = 'งบประมาณรายสัปดาห์ (Weekly Budget)';
        const wb = currentWeeklyBudget || {};
        const amt = wb.weekly_budget_amount || currentWeeklyBudgetAmount || Math.round((currentBudgetAmount || 30000) / 4);
        const pct = wb.percentage_used || 0;
        const actual = wb.actual_expense || 0;
        const rem = wb.remaining_amount || 0;
        const periodText = wb.week_period_text || wb.week_key || 'สัปดาห์นี้';

        if (subtitle) subtitle.textContent = `งบประมาณสัปดาห์นี้ (${periodText}): ${formatCurrency(amt)}`;
        if (spentText) spentText.textContent = formatCurrency(actual);
        if (pctText) pctText.textContent = `${pct}%`;
        if (remText) remText.textContent = formatCurrency(rem);

        if (subStats) {
            if (wb.daily_allowance_remaining !== undefined) {
                subStats.style.display = 'inline';
                subStats.textContent = `• ใช้ได้เฉลี่ยวันละ ${formatCurrency(wb.daily_allowance_remaining)} (อีก ${wb.days_remaining_in_week || 1} วัน)`;
            } else {
                subStats.style.display = 'none';
            }
        }

        bar.style.width = `${Math.min(100, pct)}%`;
        updateBudgetAlertBadge(alertTag, bar, pct);
    }
}

function updateBudgetAlertBadge(alertTag, bar, pct) {
    if (!alertTag || !bar) return;
    if (pct >= 100) {
        bar.className = 'budget-progress-fill progress-danger';
        alertTag.className = 'badge border-card-rose text-rose';
        alertTag.textContent = '⚠️ เกินงบประมาณแล้ว!';
    } else if (pct >= 80) {
        bar.className = 'budget-progress-fill progress-warning';
        alertTag.className = 'badge text-amber';
        alertTag.textContent = '⚡ ใกล้ครบงบ (80%+)';
    } else {
        bar.className = 'budget-progress-fill progress-safe';
        alertTag.className = 'badge text-emerald';
        alertTag.textContent = '✅ ปลอดภัย (ต่ำกว่า 80%)';
    }
}

// Render Savings Goals
function renderSavingsGoals(goals) {
    const container = document.getElementById('savingsGoalsList');
    if (!container) return;
    if (!container.dataset.delegated) {
        container.dataset.delegated = '1';
        container.addEventListener('click', (e) => {
            const btn = e.target.closest('.btn-deposit-goal');
            if (!btn) return;
            window.openDepositModal(
                btn.dataset.goalName || '',
                Number(btn.dataset.goalCurrent || 0),
                Number(btn.dataset.goalTarget || 0)
            );
        });
    }
    if (!goals || goals.length === 0) {
        container.innerHTML = `<div class="text-muted text-center py-3">ยังไม่มีเป้าหมายเงินออม กด "+ เพิ่มเป้าหมาย" เพื่อเริ่มต้น</div>`;
        return;
    }
    container.innerHTML = goals.map(g => {
        const pct = Number(g.progress_percentage ?? g.percentage ?? 0);
        const isDone = g.is_completed || pct >= 100;
        return `
            <div class="savings-card-item">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:4px;">
                    <div>
                        <strong style="color:var(--color-ink); font-size:0.88rem;">${escapeHtml(g.name)}</strong>
                        <span class="text-muted" style="font-size:0.75rem; margin-left:6px;">เป้าหมาย ${formatCurrency(g.target_amount)}</span>
                    </div>
                    <div style="display:flex; align-items:center; gap:6px;">
                        <span class="tabular-nums" style="font-weight:600; font-size:0.85rem; color:${isDone ? 'var(--color-income)' : 'var(--color-accent)'};">
                            ${formatCurrency(g.current_amount)} (${pct}%)
                        </span>
                        <button type="button" class="btn-secondary-sm btn-deposit-goal"
                            data-goal-name="${escapeHtml(g.name)}"
                            data-goal-current="${Number(g.current_amount || 0)}"
                            data-goal-target="${Number(g.target_amount || 0)}"
                            title="ฝากเงินเพิ่ม">
                            + ฝาก
                        </button>
                    </div>
                </div>
                <div class="savings-progress-bar">
                    <div class="savings-progress-fill" style="width:${Math.min(100, pct)}%; background-color:${isDone ? 'var(--color-income)' : 'var(--color-accent)'};"></div>
                </div>
            </div>
        `;
    }).join('');
}

// Render Recurring Bills
function renderRecurringBills(bills) {
    const container = document.getElementById('recurringBillsList');
    const totalEl = document.getElementById('recurringBillsTotal');
    if (!container) return;
    if (!bills || bills.length === 0) {
        container.innerHTML = `<div class="text-muted text-center py-3">ยังไม่มีบิลประจำ กด "+ เพิ่มบิลประจำ" เพื่อติดตามค่าบริการรายเดือน</div>`;
        if (totalEl) totalEl.textContent = 'รวม ฿0.00 / เดือน';
        return;
    }
    const total = bills.reduce((sum, b) => sum + (b.amount || 0), 0);
    if (totalEl) totalEl.textContent = `รวม ${formatCurrency(total)} / เดือน`;

    container.innerHTML = bills.map(b => {
        return `
            <div class="bill-card-item">
                <div style="display:flex; align-items:center; gap:8px;">
                    <span class="bill-due-badge">ทุกวันที่ ${b.due_day || 1}</span>
                    <span style="font-weight:500; font-size:0.86rem; color:var(--color-ink);">${escapeHtml(b.name)}</span>
                    <span class="cat-pill" style="font-size:0.72rem;">${escapeHtml(b.category || 'บิล')}</span>
                </div>
                <div style="display:flex; align-items:center; gap:8px;">
                    <strong class="tabular-nums text-rose" style="font-size:0.88rem;">${formatCurrency(b.amount)}</strong>
                    <button class="action-btn btn-delete" onclick="window.deleteRecurringBill(${b.id})" title="ลบบิล" aria-label="ลบบิล">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
                    </button>
                </div>
            </div>
        `;
    }).join('');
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
                            label: function (context) {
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

    // 2. Render Trend Chart
    renderTrendChart(summaryData);
}

// Trend Chart State & Multi-View Rendering
let currentTrendView = 'bar'; // 'bar' | 'line' | 'balance'
let currentSummaryData = null;

function renderTrendChart(summaryData) {
    if (summaryData) currentSummaryData = summaryData;
    const data = currentSummaryData;
    if (!data) return;

    const trendCanvas = document.getElementById('trendChart');
    if (!trendCanvas) return;
    const trendCtx = trendCanvas.getContext('2d');
    const trendData = data.daily_trend || [];

    const trendLabels = trendData.map(d => {
        const parts = d.date.split('-');
        if (parts.length === 3) return `${parseInt(parts[2], 10)}/${parseInt(parts[1], 10)}`;
        return d.date;
    });
    const expenseTrend = trendData.map(d => d.expense || 0);
    const incomeTrend = trendData.map(d => d.income || 0);
    const balanceTrend = trendData.map(d => d.balance !== undefined ? d.balance : ((d.income || 0) - (d.expense || 0)));

    if (trendChartInstance) {
        trendChartInstance.destroy();
    }

    const gradBalance = trendCtx.createLinearGradient(0, 0, 0, 260);
    gradBalance.addColorStop(0, 'rgba(14, 165, 233, 0.28)');
    gradBalance.addColorStop(1, 'rgba(14, 165, 233, 0.00)');

    const gradExpense = trendCtx.createLinearGradient(0, 0, 0, 260);
    gradExpense.addColorStop(0, 'rgba(244, 63, 94, 0.22)');
    gradExpense.addColorStop(1, 'rgba(244, 63, 94, 0.00)');

    const gradIncome = trendCtx.createLinearGradient(0, 0, 0, 260);
    gradIncome.addColorStop(0, 'rgba(16, 185, 129, 0.22)');
    gradIncome.addColorStop(1, 'rgba(16, 185, 129, 0.00)');

    let chartType = 'bar';
    let datasets = [];
    const subtitleEl = document.getElementById('trendChartSubtitle');

    if (currentTrendView === 'bar') {
        chartType = 'bar';
        if (subtitleEl) subtitleEl.textContent = 'เปรียบเทียบรายรับ-รายจ่ายจริงในแต่ละวัน (เริ่มต้นที่ 0)';
        datasets = [
            {
                label: 'รายจ่าย (Expense)',
                data: expenseTrend,
                backgroundColor: 'rgba(244, 63, 94, 0.85)',
                borderColor: '#F43F5E',
                borderWidth: 1,
                borderRadius: 4,
                order: 2
            },
            {
                label: 'รายรับ (Income)',
                data: incomeTrend,
                backgroundColor: 'rgba(16, 185, 129, 0.85)',
                borderColor: '#10B981',
                borderWidth: 1,
                borderRadius: 4,
                order: 1
            }
        ];
    } else if (currentTrendView === 'line') {
        chartType = 'line';
        if (subtitleEl) subtitleEl.textContent = 'เส้นแนวโน้มเปรียบเทียบรายรับและรายจ่ายในแต่ละวัน';
        datasets = [
            {
                label: 'รายจ่าย',
                data: expenseTrend,
                borderColor: '#F43F5E',
                backgroundColor: gradExpense,
                fill: false,
                tension: 0.35,
                borderWidth: 2.5,
                pointRadius: 3,
                pointHoverRadius: 6,
                pointBackgroundColor: '#F43F5E',
                pointBorderColor: '#FFFFFF',
                pointBorderWidth: 1.5,
                order: 2
            },
            {
                label: 'รายรับ',
                data: incomeTrend,
                borderColor: '#10B981',
                backgroundColor: gradIncome,
                fill: false,
                tension: 0.35,
                borderWidth: 2.5,
                pointRadius: 3,
                pointHoverRadius: 6,
                pointBackgroundColor: '#10B981',
                pointBorderColor: '#FFFFFF',
                pointBorderWidth: 1.5,
                order: 1
            }
        ];
    } else if (currentTrendView === 'balance') {
        chartType = 'line';
        if (subtitleEl) subtitleEl.textContent = 'ยอดสะสมสุทธิ (Cumulative Balance) ตามลำดับเวลา';
        datasets = [
            {
                label: 'ยอดสะสมสุทธิ',
                data: balanceTrend,
                borderColor: '#0EA5E9',
                backgroundColor: gradBalance,
                fill: true,
                tension: 0.35,
                borderWidth: 2.5,
                pointRadius: 3.5,
                pointHoverRadius: 6.5,
                pointBackgroundColor: '#0EA5E9',
                pointBorderColor: '#FFFFFF',
                pointBorderWidth: 1.5
            }
        ];
    }

    trendChartInstance = new Chart(trendCtx, {
        type: chartType,
        data: {
            labels: trendLabels,
            datasets: datasets
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                mode: 'index',
                intersect: false
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#64748B', font: { family: 'Space Grotesk', size: 11 }, maxRotation: 0 }
                },
                y: {
                    beginAtZero: currentTrendView !== 'balance',
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: {
                        color: '#64748B',
                        font: { family: 'Space Grotesk', size: 11 },
                        callback: function (value) { return '฿' + value.toLocaleString(); }
                    }
                }
            },
            plugins: {
                legend: {
                    position: 'top',
                    labels: { color: '#94A3B8', font: { family: 'Prompt', size: 12 }, boxWidth: 12, usePointStyle: true }
                },
                tooltip: {
                    callbacks: {
                        label: function (context) {
                            const val = context.raw || 0;
                            const idx = context.dataIndex;
                            const item = trendData[idx];
                            if (context.dataset.label === 'ยอดสะสมสุทธิ' && item && item.net !== undefined) {
                                const netSign = item.net >= 0 ? '+' : '';
                                return ` ยอดสะสม: ${formatCurrency(val)} (สุทธิวันนั้น: ${netSign}${formatCurrency(item.net)})`;
                            }
                            return ` ${context.dataset.label}: ${formatCurrency(val)}`;
                        }
                    }
                }
            }
        }
    });
}

// Table State (Filters & Client-side Pagination)
let rawTransactions = [];
const tableState = {
    currentPage: 1,
    pageSize: 15,
    filterStart: '',
    filterEnd: '',
    filterType: '',
    filterChannel: '',
    searchQuery: ''
};

// Render Transactions Table (Receives full list, applies filters & pagination)
function renderTable(transactions) {
    rawTransactions = transactions || [];
    window.transactionMap = window.transactionMap || {};
    rawTransactions.forEach(t => {
        if (t && t.id) window.transactionMap[t.id] = t;
    });
    applyTableFiltersAndRender(false);
}

function applyTableFiltersAndRender(resetPage = false) {
    if (resetPage) {
        tableState.currentPage = 1;
    }

    // 1. Filter raw transactions
    let filtered = rawTransactions.filter(tx => {
        // Filter by Date Start
        if (tableState.filterStart) {
            const txDate = tx.transaction_datetime ? tx.transaction_datetime.slice(0, 10) : '';
            if (txDate && txDate < tableState.filterStart) return false;
        }
        // Filter by Date End
        if (tableState.filterEnd) {
            const txDate = tx.transaction_datetime ? tx.transaction_datetime.slice(0, 10) : '';
            if (txDate && txDate > tableState.filterEnd) return false;
        }
        // Filter by Type
        if (tableState.filterType && tx.type !== tableState.filterType) {
            return false;
        }
        // Filter by Channel / Payment Method
        if (tableState.filterChannel) {
            const ch = tableState.filterChannel.toLowerCase();
            if (ch === 'slip') {
                if (!tx.slip_url && tx.source !== 'slip') return false;
            } else if (ch === 'email') {
                if (tx.source !== 'email' && !(tx.note || '').toLowerCase().includes('email')) return false;
            } else if (ch === 'bank') {
                const method = (tx.payment_method || '').toLowerCase();
                if (method.includes('เงินสด') || method.includes('cash') || method.includes('สด')) return false;
            } else if (ch === 'เงินสด' || ch === 'cash') {
                const method = (tx.payment_method || '').toLowerCase();
                if (!method.includes('เงินสด') && !method.includes('cash') && !method.includes('สด')) return false;
            } else {
                const method = (tx.payment_method || '').toLowerCase();
                const bank = (tx.bank_name || '').toLowerCase();
                if (!method.includes(ch) && !bank.includes(ch)) return false;
            }
        }
        // Filter by Search Query (Notes, Category, Bank, Ref)
        if (tableState.searchQuery) {
            const q = tableState.searchQuery.toLowerCase();
            const note = (tx.note || '').toLowerCase();
            const cat = (tx.category || '').toLowerCase();
            const bank = (tx.bank_name || '').toLowerCase();
            const method = (tx.payment_method || '').toLowerCase();
            const slipRef = (tx.slip_ref || '').toLowerCase();
            if (!note.includes(q) && !cat.includes(q) && !bank.includes(q) && !method.includes(q) && !slipRef.includes(q)) {
                return false;
            }
        }
        return true;
    });

    const totalCount = filtered.length;
    txCountBadge.textContent = `${totalCount.toLocaleString()} รายการ`;

    const totalPages = Math.max(1, Math.ceil(totalCount / tableState.pageSize));
    if (tableState.currentPage > totalPages) {
        tableState.currentPage = totalPages;
    }

    const startIdx = (tableState.currentPage - 1) * tableState.pageSize;
    const endIdx = startIdx + tableState.pageSize;
    const pageItems = filtered.slice(startIdx, endIdx);

    // 2. Render Table Rows
    if (totalCount === 0) {
        transactionList.innerHTML = `
            <tr>
                <td colspan="8">
                    <div class="empty-state-wrap">
                        <svg class="empty-state-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
                            <rect x="2" y="5" width="20" height="14" rx="2"></rect>
                            <line x1="2" y1="10" x2="22" y2="10"></line>
                        </svg>
                        <div class="empty-state-title">ไม่พบรายการธุรกรรมตามเงื่อนไขที่เลือก</div>
                        <div class="empty-state-desc">ลองปรับตัวกรอง หรือกดปุ่ม "ล้างตัวกรอง" เพื่อแสดงรายการทั้งหมด</div>
                    </div>
                </td>
            </tr>
        `;
    } else {
        transactionList.innerHTML = pageItems.map(tx => {
            window.transactionMap = window.transactionMap || {};
            window.transactionMap[tx.id] = tx;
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

            const safeSlipUrl = sanitizeMediaUrl(tx.slip_url);
            const slipButton = safeSlipUrl
                ? `<button type="button" class="slip-thumb-btn"
                     data-slip-url="${escapeHtml(safeSlipUrl)}"
                     data-slip-note="${escapeHtml(tx.note || '')}"
                     data-slip-amount="${Number(tx.amount || 0)}"
                     data-slip-ref="${escapeHtml(tx.slip_ref || '')}">
                     <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"></path></svg>
                     <span>สลิป</span>
                   </button>`
                : (tx.source === 'email'
                    ? '<span class="source-tag" style="background:rgba(59,130,246,0.15); color:#60A5FA;">📧 อีเมล</span>'
                    : '<span class="source-tag">แชท LINE</span>');

            return `
                <tr>
                    <td class="tabular-nums text-muted">${formattedDate}</td>
                    <td>${typeBadge}</td>
                    <td><span class="cat-pill">${escapeHtml(tx.category)}</span></td>
                    <td><span class="tx-note-text">${escapeHtml(tx.note || '-')}</span></td>
                    <td class="${amountClass} tabular-nums" style="font-weight: 600;">
                        ${amountSign}${formatCurrency(tx.amount)}
                    </td>
                    <td class="text-muted">${escapeHtml(tx.bank_name ? `${tx.payment_method} (${tx.bank_name})` : (tx.payment_method || 'โอนเงิน'))}</td>
                    <td>${slipButton}</td>
                    <td class="text-right">
                        <button type="button" class="action-btn btn-edit" title="แก้ไขรายการ" data-tx-id="${Number(tx.id)}" aria-label="แก้ไขรายการ">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>
                        </button>
                        <button type="button" class="action-btn btn-delete" title="ลบรายการ" data-tx-id="${Number(tx.id)}" aria-label="ลบรายการ">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
                        </button>
                    </td>
                </tr>
            `;
        }).join('');
        if (!transactionList.dataset.delegated) {
            transactionList.dataset.delegated = '1';
            transactionList.addEventListener('click', (e) => {
                const slipBtn = e.target.closest('.slip-thumb-btn[data-slip-url]');
                if (slipBtn) {
                    window.openSlipModal(
                        slipBtn.dataset.slipUrl || '',
                        slipBtn.dataset.slipNote || '',
                        Number(slipBtn.dataset.slipAmount || 0),
                        slipBtn.dataset.slipRef || ''
                    );
                    return;
                }
                const editBtn = e.target.closest('.btn-edit[data-tx-id]');
                if (editBtn) {
                    const txId = Number(editBtn.dataset.txId);
                    const txObj = (window.transactionMap && window.transactionMap[txId]) || {};
                    window.openEditCatModal(txId, txObj.category || '', txObj.note || '');
                    return;
                }
                const delBtn = e.target.closest('.btn-delete[data-tx-id]');
                if (delBtn) {
                    window.confirmDeleteTx(Number(delBtn.dataset.txId));
                }
            });
        }
    }

    // 3. Update Pagination Text
    const pageInfoText = document.getElementById('pageInfoText');
    if (pageInfoText) {
        if (totalCount === 0) {
            pageInfoText.textContent = 'ไม่พบรายการ';
        } else {
            const fromNum = startIdx + 1;
            const toNum = Math.min(endIdx, totalCount);
            pageInfoText.textContent = `แสดง ${fromNum.toLocaleString()} - ${toNum.toLocaleString()} จากทั้งหมด ${totalCount.toLocaleString()} รายการ`;
        }
    }

    // 4. Update Prev / Next Button States
    const btnPrevPage = document.getElementById('btnPrevPage');
    const btnNextPage = document.getElementById('btnNextPage');
    if (btnPrevPage) btnPrevPage.disabled = tableState.currentPage <= 1;
    if (btnNextPage) btnNextPage.disabled = tableState.currentPage >= totalPages;

    // 5. Render Page Numbers
    const paginationNumbers = document.getElementById('paginationNumbers');
    if (paginationNumbers) {
        paginationNumbers.innerHTML = '';
        if (totalPages > 1) {
            let pagesToShow = [];
            if (totalPages <= 7) {
                for (let i = 1; i <= totalPages; i++) pagesToShow.push(i);
            } else {
                pagesToShow.push(1);
                if (tableState.currentPage > 3) pagesToShow.push('...');
                const startP = Math.max(2, tableState.currentPage - 1);
                const endP = Math.min(totalPages - 1, tableState.currentPage + 1);
                for (let i = startP; i <= endP; i++) {
                    if (!pagesToShow.includes(i)) pagesToShow.push(i);
                }
                if (tableState.currentPage < totalPages - 2) pagesToShow.push('...');
                if (!pagesToShow.includes(totalPages)) pagesToShow.push(totalPages);
            }

            pagesToShow.forEach(p => {
                if (p === '...') {
                    const span = document.createElement('span');
                    span.className = 'page-ellipsis';
                    span.textContent = '...';
                    paginationNumbers.appendChild(span);
                } else {
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = `page-number-btn ${p === tableState.currentPage ? 'active' : ''}`;
                    btn.textContent = p;
                    btn.onclick = () => {
                        tableState.currentPage = p;
                        applyTableFiltersAndRender(false);
                    };
                    paginationNumbers.appendChild(btn);
                }
            });
        }
    }
}

function sanitizeMediaUrl(url) {
    const raw = String(url || '').trim();
    if (!raw) return '';
    if (raw.startsWith('/') || raw.startsWith('https://') || raw.startsWith('http://') || raw.startsWith('data:image/')) {
        return raw;
    }
    return '';
}

function escapeHtml(str) {
    return String(str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}

function toLocalIsoWithOffset(localDatetimeValue) {
    if (!localDatetimeValue) return null;
    const d = new Date(localDatetimeValue);
    if (isNaN(d.getTime())) return localDatetimeValue;
    const offsetMin = -d.getTimezoneOffset();
    const sign = offsetMin >= 0 ? '+' : '-';
    const absMin = Math.abs(offsetMin);
    const oh = String(Math.floor(absMin / 60)).padStart(2, '0');
    const om = String(absMin % 60).padStart(2, '0');
    const normalized = localDatetimeValue.length === 16 ? `${localDatetimeValue}:00` : localDatetimeValue;
    return `${normalized}${sign}${oh}:${om}`;
}

// Modal Handlers
window.openSlipModal = function (url, noteText, amount, ref) {
    slipModalImage.src = sanitizeMediaUrl(url);
    const cleanNote = escapeHtml(noteText || '-');
    const cleanRef = ref ? escapeHtml(ref) : '';
    slipModalDetails.innerHTML = `
        <p><strong>รายการ:</strong> ${cleanNote || '-'}</p>
        <p><strong>ยอดเงิน:</strong> ${formatCurrency(amount)}</p>
        ${cleanRef ? `<p class="text-muted"><small>รหัสอ้างอิง: ${cleanRef}</small></p>` : ''}
    `;
    slipModal.classList.add('show');
};

if (btnCloseSlipModal) btnCloseSlipModal.onclick = () => slipModal.classList.remove('show');
if (slipModal) slipModal.onclick = (e) => { if (e.target === slipModal) slipModal.classList.remove('show'); };

// Edit Transaction Modal (Comprehensive: Category, Note, Type, Amount, Datetime, Payment Method, Slip)
let selectedEditSlipFile = null;

function populateEditModal(tx) {
    if (!tx || !tx.id) return;

    const id = tx.id;
    const isIncome = tx.type === 'income';
    const amountVal = tx.amount !== undefined && tx.amount !== null ? Number(tx.amount) : 0;
    const catVal = tx.category || 'อื่นๆ';
    const noteVal = tx.note || '';
    const payVal = tx.payment_method || 'โอนเงิน';

    // 1. Original Information Banner (แสดงข้อมูลเดิมก่อนแก้ไขให้เห็นชัดเจน)
    if (origIdBadge) origIdBadge.textContent = `#${id}`;
    if (origAmountText) {
        origAmountText.textContent = `${isIncome ? '+' : '-'}${formatCurrency(amountVal)}`;
        origAmountText.style.color = isIncome ? '#10B981' : '#F87171';
    }
    if (origTypeBadge) {
        origTypeBadge.textContent = isIncome ? 'รายรับ' : 'รายจ่าย';
        origTypeBadge.className = isIncome ? 'type-badge type-income' : 'type-badge type-expense';
    }
    if (origCategoryBadge) origCategoryBadge.textContent = catVal;
    if (origPaymentBadge) origPaymentBadge.textContent = payVal;
    if (origNoteText) origNoteText.textContent = noteVal ? `"${noteVal}"` : '(ไม่มีรายละเอียด)';
    if (origDatetimeText) {
        if (tx.transaction_datetime) {
            const dt = new Date(tx.transaction_datetime);
            origDatetimeText.textContent = '📅 ' + dt.toLocaleDateString('th-TH', {
                day: '2-digit', month: 'short', year: 'numeric',
                hour: '2-digit', minute: '2-digit'
            });
        } else {
            origDatetimeText.textContent = '📅 ไม่ระบุวันเวลา';
        }
    }

    // 2. Pre-fill Form Controls with Original Data
    if (editTxId) editTxId.value = id;
    if (editModalItemName) {
        editModalItemName.textContent = `รหัสรายการ: #${id} ${noteVal ? `("${noteVal}")` : ''}`;
    }

    if (editTypeSelect) {
        editTypeSelect.value = isIncome ? 'income' : 'expense';
    }

    if (editAmountInput) {
        editAmountInput.value = amountVal > 0 ? amountVal : '';
    }

    if (editNoteInput) {
        editNoteInput.value = noteVal;
    }

    // Datetime input
    if (editDatetimeInput) {
        if (tx.transaction_datetime) {
            const dt = new Date(tx.transaction_datetime);
            const pad = (n) => String(n).padStart(2, '0');
            const localIso = `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
            editDatetimeInput.value = localIso;
        } else {
            editDatetimeInput.value = '';
        }
    }

    // Payment Method
    if (editPaymentMethodSelect) {
        let found = false;
        for (let i = 0; i < editPaymentMethodSelect.options.length; i++) {
            if (editPaymentMethodSelect.options[i].value === payVal) {
                editPaymentMethodSelect.selectedIndex = i;
                found = true;
                break;
            }
        }
        if (editCustomPaymentMethodInput) {
            if (!found && payVal) {
                editPaymentMethodSelect.value = '__custom__';
                editCustomPaymentMethodInput.style.display = 'block';
                editCustomPaymentMethodInput.value = payVal;
            } else {
                editCustomPaymentMethodInput.style.display = 'none';
                editCustomPaymentMethodInput.value = '';
            }
        }
    }

    // Category
    if (editCategorySelect) {
        const oldDynamic = editCategorySelect.querySelector('option[data-dynamic="true"]');
        if (oldDynamic) oldDynamic.remove();

        let matched = false;
        for (let i = 0; i < editCategorySelect.options.length; i++) {
            if (editCategorySelect.options[i].value === catVal) {
                editCategorySelect.selectedIndex = i;
                matched = true;
                break;
            }
        }

        if (!matched && catVal) {
            const opt = document.createElement('option');
            opt.value = catVal;
            opt.textContent = `📌 ${catVal}`;
            opt.setAttribute('data-dynamic', 'true');
            editCategorySelect.insertBefore(opt, editCategorySelect.firstChild);
            editCategorySelect.value = catVal;
        }

        if (editCustomCatInput) {
            editCustomCatInput.style.display = 'none';
            editCustomCatInput.value = '';
        }
    }

    // Slip Reset & Display
    if (editSlipFileInput) editSlipFileInput.value = '';
    selectedEditSlipFile = null;

    if (tx.slip_url) {
        if (editExistingSlipUrl) editExistingSlipUrl.value = tx.slip_url;
        if (editSlipPreviewContainer) editSlipPreviewContainer.style.display = 'flex';
        if (editSlipPreviewImg) {
            editSlipPreviewImg.src = tx.slip_url;
            editSlipPreviewImg.onclick = () => openSlipModal(tx.slip_url, noteVal, tx.amount, tx.slip_ref || '');
        }
        if (editSlipFileName) editSlipFileName.textContent = tx.bank_name ? `สลิป (${tx.bank_name})` : 'สลิปโอนเงิน / ใบเสร็จ';
        if (editSlipFileHint) editSlipFileHint.textContent = 'คลิกที่รูปเพื่อดูขนาดเต็ม';
        if (editSlipStatusText) {
            editSlipStatusText.textContent = 'มีสลิปแนบอยู่แล้ว';
            editSlipStatusText.style.color = '#10B981';
        }
        if (btnChooseEditSlipLabel) btnChooseEditSlipLabel.textContent = '🔄 เปลี่ยนรูปสลิปใหม่';
    } else {
        if (editExistingSlipUrl) editExistingSlipUrl.value = '';
        if (editSlipPreviewContainer) editSlipPreviewContainer.style.display = 'none';
        if (editSlipPreviewImg) {
            editSlipPreviewImg.src = '';
            editSlipPreviewImg.onclick = null;
        }
        if (editSlipStatusText) {
            editSlipStatusText.textContent = 'ไม่มีสลิป';
            editSlipStatusText.style.color = '#64748B';
        }
        if (btnChooseEditSlipLabel) btnChooseEditSlipLabel.textContent = '📷 อัปโหลดรูปสลิป / ใบเสร็จ';
    }
}

window.openEditCatModal = async function (id, rawCat, rawNote) {
    const txIdNum = Number(id);
    window.transactionMap = window.transactionMap || {};
    let tx = window.transactionMap[id] ||
        window.transactionMap[txIdNum] ||
        (Array.isArray(rawTransactions) ? rawTransactions.find(t => t.id === txIdNum || String(t.id) === String(id)) : null);

    let decodedCat = rawCat || '';
    let decodedNote = rawNote || '';
    try { if (typeof decodedCat === 'string' && decodedCat.includes('%')) decodedCat = decodeURIComponent(decodedCat); } catch (_) { }
    try { if (typeof decodedNote === 'string' && decodedNote.includes('%')) decodedNote = decodeURIComponent(decodedNote); } catch (_) { }

    if (tx) {
        populateEditModal(tx);
    } else {
        // Fallback placeholder while fetching
        populateEditModal({
            id: txIdNum,
            category: decodedCat || 'อื่นๆ',
            note: decodedNote,
            type: 'expense',
            amount: 0,
            payment_method: 'โอนเงิน'
        });
    }

    editCatModal.classList.add('show');

    // Fetch fresh details from API to ensure 100% complete and up-to-date data
    try {
        const res = await fetch(`/api/transactions/${id}`);
        if (res.ok) {
            const data = await res.json();
            if (data && data.transaction) {
                window.transactionMap[id] = data.transaction;
                window.transactionMap[txIdNum] = data.transaction;
                if (editTxId && editTxId.value === String(id)) {
                    populateEditModal(data.transaction);
                }
            }
        }
    } catch (_) { }
};

if (btnChooseEditSlip && editSlipFileInput) {
    btnChooseEditSlip.onclick = () => editSlipFileInput.click();
}

if (editSlipFileInput) {
    editSlipFileInput.onchange = (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        selectedEditSlipFile = file;

        const reader = new FileReader();
        reader.onload = (ev) => {
            if (editSlipPreviewContainer) editSlipPreviewContainer.style.display = 'flex';
            if (editSlipPreviewImg) {
                editSlipPreviewImg.src = ev.target.result;
                editSlipPreviewImg.onclick = () => {
                    openSlipModal(ev.target.result, 'รูปสลิปที่เลือกใหม่', editAmountInput ? editAmountInput.value : 0, '');
                };
            }
            if (editSlipFileName) editSlipFileName.textContent = file.name;
            if (editSlipFileHint) editSlipFileHint.textContent = `${(file.size / 1024).toFixed(1)} KB (พร้อมอัปโหลด)`;
            if (editSlipStatusText) {
                editSlipStatusText.textContent = 'เลือกรูปใหม่แล้ว';
                editSlipStatusText.style.color = '#38BDF8';
            }
            if (btnChooseEditSlipLabel) btnChooseEditSlipLabel.textContent = '🔄 เลือกรูปอื่น';
        };
        reader.readAsDataURL(file);
    };
}

if (btnRemoveEditSlip) {
    btnRemoveEditSlip.onclick = () => {
        selectedEditSlipFile = null;
        if (editSlipFileInput) editSlipFileInput.value = '';
        if (editExistingSlipUrl) editExistingSlipUrl.value = '';
        if (editSlipPreviewContainer) editSlipPreviewContainer.style.display = 'none';
        if (editSlipPreviewImg) {
            editSlipPreviewImg.src = '';
            editSlipPreviewImg.onclick = null;
        }
        if (editSlipStatusText) {
            editSlipStatusText.textContent = 'ไม่มีสลิป (จะลบสลิปออก)';
            editSlipStatusText.style.color = '#F87171';
        }
        if (btnChooseEditSlipLabel) btnChooseEditSlipLabel.textContent = '📷 อัปโหลดรูปสลิป / ใบเสร็จ';
    };
}

if (editPaymentMethodSelect && editCustomPaymentMethodInput) {
    editPaymentMethodSelect.addEventListener('change', () => {
        if (editPaymentMethodSelect.value === '__custom__') {
            editCustomPaymentMethodInput.style.display = 'block';
            editCustomPaymentMethodInput.focus();
        } else {
            editCustomPaymentMethodInput.style.display = 'none';
            editCustomPaymentMethodInput.value = '';
        }
    });
}

if (editCategorySelect && editCustomCatInput) {
    editCategorySelect.addEventListener('change', () => {
        if (editCategorySelect.value === '__custom__') {
            editCustomCatInput.style.display = 'block';
            editCustomCatInput.focus();
        } else {
            editCustomCatInput.style.display = 'none';
            editCustomCatInput.value = '';
        }
    });
}

if (btnCloseEditCatModal) btnCloseEditCatModal.onclick = () => editCatModal.classList.remove('show');
if (btnCancelEditCat) btnCancelEditCat.onclick = () => editCatModal.classList.remove('show');
if (editCatModal) editCatModal.onclick = (e) => { if (e.target === editCatModal) editCatModal.classList.remove('show'); };

if (btnSaveEditCat) {
    btnSaveEditCat.onclick = async () => {
        const id = editTxId.value;
        if (!id) return;

        // Category validation
        let newCat = editCategorySelect ? editCategorySelect.value : '';
        if (newCat === '__custom__') {
            newCat = editCustomCatInput ? editCustomCatInput.value.trim() : '';
            if (!newCat) {
                showToast('⚠️ กรุณาระบุชื่อหมวดหมู่');
                if (editCustomCatInput) editCustomCatInput.focus();
                return;
            }
        }

        // Amount validation
        const newAmt = editAmountInput && editAmountInput.value !== '' ? parseFloat(editAmountInput.value) : null;
        if (newAmt !== null && (isNaN(newAmt) || newAmt < 0)) {
            showToast('⚠️ กรุณาระบุจำนวนเงินที่ถูกต้อง');
            if (editAmountInput) editAmountInput.focus();
            return;
        }

        // Type
        const newType = editTypeSelect ? editTypeSelect.value : 'expense';

        // Payment Method
        let newPay = editPaymentMethodSelect ? editPaymentMethodSelect.value : '';
        if (newPay === '__custom__') {
            newPay = editCustomPaymentMethodInput ? editCustomPaymentMethodInput.value.trim() : '';
        }

        // Datetime (preserve local timezone offset so edits never shift by -7h)
        let newDatetimeIso = null;
        if (editDatetimeInput && editDatetimeInput.value) {
            newDatetimeIso = toLocalIsoWithOffset(editDatetimeInput.value);
        }

        // Note
        const newNote = editNoteInput ? editNoteInput.value.trim() : '';

        // Slip URL logic
        const existingSlip = editExistingSlipUrl ? editExistingSlipUrl.value.trim() : '';

        try {
            btnSaveEditCat.disabled = true;
            btnSaveEditCat.textContent = 'กำลังบันทึก...';

            const payload = {
                category: newCat,
                note: newNote,
                amount: newAmt,
                type: newType,
                payment_method: newPay,
                transaction_datetime: newDatetimeIso,
                slip_url: existingSlip || null
            };

            const res = await fetch(`/api/transactions/${id}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            if (!res.ok) {
                const errData = await res.json().catch(() => ({}));
                showToast(`⚠️ ${errData.detail || 'ไม่สามารถแก้ไขได้'}`);
                return;
            }

            // If user selected a new slip file to upload
            if (selectedEditSlipFile) {
                btnSaveEditCat.textContent = 'กำลังอัปโหลดรูปสลิป...';
                const formData = new FormData();
                formData.append('file', selectedEditSlipFile);
                const slipRes = await fetch(`/api/transactions/${id}/slip`, {
                    method: 'POST',
                    body: formData
                });
                if (!slipRes.ok) {
                    showToast('⚠️ บันทึกข้อมูลสำเร็จ แต่ไม่สามารถอัปโหลดรูปสลิปได้');
                }
            }

            editCatModal.classList.remove('show');
            showToast('✅ แก้ไขรายการเรียบร้อยแล้ว');
            clearAllDashboardCache();
            loadDashboardData(true);
        } catch (err) {
            console.error('Save error:', err);
            showToast('⚠️ เกิดข้อผิดพลาดในการบันทึกข้อมูล');
        } finally {
            btnSaveEditCat.disabled = false;
            btnSaveEditCat.textContent = 'บันทึกการเปลี่ยนแปลง';
        }
    };
}

// Delete Transaction
window.confirmDeleteTx = async function (id) {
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
        const createPayMethod = document.getElementById('createPaymentMethod');
        const payMethod = createPayMethod ? createPayMethod.value : 'โอนเงิน';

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
                    payment_method: payMethod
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

// ========================================================
// Transfer Between Wallets Modal Logic (ถอนเงินสด / ฝากเงินสด)
// ========================================================
const transferModal = document.getElementById('transferModal');
const btnOpenTransferModal = document.getElementById('btnOpenTransferModal');
const btnCloseTransferModal = document.getElementById('btnCloseTransferModal');
const btnCancelTransferModal = document.getElementById('btnCancelTransferModal');
const btnSubmitTransfer = document.getElementById('btnSubmitTransfer');
const btnTransferWithdraw = document.getElementById('btnTransferWithdraw');
const btnTransferDeposit = document.getElementById('btnTransferDeposit');
const transferAmount = document.getElementById('transferAmount');
const transferNote = document.getElementById('transferNote');

let transferMode = 'withdraw'; // 'withdraw' (bank -> cash) or 'deposit' (cash -> bank)

if (btnTransferWithdraw && btnTransferDeposit) {
    btnTransferWithdraw.onclick = () => {
        transferMode = 'withdraw';
        btnTransferWithdraw.classList.add('active');
        btnTransferDeposit.classList.remove('active');
        if (transferNote && !transferNote.value) {
            transferNote.placeholder = 'เช่น ถอนเงินสดใช้จ่ายประจำสัปดาห์';
        }
    };
    btnTransferDeposit.onclick = () => {
        transferMode = 'deposit';
        btnTransferDeposit.classList.add('active');
        btnTransferWithdraw.classList.remove('active');
        if (transferNote && !transferNote.value) {
            transferNote.placeholder = 'เช่น ฝากเงินสดส่วนเกินเข้าบัญชี';
        }
    };
}

if (btnOpenTransferModal) {
    btnOpenTransferModal.onclick = () => {
        if (transferAmount) transferAmount.value = '';
        if (transferNote) transferNote.value = '';
        if (transferModal) transferModal.classList.add('show');
    };
}

if (btnCloseTransferModal) btnCloseTransferModal.onclick = () => transferModal.classList.remove('show');
if (btnCancelTransferModal) btnCancelTransferModal.onclick = () => transferModal.classList.remove('show');

if (btnSubmitTransfer) {
    btnSubmitTransfer.onclick = async () => {
        const amt = parseFloat(transferAmount.value);
        if (!amt || amt <= 0) {
            alert('กรุณากรอกจำนวนเงินให้ถูกต้อง');
            return;
        }
        const fromW = transferMode === 'withdraw' ? 'bank' : 'cash';
        const toW = transferMode === 'withdraw' ? 'cash' : 'bank';
        const defaultNote = transferMode === 'withdraw' ? 'ถอนเงินสดเข้ากระเป๋า' : 'ฝากเงินสดเข้าบัญชี';
        const note = (transferNote.value || '').trim() || defaultNote;

        try {
            btnSubmitTransfer.disabled = true;
            btnSubmitTransfer.textContent = 'กำลังโอนย้าย...';
            const res = await fetch('/api/wallets/transfer', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    amount: amt,
                    from_wallet: fromW,
                    to_wallet: toW,
                    note: note
                })
            });
            if (res.ok) {
                if (transferModal) transferModal.classList.remove('show');
                const actionLabel = transferMode === 'withdraw' ? 'ถอนเงินสดเข้ากระเป๋า' : 'ฝากเงินสดเข้าบัญชี';
                showToast(`🔄 ${actionLabel} ฿${amt.toLocaleString()} สำเร็จเรียบร้อย`);
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                const err = await res.json();
                showToast('⚠️ ' + (err.detail || 'ไม่สามารถทำรายการได้'));
            }
        } catch (e) {
            showToast('⚠️ เกิดข้อผิดพลาดในการเชื่อมต่อ');
        } finally {
            btnSubmitTransfer.disabled = false;
            btnSubmitTransfer.textContent = 'ยืนยันการโอนย้าย';
        }
    };
}

// ========================================================
// Batch Slip & Receipt OCR Modal Logic (Web Batch OCR)
// ========================================================
const batchUploadModal = document.getElementById('batchUploadModal');
const btnBatchUploadSlips = document.getElementById('btnBatchUploadSlips');
const btnCloseBatchUploadModal = document.getElementById('btnCloseBatchUploadModal');
const btnCancelBatchUpload = document.getElementById('btnCancelBatchUpload');
const batchDropzone = document.getElementById('batchDropzone');
const batchFileInput = document.getElementById('batchFileInput');
const batchFilesSection = document.getElementById('batchFilesSection');
const batchSelectedCountText = document.getElementById('batchSelectedCountText');
const btnClearBatchFiles = document.getElementById('btnClearBatchFiles');
const batchFileQueueList = document.getElementById('batchFileQueueList');
const batchProgressWrap = document.getElementById('batchProgressWrap');
const batchProgressBar = document.getElementById('batchProgressBar');
const batchProgressPercent = document.getElementById('batchProgressPercent');
const batchProgressText = document.getElementById('batchProgressText');
const batchResultCard = document.getElementById('batchResultCard');
const btnStartBatchScan = document.getElementById('btnStartBatchScan');
const btnStartBatchScanText = document.getElementById('btnStartBatchScanText');

let selectedBatchFiles = [];

function formatFileSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1048576).toFixed(1) + ' MB';
}

function renderBatchFileList() {
    if (!batchFileQueueList) return;
    batchFileQueueList.innerHTML = '';

    if (selectedBatchFiles.length === 0) {
        if (batchFilesSection) batchFilesSection.style.display = 'none';
        if (btnStartBatchScan) {
            btnStartBatchScan.disabled = true;
            if (btnStartBatchScanText) btnStartBatchScanText.textContent = 'เริ่มสแกนและบันทึก (0 รูป)';
        }
        return;
    }

    if (batchFilesSection) batchFilesSection.style.display = 'block';
    if (batchSelectedCountText) {
        batchSelectedCountText.textContent = `ไฟล์ที่เลือก (${selectedBatchFiles.length} รายการ)`;
    }
    if (btnStartBatchScan) {
        btnStartBatchScan.disabled = false;
        if (btnStartBatchScanText) {
            btnStartBatchScanText.textContent = `เริ่มสแกนและบันทึก (${selectedBatchFiles.length} รูป)`;
        }
    }

    selectedBatchFiles.forEach((f, idx) => {
        const item = document.createElement('div');
        item.className = 'batch-file-item';
        item.id = `batchItem_${idx}`;

        item.innerHTML = `
            <div class="batch-file-info">
                <span style="font-size: 1.1rem;">🧾</span>
                <div>
                    <div class="batch-file-name" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</div>
                    <div class="batch-file-size">${formatFileSize(f.size)}</div>
                </div>
            </div>
            <div style="display: flex; align-items: center; gap: 8px;">
                <span class="batch-file-status pending" id="batchStatus_${idx}">⏳ รอสแกน</span>
                <button type="button" class="btn-remove-item" data-idx="${idx}" style="background:none; border:none; color: #94A3B8; cursor: pointer; padding: 2px 6px; font-size: 1rem;" title="ลบไฟล์นี้">&times;</button>
            </div>
        `;
        batchFileQueueList.appendChild(item);
    });

    // Hook remove buttons
    batchFileQueueList.querySelectorAll('.btn-remove-item').forEach(btn => {
        btn.onclick = (e) => {
            const idx = parseInt(e.currentTarget.getAttribute('data-idx'));
            selectedBatchFiles.splice(idx, 1);
            renderBatchFileList();
        };
    });
}

function addBatchFiles(files) {
    if (!files || files.length === 0) return;
    const allowed = ['image/jpeg', 'image/png', 'image/webp', 'image/jpg'];

    for (let i = 0; i < files.length; i++) {
        const file = files[i];
        if (selectedBatchFiles.length >= 20) {
            showToast('⚠️ สามารถเลือกได้สูงสุดไม่เกิน 20 รูปต่อครั้งครับ');
            break;
        }
        if (file.type && !allowed.includes(file.type.toLowerCase()) && !file.name.match(/\.(jpg|jpeg|png|webp)$/i)) {
            showToast(`⚠️ ไฟล์ ${file.name} ไม่ใช่ไฟล์รูปภาพที่รองรับ`);
            continue;
        }
        if (file.size > 10 * 1024 * 1024) {
            showToast(`⚠️ ไฟล์ ${file.name} มีขนาดใหญ่เกิน 10MB`);
            continue;
        }
        selectedBatchFiles.push(file);
    }
    renderBatchFileList();
}

if (btnBatchUploadSlips) {
    btnBatchUploadSlips.onclick = () => {
        selectedBatchFiles = [];
        renderBatchFileList();
        if (batchResultCard) batchResultCard.style.display = 'none';
        if (batchProgressWrap) batchProgressWrap.style.display = 'none';
        batchUploadModal.classList.add('show');
    };
}

if (btnCloseBatchUploadModal) btnCloseBatchUploadModal.onclick = () => batchUploadModal.classList.remove('show');
if (btnCancelBatchUpload) btnCancelBatchUpload.onclick = () => batchUploadModal.classList.remove('show');

if (btnClearBatchFiles) {
    btnClearBatchFiles.onclick = () => {
        selectedBatchFiles = [];
        renderBatchFileList();
        if (batchFileInput) batchFileInput.value = '';
        if (batchResultCard) batchResultCard.style.display = 'none';
        if (batchProgressWrap) batchProgressWrap.style.display = 'none';
    };
}

// Drag & Drop listeners
if (batchDropzone) {
    batchDropzone.onclick = () => {
        if (batchFileInput) batchFileInput.click();
    };

    batchDropzone.ondragover = (e) => {
        e.preventDefault();
        batchDropzone.classList.add('dragover');
    };

    batchDropzone.ondragleave = (e) => {
        e.preventDefault();
        batchDropzone.classList.remove('dragover');
    };

    batchDropzone.ondrop = (e) => {
        e.preventDefault();
        batchDropzone.classList.remove('dragover');
        if (e.dataTransfer && e.dataTransfer.files) {
            addBatchFiles(e.dataTransfer.files);
        }
    };
}

if (batchFileInput) {
    batchFileInput.onchange = (e) => {
        if (e.target.files) {
            addBatchFiles(e.target.files);
        }
        e.target.value = '';
    };
}

// Start Batch Scan Action
if (btnStartBatchScan) {
    btnStartBatchScan.onclick = async () => {
        if (selectedBatchFiles.length === 0) return;

        btnStartBatchScan.disabled = true;
        if (btnCancelBatchUpload) btnCancelBatchUpload.disabled = true;
        if (btnCloseBatchUploadModal) btnCloseBatchUploadModal.disabled = true;
        if (btnClearBatchFiles) btnClearBatchFiles.style.display = 'none';

        // Update all items to scanning
        selectedBatchFiles.forEach((_, idx) => {
            const st = document.getElementById(`batchStatus_${idx}`);
            if (st) {
                st.className = 'batch-file-status scanning';
                st.innerHTML = '🔄 กำลังสแกน...';
            }
        });

        if (batchProgressWrap) {
            batchProgressWrap.style.display = 'block';
            if (batchProgressBar) batchProgressBar.style.width = '30%';
            if (batchProgressPercent) batchProgressPercent.textContent = '30%';
            if (batchProgressText) batchProgressText.textContent = `กำลังวิเคราะห์รูปภาพ ${selectedBatchFiles.length} รูปด้วย Gemini AI...`;
        }

        try {
            const formData = new FormData();
            selectedBatchFiles.forEach(f => {
                formData.append('files', f);
            });

            const res = await fetch('/api/transactions/upload-slips', {
                method: 'POST',
                body: formData
            });

            if (batchProgressBar) batchProgressBar.style.width = '85%';
            if (batchProgressPercent) batchProgressPercent.textContent = '85%';

            const data = await res.json();

            if (res.ok && data.success) {
                if (batchProgressBar) batchProgressBar.style.width = '100%';
                if (batchProgressPercent) batchProgressPercent.textContent = '100%';
                if (batchProgressText) batchProgressText.textContent = 'ประมวลผลเสร็จสมบูรณ์!';

                // Update status of each item
                if (data.results && Array.isArray(data.results)) {
                    data.results.forEach((r, idx) => {
                        const st = document.getElementById(`batchStatus_${idx}`);
                        if (!st) return;
                        if (r.status === 'success') {
                            st.className = 'batch-file-status success';
                            st.innerHTML = `✅ ฿${(r.amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
                        } else if (r.status === 'duplicate') {
                            st.className = 'batch-file-status duplicate';
                            st.innerHTML = '⚠️ สลิปซ้ำ';
                        } else if (r.status === 'invalid') {
                            st.className = 'batch-file-status invalid';
                            st.innerHTML = '❌ ไม่ใช่สลิป';
                        } else {
                            st.className = 'batch-file-status error';
                            st.innerHTML = '❌ ล้มเหลว';
                        }
                    });
                }

                // Render Summary Card
                if (batchResultCard) {
                    batchResultCard.style.display = 'block';
                    batchResultCard.innerHTML = `
                        <div style="font-weight: 700; color: #34D399; margin-bottom: 6px; font-size: 0.95rem;">
                            🎉 ประมวลผลเสร็จสิ้น ${data.total_uploaded} รายการ
                        </div>
                        <div style="display: flex; gap: 16px; font-size: 0.82rem; color: #E2E8F0; flex-wrap: wrap;">
                            <div>✅ บันทึกสำเร็จ: <strong>${data.saved_count}</strong> ใบ</div>
                            <div>💰 ยอดรวม: <strong style="color: #F87171;">฿${(data.total_amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2 })}</strong></div>
                            ${data.duplicate_count > 0 ? `<div style="color: #FBBF24;">⚠️ สลิปซ้ำ: <strong>${data.duplicate_count}</strong> ใบ</div>` : ''}
                            ${data.invalid_count > 0 ? `<div style="color: #FB7185;">📷 ไม่ใช่สลิป: <strong>${data.invalid_count}</strong> ใบ</div>` : ''}
                        </div>
                    `;
                }

                showToast(`สแกนสลิปสำเร็จ ${data.saved_count} รายการ ยอดรวม ฿${(data.total_amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2 })}`);
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast(`⚠️ ${data.detail || 'เกิดข้อผิดพลาดในการสแกนสลิป'}`);
            }
        } catch (err) {
            console.error('Error during batch OCR upload:', err);
            showToast('⚠️ ไม่สามารถเชื่อมต่อกับเซิร์ฟเวอร์ได้');
        } finally {
            if (btnCancelBatchUpload) {
                btnCancelBatchUpload.disabled = false;
                btnCancelBatchUpload.textContent = 'เสร็จสิ้น (ปิด)';
            }
            if (btnCloseBatchUploadModal) btnCloseBatchUploadModal.disabled = false;
            btnStartBatchScan.disabled = true;
            if (btnStartBatchScanText) btnStartBatchScanText.textContent = 'สแกนเรียบร้อย';
        }
    };
}

// ========================================================
// CSV Export Action
// ========================================================
const btnExportCSV = document.getElementById('btnExportCSV');
if (btnExportCSV) {
    btnExportCSV.addEventListener('click', () => {
        const params = new URLSearchParams();
        if (state.startDate) params.append('start_date', state.startDate);
        if (state.endDate) params.append('end_date', state.endDate);
        if (state.type) params.append('type', state.type);
        if (state.search) params.append('search', state.search);
        showToast('📥 กำลังดาวน์โหลดไฟล์ CSV สำหรับ Excel...');
        window.location.href = `/api/export-csv?${params.toString()}`;
    });
}


// ========================================================
// Trend Chart Multi-View Controls
// ========================================================
const btnTrendBarView = document.getElementById('btnTrendBarView');
const btnTrendLineView = document.getElementById('btnTrendLineView');
const btnTrendBalanceView = document.getElementById('btnTrendBalanceView');

function setTrendView(view) {
    currentTrendView = view;
    if (btnTrendBarView) btnTrendBarView.classList.toggle('active', view === 'bar');
    if (btnTrendLineView) btnTrendLineView.classList.toggle('active', view === 'line');
    if (btnTrendBalanceView) btnTrendBalanceView.classList.toggle('active', view === 'balance');
    renderTrendChart();
}

if (btnTrendBarView) btnTrendBarView.onclick = () => setTrendView('bar');
if (btnTrendLineView) btnTrendLineView.onclick = () => setTrendView('line');
if (btnTrendBalanceView) btnTrendBalanceView.onclick = () => setTrendView('balance');

// ========================================================
// Budget Tabs & Modal Logic (Monthly & Weekly)
// ========================================================
const tabMonthlyBudget = document.getElementById('tabMonthlyBudget');
const tabWeeklyBudget = document.getElementById('tabWeeklyBudget');
const budgetModal = document.getElementById('budgetModal');
const btnEditBudget = document.getElementById('btnEditBudget');
const btnCloseBudgetModal = document.getElementById('btnCloseBudgetModal');
const btnCancelBudgetModal = document.getElementById('btnCancelBudgetModal');
const btnSaveBudgetModal = document.getElementById('btnSaveBudgetModal');
const budgetLimitInput = document.getElementById('budgetLimitInput');
const weeklyBudgetLimitInput = document.getElementById('weeklyBudgetLimitInput');
const btnAutoCalcWeeklyBudget = document.getElementById('btnAutoCalcWeeklyBudget');

if (tabMonthlyBudget) {
    tabMonthlyBudget.onclick = () => {
        currentBudgetView = 'monthly';
        updateBudgetDisplay();
    };
}
if (tabWeeklyBudget) {
    tabWeeklyBudget.onclick = () => {
        currentBudgetView = 'weekly';
        updateBudgetDisplay();
    };
}

if (btnAutoCalcWeeklyBudget) {
    btnAutoCalcWeeklyBudget.onclick = () => {
        const m = parseFloat(budgetLimitInput.value) || currentBudgetAmount || 30000;
        if (weeklyBudgetLimitInput) {
            weeklyBudgetLimitInput.value = Math.round(m / 4);
        }
    };
}

if (btnEditBudget) {
    btnEditBudget.onclick = () => {
        if (budgetLimitInput) {
            budgetLimitInput.value = (currentMonthlyBudget && currentMonthlyBudget.budget_amount) || currentBudgetAmount || 30000;
        }
        if (weeklyBudgetLimitInput) {
            weeklyBudgetLimitInput.value = (currentWeeklyBudget && currentWeeklyBudget.weekly_budget_amount) || currentWeeklyBudgetAmount || Math.round((currentBudgetAmount || 30000) / 4);
        }
        budgetModal.classList.add('show');
    };
}
if (btnCloseBudgetModal) btnCloseBudgetModal.onclick = () => budgetModal.classList.remove('show');
if (btnCancelBudgetModal) btnCancelBudgetModal.onclick = () => budgetModal.classList.remove('show');

if (btnSaveBudgetModal) {
    btnSaveBudgetModal.onclick = async () => {
        const monthlyVal = parseFloat(budgetLimitInput.value);
        const weeklyVal = weeklyBudgetLimitInput ? parseFloat(weeklyBudgetLimitInput.value) : null;
        if (!monthlyVal || monthlyVal <= 0) {
            alert('กรุณากรอกงบประมาณประจำเดือนให้ถูกต้อง');
            return;
        }
        try {
            btnSaveBudgetModal.disabled = true;
            btnSaveBudgetModal.textContent = 'กำลังบันทึก...';
            const payload = { monthly_limit: monthlyVal };
            if (weeklyVal && weeklyVal > 0) {
                payload.weekly_limit = weeklyVal;
            }
            const res = await fetch('/api/budgets', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            if (res.ok) {
                budgetModal.classList.remove('show');
                showToast('✅ บันทึกงบประมาณประจำเดือนและรายสัปดาห์เรียบร้อยแล้ว');
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast('⚠️ ไม่สามารถบันทึกงบประมาณได้');
            }
        } catch (e) {
            showToast('⚠️ เกิดข้อผิดพลาด');
        } finally {
            btnSaveBudgetModal.disabled = false;
            btnSaveBudgetModal.textContent = 'บันทึกงบประมาณ';
        }
    };
}

// ========================================================
// Savings Goals Modal Logic
// ========================================================
const savingsModal = document.getElementById('savingsModal');
const btnAddSavingsGoal = document.getElementById('btnAddSavingsGoal');
const btnCloseSavingsModal = document.getElementById('btnCloseSavingsModal');
const btnCancelSavingsModal = document.getElementById('btnCancelSavingsModal');
const btnSaveSavingsModal = document.getElementById('btnSaveSavingsModal');
const savingsNameInput = document.getElementById('savingsNameInput');
const savingsTargetInput = document.getElementById('savingsTargetInput');
const savingsInitialInput = document.getElementById('savingsInitialInput');

if (btnAddSavingsGoal) {
    btnAddSavingsGoal.onclick = () => {
        savingsNameInput.value = '';
        savingsTargetInput.value = '';
        savingsInitialInput.value = '';
        savingsModal.classList.add('show');
    };
}
if (btnCloseSavingsModal) btnCloseSavingsModal.onclick = () => savingsModal.classList.remove('show');
if (btnCancelSavingsModal) btnCancelSavingsModal.onclick = () => savingsModal.classList.remove('show');

if (btnSaveSavingsModal) {
    btnSaveSavingsModal.onclick = async () => {
        const name = savingsNameInput.value.trim();
        const target = parseFloat(savingsTargetInput.value);
        const initAmt = parseFloat(savingsInitialInput.value) || 0;
        if (!name || !target || target <= 0) {
            alert('กรุณากรอกชื่อและยอดเงินเป้าหมายให้ถูกต้อง');
            return;
        }
        try {
            btnSaveSavingsModal.disabled = true;
            btnSaveSavingsModal.textContent = 'กำลังสร้าง...';
            const res = await fetch('/api/savings-goals', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: name, target_amount: target, current_amount: initAmt })
            });
            if (res.ok) {
                savingsModal.classList.remove('show');
                showToast(`🎯 สร้างเป้าหมาย "${name}" สำเร็จแล้ว!`);
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast('⚠️ ไม่สามารถสร้างเป้าหมายได้');
            }
        } catch (e) {
            showToast('⚠️ เกิดข้อผิดพลาด');
        } finally {
            btnSaveSavingsModal.disabled = false;
            btnSaveSavingsModal.textContent = 'สร้างเป้าหมาย';
        }
    };
}

// Deposit Modal Logic
const depositModal = document.getElementById('depositModal');
const btnCloseDepositModal = document.getElementById('btnCloseDepositModal');
const btnCancelDepositModal = document.getElementById('btnCancelDepositModal');
const btnSaveDepositModal = document.getElementById('btnSaveDepositModal');
const depositGoalName = document.getElementById('depositGoalName');
const depositGoalLabel = document.getElementById('depositGoalLabel');
const depositAmountInput = document.getElementById('depositAmountInput');

window.openDepositModal = function (name, current, target) {
    depositGoalName.value = name;
    depositGoalLabel.textContent = `เป้าหมาย: "${name}" (ปัจจุบัน ${formatCurrency(current)} / ${formatCurrency(target)})`;
    depositAmountInput.value = '';
    depositModal.classList.add('show');
};

if (btnCloseDepositModal) btnCloseDepositModal.onclick = () => depositModal.classList.remove('show');
if (btnCancelDepositModal) btnCancelDepositModal.onclick = () => depositModal.classList.remove('show');

if (btnSaveDepositModal) {
    btnSaveDepositModal.onclick = async () => {
        const name = depositGoalName.value;
        const amt = parseFloat(depositAmountInput.value);
        if (!amt || amt <= 0) {
            alert('กรุณากรอกจำนวนเงินให้ถูกต้อง');
            return;
        }
        try {
            btnSaveDepositModal.disabled = true;
            btnSaveDepositModal.textContent = 'กำลังฝาก...';
            const res = await fetch('/api/savings-goals/deposit', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ goal_name: name, amount: amt })
            });
            if (res.ok) {
                depositModal.classList.remove('show');
                showToast(`💰 ฝากเงินเข้าเป้าหมาย ${name} +${formatCurrency(amt)} สำเร็จ!`);
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast('⚠️ ไม่สามารถฝากเงินได้');
            }
        } catch (e) {
            showToast('⚠️ เกิดข้อผิดพลาด');
        } finally {
            btnSaveDepositModal.disabled = false;
            btnSaveDepositModal.textContent = 'บันทึกเงินออม';
        }
    };
}

// ========================================================
// Recurring Bills Modal Logic
// ========================================================
const billModal = document.getElementById('billModal');
const btnAddRecurringBill = document.getElementById('btnAddRecurringBill');
const btnCloseBillModal = document.getElementById('btnCloseBillModal');
const btnCancelBillModal = document.getElementById('btnCancelBillModal');
const btnSaveBillModal = document.getElementById('btnSaveBillModal');
const billNameInput = document.getElementById('billNameInput');
const billAmountInput = document.getElementById('billAmountInput');
const billDueDayInput = document.getElementById('billDueDayInput');

if (btnAddRecurringBill) {
    btnAddRecurringBill.onclick = () => {
        billNameInput.value = '';
        billAmountInput.value = '';
        billDueDayInput.value = '1';
        billModal.classList.add('show');
    };
}
if (btnCloseBillModal) btnCloseBillModal.onclick = () => billModal.classList.remove('show');
if (btnCancelBillModal) btnCancelBillModal.onclick = () => billModal.classList.remove('show');

if (btnSaveBillModal) {
    btnSaveBillModal.onclick = async () => {
        const name = billNameInput.value.trim();
        const amt = parseFloat(billAmountInput.value);
        const day = parseInt(billDueDayInput.value) || 1;
        if (!name || !amt || amt <= 0) {
            alert('กรุณากรอกชื่อและจำนวนเงินให้ถูกต้อง');
            return;
        }
        try {
            btnSaveBillModal.disabled = true;
            btnSaveBillModal.textContent = 'กำลังบันทึก...';
            const res = await fetch('/api/recurring-bills', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: name, amount: amt, due_day: day })
            });
            if (res.ok) {
                billModal.classList.remove('show');
                showToast(`🔄 เพิ่มบิล "${name}" เรียบร้อยแล้ว`);
                clearAllDashboardCache();
                loadDashboardData(true);
            } else {
                showToast('⚠️ ไม่สามารถเพิ่มบิลได้');
            }
        } catch (e) {
            showToast('⚠️ เกิดข้อผิดพลาด');
        } finally {
            btnSaveBillModal.disabled = false;
            btnSaveBillModal.textContent = 'บันทึกบิลประจำ';
        }
    };
}

window.deleteRecurringBill = async function (billId) {
    if (!confirm('คุณต้องการลบรายการบิลประจำนี้ใช่หรือไม่?')) return;
    try {
        const res = await fetch(`/api/recurring-bills/${billId}`, { method: 'DELETE' });
        if (res.ok) {
            showToast('ลบบิลประจำเรียบร้อยแล้ว');
            clearAllDashboardCache();
            loadDashboardData(true);
        } else {
            showToast('⚠️ ไม่สามารถลบบิลได้');
        }
    } catch (e) {
        showToast('⚠️ เกิดข้อผิดพลาด');
    }
};

// ========================================================
// LINE Rich Menu Preview & Management Modal Logic
// ========================================================
const richMenuModal = document.getElementById('richMenuModal');
const btnSetupRichMenu = document.getElementById('btnSetupRichMenu');
const btnCloseRichMenuModal = document.getElementById('btnCloseRichMenuModal');
const btnSyncRichMenuConfirm = document.getElementById('btnSyncRichMenuConfirm');
const btnSyncRichMenuText = document.getElementById('btnSyncRichMenuText');
const richMenuImgPreview = document.getElementById('richMenuImgPreview');

if (btnSetupRichMenu) {
    btnSetupRichMenu.onclick = () => {
        if (richMenuImgPreview) {
            richMenuImgPreview.src = `/api/rich-menu-image?t=${Date.now()}`;
        }
        if (richMenuModal) richMenuModal.classList.add('show');
    };
}

if (btnCloseRichMenuModal) {
    btnCloseRichMenuModal.onclick = () => richMenuModal.classList.remove('show');
}

if (btnSyncRichMenuConfirm) {
    btnSyncRichMenuConfirm.onclick = async () => {
        try {
            btnSyncRichMenuConfirm.disabled = true;
            btnSyncRichMenuConfirm.setAttribute('aria-busy', 'true');
            if (btnSyncRichMenuText) btnSyncRichMenuText.textContent = 'กำลังเชื่อมต่อและติดตั้งไปยัง LINE Bot...';

            const res = await fetch('/api/setup-rich-menu', { method: 'POST' });
            const data = await res.json();

            if (res.ok && data.success) {
                showToast('✅ ติดตั้ง LINE Rich Menu เข้าสู่ LINE Bot สำเร็จเรียบร้อย!');
                if (btnSyncRichMenuText) btnSyncRichMenuText.textContent = 'ติดตั้งสำเร็จเรียบร้อย!';
                setTimeout(() => {
                    if (richMenuModal) richMenuModal.classList.remove('show');
                    if (btnSyncRichMenuText) btnSyncRichMenuText.textContent = 'อัปเดตและติดตั้งไปยัง LINE ทันที';
                    btnSyncRichMenuConfirm.disabled = false;
                    btnSyncRichMenuConfirm.removeAttribute('aria-busy');
                }, 1400);
            } else {
                showToast(`⚠️ เกิดข้อผิดพลาด: ${data.error || 'ไม่สามารถติดตั้งได้'}`);
                if (btnSyncRichMenuText) btnSyncRichMenuText.textContent = 'ลองใหม่อีกครั้ง';
                btnSyncRichMenuConfirm.disabled = false;
                btnSyncRichMenuConfirm.removeAttribute('aria-busy');
            }
        } catch (err) {
            console.error('Rich menu setup error:', err);
            showToast('⚠️ ไม่สามารถเชื่อมต่อกับเซิร์ฟเวอร์ได้');
            if (btnSyncRichMenuText) btnSyncRichMenuText.textContent = 'ลองใหม่อีกครั้ง';
            btnSyncRichMenuConfirm.disabled = false;
            btnSyncRichMenuConfirm.removeAttribute('aria-busy');
        }
    };
}

// ========================================================
// PC Login Modal & Event Listeners
// ========================================================
const pcLoginModal = document.getElementById('pcLoginModal');
const btnLoginHeader = document.getElementById('btnLoginHeader');
const btnCloseLoginModal = document.getElementById('btnCloseLoginModal');
const btnSubmitLoginPin = document.getElementById('btnSubmitLoginPin');
const loginPinInput = document.getElementById('loginPinInput');
const loginErrorMsg = document.getElementById('loginErrorMsg');

const btnToggleAdminLogin = document.getElementById('btnToggleAdminLogin');
const btnBackToPinLogin = document.getElementById('btnBackToPinLogin');
const pinLoginForm = document.getElementById('pinLoginForm');
const adminLoginForm = document.getElementById('adminLoginForm');
const adminPasscodeInput = document.getElementById('adminPasscodeInput');
const adminLoginErrorMsg = document.getElementById('adminLoginErrorMsg');
const btnSubmitAdminPasscode = document.getElementById('btnSubmitAdminPasscode');
const btnLogout = document.getElementById('btnLogout');

if (btnLoginHeader) {
    btnLoginHeader.onclick = () => {
        if (loginErrorMsg) loginErrorMsg.style.display = 'none';
        if (adminLoginErrorMsg) adminLoginErrorMsg.style.display = 'none';
        if (loginPinInput) loginPinInput.value = '';
        if (pcLoginModal) pcLoginModal.classList.add('show');
        if (loginPinInput) setTimeout(() => loginPinInput.focus(), 150);
    };
}

if (btnCloseLoginModal) {
    btnCloseLoginModal.onclick = () => {
        if (pcLoginModal) pcLoginModal.classList.remove('show');
    };
}

if (btnToggleAdminLogin) {
    btnToggleAdminLogin.onclick = () => {
        if (pinLoginForm) pinLoginForm.style.display = 'none';
        if (adminLoginForm) adminLoginForm.style.display = 'block';
        if (adminPasscodeInput) setTimeout(() => adminPasscodeInput.focus(), 150);
    };
}

if (btnBackToPinLogin) {
    btnBackToPinLogin.onclick = () => {
        if (adminLoginForm) adminLoginForm.style.display = 'none';
        if (pinLoginForm) pinLoginForm.style.display = 'block';
        if (loginPinInput) setTimeout(() => loginPinInput.focus(), 150);
    };
}

if (btnSubmitLoginPin && loginPinInput) {
    const handlePinLogin = async () => {
        const pin = loginPinInput.value.trim();
        if (!pin || pin.length !== 6 || !/^\d{6}$/.test(pin)) {
            if (loginErrorMsg) {
                loginErrorMsg.textContent = 'กรุณากรอกรหัส PIN เป็นตัวเลข 6 หลักให้ครบถ้วน';
                loginErrorMsg.style.display = 'block';
            }
            loginPinInput.focus();
            return;
        }

        try {
            btnSubmitLoginPin.disabled = true;
            btnSubmitLoginPin.innerHTML = '<span>กำลังตรวจสอบรหัส...</span>';
            if (loginErrorMsg) loginErrorMsg.style.display = 'none';

            const res = await fetch('/api/auth/verify-pin', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ pin: pin })
            });

            const data = await res.json();
            if (res.ok && data.success) {
                localStorage.setItem('mt_token', data.token);
                if (pcLoginModal) pcLoginModal.classList.remove('show');
                showToast(`🎉 ยินดีต้อนรับคุณ ${data.user?.display_name || ''}! เข้าสู่ระบบสำเร็จแล้ว`);
                await checkAuthStatus();
                clearAllDashboardCache();
                initRealtimeUpdates();
                loadDashboardData(true);
            } else {
                if (loginErrorMsg) {
                    loginErrorMsg.textContent = data.detail || 'รหัส PIN 6 หลักไม่ถูกต้อง หรือหมดอายุแล้ว (กรุณาพิมพ์ "รหัส pc" ใน LINE)';
                    loginErrorMsg.style.display = 'block';
                }
            }
        } catch (e) {
            if (loginErrorMsg) {
                loginErrorMsg.textContent = 'เกิดข้อผิดพลาดในการเชื่อมต่อเซิร์ฟเวอร์ กรุณาลองใหม่อีกครั้ง';
                loginErrorMsg.style.display = 'block';
            }
        } finally {
            btnSubmitLoginPin.disabled = false;
            btnSubmitLoginPin.innerHTML = '<span>ยืนยันเข้าสู่ระบบ</span>';
        }
    };

    btnSubmitLoginPin.onclick = handlePinLogin;
    loginPinInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            handlePinLogin();
        }
    });
}

if (btnSubmitAdminPasscode && adminPasscodeInput) {
    const handlePasscodeLogin = async () => {
        const passcode = adminPasscodeInput.value.trim();
        if (!passcode) {
            if (adminLoginErrorMsg) {
                adminLoginErrorMsg.textContent = 'กรุณากรอก Admin Master Passcode';
                adminLoginErrorMsg.style.display = 'block';
            }
            adminPasscodeInput.focus();
            return;
        }

        try {
            btnSubmitAdminPasscode.disabled = true;
            btnSubmitAdminPasscode.innerHTML = '<span>กำลังตรวจสอบ...</span>';
            if (adminLoginErrorMsg) adminLoginErrorMsg.style.display = 'none';

            const res = await fetch('/api/auth/verify-passcode', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ passcode: passcode })
            });

            const data = await res.json();
            if (res.ok && data.success) {
                if (data.token) {
                    localStorage.setItem('mt_token', data.token);
                } else {
                    localStorage.removeItem('mt_token');
                }
                if (pcLoginModal) pcLoginModal.classList.remove('show');
                showToast('👑 เข้าสู่ระบบในฐานะ Admin เรียบร้อยแล้ว');
                await checkAuthStatus();
                clearAllDashboardCache();
                initRealtimeUpdates();
                loadDashboardData(true);
                if (currentUser && (currentUser.role === 'admin' || currentUser.is_admin)) {
                    loadBotHealthData(false);
                }
            } else {
                if (adminLoginErrorMsg) {
                    adminLoginErrorMsg.textContent = data.detail || 'Admin Passcode ไม่ถูกต้อง';
                    adminLoginErrorMsg.style.display = 'block';
                }
            }
        } catch (e) {
            if (adminLoginErrorMsg) {
                adminLoginErrorMsg.textContent = 'เกิดข้อผิดพลาดในการเชื่อมต่อเซิร์ฟเวอร์';
                adminLoginErrorMsg.style.display = 'block';
            }
        } finally {
            btnSubmitAdminPasscode.disabled = false;
            btnSubmitAdminPasscode.innerHTML = '<span>เข้าสู่ระบบ Admin</span>';
        }
    };

    btnSubmitAdminPasscode.onclick = handlePasscodeLogin;
    adminPasscodeInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            handlePasscodeLogin();
        }
    });
}

if (btnLogout) {
    btnLogout.onclick = async () => {
        if (confirm('คุณต้องการออกจากระบบหรือไม่?')) {
            closeRealtimeUpdates();
            localStorage.removeItem('mt_token');
            try {
                await fetch('/api/auth/logout', { method: 'POST' });
            } catch (e) { }
            clearAllDashboardCache();
            currentUser = null;
            renderUserProfile(null);
            showToast('👋 ออกจากระบบเรียบร้อยแล้ว');
        }
    };
}

function copyToClipboard(text, successMsg) {
    navigator.clipboard.writeText(text).then(() => {
        showToast(successMsg);
    }).catch(() => {
        showToast('⚠️ ไม่สามารถคัดลอกได้อัตโนมัติ กรุณากดคัดลอกด้วยตนเอง');
    });
}


// Global Modal Dismissal (Backdrop Click & Escape Key)
document.querySelectorAll('.modal-backdrop').forEach(modal => {
    modal.addEventListener('click', (e) => {
        if (e.target === modal) {
            modal.classList.remove('show');
        }
    });
});

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        document.querySelectorAll('.modal-backdrop.show').forEach(m => m.classList.remove('show'));
    }
});

// ========================================================
// Table Controls Initialization (Filters & Pagination)
// ========================================================
function initTableControls() {
    const tableFilterStart = document.getElementById('tableFilterStart');
    const tableFilterEnd = document.getElementById('tableFilterEnd');
    const tableFilterType = document.getElementById('tableFilterType');
    const tableFilterChannel = document.getElementById('tableFilterChannel');
    const tableSearchInput = document.getElementById('tableSearchInput');
    const btnResetTableFilters = document.getElementById('btnResetTableFilters');
    const pageSizeSelect = document.getElementById('pageSizeSelect');
    const btnPrevPage = document.getElementById('btnPrevPage');
    const btnNextPage = document.getElementById('btnNextPage');

    if (tableFilterStart) {
        tableFilterStart.addEventListener('change', (e) => {
            tableState.filterStart = e.target.value;
            applyTableFiltersAndRender(true);
        });
    }

    if (tableFilterEnd) {
        tableFilterEnd.addEventListener('change', (e) => {
            tableState.filterEnd = e.target.value;
            applyTableFiltersAndRender(true);
        });
    }

    if (tableFilterType) {
        tableFilterType.addEventListener('change', (e) => {
            tableState.filterType = e.target.value;
            applyTableFiltersAndRender(true);
        });
    }

    if (tableFilterChannel) {
        tableFilterChannel.addEventListener('change', (e) => {
            tableState.filterChannel = e.target.value;
            applyTableFiltersAndRender(true);
        });
    }

    if (tableSearchInput) {
        let debounceTimer = null;
        tableSearchInput.addEventListener('input', (e) => {
            clearTimeout(debounceTimer);
            debounceTimer = setTimeout(() => {
                tableState.searchQuery = e.target.value.trim();
                applyTableFiltersAndRender(true);
            }, 150);
        });
    }

    if (btnResetTableFilters) {
        btnResetTableFilters.addEventListener('click', () => {
            tableState.filterStart = '';
            tableState.filterEnd = '';
            tableState.filterType = '';
            tableState.filterChannel = '';
            tableState.searchQuery = '';
            if (tableFilterStart) tableFilterStart.value = '';
            if (tableFilterEnd) tableFilterEnd.value = '';
            if (tableFilterType) tableFilterType.value = '';
            if (tableFilterChannel) tableFilterChannel.value = '';
            if (tableSearchInput) tableSearchInput.value = '';
            applyTableFiltersAndRender(true);
            showToast('🔄 ล้างตัวกรองรายการเรียบร้อย');
        });
    }

    if (pageSizeSelect) {
        pageSizeSelect.addEventListener('change', (e) => {
            tableState.pageSize = parseInt(e.target.value, 10) || 15;
            applyTableFiltersAndRender(true);
        });
    }

    if (btnPrevPage) {
        btnPrevPage.addEventListener('click', () => {
            if (tableState.currentPage > 1) {
                tableState.currentPage--;
                applyTableFiltersAndRender(false);
            }
        });
    }

    if (btnNextPage) {
        btnNextPage.addEventListener('click', () => {
            tableState.currentPage++;
            applyTableFiltersAndRender(false);
        });
    }
}

// ========================================================
// Real-Time Live Updates via Server-Sent Events (SSE)
// ========================================================
let dashboardEventSource = null;
let sseRefreshTimer = null;

function closeRealtimeUpdates() {
    if (sseRefreshTimer) {
        clearTimeout(sseRefreshTimer);
        sseRefreshTimer = null;
    }
    if (dashboardEventSource) {
        try {
            dashboardEventSource.close();
        } catch (_) { }
        dashboardEventSource = null;
    }
}

function initRealtimeUpdates() {
    if (!window.EventSource || !currentUser) return;
    closeRealtimeUpdates();
    try {
        dashboardEventSource = new EventSource('/api/stream-updates');
        dashboardEventSource.onmessage = function (e) {
            try {
                const data = JSON.parse(e.data);
                if (data.event === 'connected') return;

                clearAllDashboardCache();
                if (Date.now() - lastManualRefreshAt < 1200) {
                    return;
                }
                showToast('⚡ มีรายการใหม่ อัปเดตข้อมูลบนแดชบอร์ดทันที', 3000);
                if (sseRefreshTimer) clearTimeout(sseRefreshTimer);
                sseRefreshTimer = setTimeout(() => {
                    loadDashboardData(true);
                }, 350);
            } catch (err) {
                console.error('Error handling SSE message:', err);
            }
        };
        dashboardEventSource.onerror = function () {
            console.debug('SSE disconnected, waiting or reconnecting...');
            if (!currentUser) closeRealtimeUpdates();
        };
    } catch (e) {
        console.warn('Realtime update setup error:', e);
    }
}

// ========================================================
// Primary Tab Navigation & Bot Health Monitoring Hub
// ========================================================
let currentMainTab = 'finance';
let botHealthDataCache = null;

function logDiagConsole(level, message) {
    const box = document.getElementById('diagConsoleBox');
    if (!box) return;
    const now = new Date();
    const timeStr = now.toLocaleTimeString('th-TH', { hour12: false });
    const safeLevel = ['info', 'success', 'warning', 'error'].includes(level) ? level : 'info';
    const line = document.createElement('div');
    line.className = `terminal-line ${safeLevel}`;
    const timeSpan = document.createElement('span');
    timeSpan.className = 'time';
    timeSpan.textContent = `[${timeStr}]`;
    const textSpan = document.createElement('span');
    textSpan.className = 'text';
    textSpan.textContent = String(message || '');
    line.appendChild(timeSpan);
    line.appendChild(document.createTextNode(' '));
    line.appendChild(textSpan);
    box.appendChild(line);
    box.scrollTop = box.scrollHeight;
}

function switchMainTab(targetTab) {
    if (targetTab !== 'finance' && targetTab !== 'health' && targetTab !== 'manual') targetTab = 'finance';
    currentMainTab = targetTab;

    const tabBtnFinance = document.getElementById('tabBtnFinance');
    const tabBtnBotHealth = document.getElementById('tabBtnBotHealth');
    const tabBtnManual = document.getElementById('tabBtnManual');
    const tabPanelFinance = document.getElementById('tabPanelFinance');
    const tabPanelBotHealth = document.getElementById('tabPanelBotHealth');
    const tabPanelManual = document.getElementById('tabPanelManual');

    // Reset active classes
    if (tabBtnFinance) {
        tabBtnFinance.classList.remove('active');
        tabBtnFinance.setAttribute('aria-selected', 'false');
    }
    if (tabBtnBotHealth) {
        tabBtnBotHealth.classList.remove('active');
        tabBtnBotHealth.setAttribute('aria-selected', 'false');
    }
    if (tabBtnManual) {
        tabBtnManual.classList.remove('active');
        tabBtnManual.setAttribute('aria-selected', 'false');
    }

    if (tabPanelFinance) tabPanelFinance.style.display = 'none';
    if (tabPanelBotHealth) tabPanelBotHealth.style.display = 'none';
    if (tabPanelManual) tabPanelManual.style.display = 'none';

    if (targetTab === 'health') {
        if (tabBtnBotHealth) {
            tabBtnBotHealth.classList.add('active');
            tabBtnBotHealth.setAttribute('aria-selected', 'true');
        }
        if (tabPanelBotHealth) tabPanelBotHealth.style.display = 'block';

        if (window.location.hash !== '#health') {
            history.replaceState(null, '', '#health');
        }
        loadBotHealthData(false);
    } else if (targetTab === 'manual') {
        if (tabBtnManual) {
            tabBtnManual.classList.add('active');
            tabBtnManual.setAttribute('aria-selected', 'true');
        }
        if (tabPanelManual) tabPanelManual.style.display = 'block';

        if (!window.location.hash.startsWith('#manual')) {
            history.replaceState(null, '', '#manual');
        }
    } else {
        if (tabBtnFinance) {
            tabBtnFinance.classList.add('active');
            tabBtnFinance.setAttribute('aria-selected', 'true');
        }
        if (tabPanelFinance) tabPanelFinance.style.display = 'block';

        if (window.location.hash === '#health' || window.location.hash.startsWith('#manual')) {
            history.replaceState(null, '', '#finance');
        }
    }
}

async function loadBotHealthData(forceRefresh = false) {
    try {
        if (forceRefresh) {
            logDiagConsole('info', 'กำลังรีเฟรชข้อมูลสุขภาพบอทสดจากเซิร์ฟเวอร์...');
        }
        const resp = await fetch(`/api/bot-health?refresh=${forceRefresh ? 'true' : 'false'}`);
        if (!resp.ok) {
            throw new Error(`HTTP Error: ${resp.status}`);
        }
        const data = await resp.json();
        botHealthDataCache = data;
        window.botHealthDataCache = data;
        renderBotHealthUI(data);
        if (forceRefresh) {
            logDiagConsole('success', 'รีเฟรชข้อมูลสุขภาพบอทและโควตาสำเร็จเรียบร้อย');
            showToast('✅ อัปเดตข้อมูลสุขภาพบอทสดเรียบร้อย');
        }
    } catch (err) {
        console.error('Error fetching bot health:', err);
        logDiagConsole('error', `ไม่สามารถดึงข้อมูลสุขภาพบอทได้: ${err.message}`);
    }
}

function renderBotHealthUI(data) {
    if (!data) return;

    const line = data.line_bot || {};
    const quota = line.quota || {};
    const ai = data.ai_engine || {};
    const db = data.database || {};
    const overall = data.overall || {};
    const sched = data.scheduler || {};
    const sys = data.system || {};
    const inb = data.inbound_integrations || {};

    // 1. Header Button & Tab Chip
    const headerText = document.getElementById('headerBotText');
    const headerDot = document.getElementById('headerBotDot');
    const tabChipVal = document.getElementById('tabChipQuotaVal');

    const used = quota.used !== undefined ? quota.used : 0;
    const limit = quota.limit || 300;
    const remaining = quota.remaining !== undefined ? quota.remaining : (limit - used);

    if (headerText) {
        headerText.textContent = `🤖 LINE Push: ${used}/${limit} (เหลือ ${remaining})`;
    }
    if (tabChipVal) {
        tabChipVal.textContent = `${used}/${limit} Push`;
    }
    if (headerDot) {
        headerDot.className = quota.status_level === 'safe' ? 'pulsing-dot-emerald' : (quota.status_level === 'warning' ? 'pulsing-dot-amber' : 'pulsing-dot-rose');
    }

    // 2. Hero Banner
    const heroBadge = document.getElementById('heroOverallBadge');
    const heroDot = document.getElementById('heroOverallDot');
    const heroStatusText = document.getElementById('heroOverallStatusText');
    const heroTitle = document.getElementById('heroOverallTitle');
    const heroUptime = document.getElementById('heroUptimePill');
    const healthCheckedAt = document.getElementById('healthCheckedAt');

    if (heroStatusText) heroStatusText.textContent = overall.status === 'operational' ? 'ALL SYSTEMS OPERATIONAL' : (overall.status === 'degraded' ? 'PARTIAL DEGRADATION' : 'NEEDS ATTENTION');
    if (heroBadge) heroBadge.className = `status-badge-lg badge-${overall.badge_color || 'emerald'}`;
    if (heroDot) heroDot.className = `pulsing-dot-${overall.badge_color || 'emerald'}`;
    if (heroTitle) heroTitle.textContent = overall.title || 'สถานะระบบบอทและโควตา Push Message';
    if (heroUptime && sys.uptime_formatted) heroUptime.textContent = `Uptime: ${sys.uptime_formatted}`;
    if (healthCheckedAt && overall.checked_at) healthCheckedAt.textContent = overall.checked_at;

    // 3. Quota Meter Card
    const quotaUsageNum = document.getElementById('quotaUsageNum');
    const quotaLimitNum = document.getElementById('quotaLimitNum');
    const quotaPctBadge = document.getElementById('quotaPctBadge');
    const quotaProgressBar = document.getElementById('quotaProgressBar');
    const quotaRemainingVal = document.getElementById('quotaRemainingVal');
    const quotaDailyAvgVal = document.getElementById('quotaDailyAvgVal');
    const quotaProjectedVal = document.getElementById('quotaProjectedVal');
    const quotaResetDateVal = document.getElementById('quotaResetDateVal');

    if (quotaUsageNum) quotaUsageNum.textContent = Number(used).toLocaleString();
    if (quotaLimitNum) quotaLimitNum.textContent = Number(limit).toLocaleString();

    const pct = quota.usage_percent !== undefined ? quota.usage_percent : 0;
    if (quotaPctBadge) {
        quotaPctBadge.textContent = `${pct}%`;
        quotaPctBadge.className = `quota-pct-badge status-badge-lg badge-${quota.badge_color || 'emerald'}`;
    }
    if (quotaProgressBar) {
        quotaProgressBar.style.width = `${Math.min(100, Math.max(0, pct))}%`;
        quotaProgressBar.className = `quota-fill fill-${quota.status_level || 'safe'}`;
    }
    if (quotaRemainingVal) {
        quotaRemainingVal.textContent = `${remaining} ข้อความ`;
    }
    if (quotaDailyAvgVal) {
        quotaDailyAvgVal.textContent = `~${quota.daily_avg_usage || 0} / วัน`;
    }
    if (quotaProjectedVal) {
        quotaProjectedVal.textContent = `~${quota.projected_month_end || 0} ข้อความ`;
    }
    if (quotaResetDateVal) {
        quotaResetDateVal.textContent = `${quota.reset_date_str || '-'} (อีก ${quota.days_until_reset || 0} วัน)`;
    }

    // 4. LINE Bot Profile Card
    const botPic = document.getElementById('botProfilePic');
    const botName = document.getElementById('botDisplayName');
    const botId = document.getElementById('botBasicId');
    const botMode = document.getElementById('botChatMode');
    const botLatency = document.getElementById('botApiLatency');

    const botInfo = line.bot_info || {};
    if (botPic && botInfo.picture_url) botPic.src = botInfo.picture_url;
    if (botName && botInfo.display_name) botName.textContent = botInfo.display_name;
    if (botId && botInfo.basic_id) botId.textContent = botInfo.basic_id;
    if (botMode) botMode.textContent = botInfo.chat_mode ? `${botInfo.chat_mode.toUpperCase()} (Webhook Mode)` : 'Bot Mode';
    if (botLatency && line.latency_ms !== undefined) botLatency.textContent = `${line.latency_ms} ms`;

    // 5. Google Gemini AI Card
    const aiModelName = document.getElementById('aiModelName');
    const aiStatusBadge = document.getElementById('aiStatusBadge');
    const aiStatusDesc = document.getElementById('aiStatusDesc');
    const aiVisionStatus = document.getElementById('aiVisionStatus');
    const aiLatencyVal = document.getElementById('aiLatencyVal');
    const aiRateNotice = document.getElementById('aiRateLimitNotice');

    if (aiModelName && ai.model) aiModelName.textContent = ai.model;
    if (aiStatusBadge) {
        aiStatusBadge.textContent = ai.status_text || 'พร้อมใช้งาน';
        aiStatusBadge.className = `badge badge-${ai.badge_color || 'emerald'}`;
    }
    if (aiStatusDesc && ai.detail) aiStatusDesc.textContent = ai.detail;
    if (aiVisionStatus) {
        aiVisionStatus.textContent = ai.vision_active ? '🟢 พร้อมถอดสลิป' : '⚠️ ปิดชั่วคราว';
    }
    if (aiLatencyVal && ai.latency_ms !== undefined) {
        aiLatencyVal.textContent = `${ai.latency_ms} ms`;
    }
    if (aiRateNotice) {
        aiRateNotice.style.display = ai.status === 'rate_limited' ? 'block' : 'none';
    }

    // 6. Database Card
    const dbEngine = document.getElementById('dbEngineName');
    const dbLatency = document.getElementById('dbLatencyVal');
    const dbTxCount = document.getElementById('dbTxCountVal');
    const dbSlipsCount = document.getElementById('dbSlipsCountVal');
    const dbSize = document.getElementById('dbSizeVal');

    if (dbEngine && db.type) dbEngine.textContent = db.type;
    if (dbLatency && db.latency_ms !== undefined) dbLatency.textContent = `${db.latency_ms} ms`;
    if (dbTxCount && db.transactions_count !== undefined) dbTxCount.textContent = `${db.transactions_count} รายการ`;
    if (dbSlipsCount && db.slips_cached_count !== undefined) dbSlipsCount.textContent = `${db.slips_cached_count} ภาพ`;
    if (dbSize) {
        dbSize.textContent = db.db_size_kb ? `${db.db_size_kb} KB` : 'Cloud Pool Managed';
    }

    // 7. Scheduler Jobs Card
    const jobWeeklyNext = document.getElementById('jobWeeklyNext');
    const jobEveningNext = document.getElementById('jobEveningNext');
    const ssePill = document.getElementById('sseSubscribersPill');

    const jobs = sched.jobs || [];
    const weeklyJob = jobs.find(j => j.id === 'weekly_summary_monday');
    const eveningJob = jobs.find(j => j.id === 'evening_nudge_daily');

    if (jobWeeklyNext) {
        jobWeeklyNext.textContent = weeklyJob && weeklyJob.next_run_formatted ? weeklyJob.next_run_formatted : 'จันทร์ 08:00 น.';
    }
    if (jobEveningNext) {
        if (eveningJob && eveningJob.next_run_formatted) {
            jobEveningNext.textContent = eveningJob.next_run_formatted;
            jobEveningNext.className = 'job-next-pill';
        } else {
            jobEveningNext.textContent = 'ปิดใช้งาน';
            jobEveningNext.className = 'badge';
        }
    }
    if (ssePill && inb.sse_active_subscribers !== undefined) {
        ssePill.textContent = `${inb.sse_active_subscribers} แดชบอร์ดออนไลน์`;
    }
}

function initTabNavigation() {
    const tabBtnFinance = document.getElementById('tabBtnFinance');
    const tabBtnBotHealth = document.getElementById('tabBtnBotHealth');
    const tabBtnManual = document.getElementById('tabBtnManual');
    const btnHeaderBotHealth = document.getElementById('btnHeaderBotHealth');
    const btnHeaderManual = document.getElementById('btnHeaderManual');

    if (tabBtnFinance) {
        tabBtnFinance.addEventListener('click', () => switchMainTab('finance'));
    }
    if (tabBtnBotHealth) {
        tabBtnBotHealth.addEventListener('click', () => switchMainTab('health'));
    }
    if (tabBtnManual) {
        tabBtnManual.addEventListener('click', () => switchMainTab('manual'));
    }
    if (btnHeaderBotHealth) {
        btnHeaderBotHealth.addEventListener('click', () => switchMainTab('health'));
    }
    if (btnHeaderManual) {
        btnHeaderManual.addEventListener('click', () => switchMainTab('manual'));
    }

    // Attach copy event listeners for interactive command chips & table buttons
    document.querySelectorAll('.cmd-copy-chip, .btn-table-copy').forEach(btn => {
        btn.addEventListener('click', (e) => {
            const textToCopy = btn.getAttribute('data-copy');
            if (textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast(`📋 คัดลอกคำสั่ง "${textToCopy}" เรียบร้อยแล้ว นำไปวางใน LINE ได้ทันที!`);
                }).catch(() => {
                    showToast(`คัดลอก: ${textToCopy}`);
                });
            }
        });
    });

    // Attach smooth scroll click listeners for manual quick jumps
    document.querySelectorAll('.manual-quick-jumps .jump-chip[data-jump]').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.preventDefault();
            const targetId = btn.getAttribute('data-jump');
            const targetEl = document.getElementById(targetId);
            if (targetEl) {
                targetEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        });
    });

    window.addEventListener('hashchange', () => {
        if (window.location.hash === '#health') {
            switchMainTab('health');
        } else if (window.location.hash.startsWith('#manual')) {
            switchMainTab('manual');
        } else {
            switchMainTab('finance');
        }
    });

    if (window.location.hash === '#health') {
        switchMainTab('health');
    } else if (window.location.hash.startsWith('#manual')) {
        switchMainTab('manual');
    }
}

function initBotHealthControls() {
    const btnRefresh = document.getElementById('btnHealthRefresh');
    const btnPingLine = document.getElementById('btnHealthPingLine');
    const btnPingAI = document.getElementById('btnHealthPingAI');
    const btnTestPush = document.getElementById('btnHealthTestPush');
    const btnCopyBotId = document.getElementById('btnCopyBotId');
    const btnCopyReport = document.getElementById('btnCopyHealthSummary');
    const btnClearConsole = document.getElementById('btnClearDiagLog');

    if (btnRefresh) {
        btnRefresh.addEventListener('click', () => loadBotHealthData(true));
    }

    if (btnPingLine) {
        btnPingLine.addEventListener('click', async () => {
            logDiagConsole('info', 'กำลังส่งคำขอ Ping ไปยัง LINE Messaging API...');
            btnPingLine.disabled = true;
            try {
                const res = await fetch('/api/bot/test-ping', { method: 'POST' });
                const json = await res.json();
                if (json.success) {
                    logDiagConsole('success', `[LINE API PING] ตอบกลับสำเร็จ: Latency ${json.latency_ms} ms | ส่ง Push ไปแล้ว ${json.total_usage} ข้อความ`);
                    showToast(`⚡ Ping LINE สำเร็จ (${json.latency_ms} ms)`);
                } else {
                    logDiagConsole('error', `[LINE API PING] ล้มเหลว: ${json.error || 'Unknown error'}`);
                    showToast('❌ Ping LINE ล้มเหลว');
                }
            } catch (e) {
                logDiagConsole('error', `[LINE API PING] ขัดข้อง: ${e.message}`);
            } finally {
                btnPingLine.disabled = false;
            }
        });
    }

    if (btnPingAI) {
        btnPingAI.addEventListener('click', async () => {
            logDiagConsole('info', 'กำลังทดสอบความพร้อมของ Google Gemini AI Engine...');
            btnPingAI.disabled = true;
            try {
                const res = await fetch('/api/bot/test-ai', { method: 'POST' });
                const json = await res.json();
                if (json.status === 'ready') {
                    logDiagConsole('success', `[GEMINI AI] โมเดล ${json.model} พร้อมทำงาน: Latency ${json.latency_ms || '-'} ms`);
                    showToast(`🧠 Gemini AI พร้อมใช้งาน (${json.latency_ms} ms)`);
                } else if (json.status === 'rate_limited') {
                    logDiagConsole('warning', `[GEMINI AI] แจ้งเตือน: ${json.status_text} (ระบบคำนวณและตอบแบบ Regex ยังทำงานปกติ)`);
                    showToast('⚠️ Gemini ติดขีดจำกัดฟรี (429 Rate Limited)');
                } else {
                    logDiagConsole('error', `[GEMINI AI] ขัดข้อง: ${json.status_text || 'Error'}`);
                    showToast('❌ ตรวจสอบ Gemini AI พบปัญหา');
                }
            } catch (e) {
                logDiagConsole('error', `[GEMINI AI] ขัดข้อง: ${e.message}`);
            } finally {
                btnPingAI.disabled = false;
            }
        });
    }

    if (btnTestPush) {
        btnTestPush.addEventListener('click', async () => {
            if (!confirm('ยืนยันส่งข้อความ Push ทดสอบเข้า LINE ของคุณทันที? (การกดทดสอบจะนับโควตา Push 1 ข้อความ)')) {
                return;
            }
            logDiagConsole('info', 'กำลังส่ง Push Flex Message ทดสอบเข้า LINE Admin...');
            btnTestPush.disabled = true;
            try {
                const res = await fetch('/api/test-weekly-push', { method: 'POST' });
                const json = await res.json();
                if (json.success) {
                    logDiagConsole('success', `[LINE PUSH] ส่งสำเร็จไปยัง LINE Admin: ${json.target_user_id || 'Admin'}`);
                    showToast('🚀 ส่ง Push ทดสอบเข้า LINE สำเร็จแล้ว!');
                    loadBotHealthData(true);
                } else {
                    logDiagConsole('error', `[LINE PUSH] ส่งล้มเหลว: ${json.message || 'Error'}`);
                    showToast(`❌ ${json.message || 'ส่ง Push ล้มเหลว'}`);
                }
            } catch (e) {
                logDiagConsole('error', `[LINE PUSH] ข้อผิดพลาด: ${e.message}`);
                showToast('❌ ข้อผิดพลาดในการส่ง Push');
            } finally {
                btnTestPush.disabled = false;
            }
        });
    }

    if (btnCopyBotId) {
        btnCopyBotId.addEventListener('click', () => {
            const botIdText = document.getElementById('botBasicId')?.textContent || '@243nijbx';
            navigator.clipboard.writeText(botIdText).then(() => {
                showToast(`📋 คัดลอก Bot ID: ${botIdText}`);
            }).catch(() => {
                prompt('คัดลอก Bot ID:', botIdText);
            });
        });
    }

    if (btnCopyReport) {
        btnCopyReport.addEventListener('click', () => {
            if (!botHealthDataCache) {
                showToast('กำลังโหลดข้อมูล กรุณารอสักครู่');
                return;
            }
            const data = botHealthDataCache;
            const q = data.line_bot?.quota || {};
            const sys = data.system || {};
            const eveningJob = (data.scheduler?.jobs || []).find(j => j.id === 'evening_nudge_daily');
            const report = `=== รายงานสถานะสุขภาพบอท Money Tracker PRO ===
เวลาที่ตรวจสอบ: ${data.overall?.checked_at_full || '-'}
สถานะโดยรวม: ${data.overall?.title || '-'}
เซิร์ฟเวอร์ Uptime: ${sys.uptime_formatted || '-'}

[LINE Messaging API & Push Quota]
- บอท: ${data.line_bot?.bot_info?.display_name || '-'} (${data.line_bot?.bot_info?.basic_id || '-'})
- โควตา Push รายเดือน: ${q.used || 0} / ${q.limit || 300} ข้อความ (ใช้ไป ${q.usage_percent || 0}%)
- คงเหลือที่ส่งได้: ${q.remaining || 0} ข้อความ (สถานะ: ${q.status_text || '-'})
- รอบรีเซ็ตโควตา: ${q.reset_date_str || '-'}

[Google Gemini AI]
- โมเดล: ${data.ai_engine?.model || '-'}
- สถานะ: ${data.ai_engine?.status_text || '-'}

[ฐานข้อมูล & จัดเก็บสลิป]
- Engine: ${data.database?.type || '-'} (${data.database?.latency_ms || 0} ms)
- ธุรกรรมทั้งหมด: ${data.database?.transactions_count || 0} รายการ
- สลิปที่จัดเก็บ: ${data.database?.slips_cached_count || 0} ไฟล์

[ตารางงานอัตโนมัติ]
- สรุปสัปดาห์: ทุกวันจันทร์ 08:00 น.
- เช็คอินก่อนนอน: ${eveningJob && eveningJob.next_run_formatted ? eveningJob.next_run_formatted : 'ปิดใช้งาน'}
- Multi-user OCR: ระบบรองรับผู้ใช้งานหลายคนพร้อมแยกบัญชีเด็ดขาด
==============================================`;

            navigator.clipboard.writeText(report).then(() => {
                showToast('📋 คัดลอกรายงานสถานะเรียบร้อยแล้ว');
                logDiagConsole('info', 'คัดลอกรายงานสรุปสถานะสุขภาพบอทไปยัง Clipboard สำเร็จ');
            }).catch(() => {
                prompt('คัดลอกรายงานสถานะ:', report);
            });
        });
    }

    if (btnClearConsole) {
        btnClearConsole.addEventListener('click', () => {
            const box = document.getElementById('diagConsoleBox');
            if (box) {
                box.innerHTML = '';
                logDiagConsole('info', 'คอนโซลถูกล้างเรียบร้อย');
            }
        });
    }
}

// Initial Load - Set default to "This Month" (เดือนนี้) & Init Real-Time SSE
document.addEventListener('DOMContentLoaded', async () => {
    initTableControls();
    initTabNavigation();
    initBotHealthControls();
    await checkAuthStatus();
    setDatePreset('month');
    if (currentUser) {
        initRealtimeUpdates();
    }
    if (currentUser && (currentUser.role === 'admin' || currentUser.is_admin)) {
        loadBotHealthData(false);
    }
});
