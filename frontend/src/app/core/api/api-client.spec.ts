import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { firstValueFrom } from 'rxjs';
import { ApiClient } from './api-client';
import { ApiError } from './api-error';
import { errorInterceptor } from './error-interceptor';

describe('ApiClient', () => {
  let api: ApiClient;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([errorInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    api = TestBed.inject(ApiClient);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('prefixes /api and drops undefined params', async () => {
    const result = firstValueFrom(api.get<string[]>('/state', { prefix: undefined, a: 1 }));
    const req = http.expectOne('/api/state?a=1');
    req.flush(['x']);
    expect(await result).toEqual(['x']);
  });

  it('turns HTTP errors into an ApiError carrying FastAPI detail', async () => {
    const result = firstValueFrom(api.post('/tools/weather/test', {}));
    http
      .expectOne('/api/tools/weather/test')
      .flush({ detail: 'no connection' }, { status: 422, statusText: 'Unprocessable' });
    const err = await result.catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(422);
    expect((err as ApiError).detail).toBe('no connection');
    expect((err as ApiError).message).toContain('no connection');
  });

  it('raw() returns error responses as data instead of throwing', async () => {
    const result = firstValueFrom(api.raw('DELETE', '/automations/nope'));
    http
      .expectOne('/api/automations/nope')
      .flush(JSON.stringify({ detail: 'not found' }), { status: 404, statusText: 'Not Found' });
    const res = await result;
    expect(res.status).toBe(404);
    expect(res.ok).toBe(false);
    expect(res.body).toEqual({ detail: 'not found' });
  });
});
