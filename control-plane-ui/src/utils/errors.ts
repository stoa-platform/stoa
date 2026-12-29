interface CaughtError {
  message?: string;
  response?: { data?: { detail?: string } };
}

/** Message of a caught value, or undefined when it has none. */
export function errorMessage(error: unknown): string | undefined {
  return (error as CaughtError | null | undefined)?.message;
}

/** Reason given by the API for a failed request, or undefined when there is none. */
export function errorDetail(error: unknown): string | undefined {
  return (error as CaughtError | null | undefined)?.response?.data?.detail;
}
