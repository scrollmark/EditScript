import { EditError } from "./errors.js";
import type {
  Constraint,
  EntitySelector,
  Op,
  Placement,
  QueryPredicate,
  QuerySelector,
  RangeSelector,
  Script,
  Selector,
  TimeValue,
  UnionSelector,
} from "./types.js";

export const CLOSED_VERBS: ReadonlySet<string> = new Set([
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
]);

const IDENT_RE = /[A-Za-z_][A-Za-z0-9_-]*/;
const UINT_RE = /[0-9]+/;
const DURATION_RE = /-?\d+(?:\.\d+)?(?:ms|s|f|b)(?![A-Za-z0-9_])/;
const TIMECODE_RE = /\d+:\d+(?::\d+)?(?:\.\d+)?/;
const NUMBER_RE = /-?\d+(?:\.\d+)?/;
const CMP_OPS: readonly string[] = [">=", "<=", "==", ">", "<", "="];
const UNIT_SUFFIX_RE = /[A-Za-z][A-Za-z0-9]*/;
const TIME_VALUE_SINGLE_KEYS = new Set(["s", "ms", "f", "b", "tc"]);
const RATIONAL_DURATION_RE = /^(\d+(?:\.\d+)?)(s|ms|f)$/;
const RATIONAL_TIMECODE_RE = /^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$/;

interface Fraction {
  n: bigint;
  d: bigint;
}

const DEFAULT_FPS: Fraction = { n: 30n, d: 1n };

export function parseOe(text: string): Script {
  return new Parser(text, DEFAULT_FPS).parseScript();
}

export function parseValueToken(text: string): unknown {
  const parser = new Parser(text, DEFAULT_FPS);
  parser.skipHorizontal();
  if (parser.eof()) {
    throw new EditError("PARSE", "expected value");
  }
  const value = parser.parseValue();
  parser.skipHorizontal();
  if (!parser.eof()) {
    throw new EditError("PARSE", "unexpected trailing input");
  }
  return value;
}

class Parser {
  readonly text: string;
  readonly fps: Fraction;
  i = 0;

  constructor(text: string, fps: Fraction) {
    this.text = text;
    this.fps = fps;
  }

  parseScript(): Script {
    const ops: Record<string, unknown>[] = [];
    const constraints: Record<string, unknown>[] = [];
    let scope: Record<string, unknown> | undefined;
    this.skipSeparators();
    while (!this.eof()) {
      if (this.peek() === "/") {
        ops.push(this.parseStatement());
      } else if (this.peek() === "!") {
        constraints.push(this.parseConstraint());
      } else if (this.lookingAtWord("scope")) {
        scope = this.parseScope();
      } else {
        throw this.error("PARSE", "expected scope, constraint, or /verb");
      }
      this.skipSeparators();
    }
    const data: Record<string, unknown> = {
      version: 1,
      constraints,
      ops,
    };
    if (scope !== undefined) {
      data["scope"] = scope;
    }
    return scriptFromJson(data);
  }

  parseScope(): Record<string, unknown> {
    this.expectWord("scope");
    this.skipHorizontal();
    const selector = this.parseSelector();
    this.finishStatement();
    return selector;
  }

  parseConstraint(): Record<string, unknown> {
    const start = this.i;
    if (this.peek() !== "!") {
      throw this.error("PARSE", "expected '!'", start);
    }
    this.advance();
    const name = this.parseIdent();
    const result: Record<string, unknown> = { name };
    if (this.continueStatement()) {
      if (this.peek() === "@" || this.lookingAtWord("where") || this.peek() === "[") {
        result["target"] = this.parseSelector();
      } else if (this.startsWithCmp()) {
        const cmpOp = this.parseCmp();
        this.skipHorizontal();
        result["value"] = { cmp: cmpOp, value: this.parseValue() };
      } else {
        result["value"] = this.parseValue();
      }
    }
    this.finishStatement();
    return result;
  }

