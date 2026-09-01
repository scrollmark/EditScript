import { EditError } from "./errors.js";
import { parseValueToken } from "./parse.js";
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
  UnionSelector,
} from "./types.js";

const IDENT_RE = /^[A-Za-z_][A-Za-z0-9_-]*$/;
const TIME_VALUE_SINGLE_KEYS = new Set(["s", "ms", "f", "b", "tc"]);

export function formatOe(script: Script): string {
  const blocks: string[] = [];
  if (script.scope !== undefined) {
    blocks.push(`scope ${formatSelector(script.scope)}`);
  }
  if (script.ops.length > 0) {
    blocks.push(script.ops.map(formatOp).join("\n"));
  }
  if (script.constraints.length > 0) {
    blocks.push(script.constraints.map(formatConstraint).join("\n"));
  }
  if (blocks.length === 0) {
    return "";
  }
  return `${blocks.join("\n\n")}\n`;
}

function formatOp(op: Op): string {
  const headParts: string[] = [`/${op.op}`];
  if (op.selector !== undefined) {
    headParts.push(formatSelector(op.selector));
  }
  const params = op.params ?? {};
  const paramParts = Object.entries(params).map(([key, value]) => formatParam(key, value));
  const placement = op.placement !== undefined ? formatPlacement(op.placement) : undefined;
  if (paramParts.length >= 2) {
    const line = headParts.join(" ");
    const cont = `  ${paramParts.join(" ")}`;
    if (placement !== undefined) {
      return `${line}\n${cont} ${placement}`;
    }
    return `${line}\n${cont}`;
  }
  if (paramParts.length > 0) {
    const first = paramParts[0];
    if (first !== undefined) {
      headParts.push(first);
    }
  }
  if (placement !== undefined) {
    headParts.push(placement);
  }
  return headParts.join(" ");
}

function formatParam(key: string, value: unknown): string {
  if (value === true) {
    return key;
  }
  return `${key}=${formatValue(value)}`;
}

function formatPlacement(placement: Placement): string {
  let track: string;
  if (typeof placement.track === "string") {
    track = placement.track;
  } else {
    track = formatEntity(placement.track);
  }
  let result = `-> ${track}`;
  if (placement.at !== undefined) {
    result += ` @ ${formatTime(placement.at)}`;
  }
  return result;
}

function formatConstraint(constraint: Constraint): string {
  const parts: string[] = [`!${constraint.name}`];
  if (constraint.target !== undefined) {
    parts.push(formatSelector(constraint.target));
  }
  if (constraint.value !== undefined) {
    if (isCmpValue(constraint.value)) {
      const cmpObj = constraint.value as Record<string, unknown>;
      parts.push(`${cmpObj["cmp"]} ${formatValue(cmpObj["value"])}`);
    } else {
      parts.push(formatValue(constraint.value));
    }
  }
  return parts.join(" ");
}

function formatSelector(selector: Selector): string {
  if (selector.type === "entity") {
    return formatEntity(selector);
  }
  if (selector.type === "range") {
    return formatRange(selector);
  }
  if (selector.type === "query") {
    return formatQuery(selector);
  }
  if (selector.type === "union") {
    return selector.items.map(formatSelector).join(" ");
  }
  throw new EditError("PARSE", `unknown selector type: ${JSON.stringify(selector)}`);
}

function formatEntity(entity: EntitySelector): string {
  if (entity.namespace !== undefined) {
    return `@${entity.namespace}:${formatEntityId(entity.id)}`;
  }
  if (entity.quoted === true) {
    return `@${quoteString(entity.id)}`;
  }
  return `@${formatEntityId(entity.id)}`;
}

function formatEntityId(entityId: string): string {
  if (isDottedIdent(entityId)) {
    return entityId;
  }
  return quoteString(entityId);
}

function formatRange(rng: RangeSelector): string {
  const inner = formatRangeInner(rng.start, rng.end, rng.clock);
  if (rng.entity !== undefined) {
    return `@${formatEntityRef(rng.entity)}[${inner}]`;
  }
  return `[${inner}]`;
}

function formatRangeInner(start: unknown, end: unknown, clock: string | undefined): string {
  const span = `${formatTime(start)}..${formatTime(end)}`;
  if (clock !== undefined) {
    return `${clock}: ${span}`;
  }
  return span;
}

function formatEntityRef(name: string): string {
  if (name.includes(":")) {
    const colon = name.indexOf(":");
    const namespace = name.slice(0, colon);
    const rest = name.slice(colon + 1);
    if (isIdent(namespace) && isDottedIdent(rest)) {
      return `${namespace}:${rest}`;
    }
  }
  if (isDottedIdent(name)) {
    return name;
  }
  return quoteString(name);
}

function formatQuery(query: QuerySelector): string {
  let joiner: string;
  let preds: QueryPredicate[];
  if (query.all !== undefined) {
    joiner = " & ";
    preds = query.all;
  } else if (query.any !== undefined) {
    joiner = " | ";
    preds = query.any;
  } else {
    throw new EditError("PARSE", "query selector requires exactly one of all or any");
  }
  return `where ${preds.map(formatPred).join(joiner)}`;
}

function formatPred(pred: QueryPredicate): string {
  if (pred.eq !== undefined) {
    return `${pred.pred}=${formatSelector(pred.eq)}`;
  }
  const cmpOp = pred.cmp ?? "=";
  return `${pred.pred} ${cmpOp} ${formatValue(pred.value)}`;
}

