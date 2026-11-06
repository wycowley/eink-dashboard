import { HttpContextToken, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { catchError, throwError } from 'rxjs';
import { ApiError } from './api-error';

/** Set on a request to receive the raw HttpErrorResponse instead of an ApiError. */
export const RAW_ERRORS = new HttpContextToken<boolean>(() => false);

/** Turns every failed /api call into an ApiError with a readable message. */
export const errorInterceptor: HttpInterceptorFn = (req, next) => {
  if (req.context.get(RAW_ERRORS)) return next(req);
  return next(req).pipe(
    catchError((err: unknown) => {
      if (!(err instanceof HttpErrorResponse)) return throwError(() => err);
      if (err.status === 0) {
        return throwError(() => new ApiError(0, 'Backend unreachable'));
      }
      const detail = (err.error as { detail?: unknown } | null)?.detail;
      const reason = typeof detail === 'string' ? detail : err.statusText;
      return throwError(
        () => new ApiError(err.status, `${req.method} ${req.url} → ${err.status} ${reason}`, detail),
      );
    }),
  );
};
