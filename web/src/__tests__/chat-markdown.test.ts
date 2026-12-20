import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { MarkdownView, highlightCode } from '../chat/MarkdownView';
import { isWelcomeMessage } from '../utils/chatHistory';
import type { ConversationalMessage } from '../types';

function render(markdown: string): string {
  return renderToStaticMarkup(React.createElement(MarkdownView, { content: markdown, messageId: 'msg-1' }));
}

describe('isWelcomeMessage', () => {
  const base = { role: 'assistant', content: 'hi', timestamp: '12:00' } as ConversationalMessage;

  it('recognises the boot greeting the controller actually creates', () => {
    // The greeting id is `chat-init-...`; matching only `init-` counted it as a
    // real turn, which shifted prompt rewind by one message.
    expect(isWelcomeMessage({ ...base, id: 'chat-init-1795095363916', toolsUsed: ['chat_ready'] })).toBe(true);
  });

  it('leaves real turns in the transcript', () => {
    expect(isWelcomeMessage({ ...base, id: 'usr-cmd-1' })).toBe(false);
    expect(isWelcomeMessage({ ...base, id: 'ai-cmd-1' })).toBe(false);
    expect(isWelcomeMessage({ ...base, id: 'some-session:u:2:2026-01-01' })).toBe(false);
  });
});

describe('MarkdownView', () => {
  it('renders headings, lists and inline emphasis as elements, not literal asterisks', () => {
    const html = render('# Title\n\nSome **bold** and `code` text.\n\n- one\n- two');

    expect(html).toContain('<h1');
    expect(html).toContain('Title');
    expect(html).toContain('<strong');
    expect(html).toContain('<code');
    expect(html).toContain('<ul');
    expect(html.match(/<li/g)).toHaveLength(2);
    // The regression this guards: answers used to be printed as raw markdown.
    expect(html).not.toContain('**bold**');
    expect(html).not.toContain('- one');
  });

  it('renders GFM tables as real tables', () => {
    const html = render('| Tool | Status |\n| --- | :--: |\n| read_file | ready |\n| write_file | ready |');

    expect(html).toContain('<table');
    expect(html).toContain('<thead');
    expect(html).toContain('<th');
    expect(html.match(/<td/g)).toHaveLength(4);
    expect(html).toContain('read_file');
    // Pipe soup would leave the divider row visible.
    expect(html).not.toContain('---');
  });

  it('renders task-list items as disabled checkboxes', () => {
    const html = render('- [x] shipped\n- [ ] pending');

    expect(html).toContain('type="checkbox"');
    expect(html).toContain('disabled');
    expect(html.match(/checked/g)?.length).toBeGreaterThanOrEqual(1);
    expect(html).toContain('shipped');
    expect(html).not.toContain('[x]');
  });

  it('renders fenced code as a highlighted card with a language label', () => {
    const html = render('```python\ndef add(a, b):\n    return a + b\n```');

    expect(html).toContain('python');
    expect(html).toContain('Copy');
    // highlight.js marks keywords with its own classes, so colour comes for free.
    expect(html).toContain('hljs-keyword');
    expect(html).not.toContain('```');
  });

  it('keeps an unterminated code fence readable instead of dropping the body', () => {
    const html = render('```ts\nconst x = 1;');

    expect(html).toContain('const');
    expect(html).toContain('ts');
  });

  it('refuses javascript: link targets while keeping the label', () => {
    const html = render('[click me](javascript:alert(1))');

    expect(html).toContain('click me');
    expect(html.toLowerCase()).not.toContain('javascript:');
  });

  it('escapes raw HTML in an answer instead of executing it', () => {
    const html = render('<img src=x onerror="alert(1)"> and <script>alert(2)</script>');

    expect(html).not.toContain('onerror="alert(1)"');
    expect(html).not.toContain('<script>alert(2)</script>');
  });

  it('degrades to escaped text when the highlighter cannot handle the input', () => {
    const highlighted = highlightCode('<not really code>', 'unknown-language');

    expect(highlighted).not.toContain('<not really code>');
    expect(highlighted).toContain('&lt;');
  });
});
