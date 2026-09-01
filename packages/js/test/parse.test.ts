import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { formatOe, parseOe } from "../src/index.js";
import { selectorFromJson } from "../src/parse.js";

const here = dirname(fileURLToPath(import.meta.url));
const fixturePath = resolve(
  here,
  "../../python/tests/fixtures/tighten-intro.oe",
);

const CLOSED_VERBS: readonly string[] = [
  "cut",
  "trim",
  "split",
  "delete",
  "move",
  "insert",
  "remove",
  "speed",
  "freeze",
  "reverse",
  "crop",
  "reframe",
  "zoom",
  "color",
  "caption",
  "title",
  "broll",
  "overlay",
  "volume",
  "duck",
  "normalize",
  "music",
  "sfx",
  "generate",
  "peek",
  "sheet",
  "mark",
  "render",
];

function loadFixture(): string {
  return readFileSync(fixturePath, "utf8");
}

function sortKeys(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(sortKeys);
  }
  if (value !== null && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    const sorted: Record<string, unknown> = {};
    for (const key of Object.keys(obj).sort()) {
      sorted[key] = sortKeys(obj[key]);
    }
    return sorted;
  }
  return value;
}

function assertCode(fn: () => void, code: string): void {
  try {
    fn();
  } catch (err) {
    assert.ok(err && typeof err === "object" && "code" in err);
    assert.equal((err as { code: string }).code, code);
    return;
  }
  assert.fail(`expected error with code ${code}`);
}

test("parseOe reads tighten-intro.oe with remove as first op", () => {
  const script = parseOe(loadFixture());
  assert.equal(script.ops[0]?.op, "remove");
});

test("unknown verb throws UNKNOWN_VERB", () => {
  assertCode(() => {
    parseOe("/make-it-awesome @intro");
  }, "UNKNOWN_VERB");
});

test("Python oe parse JSON equals JS parseOe on the fixture", () => {
  const text = loadFixture();
  const pythonJson: unknown = JSON.parse(
    execFileSync("oe", ["parse", fixturePath], { encoding: "utf8" }),
  );
  const jsJson: unknown = JSON.parse(JSON.stringify(parseOe(text)));
  assert.deepEqual(sortKeys(jsJson), sortKeys(pythonJson));
});

test("rejects English prose as PARSE", () => {
  assertCode(() => {
    parseOe("make the intro tighter");
  }, "PARSE");
});

test("tighten-intro.oe AST extras match Python", () => {
  const script = parseOe(loadFixture());
  assert.equal(script.version, 1);
  assert.deepEqual(script.scope, { type: "entity", id: "intro" });
  assert.equal(script.ops[0]?.params?.["ripple"], true);

  const pauseSelector = script.ops[0]?.selector;
  assert.equal(pauseSelector?.type, "query");
  if (pauseSelector?.type === "query") {
    assert.equal(pauseSelector.any, undefined);
    assert.equal(pauseSelector.all?.[0]?.pred, "pause");
    assert.equal(pauseSelector.all?.[0]?.cmp, ">");
    assert.deepEqual(pauseSelector.all?.[0]?.value, { ms: 400 });
    assert.deepEqual(pauseSelector.all?.[1]?.eq, {
      type: "entity",
      id: "nikhil",
    });
  }

  assert.deepEqual(script.ops[1]?.params?.["filler"], ["um", "uh", "like"]);

  const music = script.ops[2];
  assert.equal(music?.op, "music");
  assert.deepEqual(music?.selector, {
    type: "union",
    items: [
      { type: "entity", id: "upbeat-track" },
      {
        type: "range",
        start: { s: 0 },
        end: { entity: "intro", field: "end" },
      },
    ],
  });
  assert.equal(music?.params?.["volume"], "-16dB");
  assert.deepEqual(music?.params?.["duck"], {
    target: { type: "entity", id: "dialogue" },
    value: "-8dB",
  });
  assert.deepEqual(music?.params?.["fadeout"], { s: 2 });

  const caption = script.ops[3];
  assert.equal(caption?.op, "caption");
  assert.deepEqual(caption?.params?.["style"], {
    type: "entity",
    id: "captions.bold",
  });
  assert.deepEqual(caption?.params?.["words"], { start: 3, end: 5 });
  assert.equal(caption?.params?.["emphasize"], "keywords");
});

test("closed verb set parses", () => {
  for (const verb of CLOSED_VERBS) {
    const script = parseOe(`/${verb} @clip`);
    assert.equal(script.ops[0]?.op, verb);
    assert.deepEqual(script.ops[0]?.selector, { type: "entity", id: "clip" });
  }
});

test("quoted entity sets quoted true", () => {
  const script = parseOe('/cut @"we launched last year"');
  assert.deepEqual(script.ops[0]?.selector, {
    type: "entity",
    id: "we launched last year",
    quoted: true,
  });
});

test("namespaced entity and src clock range", () => {
  const namespaced = parseOe("/peek @speaker:nikhil");
  assert.deepEqual(namespaced.ops[0]?.selector, {
    type: "entity",
    id: "nikhil",
    namespace: "speaker",
  });

  const srcRange = parseOe("/cut @interview[src: 2:14..2:20]");
  assert.deepEqual(srcRange.ops[0]?.selector, {
    type: "range",
    entity: "interview",
    clock: "src",
    start: { tc: "2:14" },
    end: { tc: "2:20" },
  });
});

