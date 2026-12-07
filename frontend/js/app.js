/**
 * SmartDay AI — Phase 4 Core Application Client
 * Complete Single-Page Application with Authentication, Real-Time Notifications,
 * Web Audio Chime, Multi-Agent Assistant, and Responsive SaaS UI.
 */

// ==================== State Management ====================
const State = {
  token: localStorage.getItem("smartday_token") || null,
  user: null,
  settings: {
    sound_enabled: true,
    sound_volume: 0.8,
    notification_enabled: true,
    reminder_minutes: 10,
    work_start_hour: 8,
    work_end_hour: 20,
    timezone: "Asia/Kolkata",
    theme: "light",
  },
  currentView: "dashboard",
  tasks: [],
  dashboardData: null,
  notifications: [],
  notifFilter: "all",
  taskFilter: "all",
  taskSearch: "",
  playedNotificationIds: new Set(JSON.parse(sessionStorage.getItem("smartday_played_sounds") || "[]")),
  pollInterval: null,
  swRegistration: null,
  pushSubscription: null,
  vapidPublicKey: null,
  vapidConfigured: false,
  vapidError: null,
};

// Cross-tab synchronization via BroadcastChannel
let notifChannel = null;
try {
  notifChannel = new BroadcastChannel("smartday_notifications");
  notifChannel.onmessage = (event) => {
    if (event.data && event.data.type === "REMINDER_DELIVERED") {
      event.data.ids.forEach((id) => State.playedNotificationIds.add(id));
      sessionStorage.setItem("smartday_played_sounds", JSON.stringify(Array.from(State.playedNotificationIds)));
      updateNotificationBadge();
    }
  };
} catch (e) {
  // BroadcastChannel unsupported fallback
}

// Helpers
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
};
const fmtDateTime = (iso) => {
  if (!iso) return "None";
  const d = new Date(iso);
  return isNaN(d) ? "None" : d.toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

// ==================== Audio Engine (Web Audio API) ====================
const SoundEngine = {
  ctx: null,
  unlocked: false,

  init() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) this.ctx = new AudioCtx();
    }
    if (this.ctx && this.ctx.state === "suspended") {
      this.ctx.resume().then(() => { this.unlocked = true; });
    } else if (this.ctx) {
      this.unlocked = true;
    }
  },

  playChime(volume = 0.8) {
    try {
      this.init();
      if (!this.ctx) return;

      const now = this.ctx.currentTime;
      const vol = Math.max(0.01, Math.min(1.0, volume));

      // Master Gain
      const masterGain = this.ctx.createGain();
      masterGain.gain.setValueAtTime(vol * 0.4, now);
      masterGain.connect(this.ctx.destination);

      // Tone 1: 587.33 Hz (D5) - gentle start
      const osc1 = this.ctx.createOscillator();
      const gain1 = this.ctx.createGain();
      osc1.type = "sine";
      osc1.frequency.setValueAtTime(587.33, now);
      gain1.gain.setValueAtTime(0, now);
      gain1.gain.linearRampToValueAtTime(0.8, now + 0.04);
      gain1.gain.exponentialRampToValueAtTime(0.001, now + 0.55);
      osc1.connect(gain1);
      gain1.connect(masterGain);
      osc1.start(now);
      osc1.stop(now + 0.6);

      // Tone 2: 880 Hz (A5) - uplifting harmonic chime
      const osc2 = this.ctx.createOscillator();
      const gain2 = this.ctx.createGain();
      osc2.type = "sine";
      osc2.frequency.setValueAtTime(880, now + 0.12);
      gain2.gain.setValueAtTime(0, now + 0.12);
      gain2.gain.linearRampToValueAtTime(1.0, now + 0.16);
      gain2.gain.exponentialRampToValueAtTime(0.001, now + 0.95);
      osc2.connect(gain2);
      gain2.connect(masterGain);
      osc2.start(now + 0.12);
      osc2.stop(now + 1.0);
    } catch (err) {
      console.warn("Sound playback error:", err);
    }
  },
};

// Unlock AudioContext on first user interaction
["click", "keydown", "touchstart"].forEach((evt) => {
  window.addEventListener(evt, () => SoundEngine.init(), { once: true });
});

// ==================== API Request Wrapper ====================
async function apiFetch(endpoint, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (State.token) {
    headers["Authorization"] = `Bearer ${State.token}`;
  }

  try {
    const res = await fetch(endpoint, { credentials: "same-origin", ...options, headers });
    if (res.status === 401) {
      // Unauthorized or session expired
      handleLogout(false);
      showAuthAlert("Your session has expired. Please sign in again.", "error");
      throw new Error("Session expired");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || data.message || `Request failed with status ${res.status}`);
    }
    return data;
  } catch (err) {
    throw err;
  }
}

// ==================== Authentication Flow (Feature 1) ====================
function initAuth() {
  // Navigation between auth forms
  $("link-go-register")?.addEventListener("click", (e) => {
    e.preventDefault();
    showAuthForm("register");
  });
  $("link-go-login")?.addEventListener("click", (e) => {
    e.preventDefault();
    showAuthForm("login");
  });
  $("link-forgot-pw")?.addEventListener("click", (e) => {
    e.preventDefault();
    showAuthForm("forgot");
  });
  $("link-forgot-to-login")?.addEventListener("click", (e) => {
    e.preventDefault();
    showAuthForm("login");
  });

  // Login submission
  $("login-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = $("login-email").value.trim();
    const password = $("login-password").value;
    const rememberMe = $("login-remember").checked;

    setBtnLoading("btn-login", true, "Signing in...");
    clearAuthAlert();

    try {
      const data = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password, remember_me: rememberMe }),
      });
      State.token = data.access_token;
      State.user = data.user;
      localStorage.setItem("smartday_token", data.access_token);
      showToast({ title: "Welcome back!", message: `Logged in as ${data.user.full_name}`, type: "success" });
      bootstrapApp();
    } catch (err) {
      showAuthAlert(err.message, "error");
    } finally {
      setBtnLoading("btn-login", false, "Sign In");
    }
  });

  // Register submission
  $("register-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fullName = $("reg-name").value.trim();
    const email = $("reg-email").value.trim();
    const password = $("reg-password").value;
    const confirmPw = $("reg-confirm-password").value;

    if (password !== confirmPw) {
      return showAuthAlert("Passwords do not match. Please re-enter.", "error");
    }
    if (password.length < 6) {
      return showAuthAlert("Password must be at least 6 characters long.", "error");
    }

    setBtnLoading("btn-register", true, "Creating Account...");
    clearAuthAlert();

    try {
      const data = await apiFetch("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ full_name: fullName, email, password }),
      });
      State.token = data.access_token;
      State.user = data.user;
      localStorage.setItem("smartday_token", data.access_token);
      showToast({ title: "Account Created!", message: `Welcome to SmartDay AI, ${data.user.full_name}!`, type: "success" });
      bootstrapApp();
    } catch (err) {
      showAuthAlert(err.message, "error");
    } finally {
      setBtnLoading("btn-register", false, "Create Free Account");
    }
  });

  // Password strength meter
  $("reg-password")?.addEventListener("input", (e) => {
    evaluatePasswordStrength(e.target.value);
  });

  // Forgot password token request
  $("forgot-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = $("forgot-email").value.trim();
    setBtnLoading("btn-forgot-req", true, "Generating Token...");
    clearAuthAlert();

    try {
      const data = await apiFetch("/api/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({ email }),
      });
      if (data.reset_token) {
        $("reset-token-box").style.display = "block";
        $("generated-token").value = data.reset_token;
        $("reset-notice").textContent = data.notice;
        $("btn-forgot-req").style.display = "none";
      } else {
        showAuthAlert(data.message, "success");
      }
    } catch (err) {
      showAuthAlert(err.message, "error");
    } finally {
      setBtnLoading("btn-forgot-req", false, "Generate Recovery Token");
    }
  });

  // Submit reset with token
  $("btn-submit-reset")?.addEventListener("click", async () => {
    const token = $("generated-token").value.trim();
    const newPassword = $("reset-new-pw").value;
    if (!newPassword || newPassword.length < 6) {
      return showAuthAlert("New password must be at least 6 characters.", "error");
    }

    try {
      const data = await apiFetch("/api/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({ token, new_password: newPassword }),
      });
      showAuthAlert(data.message + " Please log in.", "success");
      setTimeout(() => showAuthForm("login"), 1500);
    } catch (err) {
      showAuthAlert(err.message, "error");
    }
  });
}

