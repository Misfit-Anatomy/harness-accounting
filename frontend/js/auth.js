/**
 * harness. Authentication, 2FA (TOTP), First-Run Owner Setup,
 * Users & Access (Owner only), and My Account UI.
 * Reuses existing design system tokens and helpers from /utils.js.
 */

window.__harnessUser = null;
window.__harnessCsrfToken = "";
window.__harnessAuthResolved = null;

function getCurrentUser() {
  return window.__harnessUser || null;
}

function isOwner() {
  const u = getCurrentUser();
  return !!u && String(u.role || "").toLowerCase() === "owner";
}

function isReadOnlyUser() {
  const u = getCurrentUser();
  return !!u && String(u.role || "").toLowerCase() === "read_only";
}

function roleLabel(role) {
  switch (String(role || "").toLowerCase()) {
    case "owner":
      return "Owner";
    case "admin":
      return "Admin";
    case "bookkeeper":
      return "Bookkeeper";
    case "read_only":
      return "Read-only";
    case "client_viewer":
      return "Client viewer";
    default:
      return role || "User";
  }
}

function renderSidebarUserBar() {
  const bar = document.getElementById("sidebar-user-bar");
  if (!bar) return;
  const u = getCurrentUser();
  if (!u) {
    bar.classList.add("hidden");
    bar.innerHTML = "";
    return;
  }
  bar.classList.remove("hidden");
  bar.innerHTML = `
    <div class="sidebar-user-meta">
      <div class="sidebar-user-name" title="${esc(u.email)}">${esc(u.name || u.email)}</div>
      <div class="sidebar-user-role">${esc(roleLabel(u.role))}</div>
    </div>
    <div class="sidebar-user-actions">
      <button type="button" class="sidebar-user-btn" onclick="openMyAccountTab()" title="My account">Account</button>
      <button type="button" class="sidebar-user-btn" onclick="performLogout()" title="Sign out">Sign out</button>
    </div>
  `;
}

function applyRoleUiGuards() {
  const u = getCurrentUser();
  const addClientBtn = document.getElementById("btn-new-client");
  if (addClientBtn) {
    addClientBtn.style.display = !u || ["owner", "admin"].includes(u.role) ? "" : "none";
  }
  const quickUploadBtn = document.getElementById("btn-quick-upload");
  const newBtn = document.getElementById("btn-qb-new");
  if (isReadOnlyUser()) {
    if (quickUploadBtn) quickUploadBtn.style.display = "none";
    if (newBtn) newBtn.style.display = "none";
  } else {
    if (quickUploadBtn) quickUploadBtn.style.display = "";
    if (newBtn) newBtn.style.display = "";
  }
  renderSidebarUserBar();
}

function openMyAccountTab() {
  state.firmSettingsTab = "account";
  enterFirmWorkspace("firm-settings");
}

function hideAuthOverlay() {
  const el = document.getElementById("auth-screen-overlay");
  if (el) {
    el.classList.add("hidden");
    el.innerHTML = "";
  }
  const shell = document.querySelector(".app-shell");
  if (shell) shell.classList.remove("auth-blurred");
}

function showAuthOverlay(html) {
  let el = document.getElementById("auth-screen-overlay");
  if (!el) {
    el = document.createElement("div");
    el.id = "auth-screen-overlay";
    el.className = "auth-overlay";
    document.body.appendChild(el);
  }
  el.classList.remove("hidden");
  el.innerHTML = `<div class="auth-card">${html}</div>`;
  const shell = document.querySelector(".app-shell");
  if (shell) shell.classList.add("auth-blurred");
}

function _authHeaderHtml(subtitle) {
  return `
    <div class="auth-brand">harness<span class="auth-brand-dot">.</span></div>
    <p class="auth-subtitle">${esc(subtitle)}</p>
  `;
}

function _authErrHtml(id = "auth-error-msg") {
  return `<div id="${id}" class="form-error-banner hidden" role="alert"></div>`;
}