test("decimal seconds stay a string in the AST", () => {
  const script = parseOe("/remove where pause > 12.4s");
  const selector = script.ops[0]?.selector;
  assert.equal(selector?.type, "query");
  if (selector?.type === "query") {
    assert.deepEqual(selector.all?.[0]?.value, { s: "12.4" });
  }
});

test("query OR emits any", () => {
  const script = parseOe("/remove where speaker=@a | speaker=@b");
  const selector = script.ops[0]?.selector;
  assert.equal(selector?.type, "query");
  if (selector?.type === "query") {
    assert.equal(selector.all, undefined);
    assert.equal(selector.any?.length, 2);
  }
});

test("mixed AND/OR in where is PARSE", () => {
  assertCode(() => {
    parseOe("/remove where pause>400ms & speaker=@a | speaker=@b");
  }, "PARSE");
});

test("bare ident param is true", () => {
  const script = parseOe("/delete @clip-18 ripple");
  assert.equal(script.ops[0]?.params?.["ripple"], true);
});

test("negative frames and placement", () => {
  const trim = parseOe("/trim @clip-18 out=-12f ripple");
  assert.deepEqual(trim.ops[0]?.params?.["out"], { f: -12 });

  const insert = parseOe("/insert @broll -> V2 @ 00:34");
  assert.deepEqual(insert.ops[0]?.placement, {
    track: "V2",
    at: { tc: "00:34" },
  });
});

test("formatOe roundtrips tighten-intro.oe", () => {
  const text = loadFixture();
  const once = parseOe(text);
  const twice = parseOe(formatOe(once));
  assert.deepEqual(sortKeys(once), sortKeys(twice));
});

test("duration-shaped strings stay quoted", () => {
  const formatted = formatOe(parseOe('/title text="2s"'));
  const twice = parseOe(formatted);
  assert.equal(twice.ops[0]?.params?.["text"], "2s");
  assert.ok(formatted.includes('text="2s"'));
});

test("parseOe reads juxtaposed cut ranges as a union", () => {
  const script = parseOe("/cut [1s..2s] [4s..5s]\n");
  const selector = script.ops[0]?.selector;
  assert.equal(selector?.type, "union");
  if (selector?.type !== "union") {
    return;
  }
  assert.equal(selector.items.length, 2);
  assert.equal(selector.items[0]?.type, "range");
  assert.equal(selector.items[1]?.type, "range");
});

test("formatOe roundtrips juxtaposed cut ranges", () => {
  const text = "/cut [1s..2s] [4s..5s]\n";
  const once = parseOe(text);
  const formatted = formatOe(once);
  const twice = parseOe(formatted);
  assert.deepEqual(sortKeys(once), sortKeys(twice));
  assert.match(formatted, /\[1s\.\.2s\] \[4s\.\.5s\]/);
});

test("parseOe reads dotted numeric clip ids", () => {
  const script = parseOe("/peek @clip-0.1");
  assert.deepEqual(script.ops[0]?.selector, { type: "entity", id: "clip-0.1" });
});

test("one-item union selector throws PARSE", () => {
  assertCode(() => {
    selectorFromJson({
      type: "union",
      items: [{ type: "entity", id: "clip" }],
    });
  }, "PARSE");
});

test("entity-attached range is not a union", () => {
  const script = parseOe("/cut @interview[src: 2:14..2:20]");
  const selector = script.ops[0]?.selector;
  assert.equal(selector?.type, "range");
  if (selector?.type !== "range") {
    return;
  }
  assert.equal(selector.entity, "interview");
  assert.equal(selector.clock, "src");
});

test("spaced quoted entity then range is a union", () => {
  const script = parseOe('/cut @"hook line" [76s..90s]');
  const selector = script.ops[0]?.selector;
  assert.equal(selector?.type, "union");
  if (selector?.type !== "union") {
    return;
  }
  assert.equal(selector.items.length, 2);
  assert.deepEqual(selector.items[0], {
    type: "entity",
    id: "hook line",
    quoted: true,
  });
  assert.equal(selector.items[1]?.type, "range");
  if (selector.items[1]?.type !== "range") {
    return;
  }
  assert.equal(selector.items[1].entity, undefined);
  assert.deepEqual(selector.items[1].start, { s: 76 });
  assert.deepEqual(selector.items[1].end, { s: 90 });
});

test("standalone src and tl clocks parse on a range", () => {
  const src = parseOe("/cut [src: 1s..2s]");
  const srcSel = src.ops[0]?.selector;
  assert.equal(srcSel?.type, "range");
  if (srcSel?.type === "range") {
    assert.equal(srcSel.clock, "src");
    assert.deepEqual(srcSel.start, { s: 1 });
    assert.deepEqual(srcSel.end, { s: 2 });
    assert.equal(srcSel.entity, undefined);
  }

  const tl = parseOe("/cut [tl: 1s..2s]");
  const tlSel = tl.ops[0]?.selector;
  assert.equal(tlSel?.type, "range");
  if (tlSel?.type === "range") {
    assert.equal(tlSel.clock, "tl");
    assert.deepEqual(tlSel.start, { s: 1 });
    assert.deepEqual(tlSel.end, { s: 2 });
  }
});

test("formatOe roundtrips standalone clocks and spaced quote union", () => {
  for (const text of [
    "/cut [src: 1s..2s]\n",
    "/cut [tl: 1s..2s]\n",
    '/cut @"hook line" [76s..90s]\n',
  ]) {
    const once = parseOe(text);
    const formatted = formatOe(once);
    const twice = parseOe(formatted);
    assert.deepEqual(sortKeys(once), sortKeys(twice));
  }
});