function showAuthForm(name) {
  $("login-form").style.display = name === "login" ? "flex" : "none";
  $("register-form").style.display = name === "register" ? "flex" : "none";
  $("forgot-form").style.display = name === "forgot" ? "flex" : "none";
  clearAuthAlert();
  if (name === "forgot") {
    $("reset-token-box").style.display = "none";
    $("btn-forgot-req").style.display = "block";
  } else if (name === "register") {
    window.history.replaceState(null, "", "/register.html");
  } else if (name === "login") {
    window.history.replaceState(null, "", "/login.html");
  }
}

function showAuthAlert(msg, type = "error") {
  const box = $("auth-alert");
  if (!box) return;
  box.textContent = msg;
  box.className = `auth-alert auth-alert-${type}`;
  box.style.display = "flex";
}

function clearAuthAlert() {
  const box = $("auth-alert");
  if (box) box.style.display = "none";
}

function setBtnLoading(btnId, isLoading, defaultText) {
  const btn = $(btnId);
  if (!btn) return;
  btn.disabled = isLoading;
  const textSpan = btn.querySelector(".btn-text");
  const spinner = btn.querySelector(".spinner");
  if (textSpan) textSpan.textContent = isLoading ? "Processing..." : defaultText;
  if (spinner) spinner.style.display = isLoading ? "inline-block" : "none";
}

function togglePasswordVisibility(inputId, btn) {
  const input = $(inputId);
  if (!input) return;
  const isPw = input.type === "password";
  input.type = isPw ? "text" : "password";
  btn.style.color = isPw ? "var(--primary)" : "var(--text-light)";
}

function evaluatePasswordStrength(password) {
  const fill = $("pw-strength-fill");
  const label = $("pw-strength-text");
  if (!fill || !label) return;

  let score = 0;
  if (password.length >= 6) score += 25;
  if (password.length >= 10) score += 25;
  if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score += 25;
  if (/[0-9]/.test(password) || /[^A-Za-z0-9]/.test(password)) score += 25;

  fill.style.width = `${score}%`;
  if (score === 0) {
    fill.style.backgroundColor = "transparent";
    label.textContent = "Too short";
    label.style.color = "var(--text-muted)";
  } else if (score <= 50) {
    fill.style.backgroundColor = "var(--danger)";
    label.textContent = "Weak";
    label.style.color = "var(--danger)";
  } else if (score === 75) {
    fill.style.backgroundColor = "var(--warning)";
    label.textContent = "Good";
    label.style.color = "var(--warning)";
  } else {
    fill.style.backgroundColor = "var(--success)";
    label.textContent = "Strong";
    label.style.color = "var(--success)";
  }
}

async function handleLogout(callApi = true) {
  if (callApi && State.token) {
    try { await apiFetch("/api/auth/logout", { method: "POST" }); } catch (e) {}
  }
  State.token = null;
  State.user = null;
  localStorage.removeItem("smartday_token");
  if (State.pollInterval) clearInterval(State.pollInterval);

  $("app-layout").style.display = "none";
  $("auth-view").style.display = "flex";
  showAuthForm("login");
}

// ==================== Application Initialization ====================
async function bootstrapApp() {
  const path = window.location.pathname.toLowerCase();

  if (!State.token) {
    $("auth-view").style.display = "flex";
    $("app-layout").style.display = "none";
    if (path.includes("register")) {
      showAuthForm("register");
    } else {
      showAuthForm("login");
    }
    return;
  }

  try {
    // Fetch profile and settings
    const data = await apiFetch("/api/auth/me");
    State.user = data.user;
    State.settings = { ...State.settings, ...(data.settings || {}) };

    // Update URL to dashboard when authenticated
    if (path === "/" || path.includes("login") || path.includes("register")) {
      window.history.replaceState(null, "", "/dashboard.html");
    }

    // Update Header Profile Display
    $("header-user-name").textContent = State.user.full_name;
    $("dropdown-name").textContent = State.user.full_name;
    $("dropdown-email").textContent = State.user.email;
    $("user-avatar").textContent = State.user.full_name.charAt(0).toUpperCase();

    // Populate Settings View
    $("prof-name").value = State.user.full_name;
    $("prof-email").value = State.user.email;
    $("set-notif-enabled").checked = State.settings.notification_enabled;
    $("set-sound-enabled").checked = State.settings.sound_enabled;
    $("set-sound-vol").value = State.settings.sound_volume;
    $("vol-display").textContent = `${Math.round(State.settings.sound_volume * 100)}%`;
    $("set-reminder-lead").value = State.settings.reminder_minutes;
    $("set-start-hour").value = State.settings.work_start_hour;
    $("set-end-hour").value = State.settings.work_end_hour;
    if ($("set-timezone")) {
      $("set-timezone").value = State.settings.timezone || "Asia/Kolkata";
    }
    $("set-theme").value = State.settings.theme;
    $("sched-work-hours").textContent = `${String(State.settings.work_start_hour).padStart(2, "0")}:00 - ${String(State.settings.work_end_hour).padStart(2, "0")}:00`;

    applyTheme(State.settings.theme);

    // Show App Layout
    $("auth-view").style.display = "none";
    $("app-layout").style.display = "flex";

    // Register Service Worker & update push notification UI (never auto-requests permission!)
    await initServiceWorkerAndPushUI();

    // Initial data load
    await loadDashboard();
    await loadTasks();
    await loadNotifications();

    // Handle notification click deep-link (?open_task=<id>)
    const openTaskId = new URLSearchParams(window.location.search).get("open_task");
    if (openTaskId) {
      const tid = parseInt(openTaskId, 10);
      if (!isNaN(tid)) {
        switchView("tasks");
        editTaskModal(tid);
      }
      window.history.replaceState(null, "", "/dashboard.html");
    }

    // Start Real-Time Polling Engine (every 10 seconds) for in-app toasts when tab is open
    if (State.pollInterval) clearInterval(State.pollInterval);
    State.pollInterval = setInterval(pollNotifications, 10000);
    pollNotifications();
  } catch (err) {
    console.error("Bootstrap error:", err);
    handleLogout(false);
  }
}

