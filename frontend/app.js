const API = ""; // same-origin

let SESSION = null; // { session_id, role, account_id, display_name }

// ---------- Login screen ----------
const roleTabs = document.getElementById("role-tabs");
const customerPanel = document.getElementById("customer-panel");
const internalPanel = document.getElementById("internal-panel");
const accountSelect = document.getElementById("account-select");
let selectedRoleTab = "customer";

roleTabs.addEventListener("click", (e) => {
  const btn = e.target.closest(".tab");
  if (!btn) return;
  [...roleTabs.children].forEach(c => c.classList.remove("active"));
  btn.classList.add("active");
  selectedRoleTab = btn.dataset.role;
  customerPanel.classList.toggle("hidden", selectedRoleTab !== "customer");
  internalPanel.classList.toggle("hidden", selectedRoleTab !== "internal");
});

async function loadAccounts() {
  const res = await fetch(`${API}/api/accounts`);
  const accounts = await res.json();
  accountSelect.innerHTML = accounts.map(
    a => `<option value="${a.account_id}">${a.account_name} &mdash; ${a.plan} (${a.account_id})</option>`
  ).join("");
}
loadAccounts();

document.getElementById("enter-btn").addEventListener("click", async () => {
  let role, account_id = null;
  if (selectedRoleTab === "customer") {
    role = "customer";
    account_id = accountSelect.value;
  } else {
    role = document.getElementById("staff-role-select").value;
  }
  const res = await fetch(`${API}/api/session/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role, account_id }),
  });
  if (!res.ok) {
    alert("Could not start session.");
    return;
  }
  SESSION = await res.json();
  enterConsole();
});

document.getElementById("switch-session-btn").addEventListener("click", () => {
  SESSION = null;
  document.getElementById("console").classList.add("hidden");
  document.getElementById("login-screen").classList.remove("hidden");
  document.getElementById("chat-scroll").innerHTML = `<div class="chat-welcome" id="chat-welcome"></div>`;
});

// ---------- Enter console ----------
function enterConsole() {
  document.getElementById("login-screen").classList.add("hidden");
  document.getElementById("console").classList.remove("hidden");

  const roleLabel = { customer: "Customer", internal_support: "Support Agent", internal_manager: "Support Manager" }[SESSION.role] || SESSION.role;
  document.getElementById("session-role").textContent = roleLabel;
  document.getElementById("session-account").textContent = SESSION.role === "customer" ? SESSION.account_id : SESSION.display_name;

  const isInternal = SESSION.role !== "customer";
  document.getElementById("nav-insights").classList.toggle("hidden", !isInternal);
  document.getElementById("nav-log").classList.toggle("hidden", !isInternal);

  const welcome = document.getElementById("chat-welcome");
  welcome.innerHTML = SESSION.role === "customer"
    ? `Signed in as <b>${SESSION.display_name}</b>. Ask about your orders, shipments, tickets, or policies &mdash; this agent only sees data for your account.`
    : `Signed in as ParcelPilot staff (<b>${roleLabel}</b>). You can look up any account, run calculations, and prepare escalations or ticket actions.`;
}

// ---------- Nav ----------
document.querySelectorAll(".nav-item").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
    document.getElementById(`view-${btn.dataset.view}`).classList.add("active");
    if (btn.dataset.view === "insights") loadInsights();
    if (btn.dataset.view === "log") loadLog();
  });
});

// ---------- Chat ----------
const chatScroll = document.getElementById("chat-scroll");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");

function scrollToBottom() {
  chatScroll.scrollTop = chatScroll.scrollHeight;
}

function addUserMessage(text) {
  const row = document.createElement("div");
  row.className = "msg-row msg-user";
  row.innerHTML = `<div class="msg-bubble-user"></div>`;
  row.querySelector(".msg-bubble-user").textContent = text;
  chatScroll.appendChild(row);
  scrollToBottom();
}

function addTypingIndicator() {
  const row = document.createElement("div");
  row.className = "msg-row msg-agent";
  row.id = "typing-row";
  row.innerHTML = `<div class="msg-avatar">PP</div><div class="typing-dots"><span></span><span></span><span></span></div>`;
  chatScroll.appendChild(row);
  scrollToBottom();
}
function removeTypingIndicator() {
  document.getElementById("typing-row")?.remove();
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function addAgentMessage(reply, trace, pendingAction) {
  const row = document.createElement("div");
  row.className = "msg-row msg-agent";
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble-agent";

  // tool trace stubs, above the reply text
  (trace || []).forEach((t, i) => {
    const stub = document.createElement("div");
    stub.className = "trace-stub";
    stub.innerHTML = `
      <div class="trace-stub-head">
        <span class="chev">&#9656;</span>
        <span class="trace-tag">tool</span>
        <span>${escapeHtml(t.tool)}</span>
      </div>
      <div class="trace-stub-body"></div>`;
    stub.querySelector(".trace-stub-body").textContent =
      `input:  ${JSON.stringify(t.input)}\noutput: ${JSON.stringify(t.output, null, 1)}`;
    stub.querySelector(".trace-stub-head").addEventListener("click", () => stub.classList.toggle("open"));
    bubble.appendChild(stub);
  });

  const textDiv = document.createElement("div");
  textDiv.textContent = reply;
  bubble.appendChild(textDiv);

  row.innerHTML = `<div class="msg-avatar">PP</div>`;
  row.appendChild(bubble);
  chatScroll.appendChild(row);

  if (pendingAction) {
    addActionCard(pendingAction);
  }
  scrollToBottom();
}

function addActionCard(action) {
  const wrap = document.createElement("div");
  wrap.className = "action-card";
  wrap.innerHTML = `
    <div class="action-slip">
      <div class="action-slip-label">Pending confirmation &middot; ${action.confirmation_id}</div>
      <div class="action-slip-summary"></div>
      <div class="action-slip-btns">
        <button class="btn-confirm">Confirm &amp; execute</button>
        <button class="btn-cancel">Cancel</button>
      </div>
    </div>`;
  wrap.querySelector(".action-slip-summary").textContent = action.summary;
  const slip = wrap.querySelector(".action-slip");

  wrap.querySelector(".btn-confirm").addEventListener("click", async () => {
    slip.querySelectorAll("button").forEach(b => b.disabled = true);
    const res = await fetch(`${API}/api/actions/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: SESSION.session_id, confirmation_id: action.confirmation_id }),
    });
    const data = await res.json();
    slip.classList.add("resolved");
    const result = document.createElement("div");
    result.className = "action-slip-result";
    result.textContent = res.ok ? `\u2713 ${data.message}` : `\u2717 ${data.detail || "Could not execute."}`;
    slip.appendChild(result);
    wrap.querySelector(".action-slip-btns").remove();
  });

  wrap.querySelector(".btn-cancel").addEventListener("click", async () => {
    slip.querySelectorAll("button").forEach(b => b.disabled = true);
    await fetch(`${API}/api/actions/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: SESSION.session_id, confirmation_id: action.confirmation_id }),
    });
    slip.classList.add("resolved");
    const result = document.createElement("div");
    result.className = "action-slip-result";
    result.style.color = "var(--text-faint)";
    result.textContent = "Cancelled \u2014 no changes made.";
    slip.appendChild(result);
    wrap.querySelector(".action-slip-btns").remove();
  });

  chatScroll.appendChild(wrap);
  scrollToBottom();
}

chatForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = chatInput.value.trim();
  if (!text || !SESSION) return;
  chatInput.value = "";
  addUserMessage(text);
  addTypingIndicator();

  try {
    const res = await fetch(`${API}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: SESSION.session_id, message: text }),
    });
    removeTypingIndicator();
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      addAgentMessage(err.detail || "Something went wrong.", [], null);
      return;
    }
    const data = await res.json();
    addAgentMessage(data.reply, data.trace, data.pending_action);
  } catch (err) {
    removeTypingIndicator();
    addAgentMessage("Network error \u2014 could not reach the server.", [], null);
  }
});

