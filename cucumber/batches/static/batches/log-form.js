/* "All N" on the Contamination page only fills "How many" (U1.4a Q3 a).

   A convenience: the rule "not more than the batch holds" is the service's.
   The form is swapped by htmx, so the button listens on the document. */
(function () {
  "use strict";

  document.addEventListener("click", function (event) {
    const button = event.target.closest && event.target.closest("[data-fill]");
    const field = button && document.getElementById(button.dataset.fill);
    if (field) {
      field.value = button.dataset.value;
      field.focus();
    }
  });
})();