// Live Clock
setInterval(() => {
  const clock = $("clock");
  if (clock) {
    clock.textContent = new Date().toLocaleTimeString([], { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
}, 1000);

// ==================== Navigation & View Switching ====================
function switchView(viewName, filterParam = null) {
  State.currentView = viewName;

  // Update sidebar active buttons
  document.querySelectorAll(".sidebar-nav .nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });

  // Update visible section
  document.querySelectorAll(".content-view").forEach((section) => {
    section.classList.toggle("active", section.id === `view-${viewName}`);
  });

  // Update Header Title
  const titles = {
    dashboard: "Dashboard",
    tasks: "Task Management",
    scheduler: "Smart Scheduler",
    assistant: "AI Assistant",
    analytics: "Productivity Analytics",
    notifications: "Notification Center",
    settings: "Settings & Profile",
  };
  $("page-title").textContent = titles[viewName] || "Dashboard";

  // Close mobile sidebar if open
  closeMobileSidebar();

  // If specific view action
  if (viewName === "dashboard") loadDashboard();
  if (viewName === "tasks") {
    if (filterParam) filterTasks(filterParam);
    loadTasks();
  }
  if (viewName === "scheduler") renderScheduler();
  if (viewName === "analytics") renderAnalytics();
  if (viewName === "notifications") {
    if (filterParam) filterNotifications(filterParam);
    loadNotifications();
  }
}

function toggleSidebar() {
  $("sidebar").classList.toggle("mobile-open");
}

function closeMobileSidebar() {
  $("sidebar")?.classList.remove("mobile-open");
}

// Dropdown Toggles
function toggleNotifDropdown(forceState = null) {
  const menu = $("notif-dropdown");
  const isOpen = forceState !== null ? !forceState : menu.style.display === "block";
  menu.style.display = isOpen ? "none" : "block";
  if (!isOpen) {
    renderNotifDropdown();
    $("user-dropdown").style.display = "none";
  }
}

function toggleUserDropdown(forceState = null) {
  const menu = $("user-dropdown");
  const isOpen = forceState !== null ? !forceState : menu.style.display === "block";
  menu.style.display = isOpen ? "none" : "block";
  if (!isOpen) {
    $("notif-dropdown").style.display = "none";
  }
}

// Close dropdowns on outside click
document.addEventListener("click", (e) => {
  if (!e.target.closest(".notif-dropdown-wrap")) {
    $("notif-dropdown")?.style && ($("notif-dropdown").style.display = "none");
  }
  if (!e.target.closest(".user-pill-wrap")) {
    $("user-dropdown")?.style && ($("user-dropdown").style.display = "none");
  }
});

// ==================== Data Loading (Dashboard & Tasks) ====================
async function loadDashboard() {
  try {
    const data = await apiFetch("/api/dashboard");
    State.dashboardData = data;

    // Render KPI Cards
    $("kpi-total").textContent = data.stats.total_tasks;
    $("kpi-pending").textContent = data.stats.pending_tasks;
    $("kpi-completed").textContent = data.stats.completed_tasks;
    $("kpi-due-today").textContent = data.stats.due_today_tasks;
    $("kpi-overdue").textContent = data.stats.overdue_tasks;
    $("kpi-rate").textContent = `${data.stats.completion_rate}%`;

    // Overdue Alert Banner
    $("overdue-banner").style.display = data.stats.overdue_tasks > 0 ? "flex" : "none";

    // Reminder Agent alerts
    const alertsEl = $("alerts-container");
    if (data.reminders && data.reminders.length > 0) {
      alertsEl.innerHTML = data.reminders.map((r) => `
        <div class="rule-alert ${r.level}">
          <svg style="width:18px;height:18px;flex-shrink:0;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
          <span>${esc(r.message)}</span>
        </div>
      `).join("");
    } else {
      alertsEl.innerHTML = "";
    }

    // Ranked Tasks list
    const rankedList = $("ranked-list");
    if (data.ranked && data.ranked.length > 0) {
      rankedList.innerHTML = data.ranked.map((t) => `
        <li class="ranked-item ${t.priority}">
          <div class="ranked-num">${t.rank}</div>
          <div class="ranked-content">
            <div class="ranked-title">${esc(t.title)}</div>
            <div class="ranked-meta">
              <span class="badge badge-${t.priority}">${t.priority}</span>
              ${t.status === "overdue" ? '<span class="badge badge-overdue">Overdue</span>' : ""}
              ${t.status === "due_today" ? '<span class="badge badge-due-today">Due Today</span>' : ""}
              <span>${t.duration_minutes}m</span>
              <span>${t.deadline ? "Due " + fmtDateTime(t.deadline) : "No deadline"}</span>
            </div>
          </div>
          <div class="ranked-score" title="${esc(t.reason)}">Score ${t.score}</div>
          <div class="ranked-actions">
            <button class="btn-sm btn-outline" onclick="completeTask(${t.id})" title="Mark Complete">Done</button>
            <button class="btn-sm btn-outline-danger" onclick="deleteTask(${t.id})" title="Delete">✕</button>
          </div>
        </li>
      `).join("");
    } else {
      rankedList.innerHTML = `<li class="empty-state"><p>No pending tasks! Click '+ Add Task' to start.</p></li>`;
    }

    // Conflicts Warning Box
    const confBox = $("conflicts-box");
    if (data.conflicts && data.conflicts.length > 0) {
      confBox.style.display = "block";
      confBox.innerHTML = `<strong>⚠️ Schedule Conflicts Detected:</strong>` +
        data.conflicts.map((c) => `<div class="conflict-msg">• ${esc(c.message)}</div>`).join("");
    } else {
      confBox.style.display = "none";
      confBox.innerHTML = "";
    }

    // Today's Smart Plan
    const planList = $("today-plan-list");
    if (data.schedule && data.schedule.length > 0) {
      planList.innerHTML = data.schedule.map((p) => `
        <li class="plan-item ${p.misses_deadline ? "misses-dl" : ""}">
          <div class="plan-time-badge">${fmtTime(p.start)} - ${fmtTime(p.end)}</div>
          <div class="plan-info">
            <div class="plan-title">${esc(p.title)}</div>
            <div class="plan-sub">
              ${p.fixed ? '<span class="legend-badge legend-fixed" style="display:inline-flex;"><span class="dot"></span> Fixed Time</span> • ' : '<span class="legend-badge legend-ranked" style="display:inline-flex;"><span class="dot"></span> Flexible</span> • '}
              ${p.misses_deadline ? '<span class="text-danger font-bold">⚠️ Misses deadline</span>' : "Scheduled on time"}
            </div>
          </div>
          <button class="btn-sm btn-outline" onclick="completeTask(${p.task_id})">Done</button>
        </li>
      `).join("");
    } else {
      planList.innerHTML = `<li class="empty-state"><p>No tasks scheduled today. Add tasks to let the Scheduler Agent optimize your day.</p></li>`;
    }

    // Notification counter
    updateNotificationBadge(data.stats.unread_notifications);
  } catch (err) {
    console.error("Dashboard load failed:", err);
  }
}

async function loadTasks() {
  try {
    const tasks = await apiFetch("/api/tasks");
    State.tasks = tasks;
    renderTasksTable();
  } catch (err) {
    console.error("Tasks load failed:", err);
  }
}

function filterTasks(mode) {
  State.taskFilter = mode;
  document.querySelectorAll(".filter-tabs .tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.filter === mode);
  });
  renderTasksTable();
}

function handleTaskSearch() {
  State.taskSearch = $("task-search-input").value.trim().toLowerCase();
  renderTasksTable();
}

function renderTasksTable() {
  const tbody = $("tasks-tbody");
  const emptyState = $("tasks-empty-state");
  if (!tbody) return;

  const now = new Date();
  let list = State.tasks.slice();

  // Filter tab
  if (State.taskFilter === "pending") list = list.filter((t) => t.status === "pending");
  if (State.taskFilter === "done") list = list.filter((t) => t.status === "done");
  if (State.taskFilter === "high") list = list.filter((t) => t.priority === "high");
  if (State.taskFilter === "overdue") {
    list = list.filter((t) => t.status === "pending" && t.deadline && new Date(t.deadline) < now);
  }

  // Search input
  if (State.taskSearch) {
    list = list.filter((t) =>
      t.title.toLowerCase().includes(State.taskSearch) ||
      (t.description && t.description.toLowerCase().includes(State.taskSearch))
    );
  }

  if (list.length === 0) {
    tbody.innerHTML = "";
    emptyState.style.display = "flex";
    return;
  }

  emptyState.style.display = "none";
  tbody.innerHTML = list.map((t) => {
    const isDone = t.status === "done";
    const isOverdue = !isDone && t.deadline && new Date(t.deadline) < now;

    let deadlineBadge = `<span class="badge badge-no-dl">No deadline</span>`;
    if (t.deadline) {
      if (isOverdue) {
        deadlineBadge = `<span class="badge badge-overdue">Overdue (${fmtDateTime(t.deadline)})</span>`;
      } else {
        deadlineBadge = `<span class="badge badge-upcoming">${fmtDateTime(t.deadline)}</span>`;
      }
    }

    return `
      <tr>
        <td>
          <span class="badge ${isDone ? "badge-done" : "badge-pending"}">${isDone ? "Completed" : "Pending"}</span>
        </td>
        <td>
          <div class="task-cell-title">${esc(t.title)}</div>
          ${t.description ? `<div class="task-cell-desc">${esc(t.description)}</div>` : ""}
        </td>
        <td>
          <span class="badge badge-${t.priority}">${t.priority.toUpperCase()}</span>
        </td>
        <td>${deadlineBadge}</td>
        <td>${t.duration_minutes} min</td>
        <td>${t.start_time ? `<span class="legend-badge legend-fixed"><span class="dot"></span> ${fmtDateTime(t.start_time)}</span>` : "—"}</td>
        <td>${t.reminder_minutes ? `${t.reminder_minutes}m before` : "10m before"}</td>
        <td class="text-right">
          <div class="dropdown-actions" style="display:inline-flex;gap:6px;">
            ${!isDone ? `<button class="btn-sm btn-primary" onclick="completeTask(${t.id})">Complete</button>` : ""}
            <button class="btn-sm btn-outline" onclick="editTaskModal(${t.id})">Edit</button>
            <button class="btn-sm btn-outline-danger" onclick="deleteTask(${t.id})">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

// ==================== Task Creation & Modification ====================
function openAddTaskModal(taskId = null) {
  $("task-edit-id").value = taskId || "";
  $("modal-title").textContent = taskId ? "Edit Task" : "Create New Task";
  $("task-modal-form").reset();
  $("task-reminder-lead").value = State.settings.reminder_minutes || 10;
  $("task-modal").style.display = "flex";
}

function editTaskModal(taskId) {
  const task = State.tasks.find((t) => t.id === taskId);
  if (!task) return;
  openAddTaskModal(taskId);
  $("task-title").value = task.title;
  $("task-desc").value = task.description || "";
  $("task-priority").value = task.priority;
  $("task-duration").value = task.duration_minutes;
  $("task-reminder-lead").value = task.reminder_minutes || 10;

  if (task.deadline) {
    const d = new Date(task.deadline);
    $("task-deadline").value = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }
  if (task.start_time) {
    const s = new Date(task.start_time);
    $("task-start").value = new Date(s.getTime() - s.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }
}

function closeTaskModal() {
  $("task-modal").style.display = "none";
}

function closeModalOnBackdrop(e, modalId) {
  if (e.target.id === modalId) {
    $(modalId).style.display = "none";
  }
}

async function handleTaskFormSubmit(e) {
  e.preventDefault();
  const editId = $("task-edit-id").value;
  const title = $("task-title").value.trim();
  const description = $("task-desc").value.trim();
  const priority = $("task-priority").value;
  const duration_minutes = parseInt($("task-duration").value, 10);
  const deadline = $("task-deadline").value ? new Date($("task-deadline").value).toISOString() : null;
  const start_time = $("task-start").value ? new Date($("task-start").value).toISOString() : null;
  const reminder_minutes = parseInt($("task-reminder-lead").value, 10) || 10;

  const payload = { title, description, priority, duration_minutes, deadline, start_time, reminder_minutes };

  try {
    let result;
    if (editId) {
      result = await apiFetch(`/api/tasks/${editId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      showToast({ title: "Task Updated", message: `'${title}' updated successfully.`, type: "success" });
    } else {
      result = await apiFetch("/api/tasks", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      showToast({ title: "Task Created", message: `'${title}' scheduled. Reminder set for ${reminder_minutes}m before.`, type: "success" });
    }

    if (result.warnings && result.warnings.length) {
      result.warnings.forEach((w) => showToast({ title: "Agent Advisory", message: w, type: "conflict" }));
    }

    closeTaskModal();
    await loadDashboard();
    await loadTasks();
    await loadNotifications();
  } catch (err) {
    alert("Error saving task: " + err.message);
  }
}

async function completeTask(taskId) {
  try {
    await apiFetch(`/api/tasks/${taskId}/complete`, { method: "PATCH" });
    showToast({ title: "Task Completed! 🎉", message: "Great job! Future reminders for this task are cancelled.", type: "success" });
    await loadDashboard();
    await loadTasks();
    await loadNotifications();
  } catch (err) {
    alert("Error completing task: " + err.message);
  }
}

async function deleteTask(taskId) {
  if (!confirm("Are you sure you want to delete this task? All scheduled reminders will be removed.")) return;
  try {
    await apiFetch(`/api/tasks/${taskId}`, { method: "DELETE" });
    showToast({ title: "Task Deleted", message: "Task removed from your schedule.", type: "reminder" });
    await loadDashboard();
    await loadTasks();
    await loadNotifications();
  } catch (err) {
    alert("Error deleting task: " + err.message);
  }
}

// ==================== Smart Scheduler View ====================
function renderScheduler() {
  const container = $("scheduler-timeline-items");
  const conflictsBox = $("scheduler-conflicts-container");
  if (!container || !State.dashboardData) return;

  const plan = State.dashboardData.schedule || [];
  const conflicts = State.dashboardData.conflicts || [];

  // Conflicts Box
  if (conflicts.length > 0) {
    conflictsBox.innerHTML = `
      <div class="conflicts-box">
        <strong>⚠️ Temporal Overlaps Detected by Conflict Agent (${conflicts.length}):</strong>
        ${conflicts.map((c) => `<div class="conflict-msg">• ${esc(c.message)}</div>`).join("")}
      </div>
    `;
  } else {
    conflictsBox.innerHTML = "";
  }

  // Timeline Items
  if (plan.length === 0) {
    container.innerHTML = `<div class="empty-state"><p>No tasks scheduled today. Create tasks with fixed start times or flexible deadlines to view your visual schedule.</p></div>`;
    return;
  }

  container.innerHTML = plan.map((p) => {
    const taskObj = State.tasks.find((t) => t.id === p.task_id);
    const isCompleted = taskObj && taskObj.status === "done";
    const typeClass = p.fixed ? "fixed-event" : "ranked-event";
    const completedClass = isCompleted ? "completed-event" : "";
    const lateClass = p.misses_deadline ? "late-event" : "";

    return `
      <div class="timeline-event-card ${typeClass} ${completedClass} ${lateClass}">
        <div class="timeline-time-col">
          <span class="time-range">${fmtTime(p.start)} - ${fmtTime(p.end)}</span>
          <span class="time-tag">${p.fixed ? "Fixed Slot" : "Flexible Ranked"}</span>
        </div>
        <div class="timeline-body-col">
          <div class="timeline-event-title">${esc(p.title)}</div>
          <div class="timeline-event-details">
            ${isCompleted ? '<span class="badge badge-done">Completed</span> • ' : ""}
            ${p.misses_deadline ? '<span class="text-danger font-bold">⚠️ Misses Deadline</span> • ' : ""}
            ${taskObj ? `${taskObj.duration_minutes} min • Priority: ${taskObj.priority.toUpperCase()}` : ""}
          </div>
        </div>
        ${!isCompleted ? `<button class="btn-sm btn-outline" onclick="completeTask(${p.task_id})">Mark Done</button>` : ""}
      </div>
    `;
  }).join("");
}

// ==================== Analytics View (Charts) ====================
function renderAnalytics() {
  if (!State.dashboardData) return;
  const stats = State.dashboardData.stats;
  const tasks = State.tasks;

  // Chart 1: Priority Distribution Bar Chart (SVG)
  const high = tasks.filter((t) => t.priority === "high").length;
  const med = tasks.filter((t) => t.priority === "medium").length;
  const low = tasks.filter((t) => t.priority === "low").length;
  const maxPri = Math.max(1, high, med, low);

  $("chart-priority").innerHTML = `
    <div style="width:100%;display:flex;flex-direction:column;gap:12px;">
      <div>
        <div style="display:flex;justify-content:space-between;font-size:0.82rem;font-weight:600;margin-bottom:4px;">
          <span style="color:var(--danger)">High Priority</span>
          <span>${high} (${Math.round((high / Math.max(1, tasks.length)) * 100)}%)</span>
        </div>
        <div style="height:10px;background:var(--bg-subtle);border-radius:6px;overflow:hidden;">
          <div style="width:${(high / maxPri) * 100}%;height:100%;background:var(--danger);transition:width 0.4s ease;"></div>
        </div>
      </div>
      <div>
        <div style="display:flex;justify-content:space-between;font-size:0.82rem;font-weight:600;margin-bottom:4px;">
          <span style="color:var(--warning)">Medium Priority</span>
          <span>${med} (${Math.round((med / Math.max(1, tasks.length)) * 100)}%)</span>
        </div>
        <div style="height:10px;background:var(--bg-subtle);border-radius:6px;overflow:hidden;">
          <div style="width:${(med / maxPri) * 100}%;height:100%;background:var(--warning);transition:width 0.4s ease;"></div>
        </div>
      </div>
      <div>
        <div style="display:flex;justify-content:space-between;font-size:0.82rem;font-weight:600;margin-bottom:4px;">
          <span style="color:var(--success)">Low Priority</span>
          <span>${low} (${Math.round((low / Math.max(1, tasks.length)) * 100)}%)</span>
        </div>
        <div style="height:10px;background:var(--bg-subtle);border-radius:6px;overflow:hidden;">
          <div style="width:${(low / maxPri) * 100}%;height:100%;background:var(--success);transition:width 0.4s ease;"></div>
        </div>
      </div>
    </div>
  `;

  // Chart 2: Completion Progress Circle (SVG)
  const rate = stats.completion_rate || 0;
  const strokeDash = (rate / 100) * 283;
  $("chart-completion").innerHTML = `
    <div style="display:flex;flex-direction:column;align-items:center;gap:10px;">
      <svg width="120" height="120" viewBox="0 0 100 100">
        <circle cx="50" cy="50" r="45" fill="none" stroke="var(--border)" stroke-width="8"/>
        <circle cx="50" cy="50" r="45" fill="none" stroke="var(--primary)" stroke-width="8"
          stroke-dasharray="283" stroke-dashoffset="${283 - strokeDash}"
          stroke-linecap="round" transform="rotate(-90 50 50)" style="transition:stroke-dashoffset 0.6s ease;"/>
        <text x="50" y="55" font-size="18" font-weight="700" text-anchor="middle" fill="currentColor">${rate}%</text>
      </svg>
      <span style="font-size:0.82rem;color:var(--text-muted);">${stats.completed_tasks} of ${stats.total_tasks} Tasks Completed</span>
    </div>
  `;

  // Chart 3: Workload Minutes
  const totalMins = tasks.reduce((acc, t) => acc + (t.status === "pending" ? t.duration_minutes : 0), 0);
  const doneMins = tasks.reduce((acc, t) => acc + (t.status === "done" ? t.duration_minutes : 0), 0);
  $("chart-workload").innerHTML = `
    <div style="display:flex;flex-direction:column;gap:12px;width:100%;text-align:center;">
      <div style="font-size:2rem;font-weight:800;color:var(--primary);">${Math.round(totalMins / 60 * 10) / 10} hrs</div>
      <span style="font-size:0.84rem;color:var(--text-muted);">Total Pending Workload (${totalMins} minutes)</span>
      <div style="font-size:0.8rem;color:var(--success);font-weight:600;">✓ ${Math.round(doneMins / 60 * 10) / 10} hrs of tasks completed to date</div>
    </div>
  `;

  // Insights
  $("analytics-insights").innerHTML = `
    <div class="insight-item">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4"/></svg>
      <div class="insight-text">
        <strong>Conflict Elimination:</strong> ${stats.conflicts_count > 0 ? `${stats.conflicts_count} overlapping event(s) detected. Adjust start times to maintain an efficient day.` : "Schedule has zero conflicts! Perfect execution alignment."}
      </div>
    </div>
    <div class="insight-item">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
      <div class="insight-text">
        <strong>Urgency Buffer:</strong> ${stats.overdue_tasks > 0 ? `${stats.overdue_tasks} overdue task(s) are given a +50 ranking boost to clear your backlog.` : "No tasks are overdue. You are working ahead of deadlines!"}
      </div>
    </div>
  `;
}

// ==================== AI Assistant Chat ====================
$("chat-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("chat-input");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  sendChatPrompt(text);
});

async function sendChatPrompt(promptText) {
  const container = $("chat-messages");
  if (!container) return;

  // Append User message
  const userBubble = document.createElement("div");
  userBubble.className = "chat-bubble bubble-user";
  userBubble.innerHTML = `<div class="bubble-content">${esc(promptText)}</div>`;
  container.appendChild(userBubble);
  container.scrollTop = container.scrollHeight;

  // Append Loading indicator
  const loadingBubble = document.createElement("div");
  loadingBubble.className = "chat-bubble bubble-ai";
  loadingBubble.innerHTML = `<div class="bubble-content"><em>SmartDay AI is analyzing your schedule...</em></div>`;
  container.appendChild(loadingBubble);
  container.scrollTop = container.scrollHeight;

  try {
    const data = await apiFetch("/api/assistant/chat", {
      method: "POST",
      body: JSON.stringify({ message: promptText }),
    });

    // Format Markdown-like text into HTML
    let formattedReply = esc(data.reply)
      .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.*?)\*/g, "<em>$1</em>")
      .replace(/`(.*?)`/g, "<code>$1</code>")
      .replace(/\n\n/g, "<br><br>")
      .replace(/\n/g, "<br>");

    loadingBubble.innerHTML = `<div class="bubble-content">${formattedReply}</div>`;
  } catch (err) {
    loadingBubble.innerHTML = `<div class="bubble-content text-danger">Assistant error: ${esc(err.message)}</div>`;
  }
  container.scrollTop = container.scrollHeight;
}

// ==================== Real-Time Notifications & Polling (Feature 2) ====================
async function pollNotifications() {
  if (!State.token) return;
  try {
    const res = await apiFetch("/api/notifications/poll");
    const dueList = res.notifications || [];

    if (dueList.length > 0) {
      // Filter out any IDs already played in this or other tabs
      const freshItems = dueList.filter((n) => !State.playedNotificationIds.has(n.id));

      if (freshItems.length > 0) {
        // Play notification sound exactly ONCE for this batch
        if (res.sound_enabled && State.settings.sound_enabled) {
          SoundEngine.playChime(res.sound_volume ?? State.settings.sound_volume);
        }

        // Show in-app toasts & desktop notifications
        freshItems.forEach((n) => {
          State.playedNotificationIds.add(n.id);
          showToast({
            id: n.id,
            taskId: n.task_id,
            title: n.title,
            message: n.message,
            time: n.scheduled_notification_time,
            type: n.notification_type,
          });

          // Browser Desktop Notification
          showBrowserNotification(n.title, n.message, n.task_id);
        });

        // Persist and broadcast to other open tabs
        sessionStorage.setItem("smartday_played_sounds", JSON.stringify(Array.from(State.playedNotificationIds)));
        if (notifChannel) {
          notifChannel.postMessage({ type: "REMINDER_DELIVERED", ids: freshItems.map((n) => n.id) });
        }

        // Refresh notification records and dashboard badge
        await loadNotifications();
      }
    }
  } catch (err) {
    // Fail silently on poll network blip
  }
}

// In-App Toast Popup
function showToast({ id, taskId, title, message, time, type = "reminder" }) {
  const container = $("toast-container");
  if (!container) return;

  const toast = document.createElement("div");
  toast.className = `toast-item toast-${type}`;
  toast.id = `toast-${id || Date.now()}`;

  const timeStr = time ? fmtTime(time) : "Now";

  toast.innerHTML = `
    <div class="toast-header">
      <div class="toast-title-wrap">
        <span class="toast-badge">${type.toUpperCase()}</span>
        <span class="toast-title">${esc(title)}</span>
      </div>
      <span class="toast-time">${timeStr}</span>
    </div>
    <div class="toast-msg">${esc(message)}</div>
    <div class="toast-actions">
      ${taskId ? `<button class="toast-btn toast-btn-primary" onclick="openTaskFromNotif(${taskId}, '${toast.id}')">Open Task</button>` : ""}
      ${taskId ? `<button class="toast-btn" onclick="completeTaskFromNotif(${taskId}, '${toast.id}')">Mark Complete</button>` : ""}
      <button class="toast-btn toast-btn-dismiss" onclick="dismissToast('${toast.id}')">Dismiss</button>
    </div>
  `;

  container.appendChild(toast);
  // Animate enter
  requestAnimationFrame(() => toast.classList.add("show"));

  // Auto-dismiss after 14 seconds
  setTimeout(() => dismissToast(toast.id), 14000);
}

function dismissToast(toastId) {
  const el = $(toastId);
  if (!el) return;
  el.classList.remove("show");
  setTimeout(() => el.remove(), 400);
}

function openTaskFromNotif(taskId, toastId) {
  dismissToast(toastId);
  switchView("tasks");
  editTaskModal(taskId);
}

function completeTaskFromNotif(taskId, toastId) {
  dismissToast(toastId);
  completeTask(taskId);
}

// ==================== Web Push, Service Worker & Browser Notification API ====================
function urlBase64ToUint8Array(base64String) {
  const clean = String(base64String || "")
    .trim()
    .replace(/^["']+|["']+$/g, "")
    .replace(/\s+/g, "");
  if (!clean || !/^[A-Za-z0-9\-_+/=]+$/.test(clean)) {
    throw new Error("Invalid VAPID public key encoding received from server.");
  }

  const normalized = clean.replace(/-/g, "+").replace(/_/g, "/").replace(/=+$/, "");
  const padding = "=".repeat((4 - (normalized.length % 4)) % 4);
  let rawData;
  try {
    rawData = window.atob(normalized + padding);
  } catch (e) {
    throw new Error("VAPID public key could not be base64-decoded.");
  }

  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }

  if (outputArray.length === 32) {
    throw new Error(
      "Invalid VAPID public key: decoded to 32 bytes (looks like a private key instead of a 65-byte uncompressed public key)."
    );
  }
  if (outputArray.length !== 65) {
    throw new Error(
      `Invalid VAPID public key length (${outputArray.length} bytes; expected 65 uncompressed P-256 bytes).`
    );
  }
  if (outputArray[0] !== 0x04) {
    throw new Error(
      "Invalid VAPID public key format (expected uncompressed ECDSA P-256 point starting with 0x04)."
    );
  }
  return outputArray;
}

function uint8ArraysEqual(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

function detectClientPlatform() {
  const ua = navigator.userAgent.toLowerCase();
  if (ua.includes("android")) return "android";
  if (ua.includes("iphone") || ua.includes("ipad")) return "ios";
  if (ua.includes("windows")) return "windows";
  if (ua.includes("mac")) return "macos";
  if (ua.includes("linux")) return "linux";
  return "unknown";
}

function detectClientDeviceLabel() {
  const ua = navigator.userAgent.toLowerCase();
  const plat = detectClientPlatform();
  const platLabel = plat === "windows" ? "Windows 11/10" : plat === "android" ? "Android" : plat.toUpperCase();
  let browser = "Browser";
  if (ua.includes("edg/")) browser = "Edge";
  else if (ua.includes("chrome/")) browser = "Chrome";
  else if (ua.includes("firefox/")) browser = "Firefox";
  else if (ua.includes("safari/")) browser = "Safari";
  return `${platLabel} — ${browser}`;
}

async function initServiceWorkerAndPushUI() {
  // Listen for notification clicks when a tab is already open
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (event) => {
      if (event.data && event.data.type === "OPEN_TASK_FROM_PUSH" && event.data.task_id) {
        switchView("tasks");
        editTaskModal(parseInt(event.data.task_id, 10));
      }
    });

    try {
      State.swRegistration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
      State.pushSubscription = await State.swRegistration.pushManager.getSubscription();
    } catch (err) {
      console.warn("Service worker registration error:", err);
    }
  }

  await refreshPushStatusUI();
}

async function refreshPushStatusUI() {
  const permEl = $("browser-perm-status");
  const swEl = $("sw-status");
  const subEl = $("push-sub-status");
  const vapidEl = $("vapid-server-status");
  const bannerEl = $("browser-perm-banner");
  const enableBtn = $("btn-enable-push");
  const disableBtn = $("btn-disable-push");
  const devicesEl = $("push-devices-list");

  const supported = "Notification" in window && "serviceWorker" in navigator && "PushManager" in window;
  const perm = "Notification" in window ? Notification.permission : "unsupported";

  if (permEl) {
    permEl.textContent = perm === "granted" ? "Granted (Allowed)" : perm === "denied" ? "Denied (Blocked in browser)" : perm === "default" ? "Not requested yet" : "Unsupported";
  }
  if (swEl) {
    swEl.textContent = State.swRegistration ? "Registered (/sw.js)" : ("serviceWorker" in navigator ? "Not registered" : "Unsupported");
  }

  let serverStatus = { vapid_configured: false, vapid_error: null, subscriptions: [], active_subscription_count: 0 };
  try {
    const [vapidRes, statusRes] = await Promise.all([
      apiFetch("/api/push/vapid-public-key"),
      apiFetch("/api/push/status"),
    ]);
    State.vapidPublicKey = vapidRes.public_key;
    State.vapidConfigured = Boolean(vapidRes.configured);
    State.vapidError = vapidRes.error || statusRes.vapid_error || null;
    serverStatus = statusRes;
  } catch (err) {
    console.warn("Could not fetch push status:", err);
  }

  if (vapidEl) {
    vapidEl.textContent = State.vapidConfigured
      ? "Configured (Ready)"
      : State.vapidError
      ? "Invalid VAPID config"
      : "Missing VAPID keys";
  }

  if (State.swRegistration) {
    try {
      State.pushSubscription = await State.swRegistration.pushManager.getSubscription();
    } catch (e) {}
  }

  const isSubscribedLocally = Boolean(State.pushSubscription);
  if (subEl) {
    if (!supported) subEl.textContent = "Not supported in browser";
    else subEl.textContent = isSubscribedLocally ? "Subscribed (Active)" : "Not subscribed";
  }

  if (enableBtn) enableBtn.style.display = isSubscribedLocally ? "none" : "inline-flex";
  if (disableBtn) disableBtn.style.display = isSubscribedLocally ? "inline-flex" : "none";

  // Show prompt banner only when permission isn't granted/denied or device isn't subscribed yet
  if (bannerEl) {
    if (supported && perm !== "denied" && (!isSubscribedLocally || perm === "default") && State.vapidConfigured) {
      bannerEl.style.display = "flex";
    } else {
      bannerEl.style.display = "none";
    }
  }

  if (devicesEl) {
    const subs = serverStatus.subscriptions || [];
    const errorNotice = !State.vapidConfigured && State.vapidError
      ? `<div class="setting-desc" style="color:#dc2626;margin-bottom:8px;"><strong>Server VAPID Error:</strong> ${esc(State.vapidError)}</div>`
      : "";
    if (subs.length === 0) {
      devicesEl.innerHTML = `${errorNotice}<div class="setting-desc">No devices subscribed yet. Click <strong>Enable Notifications</strong> above on your Windows PC or Android phone.</div>`;
    } else {
      devicesEl.innerHTML = errorNotice + subs.map((s) => `
        <div class="push-device-item">
          <div>
            <strong>${esc(s.device_label)}</strong>
            <span class="badge badge-pending" style="margin-left:6px;">${esc(s.platform)}</span>
            <div class="setting-desc">Added: ${fmtDateTime(s.created_at)}${s.last_used_at ? ` • Last push: ${fmtDateTime(s.last_used_at)}` : ""}</div>
          </div>
          <button type="button" class="btn-sm btn-outline-danger" onclick="removePushDevice(${s.id})">Remove</button>
        </div>
      `).join("");
    }
  }
}

function checkBrowserPermBanner() {
  refreshPushStatusUI();
}

function dismissPermBanner() {
  $("browser-perm-banner").style.display = "none";
}

async function enablePushNotifications() {
  if (!("Notification" in window) || !("serviceWorker" in navigator) || !("PushManager" in window)) {
    alert("Web Push notifications are not supported in this browser. Try Chrome, Edge, or Android Chrome.");
    return;
  }

  try {
    // Only request permission in response to user click
    const perm = await Notification.requestPermission();
    if (perm !== "granted") {
      await refreshPushStatusUI();
      showToast({
        title: "Permission Not Granted",
        message: perm === "denied"
          ? "Notifications are blocked in your browser site settings. Allow notifications for this site to enable alerts."
          : "Notification permission prompt was dismissed.",
        type: "conflict",
      });
      return;
    }

    if (!State.swRegistration) {
      State.swRegistration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    }
    await navigator.serviceWorker.ready;

    const vapidRes = await apiFetch("/api/push/vapid-public-key");
    if (!vapidRes.configured || !vapidRes.public_key) {
      showToast({
        title: "Server VAPID Configuration Error",
        message: vapidRes.error || "Browser permission granted, but VAPID keys are not set on the server yet.",
        type: "conflict",
      });
      await refreshPushStatusUI();
      return;
    }

    let applicationServerKey;
    try {
      applicationServerKey = urlBase64ToUint8Array(vapidRes.public_key);
    } catch (keyErr) {
      showToast({
        title: "Invalid VAPID Public Key",
        message: keyErr.message,
        type: "overdue",
      });
      await refreshPushStatusUI();
      return;
    }

    let sub = await State.swRegistration.pushManager.getSubscription();
    if (sub && sub.options && sub.options.applicationServerKey) {
      const existingKey = new Uint8Array(sub.options.applicationServerKey);
      if (!uint8ArraysEqual(existingKey, applicationServerKey)) {
        // Server VAPID keys changed or were corrected; replace stale browser subscription cleanly
        await sub.unsubscribe();
        sub = null;
      }
    }
    if (!sub) {
      sub = await State.swRegistration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey,
      });
    }

    State.pushSubscription = sub;
    const subJson = sub.toJSON();

    await apiFetch("/api/push/subscribe", {
      method: "POST",
      body: JSON.stringify({
        endpoint: subJson.endpoint,
        keys: subJson.keys,
        expirationTime: subJson.expirationTime || null,
        device_label: detectClientDeviceLabel(),
        platform: detectClientPlatform(),
      }),
    });

    await refreshPushStatusUI();
    showToast({
      title: "System Push Enabled!",
      message: "This device will now receive task and deadline notifications even when the webpage is closed.",
      type: "success",
    });
  } catch (err) {
    console.error("Push subscription error:", err);
    const msg = String(err && err.message ? err.message : err);
    const friendlyMsg = msg.toLowerCase().includes("applicationserverkey")
      ? "The server VAPID_PUBLIC_KEY is invalid for PushManager. Ensure Render uses an unpadded 87-char base64url public key generated by generate_vapid.py."
      : msg;
    showToast({ title: "Push Setup Failed", message: friendlyMsg, type: "overdue" });
  }
}

