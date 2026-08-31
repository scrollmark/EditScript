export const ERROR_CODES: ReadonlySet<string> = new Set([
  "PARSE",
  "UNKNOWN_VERB",
  "UNRESOLVED_ENTITY",
  "UNNAMED_SPEAKER",
  "CONSTRAINT",
  "UNSUPPORTED_OP",
  "NOT_READY",
  "SPEND_REQUIRED",
]);

export class EditError extends Error {
  readonly code: string;
  readonly line: number | null;
  readonly column: number | null;

  constructor(
    code: string,
    message: string,
    line: number | null = null,
    column: number | null = null,
  ) {
    super(message);
    this.name = "EditError";
    if (!ERROR_CODES.has(code)) {
      throw new Error(`unknown error code: ${code}`);
    }
    this.code = code;
    this.line = line;
    this.column = column;
  }
}