  parseStatement(): Record<string, unknown> {
    if (this.peek() !== "/") {
      throw this.error("PARSE", "expected '/'");
    }
    this.advance();
    const verbStart = this.i;
    const verb = this.parseIdent();
    if (!CLOSED_VERBS.has(verb)) {
      throw this.error("UNKNOWN_VERB", `unknown verb: ${verb}`, verbStart);
    }
    const op: Record<string, unknown> = { op: verb };
    const params: Record<string, unknown> = {};
    if (this.continueStatement()) {
      if (this.atSelectorStart()) {
        op["selector"] = this.parseSelectorMaybeJuxtaposed();
      }
    }
    while (this.continueStatement()) {
      if (this.startsWith("->")) {
        op["placement"] = this.parsePlacement();
        continue;
      }
      if (this.atIdent()) {
        const [key, value] = this.parseParam();
        params[key] = value;
        continue;
      }
      throw this.error("PARSE", "expected param, placement, or end of statement");
    }
    if (Object.keys(params).length > 0) {
      op["params"] = params;
    }
    return op;
  }

  atSelectorStart(): boolean {
    return this.peek() === "@" || this.peek() === "[" || this.lookingAtWord("where");
  }

  parseSelectorMaybeJuxtaposed(): Record<string, unknown> {
    const items = [this.parseAttachedSelector()];
    while (this.continueStatement() && this.atSelectorStart()) {
      items.push(this.parseAttachedSelector());
    }
    if (items.length === 1) {
      const only = items[0];
      if (only === undefined) {
        throw this.error("PARSE", "expected selector");
      }
      return only;
    }
    return { type: "union", items };
  }

  parseAttachedSelector(): Record<string, unknown> {
    const selector = this.parseSelector();
    if (selector["type"] === "entity" && this.continueStatement() && this.peek() === "[") {
      const rng = this.parseRange();
      const entityId = selector["id"];
      const namespace = selector["namespace"];
      if (typeof namespace === "string") {
        rng["entity"] = `${namespace}:${entityId}`;
      } else {
        rng["entity"] = entityId;
      }
      return rng;
    }
    return selector;
  }

  parseSelector(): Record<string, unknown> {
    if (this.lookingAtWord("where")) {
      return this.parseQuery();
    }
    if (this.peek() === "@") {
      return this.parseEntity();
    }
    if (this.peek() === "[") {
      return this.parseRange();
    }
    throw this.error("PARSE", "expected selector");
  }

  parseEntity(): Record<string, unknown> {
    if (this.peek() !== "@") {
      throw this.error("PARSE", "expected '@'");
    }
    this.advance();
    if (this.peek() === '"') {
      const entityId = this.parseString();
      return { type: "entity", id: entityId, quoted: true };
    }
    const first = this.parseIdent();
    let namespace: string | undefined;
    let entityId = first;
    if (this.peek() === ":" && this.nextIsIdent(this.i + 1)) {
      this.advance();
      namespace = first;
      entityId = this.parseIdent();
    }
    while (this.peek() === ".") {
      this.advance();
      entityId = `${entityId}.${this.parseNameSegment()}`;
    }
    if (this.peek() === "[") {
      const rng = this.parseTimespecBrackets();
      rng["entity"] = namespace !== undefined ? `${namespace}:${entityId}` : entityId;
      return rng;
    }
    const result: Record<string, unknown> = { type: "entity", id: entityId };
    if (namespace !== undefined) {
      result["namespace"] = namespace;
    }
    return result;
  }

  parseTimespecBrackets(): Record<string, unknown> {
    if (this.peek() !== "[") {
      throw this.error("PARSE", "expected '['");
    }
    this.advance();
    this.skipHorizontal();
    let clock: string | undefined;
    if (this.lookingAtWord("src") || this.lookingAtWord("tl")) {
      const clockWord = this.parseIdent();
      this.skipHorizontal();
      if (this.peek() !== ":") {
        throw this.error("PARSE", "expected ':' after clock");
      }
      this.advance();
      this.skipHorizontal();
      clock = clockWord;
    }
    const start = this.parseTime();
    this.skipHorizontal();
    if (!this.startsWith("..")) {
      throw this.error("PARSE", "expected '..' in range");
    }
    this.advance(2);
    this.skipHorizontal();
    const end = this.parseTime();
    this.skipHorizontal();
    if (this.peek() !== "]") {
      throw this.error("PARSE", "expected ']'");
    }
    this.advance();
    const rng: Record<string, unknown> = { type: "range", start, end };
    if (clock !== undefined) {
      rng["clock"] = clock;
    }
    return rng;
  }

