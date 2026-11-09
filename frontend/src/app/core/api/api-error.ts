export class ApiError extends Error {
  constructor(
    /** HTTP status, or 0 when the backend couldn't be reached. */
    readonly status: number,
    message: string,
    readonly detail?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}