function _setAuthError(msg, id = "auth-error-msg") {
  const el = document.getElementById(id);
  if (!el) return;
  if (!msg) {
    el.classList.add("hidden");
    el.textContent = "";
  } else {
    el.textContent = msg;
    el.classList.remove("hidden");
  }
}

window.handleUnauthorizedSession = function () {
  window.__harnessUser = null;
  window.__harnessCsrfToken = "";
  renderSidebarUserBar();
  showLoginScreen("Your session has expired. Please sign in again.");
};

function showSetupOwnerScreen() {
  showAuthOverlay(`
    ${_authHeaderHtml("Create your Owner account to secure Harness Accounting.")}
    ${_authErrHtml()}
    <form id="form-setup-owner" class="auth-form" novalidate>
      <div class="form-group">
        <label for="setup-name">Full name</label>
        <input id="setup-name" type="text" class="form-input" autocomplete="name" required placeholder="e.g. Chanda Mulenga" />
      </div>
      <div class="form-group">
        <label for="setup-email">Work email</label>
        <input id="setup-email" type="email" class="form-input" autocomplete="email" required placeholder="owner@practice.co.zm" />
      </div>
      <div class="form-group">
        <label for="setup-password">Password (min 12 characters)</label>
        <input id="setup-password" type="password" class="form-input" autocomplete="new-password" required minlength="12" />
      </div>
      <div class="form-group">
        <label for="setup-password-confirm">Confirm password</label>
        <input id="setup-password-confirm" type="password" class="form-input" autocomplete="new-password" required minlength="12" />
      </div>
      <button type="submit" class="btn btn-primary auth-submit">Create owner account</button>
    </form>
  `);
  document.getElementById("form-setup-owner").addEventListener("submit", async (e) => {
    e.preventDefault();
    _setAuthError("");
    const name = document.getElementById("setup-name").value.trim();
    const email = document.getElementById("setup-email").value.trim();
    const pw = document.getElementById("setup-password").value;
    const pw2 = document.getElementById("setup-password-confirm").value;
    if (pw !== pw2) {
      _setAuthError("Passwords do not match.");
      return;
    }
    try {
      const res = await apiPost("/api/auth/setup-owner", { name, email, password: pw });
      window.__harnessUser = res.user;
      window.__harnessCsrfToken = res.csrf_token || "";
      if (res.mfa_setup_required) {
        showMfaSetupScreen(true);
      } else {
        completeAuthFlow();
      }
    } catch (err) {
      _setAuthError(err.message);
    }
  });
}

function showLoginScreen(noticeMsg = "") {
  showAuthOverlay(`
    ${_authHeaderHtml("Sign in to your practice workspace.")}
    ${noticeMsg ? `<div class="auth-notice">${esc(noticeMsg)}</div>` : ""}
    ${_authErrHtml()}
    <form id="form-login" class="auth-form" novalidate>
      <div class="form-group">
        <label for="login-email">Email</label>
        <input id="login-email" type="email" class="form-input" autocomplete="username" required />
      </div>
      <div class="form-group">
        <label for="login-password">Password</label>
        <input id="login-password" type="password" class="form-input" autocomplete="current-password" required />
      </div>
      <button type="submit" class="btn btn-primary auth-submit">Sign in</button>
    </form>
  `);
  document.getElementById("form-login").addEventListener("submit", async (e) => {
    e.preventDefault();
    _setAuthError("");
    const email = document.getElementById("login-email").value.trim();
    const password = document.getElementById("login-password").value;
    try {
      const res = await apiPost("/api/auth/login", { email, password });
      window.__harnessUser = res.user;
      window.__harnessCsrfToken = res.csrf_token || "";
      if (res.status === "mfa_setup_required") {
        showMfaSetupScreen(true);
      } else if (res.status === "mfa_required") {
        showMfaVerifyScreen();
      } else if (res.must_change_password) {
        showForcePasswordChangeScreen();
      } else {
        completeAuthFlow();
      }
    } catch (err) {
      _setAuthError(err.message);
    }
  });
}