async function requestBrowserNotificationPermission() {
  return enablePushNotifications();
}

async function disablePushOnThisDevice() {
  try {
    const sub = State.pushSubscription || (State.swRegistration ? await State.swRegistration.pushManager.getSubscription() : null);
    const endpoint = sub ? sub.endpoint : null;
    if (sub) {
      await sub.unsubscribe();
    }
    await apiFetch("/api/push/unsubscribe", {
      method: "POST",
      body: JSON.stringify({ endpoint }),
    });
    State.pushSubscription = null;
    await refreshPushStatusUI();
    showToast({ title: "Unsubscribed", message: "Push notifications disabled for this device.", type: "reminder" });
  } catch (err) {
    showToast({ title: "Error", message: err.message, type: "overdue" });
  }
}

async function removePushDevice(subscriptionId) {
  try {
    await apiFetch(`/api/push/subscriptions/${subscriptionId}`, { method: "DELETE" });
    await refreshPushStatusUI();
    showToast({ title: "Device Removed", message: "Device push subscription deleted.", type: "reminder" });
  } catch (err) {
    showToast({ title: "Error", message: err.message, type: "overdue" });
  }
}

async function sendTestPushNotification() {
  try {
    const res = await apiFetch("/api/push/test", { method: "POST" });
    if (res.sent > 0) {
      showToast({
        title: "Test Push Sent",
        message: `Delivered to ${res.sent} active device(s). Check your Windows/Android notification tray.`,
        type: "success",
      });
    } else {
      showToast({
        title: "Push Delivery Warning",
        message: (res.errors && res.errors.join("; ")) || "No active devices received the push.",
        type: "conflict",
      });
    }
    await refreshPushStatusUI();
  } catch (err) {
    showToast({ title: "Test Push Failed", message: err.message, type: "overdue" });
  }
}

