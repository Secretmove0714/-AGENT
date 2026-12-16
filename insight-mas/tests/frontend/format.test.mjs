import test from "node:test";
import assert from "node:assert/strict";

import {
  compareTableRows,
  escapeCsvCell,
  formatCompact,
  formatDuration,
  niceScale,
  parseNumericCell,
} from "../../src/insight_mas/web/static/js/format.js";

test("escapeCsvCell protects text formulas and leaves numeric columns intact", () => {
  assert.equal(escapeCsvCell("=SUM(A1:A2)"), "'=SUM(A1:A2)");
  assert.equal(escapeCsvCell("+cmd|' /C calc'!A0"), "'+cmd|' /C calc'!A0");
  assert.equal(escapeCsvCell("-2+3"), "'-2+3");
  assert.equal(escapeCsvCell("@SUM(A1)"), "'@SUM(A1)");
  assert.equal(escapeCsvCell("\t=bad"), "'\t=bad");
  assert.equal(escapeCsvCell("-123.45", "number"), "-123.45");
  assert.equal(escapeCsvCell("-5.20%", "percent"), "-5.20%");
  assert.equal(escapeCsvCell("=1+1", "metric"), "'=1+1");
});

test("escapeCsvCell handles commas, quotes and newlines", () => {
  assert.equal(escapeCsvCell("华东,华南"), '"华东,华南"');
  assert.equal(escapeCsvCell('他说"你好"'), '"他说""你好"""');
  assert.equal(escapeCsvCell("第一行\n第二行"), '"第一行\n第二行"');
});

test("parseNumericCell parses formatted counts and percentages", () => {
  assert.equal(parseNumericCell("1,031,500.00"), 1031500);
  assert.equal(parseNumericCell("30.71%"), 30.71);
  assert.equal(parseNumericCell("—"), null);
  assert.equal(parseNumericCell("华东"), null);
});

test("compareTableRows sorts numeric and percent columns with stable ties", () => {
  const rows = [
    { row: ["销售额", "华东", "1,031,500.00", "30.71%"], index: 0 },
    { row: ["销售额", "华南", "965,000.00", "28.73%"], index: 1 },
    { row: ["销售额", "华北", "754,000.00", "22.45%"], index: 2 },
  ];
  const desc = [...rows].sort((a, b) =>
    compareTableRows(a, b, 2, { kind: "number" }, "desc")
  );
  assert.deepEqual(desc.map((item) => item.row[1]), ["华东", "华南", "华北"]);
  const asc = [...rows].sort((a, b) =>
    compareTableRows(a, b, 3, { kind: "percent" }, "asc")
  );
  assert.deepEqual(asc.map((item) => item.row[1]), ["华北", "华南", "华东"]);

  const tied = [
    { row: ["A", "10"], index: 0 },
    { row: ["B", "10"], index: 1 },
  ];
  const stable = [...tied].sort((a, b) =>
    compareTableRows(a, b, 1, { kind: "number" }, "desc")
  );
  assert.deepEqual(stable.map((item) => item.index), [0, 1]);
});

test("niceScale handles positive, negative, zero and single-value series", () => {
  const positive = niceScale([608000, 754000, 965000, 1031500]);
  assert.equal(positive.yMin, 0);
  assert.ok(positive.yMax >= 1031500);
  assert.equal(positive.ticks[0], 0);
  assert.equal(positive.ticks.at(-1), positive.yMax);

  const negative = niceScale([-50, -120, -80]);
  assert.ok(negative.yMin <= -120);
  assert.equal(negative.yMax, 0);
  assert.equal(negative.ticks.at(-1), 0);

  const zero = niceScale([0, 0, 0]);
  assert.equal(zero.yMin, 0);
  assert.ok(zero.yMax > 0);
  assert.ok(zero.ticks.length >= 2);

  const single = niceScale([100]);
  assert.ok(single.yMax >= 100);
  assert.ok(single.ticks.length >= 2);
});

test("compact and duration formatters stay readable", () => {
  assert.equal(formatCompact(10000), "1万");
  assert.equal(formatCompact(1031500), "103.2万");
  assert.equal(formatCompact(100000000), "1亿");
  assert.equal(formatCompact(-25000), "-2.5万");
  assert.equal(formatDuration(7.2), "7 ms");
  assert.equal(formatDuration(1500), "1.50 s");
});

