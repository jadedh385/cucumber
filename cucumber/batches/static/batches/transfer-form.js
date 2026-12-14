/* The Transfer page's unit fields (U5.8b F2, F3).

   A convenience over the server rules: the form shows Counts, Container type,
   the in-number and Plants per vessel only where they apply, and fills "Plants
   in" with How many x plants per vessel. The server drops and checks them
   again on Check and Save. The form is swapped by htmx, so everything is
   applied again after every swap. A hidden field is disabled, so not posted. */
(function () {
  "use strict";

  // The live form only: the check step keeps the answers as hidden inputs.
  const UNIT = "input[type=radio][name=count_unit]";

  function field(form, name) {
    return form.querySelectorAll(
      "[name=" + name + "]:not([type=hidden]):not([name=csrfmiddlewaretoken])"
    );
  }

  function show(form, name, applies) {
    field(form, name).forEach(function (input) {
      input.disabled = !applies;
      const wrapper = input.closest(".kit-field");
      if (wrapper) {
        wrapper.hidden = !applies;
      }
    });
  }

  function unitIn(form) {
    const into = form.querySelector("input[name=into]:checked");
    if (into && into.value === "existing") {
      const picked = form.querySelector("select[name=destination]");
      const units = JSON.parse(form.dataset.destinationUnits || "{}");
      return { isExisting: true, unit: units[picked ? picked.value : ""] };
    }
    const counts = form.querySelector(UNIT + ":checked");
    return { isExisting: false, unit: counts ? counts.value : form.dataset.sourceUnit };
  }

  function prefill(form, changes, unit) {
    const per = Number(form.dataset.perVessel);
    const typed = form.querySelector("input[name=qty_in]");
    if (!per || !typed || !changes || unit !== "plant") {
      return;
    }
    // Only a blank number or the last one filled here: never staff's own.
    if (typed.value !== "" && typed.value !== typed.dataset.auto) {
      return;
    }
    const qty = Number(form.querySelector("input[name=qty]").value);
    const total = qty * per;
    const fits = Number.isInteger(total) && total >= 1 && total <= Number(form.dataset.qtyMax);
    typed.value = fits ? String(total) : "";
    typed.dataset.auto = typed.value;
  }

  function apply(form) {
    if (!form || !form.querySelector || !form.querySelector(UNIT)) {
      return;
    }
    const now = unitIn(form);
    const changes = Boolean(now.unit) && now.unit !== form.dataset.sourceUnit;
    show(form, "count_unit", !now.isExisting);
    show(form, "container_type", !now.isExisting && changes);
    show(form, "qty_in", changes);
    show(form, "plants_per_vessel", !now.isExisting && changes && now.unit === "vessel");
    prefill(form, changes, now.unit);
  }

  document.addEventListener("input", function (event) {
    if (event.target.form) {
      apply(event.target.form);
    }
  });
  document.addEventListener("change", function (event) {
    if (event.target.form) {
      apply(event.target.form);
    }
  });
  document.addEventListener("htmx:load", function (event) {
    apply(event.target.closest ? event.target.closest("form") || event.target : null);
    event.target.querySelectorAll && event.target.querySelectorAll("form").forEach(apply);
  });
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form").forEach(apply);
  });
})();
