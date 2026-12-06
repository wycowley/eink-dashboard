import { Pipe, PipeTransform } from '@angular/core';

/**
 * The little markdown the agent writes: paragraphs, bullet and numbered lists, headings,
 * **bold**, *italic*, `code` and [links](https://…). Parsed to plain data the template renders, never to HTML.
 */
export interface Span {
  text: string;
  bold?: boolean;
  italic?: boolean;
  code?: boolean;
  href?: string;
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
  const pattern =
    /\[(?<label>[^\]]+)\]\((?<href>(?:https?:\/\/|mailto:)[^\s)]+)\)|(?<url>https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"])|(\*\*|__)(?<bold>.+?)\4|`(?<code>[^`]+)`|(\*|_)(?!\s)(?<italic>.+?)\7/g;
  let at = 0;
  for (const match of text.matchAll(pattern)) {
    const g = match.groups!;
    if (match.index > at) spans.push({ text: text.slice(at, match.index) });
    if (g['href'] !== undefined) spans.push({ text: g['label'], href: g['href'] });
    else if (g['url'] !== undefined) spans.push({ text: g['url'], href: g['url'] });
    else if (g['bold'] !== undefined) spans.push({ text: g['bold'], bold: true });
    else if (g['code'] !== undefined) spans.push({ text: g['code'], code: true });
    else spans.push({ text: g['italic'], italic: true });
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