function showBrowserNotification(title, body, taskId = null) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  try {
    const notif = new Notification(title, {
      body,
      tag: `smartday-task-${taskId || Date.now()}`,
    });
    notif.onclick = () => {
      window.focus();
      switchView("scheduler");
    };
  } catch (e) {
    console.warn("Desktop notification display error:", e);
  }
}

// Notification Center Loading
async function loadNotifications() {
  try {
    const list = await apiFetch(`/api/notifications?filter=${State.notifFilter}`);
    State.notifications = list;
    renderNotificationCenter();
    renderNotifDropdown();
    updateNotificationBadge();
  } catch (err) {
    console.error("Notifications load error:", err);
  }
}

function filterNotifications(filterMode) {
  State.notifFilter = filterMode;
  document.querySelectorAll("[data-notif-filter]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.notifFilter === filterMode);
  });
  loadNotifications();
}

function renderNotificationCenter() {
  const container = $("notif-center-list");
  const emptyState = $("notif-empty-state");
  if (!container) return;

  const list = State.notifications;
  if (list.length === 0) {
    container.innerHTML = "";
    emptyState.style.display = "flex";
    return;
  }

  emptyState.style.display = "none";
  container.innerHTML = list.map((n) => {
    const isUnread = n.status === "delivered";
    return `
      <div class="notif-card ${isUnread ? "unread" : ""} card-${n.notification_type}">
        <div class="notif-icon-col">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:18px;height:18px;"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
        </div>
        <div class="notif-main-col">
          <div class="notif-card-title">${esc(n.title)}</div>
          <div class="notif-card-msg">${esc(n.message)}</div>
          <div class="notif-card-meta">
            Scheduled: ${fmtDateTime(n.scheduled_notification_time)} • Status: <strong>${n.status.toUpperCase()}</strong>
          </div>
        </div>
        <div class="notif-actions-col">
          ${isUnread ? `<button class="btn-sm btn-outline" onclick="markNotificationRead(${n.id})">Mark Read</button>` : ""}
          ${n.task_id ? `<button class="btn-sm btn-primary" onclick="openTaskFromNotif(${n.task_id}, '')">View Task</button>` : ""}
          <button class="btn-sm btn-outline-danger" onclick="dismissNotificationRecord(${n.id})">✕</button>
        </div>
      </div>
    `;
  }).join("");
}