async function showMfaSetupScreen(mandatory = true) {
  showAuthOverlay(`
    ${_authHeaderHtml(mandatory ? "Two-factor authentication is required for your role." : "Set up two-factor authentication.")}
    ${_authErrHtml()}
    <div id="mfa-setup-loading" style="text-align:center; padding:18px; color:var(--text-muted);">Generating authenticator key...</div>
  `);
  try {
    const setup = await apiPost("/api/auth/2fa/setup", {});
    showAuthOverlay(`
      ${_authHeaderHtml("Scan this QR code with your authenticator app.")}
      ${_authErrHtml()}
      <div class="mfa-qr-wrap">${setup.qr_svg}</div>
      <div class="mfa-secret-box">
        <span class="mfa-secret-label">Manual key:</span>
        <code class="mfa-secret-code">${esc(setup.secret)}</code>
      </div>
      <form id="form-mfa-setup" class="auth-form" novalidate>
        <div class="form-group">
          <label for="mfa-setup-code">6-digit verification code</label>
          <input id="mfa-setup-code" type="text" class="form-input" inputmode="numeric" maxlength="6" autocomplete="one-time-code" required placeholder="000000" />
        </div>
        <button type="submit" class="btn btn-primary auth-submit">Verify and enable 2FA</button>
      </form>
      <div class="auth-footer-links">
        <button type="button" class="auth-link-btn" onclick="performLogout()">Sign out</button>
      </div>
    `);
    document.getElementById("form-mfa-setup").addEventListener("submit", async (e) => {
      e.preventDefault();
      _setAuthError("");
      const code = document.getElementById("mfa-setup-code").value.trim();
      try {
        const res = await apiPost("/api/auth/2fa/verify-setup", { code });
        window.__harnessUser = res.user;
        window.__harnessCsrfToken = res.csrf_token || "";
        showRecoveryCodesScreen(res.recovery_codes || [], res.user && res.user.must_change_password);
      } catch (err) {
        _setAuthError(err.message);
      }
    });
  } catch (err) {
    _setAuthError(err.message);
  }
}

function showRecoveryCodesScreen(codes, mustChangePwd = false) {
  const listHtml = codes.map((c) => `<div class="recovery-code-item">${esc(c)}</div>`).join("");
  showAuthOverlay(`
    ${_authHeaderHtml("Save your one-time recovery codes now.")}
    <p class="auth-muted-note">Each code can only be used once if you lose access to your authenticator app. These codes will not be shown again.</p>
    <div class="recovery-codes-grid">${listHtml}</div>
    <button type="button" class="btn btn-secondary auth-submit" style="margin-bottom:8px;" id="btn-copy-recovery">Copy recovery codes</button>
    <button type="button" class="btn btn-primary auth-submit" id="btn-continue-recovery">I have saved these codes</button>
  `);
  document.getElementById("btn-copy-recovery").addEventListener("click", () => {
    if (navigator.clipboard) navigator.clipboard.writeText(codes.join("\n")).catch(() => {});
    showToast("Recovery codes copied.");
  });
  document.getElementById("btn-continue-recovery").addEventListener("click", () => {
    if (mustChangePwd) {
      showForcePasswordChangeScreen();
    } else {
      completeAuthFlow();
    }
  });
}

