(function () {
  "use strict";

  const form = document.getElementById("reservation-form");
  if (!form) {
    return;
  }

  const dateInput = form.querySelector('[name="booking_date"]');
  const timeInput = form.querySelector('[name="booking_time"]');
  const guestsInput = form.querySelector('[name="number_of_guests"]');
  const statusEl = document.getElementById("availability-status");
  const submitBtn = form.querySelector('button[type="submit"]');
  const originalBtnText = submitBtn ? submitBtn.textContent : "";

  let debounceTimer = null;
  let latestRequestId = 0;

  function setStatus(variant, message) {
    if (!statusEl) {
      return;
    }
    if (!message) {
      statusEl.className = "mt-3 d-none";
      statusEl.textContent = "";
      return;
    }
    statusEl.className = "alert alert-" + variant + " mt-3 mb-3";
    statusEl.textContent = message;
  }

  function formatTime(value) {
    if (typeof value !== "string") {
      return "";
    }
    return value.slice(0, 5);
  }

  function checkAvailability() {
    if (!dateInput || !timeInput || !guestsInput || !statusEl) {
      return;
    }
    const dateVal = dateInput.value.trim();
    const timeVal = timeInput.value.trim();
    const guestsVal = guestsInput.value.trim();

    if (!dateVal || !timeVal || !guestsVal) {
      latestRequestId += 1;
      setStatus("", "");
      return;
    }

    const requestId = ++latestRequestId;
    const url =
      "/api/reservations/availability/?date=" +
      encodeURIComponent(dateVal) +
      "&time=" +
      encodeURIComponent(timeVal) +
      "&guests=" +
      encodeURIComponent(guestsVal);

    fetch(url, { headers: { Accept: "application/json" } })
      .then(function (response) {
        return response
          .json()
          .catch(function () {
            return {};
          })
          .then(function (data) {
            return { ok: response.ok, status: response.status, data: data };
          });
      })
      .then(function (result) {
        if (requestId !== latestRequestId) {
          return;
        }
        if (!result.ok) {
          const detail =
            result.data && typeof result.data.detail === "string"
              ? result.data.detail
              : "Could not check table availability.";
          setStatus("danger", detail);
          return;
        }

        if (!result.data || !Array.isArray(result.data.tables)) {
          setStatus("danger", "Could not check availability right now.");
          return;
        }
        const tables = result.data.tables;
        const startLabel = formatTime(result.data.time || timeVal);
        const endLabel = formatTime(result.data.end_time || "");
        const windowLabel =
          startLabel && endLabel
            ? " (" + startLabel + "\u2013" + endLabel + ")"
            : "";

        if (tables.length > 0) {
          setStatus(
            "success",
            tables.length + " table(s) available" + windowLabel
          );
        } else {
          setStatus(
            "warning",
            "No tables available for the selected date, time, and guest count" +
              windowLabel +
              "."
          );
        }
      })
      .catch(function () {
        if (requestId !== latestRequestId) {
          return;
        }
        setStatus("danger", "Unable to check availability right now.");
      });
  }

  function scheduleCheck() {
    if (debounceTimer) {
      window.clearTimeout(debounceTimer);
    }
    debounceTimer = window.setTimeout(checkAvailability, 300);
  }

  [dateInput, timeInput, guestsInput].forEach(function (input) {
    if (!input) {
      return;
    }
    input.addEventListener("input", scheduleCheck);
    input.addEventListener("change", scheduleCheck);
  });

  form.addEventListener("submit", function () {
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Submitting...";
    }
  });

  window.addEventListener("pageshow", function () {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.textContent = originalBtnText;
    }
  });
})();
