(function () {
  "use strict";
  var storageKey = "insight-mas.theme";
  var preference = "system";
  try {
    var stored = window.localStorage.getItem(storageKey);
    if (stored === "light" || stored === "dark" || stored === "system") {
      preference = stored;
    }
  } catch (_error) {
    preference = "system";
  }
  var systemDark =
    window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  var resolved =
    preference === "dark" || (preference === "system" && systemDark)
      ? "dark"
      : "light";
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themePreference = preference;
  document.documentElement.style.colorScheme = resolved;
})();

