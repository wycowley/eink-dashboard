/** The one error shape every typed API call fails with (see error-interceptor.ts). */
export class ApiError extends Error {
  constructor(
    /** HTTP status, or 0 when the backend couldn't be reached. */
    readonly status: number,
    message: string,
    /** FastAPI's `detail` field, when the response had one. */
    readonly detail?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}
