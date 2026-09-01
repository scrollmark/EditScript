export type TimeValue =
  | { s: number | string }
  | { ms: number }
  | { f: number }
  | { b: number }
  | { tc: string }
  | { entity: string; field?: string };

export interface EntitySelector {
  type: "entity";
  id: string;
  namespace?: string;
  quoted?: boolean;
}

export interface RangeSelector {
  type: "range";
  start: TimeValue;
  end: TimeValue;
  clock?: "src" | "tl";
  entity?: string;
}

export interface QueryPredicate {
  pred: string;
  cmp?: string;
  value?: unknown;
  eq?: Selector;
}

export interface QuerySelector {
  type: "query";
  all?: QueryPredicate[];
  any?: QueryPredicate[];
}

export interface UnionSelector {
  type: "union";
  items: Selector[];
}

export type Selector = EntitySelector | RangeSelector | QuerySelector | UnionSelector;

export interface Constraint {
  name: string;
  target?: Selector;
  value?: unknown;
}

export interface Placement {
  track: string | EntitySelector;
  at?: TimeValue;
}

export interface Op {
  op: string;
  selector?: Selector;
  params?: Record<string, unknown>;
  placement?: Placement;
}

export interface Script {
  version: 1;
  scope?: Selector;
  constraints: Constraint[];
  ops: Op[];
}