  parseRange(): Record<string, unknown> {
    if (this.peek() !== "[") {
      throw this.error("PARSE", "expected '['");
    }
    this.advance();
    this.skipHorizontal();
    const start = this.parseTime();
    this.skipHorizontal();
    if (!this.startsWith("..")) {
      throw this.error("PARSE", "expected '..' in range");
    }
    this.advance(2);
    this.skipHorizontal();
    const end = this.parseTime();
    this.skipHorizontal();
    if (this.peek() !== "]") {
      throw this.error("PARSE", "expected ']'");
    }
    this.advance();
    return { type: "range", start, end };
  }

  parseQuery(): Record<string, unknown> {
    this.expectWord("where");
    this.skipHorizontal();
    const preds = [this.parsePred()];
    let combinator: string | undefined;
    while (this.continueStatement() && (this.peek() === "&" || this.peek() === "|")) {
      const op = this.peek();
      if (combinator !== undefined && op !== combinator) {
        throw this.error("PARSE", "mixed '&' and '|' in where without grouping");
      }
      combinator = op;
      this.advance();
      this.skipHorizontal();
      preds.push(this.parsePred());
    }
    const key = combinator === "|" ? "any" : "all";
    return { type: "query", [key]: preds };
  }

  parsePred(): Record<string, unknown> {
    const name = this.parseIdent();
    this.skipHorizontal();
    const cmpOp = this.parseCmp();
    this.skipHorizontal();
    const value = this.parseValue();
    if (
      cmpOp === "=" &&
      typeof value === "object" &&
      value !== null &&
      (value as Record<string, unknown>)["type"] === "entity"
    ) {
      return { pred: name, eq: value };
    }
    return { pred: name, cmp: cmpOp, value };
  }

  parseParam(): [string, unknown] {
    const name = this.parseIdent();
    this.skipHorizontal();
    if (this.peek() === "=") {
      this.advance();
      this.skipHorizontal();
      return [name, this.parseValue()];
    }
    return [name, true];
  }

  parsePlacement(): Record<string, unknown> {
    if (!this.startsWith("->")) {
      throw this.error("PARSE", "expected '->'");
    }
    this.advance(2);
    this.skipHorizontal();
    let track: unknown;
    if (this.peek() === "@") {
      const entityTrack = this.parseEntity();
      if (entityTrack["type"] !== "entity") {
        throw this.error("PARSE", "placement track must be an entity");
      }
      track = entityTrack;
    } else {
      track = this.parseIdent();
    }
    const result: Record<string, unknown> = { track };
    this.skipHorizontal();
    if (this.peek() === "@") {
      this.advance();
      this.skipHorizontal();
      result["at"] = this.parseTime();
    }
    return result;
  }

  parseValue(): unknown {
    if (this.peek() === '"') {
      return this.parseString();
    }
    if (this.peek() === "[") {
      return this.parseBracketValue();
    }
    if (this.peek() === "@") {
      const entity = this.parseEntity();
      this.skipHorizontal();
      if (this.peek() === ":") {
        const saved = this.i;
        this.advance();
        this.skipHorizontal();
        if (this.atScalarStart()) {
          const attached = this.parseScalar();
          return { target: entity, value: attached };
        }
        this.i = saved;
      }
      return entity;
    }
    if (this.lookingAtWord("true")) {
      this.expectWord("true");
      return true;
    }
    if (this.lookingAtWord("false")) {
      this.expectWord("false");
      return false;
    }
    if (this.match(DURATION_RE) !== null) {
      return this.parseDuration();
    }
    if (this.match(TIMECODE_RE) !== null) {
      return this.parseTimecode();
    }
    if (this.match(NUMBER_RE) !== null) {
      return this.parseNumberValue();
    }
    if (this.atIdent()) {
      return this.parseIdent();
    }
    throw this.error("PARSE", "expected value");
  }

  parseBracketValue(): unknown {
    const start = this.i;
    if (this.peek() !== "[") {
      throw this.error("PARSE", "expected '['");
    }
    this.advance();
    this.skipHorizontal();
    if (this.peek() === "]") {
      this.advance();
      return [];
    }
    const first = this.parseValue();
    this.skipHorizontal();
    if (this.startsWith("..")) {
      if (!isTimeShaped(first)) {
        this.i = start;
        return this.parseRange();
      }
      this.advance(2);
      this.skipHorizontal();
      const end = this.parseTime();
      this.skipHorizontal();
      if (this.peek() !== "]") {
        throw this.error("PARSE", "expected ']'");
      }
      this.advance();
      return { type: "range", start: first, end };
    }
    const items: unknown[] = [first];
    while (this.peek() === ",") {
      this.advance();
      this.skipHorizontal();
      items.push(this.parseValue());
      this.skipHorizontal();
    }
    if (this.peek() !== "]") {
      throw this.error("PARSE", "expected ']' in list");
    }
    this.advance();
    return items;
  }

