import { describe, expect, it } from 'vitest';
import { parseMarkdown } from './markdown';

const spans = (text: string) => (parseMarkdown(text)[0] as { spans: unknown[] }).spans;

describe('parseMarkdown links', () => {
  it('parses markdown links', () => {
    expect(spans('See [the docs](https://example.com/a_b_c) now.')).toEqual([
      { text: 'See ' },
      { text: 'the docs', href: 'https://example.com/a_b_c' },
      { text: ' now.' },
    ]);
  });

  it('autolinks bare urls without trailing punctuation', () => {
    expect(spans('Go to https://example.com/x_y.')).toEqual([
      { text: 'Go to ' },
      { text: 'https://example.com/x_y', href: 'https://example.com/x_y' },
      { text: '.' },
    ]);
  });

  it('leaves non-http links as text', () => {
    expect(spans('[x](javascript:alert(1))')).toEqual([{ text: '[x](javascript:alert(1))' }]);
  });

  it('still parses bold, code and italic', () => {
    expect(spans('**a** `b` *c*')).toEqual([
      { text: 'a', bold: true },
      { text: ' ' },
      { text: 'b', code: true },
      { text: ' ' },
      { text: 'c', italic: true },
    ]);
  });
});
