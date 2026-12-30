// Run with: node smoke.js  (requires jsdom: npm i jsdom --no-save)
"use strict";
const fs = require("fs");
const path = require("path");

const root = __dirname;
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");

let JSDOM, VirtualConsole;
try {
  ({ JSDOM, VirtualConsole } = require("jsdom"));
} catch (e) {
  console.log("jsdom not installed — skipping runtime test.");
  process.exit(0);
}

function loadPage(file, scripts) {
  const html = read(file);
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => errors.push("jsdomError: " + e.message));
  virtualConsole.on("error", (m) => errors.push("console.error: " + m));
  const dom = new JSDOM(html, {
    url: "file:///" + path.join(root, file),
    runScripts: "outside-only",
    pretendToBeVisual: true,
    virtualConsole
  });
  const { window } = dom;

  window.fetch = function (url) {
    const file = String(url).replace(/^\.?\//, "");
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve(JSON.parse(read(file)))
    });
  };

  scripts.forEach((src) => window.eval(read(src)));
  window.dispatchEvent(new window.Event("DOMContentLoaded"));
  return { window, errors };
}

let failed = 0;
function assert(cond, msg) {
  if (!cond) {
    console.error("FAIL:", msg);
    failed = 1;
  } else {
    console.log("ok:", msg);
  }
}
const flush = () => new Promise((r) => setTimeout(r, 20));