  parseTime(): Record<string, unknown> {
    if (this.peek() === "@") {
      return this.parseEntityTime();
    }
    if (this.match(DURATION_RE) !== null) {
      return this.parseDuration();
    }
    if (this.match(TIMECODE_RE) !== null) {
      return this.parseTimecode();
    }
    throw this.error("PARSE", "expected time");
  }

  parseEntityTime(): Record<string, unknown> {
    if (this.peek() !== "@") {
      throw this.error("PARSE", "expected '@'");
    }
    this.advance();
    const entityId = this.parseIdent();
    let field: string | undefined;
    if (this.peek() === ".") {
      this.advance();
      field = this.parseIdent();
      while (this.peek() === ".") {
        this.advance();
        field = `${field}.${this.parseIdent()}`;
      }
    }
    const result: Record<string, unknown> = { entity: entityId };
    if (field !== undefined) {
      result["field"] = field;
    }
    return result;
  }

  parseDuration(): Record<string, unknown> {
    const matched = this.match(DURATION_RE);
    if (matched === null) {
      throw this.error("PARSE", "expected duration");
    }
    const token = matched[0];
    this.advance(token.length);
    const sign = token.startsWith("-") ? -1 : 1;
    const body = sign === -1 ? token.slice(1) : token;
    let numText: string;
    let unit: string;
    if (body.endsWith("ms")) {
      numText = body.slice(0, -2);
      unit = "ms";
    } else if (body.endsWith("s")) {
      numText = body.slice(0, -1);
      unit = "s";
    } else if (body.endsWith("f")) {
      numText = body.slice(0, -1);
      unit = "f";
    } else {
      numText = body.slice(0, -1);
      unit = "b";
    }
    if (unit === "b") {
      if (numText.includes(".")) {
        throw this.error("PARSE", `beat count must be an integer: ${JSON.stringify(token)}`);
      }
      return { b: sign * Number(numText) };
    }
    parseRationalTime(`${numText}${unit}`, this.fps);
    if (unit === "s") {
      if (numText.includes(".")) {
        const seconds: number | string = sign === 1 ? numText : `-${numText}`;
        return { s: seconds };
      }
      return { s: sign * Number(numText) };
    }
    if (numText.includes(".")) {
      throw this.error("PARSE", `${unit} count must be an integer: ${JSON.stringify(token)}`);
    }
    return { [unit]: sign * Number(numText) };
  }

  parseTimecode(): Record<string, unknown> {
    const matched = this.match(TIMECODE_RE);
    if (matched === null) {
      throw this.error("PARSE", "expected timecode");
    }
    const token = matched[0];
    parseRationalTime(token, this.fps);
    this.advance(token.length);
    return { tc: token };
  }

  parseNumberValue(): unknown {
    const matched = this.match(NUMBER_RE);
    if (matched === null) {
      throw this.error("PARSE", "expected number");
    }
    const numText = matched[0];
    this.advance(numText.length);
    const unitMatch = this.match(UNIT_SUFFIX_RE);
    if (unitMatch !== null) {
      const unit = unitMatch[0];
      this.advance(unit.length);
      return `${numText}${unit}`;
    }
    this.skipHorizontal();
    if (this.startsWith("..")) {
      this.advance(2);
      this.skipHorizontal();
      const endMatch = this.match(NUMBER_RE);
      if (endMatch === null) {
        throw this.error("PARSE", "expected number after '..'");
      }
      const endText = endMatch[0];
      this.advance(endText.length);
      return { start: numberToken(numText), end: numberToken(endText) };
    }
    return numberToken(numText);
  }

  parseScalar(): unknown {
    if (this.match(DURATION_RE) !== null) {
      return this.parseDuration();
    }
    if (this.match(TIMECODE_RE) !== null) {
      return this.parseTimecode();
    }
    if (this.match(NUMBER_RE) !== null) {
      return this.parseNumberValue();
    }
    if (this.peek() === '"') {
      return this.parseString();
    }
    throw this.error("PARSE", "expected scalar value");
  }

  atScalarStart(): boolean {
    return (
      this.match(DURATION_RE) !== null ||
      this.match(TIMECODE_RE) !== null ||
      this.match(NUMBER_RE) !== null ||
      this.peek() === '"'
    );
  }

