/*
 * HCMS theme: light, dark, or follow the device (the default).
 * Colours are defined in css/theme.css. This file only maps Tailwind's colour names onto those variables,
 * so every class such as bg-white, text-slate-900 or bg-teal-600 changes with the theme.
 * Load this file BEFORE tailwind.js, in the <head>.
 */
(function () {
  var SHADES = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950];
  var FAMILIES = ["slate", "teal", "amber", "emerald", "red", "rose", "indigo", "blue", "violet", "green"];
  var STORAGE_KEY = "hcms-theme";
  var dark = window.matchMedia("(prefers-color-scheme: dark)");

  // Colour names for Tailwind's browser build. Each one points at a variable in css/theme.css.
  var colors = {
    white: "rgb(var(--c-white) / <alpha-value>)",
    "on-brand": "rgb(var(--c-on-brand) / <alpha-value>)",
    brand: "rgb(var(--c-brand) / <alpha-value>)",
    "brand-deep": "rgb(var(--c-brand-deep) / <alpha-value>)",
  };
  FAMILIES.forEach(function (family) {
    colors[family] = {};
    SHADES.forEach(function (shade) {
      colors[family][shade] = "rgb(var(--c-" + family + "-" + shade + ") / <alpha-value>)";
    });
  });

  // Tailwind's script replaces window.tailwind when it loads, so this must run AFTER tailwind.js.
  // base.html calls it straight after the tailwind.js tag.
  window.hcmsConfigureTailwind = function () {
    window.tailwind.config = { darkMode: "class", theme: { extend: { colors: colors } } };
  };

  function savedChoice() {
    try { return localStorage.getItem(STORAGE_KEY); } catch (e) { return null; }
  }

  function isDark(choice) {
    return choice === "dark" || (choice !== "light" && dark.matches);
  }

  function apply() {
    var choice = savedChoice();
    var nowDark = isDark(choice);
    document.documentElement.classList.toggle("dark", nowDark);
    document.documentElement.dataset.themeChoice = choice === "light" || choice === "dark" ? choice : "system";
    refreshCharts(nowDark);
  }

  // Chart.js draws labels and grid lines in fixed colours, so update them and redraw any open charts.
  function refreshCharts(nowDark) {
    if (!window.Chart || !Chart.defaults) return;
    Chart.defaults.color = nowDark ? "#cbd5e1" : "#475569";
    Chart.defaults.borderColor = nowDark ? "#334155" : "#e2e8f0";
    Object.keys(Chart.instances || {}).forEach(function (key) { Chart.instances[key].update(); });
  }

  // Apply before the page paints, so there is no flash of the wrong theme.
  apply();
  // Chart.js loads after this script, so set its colours once it is ready.
  window.addEventListener("load", function () { refreshCharts(document.documentElement.classList.contains("dark")); });
  dark.addEventListener("change", function () {
    if (!savedChoice()) apply();
  });

  window.hcmsTheme = {
    // Switches to the opposite of what is showing now, then remembers that choice.
    toggle: function () {
      var next = document.documentElement.classList.contains("dark") ? "light" : "dark";
      try { localStorage.setItem(STORAGE_KEY, next); } catch (e) { /* private mode: applies for this page only */ }
      apply();
    },
    // Back to following the device setting.
    useDeviceSetting: function () {
      try { localStorage.removeItem(STORAGE_KEY); } catch (e) { /* ignore */ }
      apply();
    },
  };
})();
