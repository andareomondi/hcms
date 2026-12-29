/*
 * Six separate boxes for the emailed sign-in code. The single text field stays the value that is
 * submitted, so the server sees the same "code" field with or without this script. A backup code is
 * still typed into the text field.
 */
(function () {
  var wrap = document.querySelector("[data-otp-boxes]");
  var text = document.getElementById("id_code");
  var toggle = document.querySelector("[data-otp-toggle]");
  if (!wrap || !text || !toggle) return;

  var boxes = Array.prototype.slice.call(wrap.querySelectorAll("input"));

  function syncText() {
    text.value = boxes.map(function (box) { return box.value; }).join("");
  }

  function useBoxes(on) {
    wrap.hidden = !on;
    text.hidden = on;
    toggle.textContent = on ? "Use a backup code instead" : "Use the 6-digit code";
    if (on) {
      boxes[0].focus();
    } else {
      text.value = "";
      text.focus();
    }
  }

  function fillFrom(index, digits) {
    for (var i = 0; i < digits.length && index + i < boxes.length; i++) {
      boxes[index + i].value = digits.charAt(i);
    }
    var next = Math.min(index + digits.length, boxes.length - 1);
    boxes[next].focus();
    syncText();
  }

  boxes.forEach(function (box, index) {
    box.addEventListener("input", function () {
      var digits = box.value.replace(/\D/g, "");
      if (digits.length > 1) {
        fillFrom(index, digits);
        return;
      }
      box.value = digits;
      syncText();
      if (digits && boxes[index + 1]) boxes[index + 1].focus();
    });

    box.addEventListener("keydown", function (event) {
      if (event.key === "Backspace" && !box.value && boxes[index - 1]) {
        event.preventDefault();
        boxes[index - 1].value = "";
        boxes[index - 1].focus();
        syncText();
      } else if (event.key === "ArrowLeft" && boxes[index - 1]) {
        event.preventDefault();
        boxes[index - 1].focus();
      } else if (event.key === "ArrowRight" && boxes[index + 1]) {
        event.preventDefault();
        boxes[index + 1].focus();
      }
    });

    box.addEventListener("paste", function (event) {
      var pasted = ((event.clipboardData || window.clipboardData).getData("text") || "").replace(/\D/g, "");
      if (!pasted) return;
      event.preventDefault();
      fillFrom(index, pasted);
    });
  });

  toggle.hidden = false;
  toggle.addEventListener("click", function () {
    useBoxes(wrap.hidden);
  });
  useBoxes(true);
})();