  parseString(): string {
    if (this.peek() !== '"') {
      throw this.error("PARSE", "expected string");
    }
    this.advance();
    const chars: string[] = [];
    while (!this.eof() && this.peek() !== '"') {
      const ch = this.peek();
      if (ch === "\\") {
        this.advance();
        if (this.eof()) {
          throw this.error("PARSE", "unterminated string escape");
        }
        const escaped = this.peek();
        if (escaped === '"') {
          chars.push('"');
        } else if (escaped === "\\") {
          chars.push("\\");
        } else {
          chars.push(escaped);
        }
        this.advance();
        continue;
      }
      if (ch === "\n") {
        throw this.error("PARSE", "unterminated string");
      }
      chars.push(ch);
      this.advance();
    }
    if (this.peek() !== '"') {
      throw this.error("PARSE", "unterminated string");
    }
    this.advance();
    return chars.join("");
  }

  parseIdent(): string {
    const matched = this.match(IDENT_RE);
    if (matched === null) {
      throw this.error("PARSE", "expected identifier");
    }
    const ident = matched[0];
    this.advance(ident.length);
    return ident;
  }

  parseNameSegment(): string {
    const ident = this.match(IDENT_RE);
    if (ident !== null) {
      const segment = ident[0];
      this.advance(segment.length);
      return segment;
    }
    const uint = this.match(UINT_RE);
    if (uint !== null) {
      const segment = uint[0];
      this.advance(segment.length);
      return segment;
    }
    throw this.error("PARSE", "expected name segment");
  }

  parseCmp(): string {
    for (const op of CMP_OPS) {
      if (this.startsWith(op)) {
        this.advance(op.length);
        return op;
      }
    }
    throw this.error("PARSE", "expected comparison operator");
  }

  startsWithCmp(): boolean {
    return CMP_OPS.some((op) => this.startsWith(op));
  }

  finishStatement(): void {
    if (this.continueStatement()) {
      throw this.error("PARSE", "unexpected token after statement");
    }
  }

  continueStatement(): boolean {
    this.skipHorizontal();
    this.skipComment();
    this.skipHorizontal();
    if (this.eof()) {
      return false;
    }
    if (this.peek() !== "\n") {
      return true;
    }
    if (this.continuationAhead()) {
      this.consumeContinuation();
      return this.continueStatement();
    }
    return false;
  }

  continuationAhead(): boolean {
    let j = this.i;
    if (j >= this.text.length || this.text[j] !== "\n") {
      return false;
    }
    j += 1;
    let indent = 0;
    while (j < this.text.length && (this.text[j] === " " || this.text[j] === "\t")) {
      indent += 1;
      j += 1;
    }
    if (j >= this.text.length || this.text[j] === "\n" || this.text[j] === "#") {
      return false;
    }
    return indent > 0;
  }

  consumeContinuation(): void {
    if (this.peek() === "\n") {
      this.advance();
    }
    while (!this.eof() && (this.peek() === " " || this.peek() === "\t")) {
      this.advance();
    }
  }

  skipSeparators(): void {
    while (!this.eof()) {
      this.skipHorizontal();
      this.skipComment();
      if (this.peek() === "\n") {
        this.advance();
        continue;
      }
      break;
    }
  }

  skipHorizontal(): void {
    while (!this.eof() && (this.peek() === " " || this.peek() === "\t" || this.peek() === "\r")) {
      this.advance();
    }
  }

  skipComment(): void {
    if (this.peek() !== "#") {
      return;
    }
    while (!this.eof() && this.peek() !== "\n") {
      this.advance();
    }
  }

  expectWord(word: string): void {
    if (!this.lookingAtWord(word)) {
      throw this.error("PARSE", `expected ${JSON.stringify(word)}`);
    }
    this.advance(word.length);
  }

  lookingAtWord(word: string): boolean {
    if (!this.startsWith(word)) {
      return false;
    }
    const end = this.i + word.length;
    if (end < this.text.length && isIdentChar(this.text[end] ?? "")) {
      return false;
    }
    return true;
  }

  atIdent(): boolean {
    return this.match(IDENT_RE) !== null;
  }

  nextIsIdent(index: number): boolean {
    const re = new RegExp(IDENT_RE.source, "y");
    re.lastIndex = index;
    return re.exec(this.text) !== null;
  }

