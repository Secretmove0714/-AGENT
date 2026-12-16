export const THEME_STORAGE_KEY = "insight-mas.theme";
export const THEME_PREFERENCES = ["system", "light", "dark"];

export function normalizeThemePreference(value) {
  return THEME_PREFERENCES.includes(value) ? value : "system";
}

export function resolveTheme(preference, systemPrefersDark = false) {
  const normalized = normalizeThemePreference(preference);
  if (normalized === "dark") {
    return "dark";
  }
  if (normalized === "light") {
    return "light";
  }
  return systemPrefersDark ? "dark" : "light";
}

export function nextThemePreference(current) {
  const normalized = normalizeThemePreference(current);
  const index = THEME_PREFERENCES.indexOf(normalized);
  return THEME_PREFERENCES[(index + 1) % THEME_PREFERENCES.length];
}

export function readThemePreference(storage = globalThis.localStorage) {
  try {
    return normalizeThemePreference(storage?.getItem(THEME_STORAGE_KEY));
  } catch {
    return "system";
  }
}

export function saveThemePreference(preference, storage = globalThis.localStorage) {
  const normalized = normalizeThemePreference(preference);
  try {
    storage?.setItem(THEME_STORAGE_KEY, normalized);
  } catch {
    // Theme preference is optional; private mode or disabled storage should not break the page.
  }
  return normalized;
}

export function applyTheme(
  preference,
  {
    root = globalThis.document?.documentElement,
    systemPrefersDark = globalThis.window?.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false,
  } = {}
) {
  const normalized = normalizeThemePreference(preference);
  const resolved = resolveTheme(normalized, systemPrefersDark);
  if (root) {
    root.dataset.theme = resolved;
    root.dataset.themePreference = normalized;
    root.style.colorScheme = resolved;
  }
  return resolved;
}