(async () => {
  // ---------- Shop ----------
  {
    const { window, errors } = loadPage("shop.html", ["js/common.js", "js/shop.js"]);
    await flush();

    window.localStorage.setItem("ember_oak_cart_v1", "{not json");
    assert(
      window.EmberOak.getCart() && typeof window.EmberOak.getCart() === "object" &&
        Object.keys(window.EmberOak.getCart()).length === 0,
      "bad cart JSON in localStorage degrades to empty cart"
    );

    const reset = () => {
      window.document.getElementById("search-input").value = "";
      window.document.getElementById("search-input").dispatchEvent(new window.Event("input"));
      window.document.getElementById("sort-select").value = "featured";
      window.document.getElementById("sort-select").dispatchEvent(new window.Event("change"));
      window.document.querySelector('[data-roast-filter="all"]').click();
    };

    await flush();
    assert(window.document.querySelectorAll(".product-card").length === 8, "shop renders 8 product cards");
    assert(window.document.querySelector(".product-card h3").textContent === "Ember Emberhouse", "first card is featured coffee");

    window.document.getElementById("search-input").value = "cocoa";
    window.document.getElementById("search-input").dispatchEvent(new window.Event("input"));
    await flush();
    assert(window.document.querySelectorAll(".product-card").length === 3, "search 'cocoa' finds 3 products");

    window.document.getElementById("search-input").value = "zzzz";
    window.document.getElementById("search-input").dispatchEvent(new window.Event("input"));
    await flush();
    assert(window.document.querySelectorAll(".product-card").length === 0, "no-result search shows 0 cards");
    assert(window.document.getElementById("shop-status").textContent.indexOf("No coffees") === 0, "no-results message shown");

    reset();
    window.document.querySelector('[data-roast-filter="dark"]').click();
    await flush();
    assert(window.document.querySelectorAll(".product-card").length === 3, "dark roast filter shows 3 cards");
    window.document.querySelector('[data-roast-filter="medium"]').click();
    await flush();
    assert(window.document.querySelectorAll(".product-card").length === 2, "medium roast filter shows 2 cards");
    window.document.querySelector('[data-roast-filter="light"]').click();
    await flush();
    assert(window.document.querySelectorAll(".product-card").length === 3, "light roast filter shows 3 cards");

    window.document.getElementById("sort-select").value = "price-asc";
    window.document.getElementById("sort-select").dispatchEvent(new window.Event("change"));
    await flush();
    const prices = Array.from(window.document.querySelectorAll(".product-price")).map((el) => parseFloat(el.textContent.replace("$", "")));
    assert(JSON.stringify(prices) === JSON.stringify(prices.slice().sort((a, b) => a - b)), "sort price-asc orders ascending");

    window.document.querySelector('[data-add="oak-summit"]').click();
    assert(window.document.querySelector(".cart-badge").textContent === "1", "add-to-cart increments badge to 1");

    reset();
    assert(errors.length === 0, "shop page has no console errors: " + errors.join(" | "));
  }

  // ---------- Cart ----------
  {
    const { window, errors } = loadPage("cart.html", ["js/common.js", "js/cart.js"]);
    window.localStorage.clear();
    window.eval(read("js/cart.js"));
    window.dispatchEvent(new window.Event("DOMContentLoaded"));
    await flush();

    assert(window.document.getElementById("cart-empty").hidden === false, "empty cart shows empty state");
    assert(window.document.getElementById("cart-summary").hidden === true, "summary hidden when cart is empty");

    window.localStorage.setItem("ember_oak_cart_v1", JSON.stringify({ "oak-ember": 2, "oak-summit": 1 }));
    window.eval(read("js/cart.js"));
    window.dispatchEvent(new window.Event("DOMContentLoaded"));
    await flush();

    assert(window.document.querySelectorAll("#cart-lines .cart-line").length === 2, "cart renders 2 lines");
    assert(window.document.getElementById("cart-subtotal").textContent === "$55.00", "subtotal $55.00, got " + window.document.getElementById("cart-subtotal").textContent);
    assert(window.document.getElementById("cart-shipping").textContent === "Free", "shipping free over $40");
    assert(window.document.getElementById("cart-total").textContent === "$55.00", "total $55.00");

    window.document.querySelector('[data-action="inc"]').click();
    await flush();
    assert(window.document.getElementById("cart-subtotal").textContent === "$73.00", "qty increase recalculates ($73.00)");
    assert(window.EmberOak.cartCount() === 4, "cart count badge = 4");

    window.localStorage.setItem("ember_oak_cart_v1", JSON.stringify({ "oak-ember": 1, "oak-summit": 1 }));
    window.eval(read("js/cart.js"));
    window.dispatchEvent(new window.Event("DOMContentLoaded"));
    await flush();
    assert(window.document.getElementById("cart-subtotal").textContent === "$37.00", "subtotal $37.00");
    assert(window.document.getElementById("cart-shipping").textContent === "$5.00", "shipping $5 under $40");
    assert(window.document.getElementById("cart-total").textContent === "$42.00", "total $42.00");

    window.document.querySelector('[data-action="remove"]').click();
    await flush();
    assert(window.document.querySelectorAll("#cart-lines .cart-line").length === 1, "remove drops one line");

    window.document.querySelector('[data-action="remove"]').click();
    await flush();
    assert(window.document.getElementById("cart-empty").hidden === false, "empty state shown when fully emptied");
    assert(window.document.getElementById("cart-summary").hidden === true, "summary hidden when fully empty");
    assert(window.document.getElementById("cart-total").textContent === "$0.00", "total $0.00 when empty");

    // Corrupt data should not crash the cart page
    window.localStorage.setItem("ember_oak_cart_v1", ["oops", 42].toString());
    window.eval(read("js/cart.js"));
    window.dispatchEvent(new window.Event("DOMContentLoaded"));
    await flush();
    assert(window.document.getElementById("cart-empty").hidden === false, "corrupt cart data falls back to empty state");
    assert(errors.length === 0, "cart page has no console errors: " + errors.join(" | "));
  }

  // ---------- Contact ----------
  {
    const { window, errors } = loadPage("contact.html", ["js/common.js", "js/contact.js"]);
    await flush();

    const form = window.document.getElementById("contact-form");
    const submit = () => form.dispatchEvent(new window.Event("submit", { cancelable: true, bubbles: true }));

    submit();
    await flush();
    assert(window.document.getElementById("field-name").getAttribute("aria-invalid") === "true", "empty name flagged invalid");
    assert(window.document.getElementById("error-name").textContent.length > 0, "name error message shown");
    assert(window.document.getElementById("contact-success").hidden === true, "success hidden on invalid submit");

    window.document.getElementById("field-name").value = "Ana";
    window.document.getElementById("field-email").value = "not-an-email";
    window.document.getElementById("field-topic").value = "brew";
    window.document.getElementById("field-message").value = "How do I store the beans?";
    submit();
    await flush();
    assert(window.document.getElementById("field-email").getAttribute("aria-invalid") === "true", "bad email flagged invalid");
    assert(window.document.getElementById("error-email").textContent.length > 0, "email error message shown");

    window.document.getElementById("field-email").value = "ana@example.com";
    submit();
    await flush();
    assert(window.document.getElementById("contact-success").hidden === false, "valid submit shows success message");
    assert(window.document.getElementById("contact-form").hidden === true, "form hidden after success");

    window.document.getElementById("send-another").click();
    await flush();
    assert(window.document.getElementById("contact-form").hidden === false, "send-another restores the form");
    assert(window.document.getElementById("contact-success").hidden === true, "send-another hides success");
    assert(window.document.getElementById("field-name").value === "", "send-another resets fields");

    submit();
    await flush();
    assert(window.document.getElementById("field-name").getAttribute("aria-invalid") === "true", "reset form is invalid again");

    assert(errors.length === 0, "contact page has no console errors: " + errors.join(" | "));
  }

  // ---------- Home ----------
  {
    const { window, errors } = loadPage("index.html", ["js/common.js"]);
    await flush();

    assert(window.document.getElementById("site-header").children.length > 0, "header injected on home");
    assert(window.document.getElementById("site-footer").children.length > 0, "footer injected on home");
    assert(window.document.getElementById("year").textContent === String(new Date().getFullYear()), "footer year set");
    assert(window.document.querySelectorAll("#site-nav a").length === 4, "nav has 4 links including cart");

    const form = window.document.getElementById("newsletter-form");
    const status = window.document.getElementById("newsletter-status");
    form.dispatchEvent(new window.Event("submit", { cancelable: true, bubbles: true }));
    await flush();
    assert(status.textContent.indexOf("valid email") !== -1, "newsletter rejects invalid email");

    window.document.getElementById("newsletter-email").value = "a@b.co";
    form.dispatchEvent(new window.Event("submit", { cancelable: true, bubbles: true }));
    await flush();
    assert(status.textContent.indexOf("on the list") !== -1, "newsletter accepts valid email");

    const toggle = window.document.getElementById("theme-toggle");
    assert(toggle !== null, "theme toggle rendered");
    const initial = window.document.documentElement.getAttribute("data-theme");
    toggle.click();
    const after = window.document.documentElement.getAttribute("data-theme");
    assert(initial !== after, "theme toggle changes theme");
    assert(window.localStorage.getItem("ember_oak_theme") === after, "theme persisted to localStorage");

    assert(errors.length === 0, "home page has no console errors: " + errors.join(" | "));
  }

  console.log(failed ? "\nSOME CHECKS FAILED" : "\nALL CHECKS PASSED");
  process.exit(failed ? 1 : 0);
})();