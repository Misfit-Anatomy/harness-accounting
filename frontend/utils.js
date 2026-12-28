/**
 * harness. Accounting & Bookkeeping — Shared Utilities & Formatting Helpers
 * Single source of truth for currency, number, date, HTML escaping, status chips, and API helpers.
 * Loaded before app.js so all views and event handlers have guaranteed access.
 */

(function (global) {
  "use strict";

  const CURRENCY_SYMBOLS = {
    ZMW: "K ",
    USD: "$",
    ZAR: "R ",
    BWP: "P ",
    KES: "KSh ",
    GBP: "£",
    EUR: "€",
  };

  /**
   * Resolves the active currency code from global app state when a currency code is not explicitly passed.
   */
  function getActiveCurrencyCode() {
    try {
      if (typeof state !== "undefined" && state) {
        if (state.workspaceLevel === "firm") {
          return (state.firmMeta && state.firmMeta.home_currency) || "ZMW";
        }
        if (state.workspaceLevel === "my_firm" && state.myFirm && state.myFirm.currency) {
          return state.myFirm.currency;
        }
        if (state.activeClient && state.activeClient.currency) {
          return state.activeClient.currency;
        }
      }
    } catch (_) {
      // Ignore state lookup errors and fall back to ZMW
    }
    return "ZMW";
  }

  /**
   * Returns the display prefix for a currency code (e.g. ZMW -> "K ", USD -> "$").
   */
  function getCurrencyPrefix(currencyCode) {
    try {
      const code = String(currencyCode || getActiveCurrencyCode() || "ZMW")
        .trim()
        .toUpperCase();
      return CURRENCY_SYMBOLS[code] || (code ? `${code} ` : "K ");
    } catch (_) {
      return "K ";
    }
  }

  /**
   * Safely parses any input into a finite number, returning 0 for null, undefined, NaN, or invalid strings.
   */
  function toSafeNumber(val) {
    if (val === null || val === undefined || val === "") return 0;
    const n = typeof val === "number" ? val : Number(String(val).replace(/,/g, ""));
    return Number.isFinite(n) ? n : 0;
  }

  /**
   * Formats a number with 2 decimals and thousands separators. Never throws.
   * Handles null/undefined/NaN as "0.00".
   */
  function fmtNumber(val) {
    try {
      const num = toSafeNumber(val);
      return new Intl.NumberFormat("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(num);
    } catch (_) {
      return "0.00";
    }
  }

  /**
   * Formats a monetary amount with currency symbol (ZMW -> "K", USD -> "$"),
   * always 2 decimals with thousands separators, negative values with a minus sign,
   * and handles null/undefined/NaN as 0.00 without throwing.
   *
   * @param {number|string|null|undefined} amount
   * @param {string} [currency] - Currency code e.g. "ZMW" or "USD"
   * @returns {string}
   */
  function fmtMoney(amount, currency) {
    try {
      const num = toSafeNumber(amount);
      const isNeg = num < -0.00001;
      const absFormatted = new Intl.NumberFormat("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(Math.abs(num));
      const prefix = getCurrencyPrefix(currency);
      return isNeg ? `-${prefix}${absFormatted}` : `${prefix}${absFormatted}`;
    } catch (_) {
      return "K 0.00";
    }
  }

  /**
   * Formats a monetary amount with an explicit + or − sign prefix. Never throws.
   */
  function fmtSignedMoney(amount, isPositive, currency) {
    try {
      const num = toSafeNumber(amount);
      const absFormatted = new Intl.NumberFormat("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(Math.abs(num));
      const prefix = getCurrencyPrefix(currency);
      if (Math.abs(num) < 0.004) {
        return `${prefix}${absFormatted}`;
      }
      const positive = isPositive !== undefined ? Boolean(isPositive) : num > 0;
      return positive ? `+${prefix}${absFormatted}` : `-${prefix}${absFormatted}`;
    } catch (_) {
      return "K 0.00";
    }
  }

  /**
   * Backwards-compatible wrapper used by existing client-level views.
   * Delegates to fmtMoney / fmtSignedMoney.
   */
  function fmtCurrency(val, opts) {
    const options = opts || {};
    const currency = options.currency || getActiveCurrencyCode();
    if (options.explicitSign) {
      const num = toSafeNumber(val);
      return fmtSignedMoney(num, num > 0, currency);
    }
    return fmtMoney(val, currency);
  }

  /**
   * Safely formats a date string (YYYY-MM-DD) for display. Never throws.
   */
  function fmtDate(dateStr) {
    try {
      if (!dateStr) return "—";
      const s = String(dateStr).trim();
      if (!s) return "—";
      return s.slice(0, 10);
    } catch (_) {
      return "—";
    }
  }

  /**
   * Formats a financial year-end code ("12-31" -> "31 Dec"). Never throws.
   */
  function formatFyeDisplay(fye) {
    try {
      const raw = String(fye || "12-31").trim();
      const months = {
        "01": "Jan",
        "02": "Feb",
        "03": "Mar",
        "04": "Apr",
        "05": "May",
        "06": "Jun",
        "07": "Jul",
        "08": "Aug",
        "09": "Sep",
        "10": "Oct",
        "11": "Nov",
        "12": "Dec",
      };
      const parts = raw.split("-");
      if (parts.length === 2 && months[parts[0]]) {
        return `${parseInt(parts[1], 10)} ${months[parts[0]]}`;
      }
      return raw;
    } catch (_) {
      return "31 Dec";
    }
  }

  const fmtFye = formatFyeDisplay;

  /**
   * Safely escapes a value for HTML interpolation. Never throws.
   */
  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  const escapeHtml = esc;

  /**
   * Returns a status pill chip HTML string for a client status.
   */
  function getClientStatusChip(status) {
    const st = status || "Active";
    if (st === "Active") return `<span class="chip chip-green">Active</span>`;
    if (st === "Onboarding") return `<span class="chip chip-blue">Onboarding</span>`;
    if (st === "Paused") return `<span class="chip chip-orange">Paused</span>`;
    return `<span class="chip chip-neutral">${esc(st)}</span>`;
  }

  /**
   * Displays a toast notification.
   */
  function showToast(message, isError = false) {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${isError ? "error" : ""}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 3600);
  }

  /**
   * Displays or clears an inline error banner inside a modal dialog.
   */
  function showModalError(bannerId, message) {
    const el = document.getElementById(bannerId);
    if (!el) {
      if (message) showToast(message, true);
      return;
    }
    if (!message) {
      el.textContent = "";
      el.classList.add("hidden");
    } else {
      el.textContent = message;
      el.classList.remove("hidden");
    }
  }

  /**
   * Shared JSON fetch helpers (always relative URLs to prevent 127.0.0.1 vs localhost mismatches).
   */
  function normalizeApiUrl(url) {
    const s = String(url || "").trim();
    if (/^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(\/.*)$/i.test(s)) {
      return s.replace(/^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?/i, "");
    }
    return s.startsWith("/") ? s : `/${s}`;
  }

  async function parseApiResponse(res, fallbackPrefix) {
    const raw = await res.text();
    let data = {};
    if (raw) {
      try {
        data = JSON.parse(raw);
      } catch (_) {
        data = { error: raw.slice(0, 240) };
      }
    }
    if (!res.ok) {
      if (
        res.status === 401 &&
        !String(res.url || "").includes("/api/auth/login") &&
        !String(res.url || "").includes("/api/auth/2fa/verify") &&
        !String(res.url || "").includes("/api/auth/change-password") &&
        typeof global.handleUnauthorizedSession === "function"
      ) {
        global.handleUnauthorizedSession();
      }
      throw new Error(data.error || `${fallbackPrefix} (${res.status})`);
    }
    return data;
  }

  function getCsrfHeader() {
    if (global.__harnessCsrfToken) {
      return { "X-CSRF-Token": String(global.__harnessCsrfToken) };
    }
    return {};
  }

  function getClientHeader() {
    try {
      if (typeof state !== "undefined" && state) {
        if (state.workspaceLevel === "my_firm") return { "X-Client-Id": "my-firm-books" };
        if (state.workspaceLevel === "client" && state.activeClientId) {
          return { "X-Client-Id": String(state.activeClientId) };
        }
      }
    } catch (_) {}
    return {};
  }

  async function apiGet(url) {
    let res;
    try {
      res = await fetch(normalizeApiUrl(url), {
        method: "GET",
        credentials: "same-origin",
        headers: { Accept: "application/json", ...getClientHeader(), ...getCsrfHeader() },
      });
    } catch (_) {
      throw new Error("Unable to reach the local Harness Accounting server. Please ensure the server is running.");
    }
    return parseApiResponse(res, "Request failed");
  }

  async function apiPost(url, body = {}) {
    let res;
    try {
      res = await fetch(normalizeApiUrl(url), {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json", ...getClientHeader(), ...getCsrfHeader() },
        body: JSON.stringify(body),
      });
    } catch (_) {
      throw new Error("Unable to reach the local Harness Accounting server. Please ensure the server is running.");
    }
    return parseApiResponse(res, "Request failed");
  }

  async function apiDelete(url) {
    let res;
    try {
      res = await fetch(normalizeApiUrl(url), {
        method: "DELETE",
        credentials: "same-origin",
        headers: { Accept: "application/json", ...getClientHeader(), ...getCsrfHeader() },
      });
    } catch (_) {
      throw new Error("Unable to reach the local Harness Accounting server. Please ensure the server is running.");
    }
    return parseApiResponse(res, "Delete failed");
  }

  // Export all helpers onto global window scope
  global.getActiveCurrencyCode = getActiveCurrencyCode;
  global.getCurrencyPrefix = getCurrencyPrefix;
  global.toSafeNumber = toSafeNumber;
  global.fmtNumber = fmtNumber;
  global.fmtNum = fmtNumber;
  global.fmtMoney = fmtMoney;
  global.fmtSignedMoney = fmtSignedMoney;
  global.fmtCurrency = fmtCurrency;
  global.formatCurrency = fmtMoney;
  global.fmtDate = fmtDate;
  global.formatFyeDisplay = formatFyeDisplay;
  global.fmtFye = fmtFye;
  global.esc = esc;
  global.escapeHtml = escapeHtml;
  global.getClientStatusChip = getClientStatusChip;
  global.showToast = showToast;
  global.showModalError = showModalError;
  global.apiGet = apiGet;
  global.apiPost = apiPost;
  global.apiDelete = apiDelete;
})(typeof window !== "undefined" ? window : globalThis);