function showMfaVerifyScreen() {
  showAuthOverlay(`
    ${_authHeaderHtml("Enter the 6-digit code from your authenticator app.")}
    ${_authErrHtml()}
    <form id="form-mfa-verify" class="auth-form" novalidate>
      <div class="form-group">
        <label for="mfa-verify-code">Authenticator or recovery code</label>
        <input id="mfa-verify-code" type="text" class="form-input" autocomplete="one-time-code" required placeholder="000000 or XXXX-XXXX" />
      </div>
      <button type="submit" class="btn btn-primary auth-submit">Verify</button>
    </form>
    <div class="auth-footer-links">
      <button type="button" class="auth-link-btn" onclick="performLogout()">Sign out</button>
    </div>
  `);
  document.getElementById("form-mfa-verify").addEventListener("submit", async (e) => {
    e.preventDefault();
    _setAuthError("");
    const code = document.getElementById("mfa-verify-code").value.trim();
    try {
      const res = await apiPost("/api/auth/2fa/verify", { code });
      window.__harnessUser = res.user;
      window.__harnessCsrfToken = res.csrf_token || "";
      if (res.used_recovery_code) {
        showToast("Signed in with a one-time recovery code.");
      }
      if (res.user && res.user.must_change_password) {
        showForcePasswordChangeScreen();
      } else {
        completeAuthFlow();
      }
    } catch (err) {
      _setAuthError(err.message);
    }
  });
}

function showForcePasswordChangeScreen() {
  showAuthOverlay(`
    ${_authHeaderHtml("Please update your password to continue.")}
    ${_authErrHtml()}
    <form id="form-force-pw" class="auth-form" novalidate>
      <div class="form-group">
        <label for="fpw-current">Current / temporary password</label>
        <input id="fpw-current" type="password" class="form-input" autocomplete="current-password" required />
      </div>
      <div class="form-group">
        <label for="fpw-new">New password (min 12 characters)</label>
        <input id="fpw-new" type="password" class="form-input" autocomplete="new-password" required minlength="12" />
      </div>
      <div class="form-group">
        <label for="fpw-confirm">Confirm new password</label>
        <input id="fpw-confirm" type="password" class="form-input" autocomplete="new-password" required minlength="12" />
      </div>
      <button type="submit" class="btn btn-primary auth-submit">Update password</button>
    </form>
  `);
  document.getElementById("form-force-pw").addEventListener("submit", async (e) => {
    e.preventDefault();
    _setAuthError("");
    const cur = document.getElementById("fpw-current").value;
    const nw = document.getElementById("fpw-new").value;
    const nw2 = document.getElementById("fpw-confirm").value;
    if (nw !== nw2) {
      _setAuthError("New passwords do not match.");
      return;
    }
    try {
      const res = await apiPost("/api/auth/change-password", { current_password: cur, new_password: nw });
      window.__harnessCsrfToken = res.csrf_token || window.__harnessCsrfToken;
      if (window.__harnessUser) window.__harnessUser.must_change_password = false;
      completeAuthFlow();
    } catch (err) {
      _setAuthError(err.message);
    }
  });
}

function completeAuthFlow() {
  hideAuthOverlay();
  applyRoleUiGuards();
  if (typeof window.__harnessAuthResolved === "function") {
    const fn = window.__harnessAuthResolved;
    window.__harnessAuthResolved = null;
    fn();
  } else {
    enterFirmWorkspace("firm-home");
  }
}

async function performLogout() {
  try {
    await apiPost("/api/auth/logout", {});
  } catch (_) {}
  window.__harnessUser = null;
  window.__harnessCsrfToken = "";
  renderSidebarUserBar();
  showLoginScreen("You have been signed out.");
}

async function initAuthGate() {
  return new Promise(async (resolve) => {
    window.__harnessAuthResolved = resolve;
    try {
      const st = await apiGet("/api/auth/status");
      if (st.auth_disabled) {
        window.__harnessUser = null;
        window.__harnessCsrfToken = "";
        completeAuthFlow();
        return;
      }
      if (st.setup_required) {
        showSetupOwnerScreen();
        return;
      }
      if (!st.authenticated) {
        showLoginScreen();
        return;
      }
      window.__harnessUser = st.user;
      window.__harnessCsrfToken = st.csrf_token || "";
      if (st.mfa_setup_required) {
        showMfaSetupScreen(true);
        return;
      }
      if (!st.mfa_verified) {
        showMfaVerifyScreen();
        return;
      }
      if (st.must_change_password) {
        showForcePasswordChangeScreen();
        return;
      }
      completeAuthFlow();
    } catch (err) {
      showLoginScreen(err.message || "Unable to verify session.");
    }
  });
}

