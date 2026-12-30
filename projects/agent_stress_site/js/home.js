/* js/home.js — index page: renders the three featured coffees from
   data/products.json and validates the newsletter form. */
(function () {
  "use strict";

  var FEATURED_IDS = ["oak-ember", "oak-summit", "oak-harbor"];

  function money(value) {
    return "$" + value.toFixed(2);
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function roastLabel(roast) {
    if (roast === "light") return "Light roast";
    if (roast === "medium") return "Medium roast";
    if (roast === "dark") return "Dark roast";
    return "Coffee";
  }

  function featuredCard(product) {
    return (
      '<article class="coffee-card">' +
        '<div class="coffee-art art-' + escapeHtml(product.roast) + '">' +
          '<svg viewBox="0 0 120 120" aria-hidden="true" focusable="false">' +
            '<path d="M30 42h60v26a30 30 0 0 1-30 30 30 30 0 0 1-30-30V42Z" fill="currentColor" opacity="0.22"/>' +
            '<path d="M90 50h7a14 14 0 0 1 0 28h-7" fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" opacity="0.5"/>' +
            '<path d="M44 20c-4 8 4 12 0 20M62 18c-4 8 4 12 0 20" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" opacity="0.45"/>' +
          "</svg>" +
        "</div>" +
        '<div class="coffee-body">' +
          '<span class="roast-tag roast-' + escapeHtml(product.roast) + '">' + roastLabel(product.roast) + "</span>" +
          "<h3>" + escapeHtml(product.name) + "</h3>" +
          '<p class="coffee-notes">' + escapeHtml(product.notes) + "</p>" +
          '<a class="btn btn-secondary btn-sm" href="shop.html">See in the shop</a>' +
        "</div>" +
      "</article>"
    );
  }

  function initFeatured() {
    var grid = document.getElementById("featured-grid");
    if (!grid) return;

    fetch("data/products.json", { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("Products request failed: " + response.status);
        return response.json();
      })
      .then(function (data) {
        if (!data || !Array.isArray(data.products)) throw new Error("Bad products payload");
        var byId = {};
        data.products.forEach(function (product) {
          if (product && product.id) byId[product.id] = product;
        });

        var featured = FEATURED_IDS.map(function (id) { return byId[id]; })
          .filter(function (product) { return product; });

        if (featured.length === 0) {
          grid.innerHTML = '<p class="muted">Featured coffees are unavailable right now.</p>';
          return;
        }

        grid.innerHTML = featured.map(featuredCard).join("");
      })
      .catch(function () {
        grid.innerHTML = '<p class="muted">Featured coffees could not be loaded. Please try again shortly.</p>';
      });
  }

  function initNewsletter() {
    var form = document.getElementById("newsletter-form");
    var status = document.getElementById("newsletter-status");
    if (!form || !status) return;

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var input = form.querySelector("input[type=email]");
      var value = input ? input.value.trim() : "";
      var valid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value);

      if (!valid) {
        status.classList.add("is-error");
        status.textContent = "Please enter a valid email address.";
        if (input) input.focus();
        return;
      }

      status.classList.remove("is-error");
      status.textContent = "You're on the list — watch for this Tuesday's roast.";
      form.reset();
    });
  }

  function init() {
    initFeatured();
    initNewsletter();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();