  match(pattern: RegExp): RegExpExecArray | null {
    const re = new RegExp(pattern.source, "y");
    re.lastIndex = this.i;
    return re.exec(this.text);
  }

  startsWith(token: string): boolean {
    return this.text.startsWith(token, this.i);
  }

  peek(): string {
    if (this.eof()) {
      return "";
    }
    return this.text[this.i] ?? "";
  }

  advance(n = 1): void {
    this.i += n;
  }

  eof(): boolean {
    return this.i >= this.text.length;
  }

  error(code: string, message: string, index: number | null = null): EditError {
    const pos = index === null ? this.i : index;
    const line = (this.text.slice(0, pos).match(/\n/g) ?? []).length + 1;
    const lastNl = this.text.lastIndexOf("\n", pos - 1);
    const column = lastNl >= 0 ? pos - lastNl : pos + 1;
    return new EditError(code, message, line, column);
  }
}

function isIdentChar(ch: string): boolean {
  return /[A-Za-z0-9_-]/.test(ch);
}

function isTimeShaped(value: unknown): boolean {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const keys = new Set(Object.keys(value));
  if (keys.size === 1) {
    const [only] = keys;
    if (only !== undefined && TIME_VALUE_SINGLE_KEYS.has(only)) {
      return true;
    }
  }
  return keys.has("entity") && [...keys].every((key) => key === "entity" || key === "field");
}

function numberToken(text: string): number | string {
  if (text.includes(".")) {
    return text;
  }
  return Number(text);
}

function isIeeeFloat(value: unknown): boolean {
  return typeof value === "number" && !Number.isInteger(value);
}

function parseDecimal(text: string): Fraction {
  if (text.includes(".")) {
    const [whole, frac = ""] = text.split(".", 2);
    if (frac === "") {
      return { n: BigInt(whole), d: 1n };
    }
    const denom = 10n ** BigInt(frac.length);
    return { n: BigInt(whole) * denom + BigInt(frac), d: denom };
  }
  return { n: BigInt(text), d: 1n };
}

function parseRationalTime(text: string, _fps: Fraction): void {
  const stripped = text.trim();
  const durationMatch = RATIONAL_DURATION_RE.exec(stripped);
  if (durationMatch !== null) {
    const valueText = durationMatch[1] ?? "";
    const unit = durationMatch[2] ?? "";
    const value = parseDecimal(valueText);
    if (unit === "s" || unit === "ms") {
      return;
    }
    if (unit === "f") {
      if (valueText.includes(".") || value.d !== 1n) {
        throw new EditError("PARSE", `frame count must be an integer: ${JSON.stringify(text)}`);
      }
      return;
    }
    throw new EditError("PARSE", `unknown time unit: ${unit}`);
  }
  const timecodeMatch = RATIONAL_TIMECODE_RE.exec(stripped);
  if (timecodeMatch !== null) {
    return;
  }
  throw new EditError("PARSE", `invalid time: ${JSON.stringify(text)}`);
}

function requireDict(data: unknown, label: string): Record<string, unknown> {
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    throw new EditError("PARSE", `${label} must be an object`);
  }
  return data as Record<string, unknown>;
}

function isTimeValue(data: unknown): boolean {
  return isTimeShaped(data);
}

function ingestTimeValue(data: unknown): TimeValue {
  const obj = requireDict(data, "time value");
  validateTimeJson(obj);
  return obj as TimeValue;
}

function ingestValue(data: unknown): unknown {
  if (isTimeValue(data)) {
    return ingestTimeValue(data);
  }
  if (Array.isArray(data)) {
    return data.map(ingestValue);
  }
  if (typeof data === "object" && data !== null) {
    const obj = data as Record<string, unknown>;
    const result: Record<string, unknown> = {};
    for (const [key, val] of Object.entries(obj)) {
      result[key] = ingestValue(val);
    }
    return result;
  }
  return data;
}