// ============================================================================
// Settings > Users & Access (Owner only)
// ============================================================================

async function renderUsersManagementTab(container, tabsHtml) {
  const [usersRes, clientsRes] = await Promise.all([apiGet("/api/users"), apiGet("/api/clients")]);
  const users = usersRes.users || [];
  const allCompanies = [
    ...(clientsRes.my_firm ? [clientsRes.my_firm] : []),
    ...(clientsRes.clients || []),
  ];
  window.__usersCache = users;
  window.__allCompaniesForUsers = allCompanies;

  const rowsHtml = users
    .map((u) => {
      const isUnrestricted = ["owner", "admin"].includes(u.role);
      const clientsLabel = isUnrestricted
        ? "All clients"
        : u.client_ids && u.client_ids.length
        ? `${u.client_ids.length} assigned`
        : "None";
      const statusBadge = u.is_active
        ? `<span class="badge badge-green">Active</span>`
        : `<span class="badge badge-gray">Inactive</span>`;
      const mfaBadge = u.totp_enabled
        ? `<span class="badge badge-green">Enabled</span>`
        : u.requires_2fa
        ? `<span class="badge badge-orange">Required</span>`
        : `<span class="badge badge-gray">Off</span>`;
      const lockNote = u.locked_until ? `<div style="font-size:11px; color:var(--orange-text);">Locked</div>` : "";
      return `
        <tr>
          <td><strong>${esc(u.name)}</strong><div style="font-size:12px; color:var(--text-muted);">${esc(u.email)}</div>${lockNote}</td>
          <td>${esc(roleLabel(u.role))}</td>
          <td>${statusBadge}</td>
          <td>${mfaBadge}</td>
          <td>${esc(clientsLabel)}</td>
          <td style="white-space:nowrap; text-align:right;">
            <button type="button" class="btn btn-secondary btn-sm" onclick="openEditUserModal(${u.id})">Edit</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="ownerResetUserPassword(${u.id}, '${esc(u.email)}')">Reset pwd</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="ownerResetUser2FA(${u.id}, '${esc(u.email)}')">Reset 2FA</button>
          </td>
        </tr>
      `;
    })
    .join("");

  container.innerHTML = `
    ${tabsHtml}
    <div id="user-temp-pwd-banner" class="hidden" style="margin-bottom:16px;"></div>
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Users &amp; Access</div>
          <div class="card-subtitle">Manage practice accounts, roles, client assignments, passwords, and two-factor authentication</div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" onclick="openAddUserModal()">+ Add user</button>
      </div>
      <div class="card-body" style="padding:0;">
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>User</th>
                <th>Role</th>
                <th>Status</th>
                <th>2FA</th>
                <th>Clients</th>
                <th style="text-align:right;">Actions</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>
    </div>
    <dialog id="modal-user-editor" class="modal">
      <form id="form-user-editor" class="modal-card" novalidate>
        <div class="modal-header">
          <h2 id="modal-user-editor-title">Add user</h2>
          <button type="button" class="btn-close" onclick="document.getElementById('modal-user-editor').close()" aria-label="Close">✕</button>
        </div>
        <div class="modal-body" id="modal-user-editor-body"></div>
        <div class="modal-footer">
          <button type="button" class="btn btn-secondary" onclick="document.getElementById('modal-user-editor').close()">Cancel</button>
          <button type="submit" class="btn btn-primary">Save user</button>
        </div>
      </form>
    </dialog>
  `;
}