function formatValue(value: unknown): string {
  if (value === true) {
    return "true";
  }
  if (value === false) {
    return "false";
  }
  if (typeof value === "number" && Number.isInteger(value)) {
    return String(value);
  }
  if (typeof value === "string") {
    return formatString(value);
  }
  if (Array.isArray(value)) {
    const inner = value.map(formatValue).join(",");
    return `[${inner}]`;
  }
  if (typeof value === "object" && value !== null) {
    const obj = value as Record<string, unknown>;
    if (obj["type"] === "entity" && typeof obj["id"] === "string") {
      return formatEntity(obj as unknown as EntitySelector);
    }
    if (obj["type"] === "range") {
      return formatRange(obj as unknown as RangeSelector);
    }
    if (obj["type"] === "query") {
      return formatQuery(obj as unknown as QuerySelector);
    }
    return formatDictValue(obj);
  }
  throw new EditError("PARSE", `cannot format value: ${typeof value}`);
}

function formatDictValue(value: Record<string, unknown>): string {
  if (isTimeShaped(value)) {
    return formatTime(value);
  }
  const kind = value["type"];
  if (kind === "entity") {
    const entityId = value["id"];
    const namespace = value["namespace"];
    if (typeof entityId !== "string") {
      throw new EditError("PARSE", "entity value requires id");
    }
    if (namespace !== undefined && typeof namespace !== "string") {
      throw new EditError("PARSE", "entity namespace must be a string");
    }
    const entity: EntitySelector = { type: "entity", id: entityId };
    if (typeof namespace === "string") {
      entity.namespace = namespace;
    }
    return formatEntity(entity);
  }
  if (kind === "range") {
    return formatRangeDict(value);
  }
  if (Object.hasOwn(value, "target") && Object.hasOwn(value, "value")) {
    return `${formatValue(value["target"])}:${formatValue(value["value"])}`;
  }
  if (Object.hasOwn(value, "start") && Object.hasOwn(value, "end") && !Object.hasOwn(value, "type")) {
    return `${formatValue(value["start"])}..${formatValue(value["end"])}`;
  }
  if (isCmpValue(value)) {
    return `${value["cmp"]} ${formatValue(value["value"])}`;
  }
  throw new EditError("PARSE", `cannot format object value: ${JSON.stringify(Object.keys(value).sort())}`);
}

function formatRangeDict(value: Record<string, unknown>): string {
  const start = value["start"];
  const end = value["end"];
  const clock = value["clock"];
  const entity = value["entity"];
  if (clock !== undefined && typeof clock !== "string") {
    throw new EditError("PARSE", "range clock must be a string");
  }
  const inner = formatRangeInner(start, end, typeof clock === "string" ? clock : undefined);
  if (entity !== undefined) {
    if (typeof entity !== "string") {
      throw new EditError("PARSE", "range entity must be a string");
    }
    return `@${formatEntityRef(entity)}[${inner}]`;
  }
  return `[${inner}]`;
}

function formatTime(value: unknown): string {
  if (typeof value !== "object" || value === null) {
    throw new EditError("PARSE", "time value must be an object");
  }
  const obj = value as Record<string, unknown>;
  if (Object.hasOwn(obj, "ms")) {
    return `${formatTimeCount(obj["ms"])}ms`;
  }
  if (Object.hasOwn(obj, "s")) {
    return `${formatTimeCount(obj["s"])}s`;
  }
  if (Object.hasOwn(obj, "f")) {
    return `${formatTimeCount(obj["f"])}f`;
  }
  if (Object.hasOwn(obj, "b")) {
    return `${formatTimeCount(obj["b"])}b`;
  }
  if (Object.hasOwn(obj, "tc")) {
    const tc = obj["tc"];
    if (typeof tc !== "string") {
      throw new EditError("PARSE", "time value tc must be a string");
    }
    return tc;
  }
  if (Object.hasOwn(obj, "entity")) {
    const entity = obj["entity"];
    if (typeof entity !== "string") {
      throw new EditError("PARSE", "time value entity must be a string");
    }
    const field = obj["field"];
    if (field === undefined) {
      return `@${entity}`;
    }
    if (typeof field !== "string") {
      throw new EditError("PARSE", "time value field must be a string");
    }
    return `@${entity}.${field}`;
  }
  throw new EditError("PARSE", "invalid time value object");
}

function formatTimeCount(value: unknown): string {
  if (typeof value === "number" && Number.isInteger(value)) {
    return String(value);
  }
  if (typeof value === "string") {
    return value;
  }
  throw new EditError("PARSE", "time count must be an int or string, not a float");
}

function formatString(text: string): string {
  if (unquotedReparsesAsString(text)) {
    return text;
  }
  return quoteString(text);
}

function unquotedReparsesAsString(text: string): boolean {
  try {
    return parseValueToken(text) === text;
  } catch (err) {
    if (err instanceof EditError) {
      return false;
    }
    throw err;
  }
}

function quoteString(text: string): string {
  const escaped = text.replaceAll("\\", "\\\\").replaceAll('"', '\\"');
  return `"${escaped}"`;
}

function isIdent(text: string): boolean {
  return IDENT_RE.test(text);
}

function isNameSegment(text: string): boolean {
  return IDENT_RE.test(text) || /^[0-9]+$/.test(text);
}

function isDottedIdent(text: string): boolean {
  const parts = text.split(".");
  const first = parts[0];
  if (first === undefined || !IDENT_RE.test(first)) {
    return false;
  }
  return parts.every(isNameSegment);
}

function isTimeShaped(value: Record<string, unknown>): boolean {
  const keys = new Set(Object.keys(value));
  if (keys.size === 1) {
    const [only] = keys;
    if (only !== undefined && TIME_VALUE_SINGLE_KEYS.has(only)) {
      return true;
    }
  }
  return keys.has("entity") && [...keys].every((key) => key === "entity" || key === "field");
}

function isCmpValue(value: unknown): boolean {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return Object.hasOwn(obj, "cmp") && Object.hasOwn(obj, "value");
}