function renderNotifDropdown() {
  const listEl = $("dropdown-notif-list");
  if (!listEl) return;

  const delivered = State.notifications.filter((n) => n.status === "delivered" || n.status === "pending").slice(0, 6);
  if (delivered.length === 0) {
    listEl.innerHTML = `<div style="padding:16px;text-align:center;font-size:0.82rem;color:var(--text-muted);">No new notifications</div>`;
    return;
  }

  listEl.innerHTML = delivered.map((n) => `
    <div class="dropdown-notif-item ${n.status === "delivered" ? "unread" : ""}" onclick="markNotificationRead(${n.id})">
      <strong style="font-size:0.84rem;">${esc(n.title)}</strong>
      <span style="font-size:0.78rem;color:var(--text-muted);">${esc(n.message)}</span>
      <small style="font-size:0.72rem;color:var(--text-light);margin-top:2px;">${fmtTime(n.scheduled_notification_time)}</small>
    </div>
  `).join("");
}

function updateNotificationBadge(unreadCount = null) {
  let count = unreadCount;
  if (count === null) {
    count = State.notifications.filter((n) => n.status === "delivered").length;
  }
  const badgeHeader = $("header-notif-badge");
  const badgeSidebar = $("sidebar-notif-badge");

  if (badgeHeader) {
    badgeHeader.textContent = count;
    badgeHeader.style.display = count > 0 ? "inline-block" : "none";
  }
  if (badgeSidebar) {
    badgeSidebar.textContent = count;
    badgeSidebar.style.display = count > 0 ? "inline-block" : "none";
  }
}