function _clientCheckboxesHtml(selectedIds) {
  const companies = window.__allCompaniesForUsers || [];
  const selSet = new Set(selectedIds || []);
  return companies
    .map(
      (c) => `
      <label class="checkbox-label" style="display:flex; padding:4px 0;">
        <input type="checkbox" class="ue-client-chk" value="${esc(c.id)}" ${selSet.has(c.id) ? "checked" : ""} />
        <span>${esc(c.name)}</span>
      </label>
    `
    )
    .join("");
}

function _showTempPasswordBanner(email, pwd) {
  const el = document.getElementById("user-temp-pwd-banner");
  if (!el) return;
  el.classList.remove("hidden");
  el.innerHTML = `
    <div class="card" style="border-left:4px solid var(--green); padding:14px 18px; display:flex; align-items:center; justify-content:space-between; gap:12px;">
      <div>
        <strong>Temporary password for ${esc(email)}</strong> (shown once — user must change it at next sign-in):
        <div style="margin-top:4px;"><code style="font-size:15px; font-weight:700; letter-spacing:0.03em;">${esc(pwd)}</code></div>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" onclick="navigator.clipboard && navigator.clipboard.writeText('${esc(pwd)}'); showToast('Temporary password copied.');">Copy</button>
    </div>
  `;
}

function openAddUserModal() {
  const dlg = document.getElementById("modal-user-editor");
  document.getElementById("modal-user-editor-title").textContent = "Add user";
  document.getElementById("modal-user-editor-body").innerHTML = `
    <div id="err-user-editor" class="form-error-banner hidden"></div>
    <div class="form-grid">
      <div class="form-group">
        <label for="ue-name">Full name</label>
        <input id="ue-name" type="text" class="form-input" required />
      </div>
      <div class="form-group">
        <label for="ue-email">Email</label>
        <input id="ue-email" type="email" class="form-input" required />
      </div>
      <div class="form-group">
        <label for="ue-role">Role</label>
        <select id="ue-role" class="form-select">
          <option value="bookkeeper">Bookkeeper</option>
          <option value="read_only">Read-only</option>
          <option value="admin">Admin</option>
          <option value="owner">Owner</option>
          <option value="client_viewer">Client viewer (future portal)</option>
        </select>
      </div>
      <div class="form-group">
        <label for="ue-password">Password (leave blank to auto-generate)</label>
        <input id="ue-password" type="password" class="form-input" minlength="12" placeholder="Min 12 characters" />
      </div>
      <div class="form-group span-2">
        <label>Assigned clients (Owner &amp; Admin always see all)</label>
        <div style="max-height:160px; overflow-y:auto; border:1px solid var(--border); border-radius:8px; padding:8px 12px;">
          ${_clientCheckboxesHtml([])}
        </div>
      </div>
    </div>
  `;
  const form = document.getElementById("form-user-editor");
  form.onsubmit = async (e) => {
    e.preventDefault();
    showModalError("err-user-editor", "");
    const cids = Array.from(document.querySelectorAll(".ue-client-chk:checked")).map((x) => x.value);
    try {
      const res = await apiPost("/api/users", {
        name: document.getElementById("ue-name").value.trim(),
        email: document.getElementById("ue-email").value.trim(),
        role: document.getElementById("ue-role").value,
        password: document.getElementById("ue-password").value || null,
        client_ids: cids,
        must_change_password: true,
      });
      dlg.close();
      await renderCurrentView();
      if (res.temporary_password) {
        _showTempPasswordBanner(res.user.email, res.temporary_password);
      } else {
        showToast(`Created user ${res.user.email}.`);
      }
    } catch (err) {
      showModalError("err-user-editor", err.message);
    }
  };
  dlg.showModal();
}

