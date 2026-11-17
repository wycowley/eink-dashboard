import { Pipe, PipeTransform } from '@angular/core';

/**
 * The little markdown the agent writes: paragraphs, bullet and numbered lists, headings,
 * **bold**, *italic* and `code`. Parsed to plain data the template renders, never to HTML.
 */
export interface Span {
  text: string;
  bold?: boolean;
  italic?: boolean;
  code?: boolean;
}

export type Block =
  | { kind: 'p' | 'h'; spans: Span[] }
  | { kind: 'ul' | 'ol'; items: Span[][] };

const BULLET = /^\s*[-*•]\s+/;
const NUMBER = /^\s*\d+[.)]\s+/;
const HEADING = /^#{1,6}\s+/;

export function parseMarkdown(text: string): Block[] {
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  const flush = () => {
    if (paragraph.length) blocks.push({ kind: 'p', spans: inline(paragraph.join('\n')) });
    paragraph = [];
  };

  for (const line of text.split('\n')) {
    const list = BULLET.test(line) ? 'ul' : NUMBER.test(line) ? 'ol' : null;
    if (list) {
      flush();
      const item = inline(line.replace(list === 'ul' ? BULLET : NUMBER, ''));
      const last = blocks.at(-1);
      if (last?.kind === list) last.items.push(item);
      else blocks.push({ kind: list, items: [item] });
    } else if (HEADING.test(line)) {
      flush();
      blocks.push({ kind: 'h', spans: inline(line.replace(HEADING, '')) });
    } else if (!line.trim()) {
      flush();
    } else {
      paragraph.push(line);
    }
  }
  flush();
  return blocks;
}

function inline(text: string): Span[] {
  const spans: Span[] = [];
  const pattern = /(\*\*|__)(.+?)\1|`([^`]+)`|(\*|_)(?!\s)(.+?)\4/g;
  let at = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > at) spans.push({ text: text.slice(at, match.index) });
    if (match[2] !== undefined) spans.push({ text: match[2], bold: true });
    else if (match[3] !== undefined) spans.push({ text: match[3], code: true });
    else spans.push({ text: match[5], italic: true });
    at = match.index + match[0].length;
  }
  if (at < text.length) spans.push({ text: text.slice(at) });
  return spans;
}

@Pipe({ name: 'markdown' })
export class MarkdownPipe implements PipeTransform {
  transform(text: string): Block[] {
    return parseMarkdown(text);
  }
}
