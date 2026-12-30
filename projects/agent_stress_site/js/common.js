/* js/common.js — shared header, footer, theme, and cart badge.
   Included by every page. Safe to run when elements are missing. */
(function () {
  "use strict";

  var CART_KEY = "ember_oak_cart_v1";
  var THEME_KEY = "ember_oak_theme";
  var SHIPPING_THRESHOLD = 40;
  var SHIPPING_COST = 5;

  /* ---------- storage helpers (tolerate bad data) ---------- */

  function readJSON(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      if (!raw) return fallback;
      var value = JSON.parse(raw);
      return value == null ? fallback : value;
    } catch (err) {
      return fallback;
    }
  }

  function writeJSON(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (err) {
      /* storage unavailable (private mode) — fail silently */
    }
  }

  function getCart() {
    var cart = readJSON(CART_KEY, {});
    if (!cart || typeof cart !== "object" || Array.isArray(cart)) return {};
    var clean = {};
    Object.keys(cart).forEach(function (id) {
      var qty = parseInt(cart[id], 10);
      if (isFinite(qty) && qty > 0) clean[id] = qty;
    });
    return clean;
  }

  function saveCart(cart) {
    writeJSON(CART_KEY, cart);
  }

  function setQuantity(id, qty) {
    var cart = getCart();
    if (qty <= 0) delete cart[id];
    else cart[id] = qty;
    saveCart(cart);
    return cart;
  }

  function clearCart() {
    writeJSON(CART_KEY, {});
  }

  function cartCount() {
    var cart = getCart();
    var count = 0;
    Object.keys(cart).forEach(function (id) {
      count += parseInt(cart[id], 10) || 0;
    });
    return count;
  }

  /* ---------- theme ---------- */

  function applyTheme(name) {
    var value = name === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", value);
    try {
      window.localStorage.setItem(THEME_KEY, value);
    } catch (err) {
      /* ignore */
    }
    var toggle = document.getElementById("theme-toggle");
    if (toggle) {
      toggle.setAttribute("aria-label", value === "dark" ? "Switch to light theme" : "Switch to dark theme");
      var label = toggle.querySelector(".theme-label");
      if (label) label.textContent = value === "dark" ? "Light" : "Dark";
    }
  }

  function initTheme() {
    var stored = null;
    try {
      stored = window.localStorage.getItem(THEME_KEY);
    } catch (err) {
      stored = null;
    }
    if (stored !== "light" && stored !== "dark") {
      stored = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    }
    applyTheme(stored);
  }

  /* ---------- header ---------- */

  function renderCartCount() {
    var badges = document.querySelectorAll("[data-cart-count]");
    var count = cartCount();
    Array.prototype.forEach.call(badges, function (badge) {
      badge.textContent = String(count);
      badge.hidden = count === 0;
    });
  }

  function buildHeader() {
    var header = document.getElementById("site-header");
    if (!header) return;

    var path = window.location.pathname.split("/").pop() || "index.html";
    if (path === "") path = "index.html";

    function link(label, href, current) {
      return (
        '<a href="' + href + '"' + (current ? ' class="active" aria-current="page"' : "") + ">" + label + "</a>"
      );
    }

    header.innerHTML =
      '<div class="header-inner">' +
        '<a class="brand" href="index.html" aria-label="Ember &amp; Oak — home">' +
          '<svg class="brand-mark" viewBox="0 0 48 48" aria-hidden="true" focusable="false">' +
            '<circle cx="24" cy="24" r="21" fill="none" stroke="currentColor" stroke-width="2.5" opacity="0.35"/>' +
            '<path d="M24 9c6 0 10 4 10 9 0 5-4 9-10 12-6-3-10-7-10-12 0-5 4-9 10-9Z" fill="currentColor" opacity="0.9"/>' +
            '<path d="M24 15c3 0 5 2 5 5 0 2-2 4-5 6-3-2-5-4-5-6 0-3 2-5 5-5Z" fill="#fff" opacity="0.85"/>' +
          "</svg>" +
          '<span class="brand-text">Ember <span class="amp">&amp;</span> Oak</span>' +
        "</a>" +
        '<button class="nav-toggle" type="button" aria-expanded="false" aria-controls="site-nav">' +
          '<span class="nav-toggle-bars" aria-hidden="true"></span>' +
          '<span class="visually-hidden">Menu</span>' +
        "</button>" +
        '<nav id="site-nav" class="site-nav" aria-label="Main">' +
          link("Home", "index.html", path === "index.html") +
          link("Shop", "shop.html", path === "shop.html") +
          link("Contact", "contact.html", path === "contact.html") +
          '<a class="cart-link" href="cart.html">' +
            "Cart" +
            '<span class="cart-badge" data-cart-count hidden aria-label="cart items">0</span>' +
          "</a>" +
        "</nav>" +
        '<button id="theme-toggle" class="theme-toggle" type="button" aria-label="Switch theme">' +
          '<svg class="theme-icon theme-icon-moon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
            '<path d="M20.4 14.6A8.2 8.2 0 0 1 9.4 3.6a8.2 8.2 0 1 0 11 11Z" fill="currentColor"/>' +
          "</svg>" +
          '<svg class="theme-icon theme-icon-sun" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
            '<circle cx="12" cy="12" r="4" fill="currentColor"/>' +
            '<g stroke="currentColor" stroke-width="1.8" stroke-linecap="round">' +
              '<path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1"/>' +
            "</g>" +
          "</svg>" +
          '<span class="theme-label">Dark</span>' +
        "</button>" +
      "</div>";
  }

  function initNavToggle() {
    var toggle = document.querySelector(".nav-toggle");
    var nav = document.getElementById("site-nav");
    if (!toggle || !nav) return;

    function setOpen(open) {
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      nav.classList.toggle("nav-open", open);
    }

    toggle.addEventListener("click", function () {
      setOpen(!nav.classList.contains("nav-open"));
    });

    nav.addEventListener("click", function (event) {
      if (event.target.closest("a")) setOpen(false);
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") setOpen(false);
    });

    window.addEventListener("resize", function () {
      if (window.innerWidth > 720) setOpen(false);
    });
  }

  /* ---------- footer ---------- */

  function buildFooter() {
    var footer = document.getElementById("site-footer");
    if (!footer) return;

    footer.innerHTML =
      '<div class="footer-inner">' +
        '<div class="footer-brand">' +
          '<p class="footer-name">Ember <span class="amp">&amp;</span> Oak</p>' +
          "<p>Small-batch coffee roasted in the old mill house on the ridge. " +
          "Roasted every Tuesday, shipped every Thursday.</p>" +
        "</div>" +
        '<nav class="footer-nav" aria-label="Footer">' +
          '<a href="index.html">Home</a>' +
          '<a href="shop.html">Shop</a>' +
          '<a href="cart.html">Cart</a>' +
          '<a href="contact.html">Contact</a>' +
        "</nav>" +
        '<p class="footer-note">© <span id="year">2026</span> Ember &amp; Oak Roastery. ' +
        "Free shipping over $40.</p>" +
      "</div>";

    var year = document.getElementById("year");
    if (year) year.textContent = String(new Date().getFullYear());
  }

  /* ---------- contact form (shared validation helpers) ---------- */

  function setFieldError(field, message) {
    if (!field) return;
    var error = field.parentNode ? field.parentNode.querySelector(".field-error") : null;
    if (error) error.textContent = message || "";
    field.setAttribute("aria-invalid", message ? "true" : "false");
  }

  function emailIsValid(value) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value);
  }

  /* ---------- boot ---------- */

  function init() {
    initTheme();
    buildHeader();
    buildFooter();
    initNavToggle();
    renderCartCount();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  /* Expose a few helpers for cart/shop pages. */
  window.EmberOak = {
    CART_KEY: CART_KEY,
    SHIPPING_THRESHOLD: SHIPPING_THRESHOLD,
    SHIPPING_COST: SHIPPING_COST,
    getCart: getCart,
    saveCart: saveCart,
    setQuantity: setQuantity,
    clearCart: clearCart,
    cartCount: cartCount,
    renderCartCount: renderCartCount,
    applyTheme: applyTheme,
    setFieldError: setFieldError,
    emailIsValid: emailIsValid
  };
})();