// ---------- Insights ----------
async function loadInsights() {
  const body = document.getElementById("insights-body");
  body.innerHTML = `<div class="insights-empty">Loading&hellip;</div>`;
  const res = await fetch(`${API}/api/insights?session_id=${SESSION.session_id}`);
  if (!res.ok) { body.innerHTML = `<div class="insights-empty">Could not load signals.</div>`; return; }
  const data = await res.json();
  if (!data.signals.length) { body.innerHTML = `<div class="insights-empty">No signals right now.</div>`; return; }
  body.innerHTML = "";
  data.signals.forEach(s => {
    const card = document.createElement("div");
    card.className = `signal-card ${s.severity}`;
    card.innerHTML = `
      <div class="signal-top">
        <span class="signal-badge">${s.type.replace(/_/g, " ")}</span>
      </div>
      <div class="signal-title"></div>
      <div class="signal-detail"></div>`;
    card.querySelector(".signal-title").textContent = s.title;
    card.querySelector(".signal-detail").textContent = s.detail;
    body.appendChild(card);
  });
}

// ---------- Actions log ----------
async function loadLog() {
  const body = document.getElementById("log-body");
  body.innerHTML = `<div class="log-empty">Loading&hellip;</div>`;
  const res = await fetch(`${API}/api/actions/log?session_id=${SESSION.session_id}`);
  if (!res.ok) { body.innerHTML = `<div class="log-empty">Could not load log.</div>`; return; }
  const data = await res.json();
  if (!data.length) { body.innerHTML = `<div class="log-empty">No actions executed yet.</div>`; return; }
  body.innerHTML = "";
  data.slice().reverse().forEach(a => {
    const row = document.createElement("div");
    row.className = "log-row";
    row.innerHTML = `<b>${a.action_type}</b> on ${a.target_type} ${a.target_id} &middot; account ${a.account_id} &middot; by ${a.requested_by_role} &middot; ${a.executed_at || ""}`;
    body.appendChild(row);
  });
}
