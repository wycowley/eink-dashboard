import { HttpClient, HttpContext, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, map, of } from 'rxjs';
import { RAW_ERRORS } from './error-interceptor';

const BASE = '/api';

type Params = Record<string, string | number | boolean | undefined>;

/** A response exactly as the server sent it, for debugging tools. */
export interface RawResponse {
  /** HTTP status, or 0 when the backend couldn't be reached. */
  status: number;
  ok: boolean;
  ms: number;
  /** Parsed JSON when the body was JSON, otherwise the raw text. */
  body: unknown;
}

/**
 * The only code that talks to HttpClient. Resource services in core/services
 * build on it; components never use it (or HttpClient) directly.
 */
@Injectable({ providedIn: 'root' })
export class ApiClient {
  private readonly http = inject(HttpClient);

  get<T>(path: string, params?: Params): Observable<T> {
    return this.http.get<T>(BASE + path, { params: toHttpParams(params) });
  }

  post<T>(path: string, body: unknown = null): Observable<T> {
    return this.http.post<T>(BASE + path, body);
  }

  put<T>(path: string, body: unknown): Observable<T> {
    return this.http.put<T>(BASE + path, body);
  }

  delete(path: string): Observable<void> {
    return this.http.delete<void>(BASE + path);
  }

  /** Any request, never failing on HTTP errors: the caller gets status, timing and body. */
  raw(method: string, path: string, body?: unknown): Observable<RawResponse> {
    const started = performance.now();
    const elapsed = () => Math.round(performance.now() - started);
    return this.http
      .request(method, BASE + path, {
        body,
        observe: 'response',
        responseType: 'text',
        context: new HttpContext().set(RAW_ERRORS, true),
      })
      .pipe(
        map((res) => ({ status: res.status, ok: res.ok, ms: elapsed(), body: parse(res.body) })),
        catchError((err: HttpErrorResponse) =>
          of({
            status: err.status,
            ok: false,
            ms: elapsed(),
            body: err.status === 0 ? 'Backend unreachable' : parse(err.error),
          }),
        ),
      );
  }
}

function toHttpParams(params?: Params): HttpParams | undefined {
  if (!params) return undefined;
  let out = new HttpParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) out = out.set(key, String(value));
  }
  return out;
}

function parse(text: string | null): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
