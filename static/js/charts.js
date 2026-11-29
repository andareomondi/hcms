/* Renders every <canvas data-chart-id> on the page from /dashboard/api/<id>/. Local assets only. */
(function () {
  "use strict";

  function render(canvas) {
    var id = canvas.getAttribute("data-chart-id");
    fetch("/dashboard/api/" + encodeURIComponent(id) + "/", { credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) { throw new Error("HTTP " + response.status); }
        return response.json();
      })
      .then(function (cfg) {
        new Chart(canvas, {
          type: cfg.type,
          data: cfg.data,
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { title: { display: true, text: cfg.title } }
          }
        });
      })
      .catch(function () {
        var note = document.createElement("p");
        note.className = "muted";
        note.textContent = "This chart is not available to you.";
        canvas.replaceWith(note);
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("canvas[data-chart-id]").forEach(render);
  });
})();
