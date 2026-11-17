import { HttpClient, HttpContext, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, map, of } from 'rxjs';
import { ApiError } from './api-error';
import { RAW_ERRORS } from './error-interceptor';

const BASE = '/api';

type Params = Record<string, string | number | boolean | undefined>;

export interface RawResponse {
  /** HTTP status, or 0 when the backend couldn't be reached. */
  status: number;
  ok: boolean;
  ms: number;
  body: unknown;
}

/** The only code that uses HttpClient. */
@Injectable({ providedIn: 'root' })
export class ApiClient {
  private readonly http = inject(HttpClient);

  get<T>(path: string, params?: Params): Observable<T> {
    return this.http.get<T>(BASE + path, { params: toHttpParams(params) });
  }

  post<T>(path: string, body: unknown = null): Observable<T> {
    return this.http.post<T>(BASE + path, body);
  }

  patch<T>(path: string, body: unknown): Observable<T> {
    return this.http.patch<T>(BASE + path, body);
  }

  put<T>(path: string, body: unknown): Observable<T> {
    return this.http.put<T>(BASE + path, body);
  }

  delete(path: string): Observable<void> {
    return this.http.delete<void>(BASE + path);
  }

  /**
   * POSTs and emits each server-sent event's JSON data. Uses fetch, since HttpClient
   * can't read the body as it arrives. Unsubscribing aborts the request.
   */
  stream<T>(path: string, body: unknown): Observable<T> {
    return new Observable<T>((subscriber) => {
      const abort = new AbortController();
      const url = BASE + path;
      (async () => {
        const res = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
          body: JSON.stringify(body),
          signal: abort.signal,
        }).catch(() => {
          throw new ApiError(0, 'Backend unreachable');
        });
        if (!res.ok || !res.body) {
          const detail = (parse(await res.text()) as { detail?: unknown } | null)?.detail;
          const reason = typeof detail === 'string' ? detail : res.statusText;
          throw new ApiError(res.status, `POST ${url} → ${res.status} ${reason}`, detail);
        }
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += value;
          let end: number;
          while ((end = buffer.indexOf('\n\n')) >= 0) {
            const data = buffer
              .slice(0, end)
              .split('\n')
              .filter((line) => line.startsWith('data:'))
              .map((line) => line.slice(5).trimStart())
              .join('\n');
            buffer = buffer.slice(end + 2);
            if (data) subscriber.next(JSON.parse(data) as T);
          }
        }
        subscriber.complete();
      })().catch((err: unknown) => {
        if (!abort.signal.aborted) subscriber.error(err);
      });
      return () => abort.abort();
    });
  }

  /** Never fails on HTTP errors. */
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
