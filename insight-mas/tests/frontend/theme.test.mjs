import test from "node:test";
import assert from "node:assert/strict";

import {
  nextThemePreference,
  normalizeThemePreference,
  resolveTheme,
} from "../../src/insight_mas/web/static/js/theme.js";

test("theme preference normalizes unknown values to system", () => {
  assert.equal(normalizeThemePreference("dark"), "dark");
  assert.equal(normalizeThemePreference("light"), "light");
  assert.equal(normalizeThemePreference("sepia"), "system");
  assert.equal(normalizeThemePreference(null), "system");
});

test("theme resolution respects explicit preference and system setting", () => {
  assert.equal(resolveTheme("dark", false), "dark");
  assert.equal(resolveTheme("light", true), "light");
  assert.equal(resolveTheme("system", true), "dark");
  assert.equal(resolveTheme("system", false), "light");
});

test("theme toggle cycles system -> light -> dark -> system", () => {
  assert.equal(nextThemePreference("system"), "light");
  assert.equal(nextThemePreference("light"), "dark");
  assert.equal(nextThemePreference("dark"), "system");
});