function openEditUserModal(userId) {
  const u = (window.__usersCache || []).find((x) => x.id === userId);
  if (!u) return;
  const dlg = document.getElementById("modal-user-editor");
  document.getElementById("modal-user-editor-title").textContent = `Edit ${u.name}`;
  document.getElementById("modal-user-editor-body").innerHTML = `
    <div id="err-user-editor" class="form-error-banner hidden"></div>
    <div class="form-grid">
      <div class="form-group">
        <label for="ue-name">Full name</label>
        <input id="ue-name" type="text" class="form-input" value="${esc(u.name)}" required />
      </div>
      <div class="form-group">
        <label for="ue-role">Role</label>
        <select id="ue-role" class="form-select">
          <option value="bookkeeper" ${u.role === "bookkeeper" ? "selected" : ""}>Bookkeeper</option>
          <option value="read_only" ${u.role === "read_only" ? "selected" : ""}>Read-only</option>
          <option value="admin" ${u.role === "admin" ? "selected" : ""}>Admin</option>
          <option value="owner" ${u.role === "owner" ? "selected" : ""}>Owner</option>
          <option value="client_viewer" ${u.role === "client_viewer" ? "selected" : ""}>Client viewer (future portal)</option>
        </select>
      </div>
      <div class="form-group">
        <label class="checkbox-label"><input type="checkbox" id="ue-active" ${u.is_active ? "checked" : ""} /> Active account</label>
      </div>
      <div class="form-group">
        <label class="checkbox-label"><input type="checkbox" id="ue-mcp" ${u.must_change_password ? "checked" : ""} /> Force password change at next login</label>
      </div>
      <div class="form-group span-2">
        <label>Assigned clients (Owner &amp; Admin always see all)</label>
        <div style="max-height:160px; overflow-y:auto; border:1px solid var(--border); border-radius:8px; padding:8px 12px;">
          ${_clientCheckboxesHtml(u.client_ids)}
        </div>
      </div>
    </div>
  `;
  const form = document.getElementById("form-user-editor");
  form.onsubmit = async (e) => {
    e.preventDefault();
    showModalError("err-user-editor", "");
    const cids = Array.from(document.querySelectorAll(".ue-client-chk:checked")).map((x) => x.value);
    try {
      await apiPost("/api/users/update", {
        user_id: u.id,
        name: document.getElementById("ue-name").value.trim(),
        role: document.getElementById("ue-role").value,
        is_active: document.getElementById("ue-active").checked,
        must_change_password: document.getElementById("ue-mcp").checked,
        client_ids: cids,
      });
      dlg.close();
      showToast(`Updated ${u.email}.`);
      await renderCurrentView();
    } catch (err) {
      showModalError("err-user-editor", err.message);
    }
  };
  dlg.showModal();
}

