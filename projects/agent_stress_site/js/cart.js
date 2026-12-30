/* js/cart.js — cart page: quantities, remove, subtotal, shipping, total.
   Reads from localStorage; degrades gracefully when the cart is empty
   or the stored value is corrupt. */
(function () {
  "use strict";

  var EO = window.EmberOak;

  var cartBody = document.getElementById("cart-lines");
  var emptyState = document.getElementById("cart-empty");
  var summary = document.getElementById("cart-summary");

  var state = {
    products: [],
    cart: {},
    byId: {}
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
    if (roast === "light") return "Light";
    if (roast === "medium") return "Medium";
    if (roast === "dark") return "Dark";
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
        return data.products;
      });
  }

  // Remove any cart entries whose product is no longer in the catalogue,
  // then persist the cleaned cart.
  function pruneCart() {
    var changed = false;
    Object.keys(state.cart).forEach(function (id) {
      if (!state.byId[id]) {
        delete state.cart[id];
        changed = true;
      }
    });
    if (changed) {
      EO.saveCart(state.cart);
      EO.renderCartCount();
    }
  }

  function renderTotals(subtotal, shipping) {
    var subtotalEl = document.getElementById("cart-subtotal");
    var shippingEl = document.getElementById("cart-shipping");
    var totalEl = document.getElementById("cart-total");
    var note = document.getElementById("shipping-note");

    if (subtotalEl) subtotalEl.textContent = money(subtotal);
    if (shippingEl) {
      shippingEl.textContent = shipping === 0 ? "Free" : money(shipping);
      shippingEl.classList.toggle("is-free", shipping === 0);
    }
    if (totalEl) totalEl.textContent = money(subtotal + shipping);

    if (note) {
      if (subtotal === 0) {
        note.textContent = "Your cart is empty.";
      } else if (shipping === 0) {
        note.textContent = "You've unlocked free shipping.";
      } else {
        note.textContent = "Add " + money(EO.SHIPPING_THRESHOLD - subtotal) + " more for free shipping.";
      }
    }
  }

  function render() {
    if (!cartBody || !summary) return;

    // Drop stale ids before rendering so the table never shows a product we can't price.
    pruneCart();

    var entries = Object.keys(state.cart).map(function (id) {
      return { id: id, qty: state.cart[id] };
    });

    if (entries.length === 0) {
      cartBody.innerHTML = "";
      if (emptyState) emptyState.hidden = false;
      summary.hidden = true;
      renderTotals(0, 0);
      return;
    }

    if (emptyState) emptyState.hidden = true;
    summary.hidden = false;

    var subtotal = 0;
    var html = "";

    entries.forEach(function (entry) {
      var product = state.byId[entry.id];
      if (!product) return;

      var lineTotal = product.price * entry.qty;
      subtotal += lineTotal;

      html +=
        '<tr class="cart-line" data-id="' + escapeHtml(product.id) + '">' +
          "<td>" +
            '<div class="cart-line-head">' +
              '<span class="swatch swatch-' + escapeHtml(product.roast) + '" aria-hidden="true"></span>' +
              "<span>" +
                "<strong>" + escapeHtml(product.name) + "</strong>" +
                '<span class="cart-line-roast">' + roastLabel(product.roast) + " roast</span>" +
              "</span>" +
            "</div>" +
          "</td>" +
          '<td class="cart-line-price">' + money(product.price) + "</td>" +
          '<td class="cart-line-qty">' +
            '<div class="qty-control">' +
              '<button type="button" data-action="dec" data-id="' + escapeHtml(product.id) + '" aria-label="Decrease quantity of ' + escapeHtml(product.name) + '">&minus;</button>' +
              '<span class="qty-value" aria-live="polite">' + entry.qty + "</span>" +
              '<button type="button" data-action="inc" data-id="' + escapeHtml(product.id) + '" aria-label="Increase quantity of ' + escapeHtml(product.name) + '">+</button>' +
            "</div>" +
          "</td>" +
          '<td class="cart-line-total">' + money(lineTotal) + "</td>" +
          '<td class="cart-line-remove">' +
            '<button type="button" class="link-danger" data-action="remove" data-id="' + escapeHtml(product.id) + '">Remove</button>' +
          "</td>" +
        "</tr>";
    });

    cartBody.innerHTML = html;
    renderTotals(subtotal, EO.SHIPPING_THRESHOLD && subtotal >= EO.SHIPPING_THRESHOLD ? 0 : EO.SHIPPING_COST);
  }

  function persist() {
    EO.saveCart(state.cart);
    EO.renderCartCount();
  }

  function changeQty(id, delta) {
    if (!state.cart[id]) return;
    var next = state.cart[id] + delta;
    if (next <= 0) delete state.cart[id];
    else state.cart[id] = next;
    persist();
    render();
  }

  function removeItem(id) {
    if (!state.cart[id]) return;
    delete state.cart[id];
    persist();
    render();
  }

  function handleClick(event) {
    var button = event.target.closest("[data-action]");
    if (!button || !cartBody.contains(button)) return;

    var id = button.getAttribute("data-id");
    var action = button.getAttribute("data-action");

    if (action === "inc") changeQty(id, 1);
    else if (action === "dec") changeQty(id, -1);
    else if (action === "remove") removeItem(id);
  }

  function init() {
    if (!cartBody) return;

    state.cart = EO.getCart();

    fetchProducts()
      .then(function (products) {
        state.products = products;
        state.byId = {};
        products.forEach(function (product) {
          if (product && product.id) state.byId[product.id] = product;
        });
        render();
      })
      .catch(function () {
        if (emptyState) emptyState.hidden = false;
        summary.hidden = true;
        cartBody.innerHTML = "";
      });

    cartBody.addEventListener("click", handleClick);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();