async function markNotificationRead(notifId) {
  try {
    await apiFetch(`/api/notifications/${notifId}/read`, { method: "PATCH" });
    await loadNotifications();
  } catch (err) {}
}

async function markAllNotificationsRead() {
  try {
    await apiFetch("/api/notifications/mark-all-read", { method: "POST" });
    await loadNotifications();
    showToast({ title: "Notifications", message: "All notifications marked as read.", type: "reminder" });
  } catch (err) {}
}

async function dismissNotificationRecord(notifId) {
  try {
    await apiFetch(`/api/notifications/${notifId}/dismiss`, { method: "PATCH" });
    await loadNotifications();
  } catch (err) {}
}

async function confirmClearNotificationHistory() {
  if (!confirm("Are you sure you want to clear your notification history? Future upcoming reminders will be preserved.")) return;
  try {
    const res = await apiFetch("/api/notifications/clear", { method: "DELETE" });
    showToast({ title: "Cleared", message: `Removed ${res.deleted_count} historic notifications.`, type: "reminder" });
    await loadNotifications();
  } catch (err) {
    alert("Error clearing history: " + err.message);
  }
}

// Sound Testing
function testNotificationSound() {
  const vol = parseFloat($("set-sound-vol").value);
  SoundEngine.playChime(vol);
  showToast({ title: "Sound Check", message: "Playing Web Audio chime at " + Math.round(vol * 100) + "% volume.", type: "reminder" });
}