async function ownerResetUserPassword(userId, email) {
  if (!confirm(`Reset password for ${email}? This will sign them out and generate a temporary password.`)) return;
  try {
    const res = await apiPost("/api/users/reset-password", { user_id: userId });
    _showTempPasswordBanner(email, res.temporary_password);
    showToast(`Password reset for ${email}.`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function ownerResetUser2FA(userId, email) {
  if (!confirm(`Reset two-factor authentication for ${email}? This will be logged in the audit trail and revoke their sessions.`)) return;
  try {
    await apiPost("/api/users/reset-2fa", { user_id: userId });
    showToast(`2FA reset for ${email}.`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// My Account (Change Password, 2FA, Active Sessions)
// ============================================================================

async function renderMyAccountTab(container, tabsHtml) {
  const [meRes, sessRes] = await Promise.all([apiGet("/api/auth/me"), apiGet("/api/auth/sessions")]);
  const u = meRes.user;
  const sessions = sessRes.sessions || [];
  window.__harnessUser = u;

  const sessionRows = sessions
    .map(
      (s) => `
      <tr>
        <td>${esc(s.ip_address || "Unknown")} ${s.is_current ? `<span class="badge badge-green">This device</span>` : ""}</td>
        <td style="max-width:260px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${esc(s.user_agent || "")}">${esc(s.user_agent || "Browser")}</td>
        <td>${esc(fmtDate((s.last_seen_at || "").slice(0, 10)))} ${esc((s.last_seen_at || "").slice(11, 16))}</td>
        <td>${esc((s.expires_at || "").slice(0, 16).replace("T", " "))}</td>
      </tr>
    `
    )
    .join("");

  container.innerHTML = `
    ${tabsHtml}
    <div style="display:grid; gap:20px; max-width:820px;">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">My Account</div>
            <div class="card-subtitle">${esc(u.name)} · ${esc(u.email)} · ${esc(roleLabel(u.role))}</div>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="performLogout()">Sign out</button>
        </div>
        <div class="card-body">
          <div id="err-my-account-pw" class="form-error-banner hidden"></div>
          <form id="form-my-pw" class="form-grid" novalidate>
            <div class="form-group">
              <label for="mpw-current">Current password</label>
              <input id="mpw-current" type="password" class="form-input" autocomplete="current-password" required />
            </div>
            <div class="form-group">
              <label for="mpw-new">New password (min 12 characters)</label>
              <input id="mpw-new" type="password" class="form-input" autocomplete="new-password" required minlength="12" />
            </div>
            <div class="form-group span-2" style="display:flex; justify-content:flex-end;">
              <button type="submit" class="btn btn-primary">Change password</button>
            </div>
          </form>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Two-Factor Authentication (TOTP)</div>
            <div class="card-subtitle">${u.totp_enabled ? "Authenticator app is enabled on your account." : "Protect your account with an authenticator app."}</div>
          </div>
          <span class="badge ${u.totp_enabled ? "badge-green" : "badge-orange"}">${u.totp_enabled ? "Enabled" : "Not enabled"}</span>
        </div>
        <div class="card-body">
          ${
            u.totp_enabled
              ? u.requires_2fa
                ? `<div style="font-size:13px; color:var(--text-muted);">Two-factor authentication is mandatory for ${esc(roleLabel(u.role))} accounts. Ask an Owner to reset it if you replace your device.</div>`
                : `<div style="display:flex; gap:10px; align-items:center;"><input id="disable-2fa-pw" type="password" class="form-input" style="max-width:260px;" placeholder="Confirm current password" /><button type="button" class="btn btn-secondary" onclick="disableMy2FA()">Disable 2FA</button></div>`
              : `<button type="button" class="btn btn-primary" onclick="showMfaSetupScreen(false)">Set up authenticator app</button>`
          }
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Active Sessions</div>
            <div class="card-subtitle">Sessions expire after 30 minutes idle or 12 hours total</div>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="logoutAllSessions()">Sign out all devices</button>
        </div>
        <div class="card-body" style="padding:0;">
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>IP Address</th>
                  <th>Browser</th>
                  <th>Last Active</th>
                  <th>Expires (UTC)</th>
                </tr>
              </thead>
              <tbody>${sessionRows}</tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  `;

  document.getElementById("form-my-pw").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-my-account-pw", "");
    try {
      const res = await apiPost("/api/auth/change-password", {
        current_password: document.getElementById("mpw-current").value,
        new_password: document.getElementById("mpw-new").value,
      });
      if (res.csrf_token) window.__harnessCsrfToken = res.csrf_token;
      showToast("Password changed. Other sessions have been signed out.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-my-account-pw", err.message);
    }
  });
}

async function disableMy2FA() {
  const pw = (document.getElementById("disable-2fa-pw") || {}).value || "";
  if (!pw) {
    showToast("Enter your current password to disable 2FA.", true);
    return;
  }
  try {
    await apiPost("/api/auth/2fa/disable", { password: pw });
    showToast("Two-factor authentication disabled.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function logoutAllSessions() {
  if (!confirm("Sign out all active sessions including this browser?")) return;
  try {
    await apiPost("/api/auth/logout-all", {});
  } catch (_) {}
  window.__harnessUser = null;
  window.__harnessCsrfToken = "";
  renderSidebarUserBar();
  showLoginScreen("Signed out of all devices.");
}