function validateTimeJson(obj: Record<string, unknown>): void {
  for (const [key, val] of Object.entries(obj)) {
    if (isIeeeFloat(val)) {
      throw new EditError("PARSE", `time value ${JSON.stringify(key)} must not be a float`);
    }
  }
  const keys = new Set(Object.keys(obj));
  if (keys.size === 1 && keys.has("s")) {
    const s = obj["s"];
    if (typeof s === "number") {
      if (!Number.isInteger(s)) {
        throw new EditError("PARSE", "time value s must be a string or integer");
      }
      return;
    }
    if (typeof s === "string") {
      if (s.includes("/")) {
        const [num, den] = s.split("/", 2);
        BigInt(num ?? "0");
        BigInt(den ?? "1");
      } else {
        parseDecimal(s);
      }
      return;
    }
    throw new EditError("PARSE", "time value s must be a string or integer");
  }
  if (keys.size === 1 && keys.has("ms")) {
    if (!Number.isInteger(obj["ms"])) {
      throw new EditError("PARSE", "time value ms must be an integer");
    }
    return;
  }
  if (keys.size === 1 && keys.has("f")) {
    if (!Number.isInteger(obj["f"])) {
      throw new EditError("PARSE", "time value f must be an integer");
    }
    return;
  }
  if (keys.size === 1 && keys.has("b")) {
    if (!Number.isInteger(obj["b"])) {
      throw new EditError("PARSE", "time value b must be an integer");
    }
    return;
  }
  if (keys.size === 1 && keys.has("tc")) {
    const tc = obj["tc"];
    if (typeof tc !== "string") {
      throw new EditError("PARSE", "time value tc must be a string");
    }
    parseRationalTime(tc, DEFAULT_FPS);
    return;
  }
  if (keys.has("entity")) {
    const entity = obj["entity"];
    if (typeof entity !== "string") {
      throw new EditError("PARSE", "time value entity must be a string");
    }
    const field = obj["field"];
    if (field !== undefined && typeof field !== "string") {
      throw new EditError("PARSE", "time value field must be a string");
    }
    const extra = [...keys].filter((key) => key !== "entity" && key !== "field");
    if (extra.length > 0) {
      throw new EditError("PARSE", `unknown time value keys: ${JSON.stringify(extra.sort())}`);
    }
    return;
  }
  throw new EditError("PARSE", "invalid time value object");
}

export function selectorFromJson(data: unknown): Selector {
  const obj = requireDict(data, "selector");
  const selType = obj["type"];
  if (selType === "entity") {
    const entityId = obj["id"];
    if (typeof entityId !== "string") {
      throw new EditError("PARSE", "entity selector requires id");
    }
    const namespace = obj["namespace"];
    if (namespace !== undefined && typeof namespace !== "string") {
      throw new EditError("PARSE", "entity namespace must be a string");
    }
    const quotedRaw = obj["quoted"] ?? false;
    if (quotedRaw !== false && quotedRaw !== true) {
      throw new EditError("PARSE", "entity quoted must be a boolean");
    }
    const result: EntitySelector = { type: "entity", id: entityId };
    if (typeof namespace === "string") {
      result.namespace = namespace;
    }
    if (quotedRaw === true) {
      result.quoted = true;
    }
    return result;
  }
  if (selType === "range") {
    const start = obj["start"];
    const end = obj["end"];
    if (start === undefined || end === undefined) {
      throw new EditError("PARSE", "range selector requires start and end");
    }
    const clock = obj["clock"];
    if (clock !== undefined && clock !== "src" && clock !== "tl") {
      throw new EditError("PARSE", "range clock must be src or tl");
    }
    const entity = obj["entity"];
    if (entity !== undefined && typeof entity !== "string") {
      throw new EditError("PARSE", "range entity must be a string");
    }
    const result: RangeSelector = {
      type: "range",
      start: ingestTimeValue(start),
      end: ingestTimeValue(end),
    };
    if (clock === "src" || clock === "tl") {
      result.clock = clock;
    }
    if (typeof entity === "string") {
      result.entity = entity;
    }
    return result;
  }
  if (selType === "query") {
    const hasAll = Object.hasOwn(obj, "all");
    const hasAny = Object.hasOwn(obj, "any");
    if (hasAll === hasAny) {
      throw new EditError("PARSE", "query selector requires exactly one of all or any");
    }
    if (hasAll) {
      const allRaw = obj["all"];
      if (!Array.isArray(allRaw)) {
        throw new EditError("PARSE", "query selector all must be an array");
      }
      return { type: "query", all: allRaw.map(predicateFromJson) };
    }
    const anyRaw = obj["any"];
    if (!Array.isArray(anyRaw)) {
      throw new EditError("PARSE", "query selector any must be an array");
    }
    return { type: "query", any: anyRaw.map(predicateFromJson) };
  }
  if (selType === "union") {
    const itemsRaw = obj["items"];
    if (!Array.isArray(itemsRaw) || itemsRaw.length < 2) {
      throw new EditError("PARSE", "union selector requires at least two items");
    }
    const result: UnionSelector = {
      type: "union",
      items: itemsRaw.map(selectorFromJson),
    };
    return result;
  }
  throw new EditError("PARSE", `unknown selector type: ${JSON.stringify(selType)}`);
}