function updateVolumeLabel(val) {
  $("vol-display").textContent = `${Math.round(val * 100)}%`;
}

// ==================== Profile & Settings Management (Feature 4) ====================
async function handleProfileUpdate(e) {
  e.preventDefault();
  const full_name = $("prof-name").value.trim();
  const email = $("prof-email").value.trim();

  try {
    const res = await apiFetch("/api/auth/profile", {
      method: "PUT",
      body: JSON.stringify({ full_name, email }),
    });
    State.user = res.user;
    $("header-user-name").textContent = res.user.full_name;
    $("dropdown-name").textContent = res.user.full_name;
    $("dropdown-email").textContent = res.user.email;
    showToast({ title: "Profile Saved", message: "Your personal details have been updated.", type: "success" });
  } catch (err) {
    alert("Failed to update profile: " + err.message);
  }
}

async function handlePasswordChange(e) {
  e.preventDefault();
  const current_password = $("prof-curr-pw").value;
  const new_password = $("prof-new-pw").value;
  const conf_password = $("prof-conf-pw").value;

  if (new_password !== conf_password) {
    return alert("New passwords do not match.");
  }
  if (new_password.length < 6) {
    return alert("Password must be at least 6 characters.");
  }

  try {
    await apiFetch("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    });
    $("pw-change-form").reset();
    showToast({ title: "Security Updated", message: "Password updated successfully.", type: "success" });
  } catch (err) {
    alert("Password change error: " + err.message);
  }
}

async function handleSettingsUpdate(e) {
  e.preventDefault();
  const sound_enabled = $("set-sound-enabled").checked;
  const sound_volume = parseFloat($("set-sound-vol").value);
  const notification_enabled = $("set-notif-enabled").checked;
  const reminder_minutes = parseInt($("set-reminder-lead").value, 10);
  const work_start_hour = parseInt($("set-start-hour").value, 10);
  const work_end_hour = parseInt($("set-end-hour").value, 10);
  const timezone = $("set-timezone") ? $("set-timezone").value : (State.settings.timezone || "Asia/Kolkata");
  const theme = $("set-theme").value;

  const payload = {
    sound_enabled,
    sound_volume,
    notification_enabled,
    reminder_minutes,
    work_start_hour,
    work_end_hour,
    timezone,
    theme,
  };

  try {
    const updated = await apiFetch("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    State.settings = updated;
    applyTheme(theme);
    $("sched-work-hours").textContent = `${String(work_start_hour).padStart(2, "0")}:00 - ${String(work_end_hour).padStart(2, "0")}:00`;
    showToast({ title: "Preferences Saved", message: "Your system preferences have been updated in the database.", type: "success" });
    await loadDashboard();
  } catch (err) {
    alert("Error updating settings: " + err.message);
  }
}

function applyTheme(theme) {
  if (theme === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
}

// ==================== Startup ====================
document.addEventListener("DOMContentLoaded", () => {
  initAuth();
  bootstrapApp();
});
