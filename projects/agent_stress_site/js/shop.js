/* js/shop.js — product grid, roast filters, search, price sort. */
(function () {
  "use strict";

  var EO = window.EmberOak;

  var grid = document.getElementById("product-grid");
  var statusEl = document.getElementById("shop-status");
  var searchInput = document.getElementById("search-input");
  var sortSelect = document.getElementById("sort-select");
  var filterButtons = Array.prototype.slice.call(document.querySelectorAll("[data-roast-filter]"));
  var clearSearchBtn = document.getElementById("clear-search");

  var state = {
    products: [],
    roast: "all",
    query: "",
    sort: "featured"
  };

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

  function fetchProducts() {
    return fetch("data/products.json", { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("Products request failed: " + response.status);
        return response.json();
      })
      .then(function (data) {
        if (!data || !Array.isArray(data.products)) throw new Error("Bad products payload");
        return data.products.filter(function (p) {
          return p && p.id && typeof p.name === "string";
        });
      });
  }

  function visibleProducts() {
    var query = state.query.trim().toLowerCase();

    var filtered = state.products.filter(function (product) {
      if (state.roast !== "all" && product.roast !== state.roast) return false;
      if (!query) return true;
      return (
        product.name.toLowerCase().indexOf(query) !== -1 ||
        product.notes.toLowerCase().indexOf(query) !== -1 ||
        roastLabel(product.roast).toLowerCase().indexOf(query) !== -1
      );
    });

    var sorted = filtered.slice();
    if (state.sort === "price-asc") sorted.sort(function (a, b) { return a.price - b.price; });
    else if (state.sort === "price-desc") sorted.sort(function (a, b) { return b.price - a.price; });
    else if (state.sort === "name") sorted.sort(function (a, b) { return a.name.localeCompare(b.name); });
    else sorted.sort(function (a, b) { return Number(a.id === "oak-ember") - Number(b.id === "oak-ember"); });

    return sorted;
  }

  function productCard(product) {
    return (
      '<article class="product-card">' +
        '<div class="product-art art-' + escapeHtml(product.roast) + '" aria-hidden="true">' +
          '<svg class="art-cup" viewBox="0 0 120 120" focusable="false">' +
            '<path d="M30 42h60v26a30 30 0 0 1-30 30 30 30 0 0 1-30-30V42Z" fill="currentColor" opacity="0.22"/>' +
            '<path d="M90 50h7a14 14 0 0 1 0 28h-7" fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" opacity="0.5"/>' +
            '<path d="M44 20c-4 8 4 12 0 20M62 18c-4 8 4 12 0 20" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" opacity="0.45"/>' +
          "</svg>" +
          '<span class="art-swirl"></span>' +
        "</div>" +
        '<div class="product-body">' +
          '<div class="product-top">' +
            '<span class="roast-tag roast-' + escapeHtml(product.roast) + '">' + roastLabel(product.roast) + "</span>" +
            '<span class="product-price">' + money(product.price) + "</span>" +
          "</div>" +
          "<h3>" + escapeHtml(product.name) + "</h3>" +
          '<p class="product-notes">' + escapeHtml(product.notes) + "</p>" +
          '<button type="button" class="btn btn-add" data-add="' + escapeHtml(product.id) + '">Add to cart</button>' +
        "</div>" +
      "</article>"
    );
  }

  function render() {
    if (!grid) return;

    if (!state.products.length) {
      grid.innerHTML = "";
      if (statusEl) statusEl.textContent = "The roast list could not be loaded. Please try again.";
      return;
    }

    var items = visibleProducts();

    grid.innerHTML = items.map(productCard).join("");

    if (statusEl) {
      if (items.length === 0) {
        statusEl.textContent = "No coffees match that search. Try another name, note, or roast.";
      } else {
        statusEl.textContent = items.length + (items.length === 1 ? " coffee" : " coffees") + " shown";
      }
    }

    if (clearSearchBtn) clearSearchBtn.hidden = !state.query;
  }

  function setRoast(roast, button) {
    state.roast = roast;
    filterButtons.forEach(function (btn) {
      var isActive = btn.getAttribute("data-roast-filter") === roast;
      btn.classList.toggle("is-active", isActive);
      if (isActive) btn.setAttribute("aria-pressed", "true");
      else btn.setAttribute("aria-pressed", "false");
    });
    render();
  }

  function handleClick(event) {
    var addBtn = event.target.closest("[data-add]");
    if (addBtn && grid) {
      var id = addBtn.getAttribute("data-add");
      var product = state.products.filter(function (p) { return p.id === id; })[0];
      if (product) addToCart(product);
      return;
    }

    var filterBtn = event.target.closest("[data-roast-filter]");
    if (filterBtn && filterButtons.indexOf(filterBtn) !== -1) {
      setRoast(filterBtn.getAttribute("data-roast-filter"), filterBtn);
    }
  }

  function addToCart(product) {
    var cart = EO.getCart();
    cart[product.id] = (cart[product.id] || 0) + 1;
    EO.saveCart(cart);
    EO.renderCartCount();

    var button = document.querySelector('[data-add="' + product.id + '"]');
    if (button) {
      var original = button.textContent;
      button.textContent = "Added ✓";
      button.disabled = true;
      window.setTimeout(function () {
        button.textContent = original;
        button.disabled = false;
      }, 1200);
    }
  }

  function init() {
    if (!grid) return;

    filterButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        setRoast(btn.getAttribute("data-roast-filter"), btn);
      });
    });

    if (searchInput) {
      searchInput.addEventListener("input", function () {
        state.query = searchInput.value;
        render();
      });
    }

    if (sortSelect) {
      sortSelect.addEventListener("change", function () {
        state.sort = sortSelect.value;
        render();
      });
    }

    if (clearSearchBtn) {
      clearSearchBtn.addEventListener("click", function () {
        if (searchInput) {
          searchInput.value = "";
          state.query = "";
        }
        render();
        if (searchInput) searchInput.focus();
      });
    }

    if (grid) grid.addEventListener("click", handleClick);

    fetchProducts()
      .then(function (products) {
        state.products = products;
        render();
      })
      .catch(function () {
        if (statusEl) statusEl.textContent = "We could not load the coffees right now. Check your connection and refresh.";
        if (grid) grid.innerHTML = "";
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();