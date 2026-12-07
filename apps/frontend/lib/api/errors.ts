import type { components } from "./schema";

export type ErrorResponse = components["schemas"]["ErrorResponse"];

/** Client-side codes for failures that never reached the API. */
export const CLIENT_ERROR_CODES = {
  network: "network_error",
  timeout: "timeout",
  badResponse: "bad_response",
} as const;

/** Every failed API call surfaces as this, normalised from the PRD §15.5 envelope. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string | null;

  constructor(opts: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    requestId?: string | null;
  }) {
    super(opts.message);
    this.name = "ApiError";
    this.status = opts.status;
    this.code = opts.code;
    this.details = opts.details ?? {};
    this.requestId = opts.requestId ?? null;
  }

  /** Field errors from a validation_error, keyed by field name. */
  get fieldErrors(): Record<string, string[]> {
    const fe = this.details["field_errors"];
    return fe && typeof fe === "object" ? (fe as Record<string, string[]>) : {};
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  if (!body || typeof body !== "object" || !("error" in body)) return false;
  const error = (body as { error: unknown }).error;
  return (
    !!error &&
    typeof error === "object" &&
    typeof (error as { code?: unknown }).code === "string" &&
    typeof (error as { message?: unknown }).message === "string"
  );
}

export function apiErrorFromResponse(
  status: number,
  body: unknown,
  headerRequestId: string | null,
): ApiError {
  if (isErrorResponse(body)) {
    return new ApiError({
      status,
      code: body.error.code,
      message: body.error.message,
      details: body.error.details ?? {},
      requestId: body.error.request_id ?? headerRequestId,
    });
  }
  return new ApiError({
    status,
    code: CLIENT_ERROR_CODES.badResponse,
    message: `Unexpected response from the server (HTTP ${status}).`,
    requestId: headerRequestId,
  });
}