function predicateFromJson(data: unknown): QueryPredicate {
  const obj = requireDict(data, "query predicate");
  const pred = obj["pred"];
  if (typeof pred !== "string") {
    throw new EditError("PARSE", "query predicate requires pred");
  }
  const cmp = obj["cmp"];
  if (cmp !== undefined && typeof cmp !== "string") {
    throw new EditError("PARSE", "query predicate cmp must be a string");
  }
  const valueRaw = obj["value"];
  const value = valueRaw !== undefined ? ingestValue(valueRaw) : undefined;
  const eqRaw = obj["eq"];
  const eq = eqRaw !== undefined ? selectorFromJson(eqRaw) : undefined;
  const result: QueryPredicate = { pred };
  if (typeof cmp === "string") {
    result.cmp = cmp;
  }
  if (value !== undefined) {
    result.value = value;
  }
  if (eq !== undefined) {
    result.eq = eq;
  }
  return result;
}

function placementFromJson(data: unknown): Placement {
  const obj = requireDict(data, "placement");
  const trackRaw = obj["track"];
  if (trackRaw === undefined) {
    throw new EditError("PARSE", "placement requires track");
  }
  let track: string | EntitySelector;
  if (typeof trackRaw === "string") {
    track = trackRaw;
  } else {
    const selector = selectorFromJson(trackRaw);
    if (selector.type !== "entity") {
      throw new EditError("PARSE", "placement track entity must be an entity selector");
    }
    track = selector;
  }
  const atRaw = obj["at"];
  const result: Placement = { track };
  if (atRaw !== undefined) {
    result.at = ingestTimeValue(atRaw);
  }
  return result;
}

function constraintFromJson(data: unknown): Constraint {
  const obj = requireDict(data, "constraint");
  const name = obj["name"];
  if (typeof name !== "string") {
    throw new EditError("PARSE", "constraint requires name");
  }
  const result: Constraint = { name };
  const targetRaw = obj["target"];
  if (targetRaw !== undefined) {
    result.target = selectorFromJson(targetRaw);
  }
  const valueRaw = obj["value"];
  if (valueRaw !== undefined) {
    result.value = ingestValue(valueRaw);
  }
  return result;
}

function opFromJson(data: unknown): Op {
  const obj = requireDict(data, "op");
  const op = obj["op"];
  if (typeof op !== "string") {
    throw new EditError("PARSE", "op requires op name");
  }
  const result: Op = { op };
  const selectorRaw = obj["selector"];
  if (selectorRaw !== undefined) {
    result.selector = selectorFromJson(selectorRaw);
  }
  const paramsRaw = obj["params"] ?? {};
  if (typeof paramsRaw !== "object" || paramsRaw === null || Array.isArray(paramsRaw)) {
    throw new EditError("PARSE", "op params must be an object");
  }
  const params: Record<string, unknown> = {};
  for (const [key, val] of Object.entries(paramsRaw as Record<string, unknown>)) {
    params[key] = ingestValue(val);
  }
  if (Object.keys(params).length > 0) {
    result.params = params;
  }
  const placementRaw = obj["placement"];
  if (placementRaw !== undefined) {
    result.placement = placementFromJson(placementRaw);
  }
  return result;
}

function scriptFromJson(data: unknown): Script {
  const obj = requireDict(data, "script");
  const version = obj["version"];
  if (version !== 1) {
    throw new EditError("PARSE", "unknown version");
  }
  const result: Script = {
    version: 1,
    constraints: [],
    ops: [],
  };
  const scopeRaw = obj["scope"];
  if (scopeRaw !== undefined) {
    result.scope = selectorFromJson(scopeRaw);
  }
  const constraintsRaw = obj["constraints"] ?? [];
  if (!Array.isArray(constraintsRaw)) {
    throw new EditError("PARSE", "constraints must be an array");
  }
  result.constraints = constraintsRaw.map(constraintFromJson);
  const opsRaw = obj["ops"] ?? [];
  if (!Array.isArray(opsRaw)) {
    throw new EditError("PARSE", "ops must be an array");
  }
  result.ops = opsRaw.map(opFromJson);
  return result;
}
