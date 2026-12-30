/* js/contact.js — contact form with inline validation and a success state. */
(function () {
  "use strict";

  var EO = window.EmberOak;

  var form = document.getElementById("contact-form");
  var success = document.getElementById("contact-success");
  var statusEl = document.getElementById("form-status");

  var fields = {
    name: document.getElementById("field-name"),
    email: document.getElementById("field-email"),
    topic: document.getElementById("field-topic"),
    message: document.getElementById("field-message")
  };

  var limits = {
    name: 80,
    email: 120,
    topic: 80,
    message: 1200
  };

  function fieldErrorEl(field) {
    if (!field || !field.parentNode) return null;
    return field.parentNode.querySelector(".field-error");
  }

  function showError(field, message) {
    var error = fieldErrorEl(field);
    if (error) error.textContent = message || "";
    if (field) field.setAttribute("aria-invalid", message ? "true" : "false");
  }

  function clearAll() {
    Object.keys(fields).forEach(function (key) {
      showError(fields[key], "");
    });
    if (statusEl) statusEl.textContent = "";
  }

  function validate() {
    var valid = true;
    var firstInvalid = null;

    var name = fields.name.value.trim();
    if (!name) {
      showError(fields.name, "Please tell us your name.");
      valid = false;
      firstInvalid = firstInvalid || fields.name;
    } else if (name.length > limits.name) {
      showError(fields.name, "Please keep your name under " + limits.name + " characters.");
      valid = false;
      firstInvalid = firstInvalid || fields.name;
    } else {
      showError(fields.name, "");
    }

    var email = fields.email.value.trim();
    if (!email) {
      showError(fields.email, "Please enter an email address.");
      valid = false;
      firstInvalid = firstInvalid || fields.email;
    } else if (!EO.emailIsValid(email)) {
      showError(fields.email, "That doesn't look like a valid email — check for a typo.");
      valid = false;
      firstInvalid = firstInvalid || fields.email;
    } else {
      showError(fields.email, "");
    }

    var topic = fields.topic.value;
    if (!topic) {
      showError(fields.topic, "Choose a topic so we can help faster.");
      valid = false;
      firstInvalid = firstInvalid || fields.topic;
    } else {
      showError(fields.topic, "");
    }

    var message = fields.message.value.trim();
    if (!message) {
      showError(fields.message, "Please write a short message.");
      valid = false;
      firstInvalid = firstInvalid || fields.message;
    } else if (message.length < 10) {
      showError(fields.message, "A little more detail helps — at least 10 characters.");
      valid = false;
      firstInvalid = firstInvalid || fields.message;
    } else if (message.length > limits.message) {
      showError(fields.message, "Please keep your message under " + limits.message + " characters.");
      valid = false;
      firstInvalid = firstInvalid || fields.message;
    } else {
      showError(fields.message, "");
    }

    if (firstInvalid) firstInvalid.focus();
    return valid;
  }

  function handleSubmit(event) {
    event.preventDefault();
    if (!form) return;

    clearAll();

    if (!validate()) {
      if (statusEl) statusEl.textContent = "Please fix the highlighted fields and try again.";
      return;
    }

    // Simulate a successful hand-off (no network in this static site).
    if (statusEl) statusEl.textContent = "";
    form.hidden = true;
    if (success) {
      success.hidden = false;
      var heading = success.querySelector("h2");
      if (heading) heading.focus && heading.focus();
    }
  }

  function init() {
    if (!form) return;

    form.addEventListener("submit", handleSubmit);

    Object.keys(fields).forEach(function (key) {
      var field = fields[key];
      if (!field) return;
      field.addEventListener("input", function () {
        // Clear a field's error as soon as the user starts fixing it.
        if (field.getAttribute("aria-invalid") === "true") {
          showError(field, "");
          if (statusEl) statusEl.textContent = "";
        }
      });
    });

    if (success) {
      var again = document.getElementById("send-another");
      if (again) {
        again.addEventListener("click", function () {
          form.reset();
          clearAll();
          form.hidden = false;
          success.hidden = true;
          if (fields.name) fields.name.focus();
        });
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();