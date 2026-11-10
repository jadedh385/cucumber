/* "Plants per vessel" is greyed out unless the unit is vessel (U1.3 §5.3).

   A convenience over the server rule: the form is drawn already right, and
   this keeps it right when the unit changes. A greyed field is cleared and
   is not posted; absent means no estimate. The form is swapped by htmx
   (Check, Change, refusals), so it is applied again after every swap. */
(function () {
  "use strict";

  // Radio and number only: the check step keeps the answers as hidden inputs.
  const UNIT = "input[type=radio][name=count_unit]";
  const ESTIMATE = "input[type=number][name=plants_per_vessel]";

  function apply(root) {
    root.querySelectorAll(ESTIMATE).forEach(function (estimate) {
      const picked = estimate.form.querySelector(UNIT + ":checked");
      estimate.disabled = !picked || picked.value !== "vessel";
      if (estimate.disabled) {
        estimate.value = "";
      }
    });
  }

  document.addEventListener("change", function (event) {
    if (event.target.matches && event.target.matches(UNIT)) {
      apply(event.target.form);
    }
  });
  document.addEventListener("htmx:load", function (event) {
    apply(event.target);
  });
  window.addEventListener("pageshow", function () {
    apply(document);
  });
})();
