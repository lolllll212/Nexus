/**
 * Markdown renderer for NEXUS answers.
 *
 * Answers arrive as markdown: headings, lists, tables, quotes and fenced code.
 * The chat used to draw them with a hand-rolled line splitter, so tables came
 * out as pipe-soup and code had no highlighting. This renders the real grammar
 * through `react-markdown` + GFM.
 *
 * Safety: react-markdown builds a React element tree instead of injecting HTML,
 * and its default `urlTransform` strips `javascript:` targets, so an answer that
 * contains markup cannot execute. The single `dangerouslySetInnerHTML` below
 * receives highlight.js output, which is itself produced from escaped text.
 */
import React, { useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import hljs from 'highlight.js/lib/common';
import { Check, Copy, Download } from 'lucide-react';

export interface MarkdownArtifact {
  id: string;
  title: string;
  language: string;
  code: string;
  messageId: string;
}

export interface MarkdownViewProps {
  content: string;
  messageId: string;
  /** Called by the code-card download button; wire to the artifacts panel. */
  onDownload?: (artifact: MarkdownArtifact) => void;
  className?: string;
}

/** highlight.js language aliases worth knowing about; everything else falls back to auto-detect. */
const LANGUAGE_ALIASES: Record<string, string> = {
  ts: 'typescript',
  tsx: 'typescript',
  js: 'javascript',
  jsx: 'javascript',
  py: 'python',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  yml: 'yaml',
  md: 'markdown',
  htm: 'xml',
  html: 'xml',
  svg: 'xml',
  rs: 'rust',
}

function normalizeLanguage(language: string): string {
  const key = language.trim().toLowerCase();
  return LANGUAGE_ALIASES[key] || key;
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => {
    switch (character) {
      case '&':
        return '&amp;';
      case '<':
        return '&lt;';
      case '>':
        return '&gt;';
      case '"':
        return '&quot;';
      default:
        return '&#39;';
    }
  });
}

/**
 * Highlight code to HTML. Unknown languages fall back to auto-detection, and a
 * highlighter failure degrades to escaped plain text rather than a blank card.
 */
export function highlightCode(code: string, language: string): string {
  const name = normalizeLanguage(language);
  try {
    if (name && hljs.getLanguage(name)) {
      return hljs.highlight(code, { language: name, ignoreIllegals: true }).value;
    }
    return hljs.highlightAuto(code).value;
  } catch {
    return escapeHtml(code);
  }
}

const CodeCard: React.FC<{
  language: string;
  code: string;
  artifact: MarkdownArtifact;
  onDownload?: (artifact: MarkdownArtifact) => void;
}> = ({ language, code, artifact, onDownload }) => {
  const [copied, setCopied] = useState(false);
  const highlighted = useMemo(() => highlightCode(code, language), [code, language]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="my-4 overflow-hidden rounded-2xl border border-[#334155] bg-[#17181b] shadow-[0_10px_30px_rgba(20,18,28,0.16)]">
      <div className="flex items-center justify-between gap-3 border-b border-white/10 bg-[#1d1f24] px-4 py-2">
        <span className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.16em] text-[#c8c2b4]">
          <span className="h-1.5 w-1.5 rounded-full bg-[#d97757]" />
          {language || 'code'}
        </span>
        <span className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => void copy()}
            className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium text-[#d8d2c4] transition-colors hover:bg-white/10 hover:text-white"
            aria-label={copied ? 'Code copied' : 'Copy code'}
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-300" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? 'Copied' : 'Copy'}
          </button>
          {onDownload && (
            <button
              type="button"
              onClick={() => onDownload(artifact)}
              className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium text-[#d8d2c4] transition-colors hover:bg-white/10 hover:text-white"
              aria-label="Download code"
            >
              <Download className="h-3.5 w-3.5" />
              Download
            </button>
          )}
        </span>
      </div>
      <pre className="max-h-[460px] overflow-auto px-4 py-3 font-mono text-[13px] leading-6 text-[#f1eee7]">
        {/* highlight.js returns escaped markup derived from the code string. */}
        <code className="hljs bg-transparent p-0" dangerouslySetInnerHTML={{ __html: highlighted }} />
      </pre>
    </div>
  );
};

/** react-markdown hands `node` to every component; it must not reach the DOM. */
type MarkdownComponentProps = Record<string, unknown> & { node?: unknown; children?: React.ReactNode };

const stripNode = ({ node: _node, ...rest }: MarkdownComponentProps) => rest;

export const MarkdownView: React.FC<MarkdownViewProps> = ({ content, messageId, onDownload, className }) => {
  const components = useMemo(
    () => ({
      p: ({ node: _n, ...props }: MarkdownComponentProps) => <p className="my-2.5 first:mt-0 last:mb-0" {...props} />,
      h1: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <h1 className="mb-3 mt-6 text-[1.55em] font-semibold leading-tight text-[#262624] first:mt-0" {...props} />
      ),
      h2: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <h2 className="mb-2.5 mt-5 text-[1.3em] font-semibold leading-tight text-[#262624] first:mt-0" {...props} />
      ),
      h3: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <h3 className="mb-2 mt-4 text-[1.12em] font-semibold text-[#262624] first:mt-0" {...props} />
      ),
      h4: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <h4 className="mb-1.5 mt-3 text-[1em] font-semibold uppercase tracking-[0.08em] text-[#4b4842] first:mt-0" {...props} />
      ),
      ul: ({ node: _n, ...props }: MarkdownComponentProps) => <ul className="my-2.5 list-disc space-y-1 pl-6 marker:text-[#b0a89a]" {...props} />,
      ol: ({ node: _n, ...props }: MarkdownComponentProps) => <ol className="my-2.5 list-decimal space-y-1 pl-6 marker:text-[#8a857c]" {...props} />,
      li: ({ node: _n, ...props }: MarkdownComponentProps) => <li className="pl-1 leading-7" {...props} />,
      blockquote: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <blockquote className="my-3 border-l-[3px] border-[#d97757] bg-[#f7f4ee] py-1.5 pl-4 pr-3 text-[#55524c] italic" {...props} />
      ),
      hr: () => <hr className="my-5 border-0 border-t border-[#e2dbcd]" />,
      strong: ({ node: _n, ...props }: MarkdownComponentProps) => <strong className="font-semibold text-[#191813]" {...props} />,
      em: ({ node: _n, ...props }: MarkdownComponentProps) => <em className="italic" {...props} />,
      del: ({ node: _n, ...props }: MarkdownComponentProps) => <del className="text-[#8b867c] line-through" {...props} />,
      a: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <a
          className="font-medium text-[#b85c38] underline decoration-[#d97757]/40 underline-offset-2 hover:decoration-[#d97757]"
          target="_blank"
          rel="noreferrer noopener"
          {...props}
        />
      ),
      img: ({ node: _n, alt, ...props }: MarkdownComponentProps) => (
        <img alt={String(alt ?? '')} loading="lazy" className="my-3 max-h-80 rounded-xl border border-[#e4ddd0]" {...props} />
      ),
      table: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <div className="my-4 overflow-x-auto rounded-xl border border-[#e4ddd0]">
          <table className="w-full border-collapse text-[13px] leading-6" {...props} />
        </div>
      ),
      thead: ({ node: _n, ...props }: MarkdownComponentProps) => <thead className="bg-[#f1ece1] text-left" {...props} />,
      th: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <th className="whitespace-nowrap border-b border-[#e4ddd0] px-3 py-2 font-semibold text-[#3c3934]" {...props} />
      ),
      td: ({ node: _n, ...props }: MarkdownComponentProps) => <td className="border-b border-[#efe9dd] px-3 py-2 align-top last:border-0" {...props} />,
      tr: ({ node: _n, ...props }: MarkdownComponentProps) => <tr className="odd:bg-white/50" {...props} />,
      input: ({ node: _n, ...props }: MarkdownComponentProps) => (
        <input className="mr-2 h-3.5 w-3.5 translate-y-[1px] accent-[#d97757]" {...props} />
      ),
      pre: ({ children }: MarkdownComponentProps) => {
        const child = React.Children.toArray(children)[0] as
          | React.ReactElement<{ className?: string; children?: React.ReactNode }>
          | undefined;
        const className = child?.props?.className || '';
        const language = /language-([\w+#.-]+)/.exec(className)?.[1] || 'code';
        const code = String(child?.props?.children ?? '').replace(/\n$/, '');
        const artifact: MarkdownArtifact = {
          id: `${messageId}-code-${language}-${code.length}`,
          title: `${language} artifact`,
          language,
          code,
          messageId,
        };
        return <CodeCard language={language} code={code} artifact={artifact} onDownload={onDownload} />;
      },
      code: ({ node: _n, className, children, ...props }: MarkdownComponentProps) => {
        // Inline code never carries a language- class; block code is handled by `pre`.
        const isBlock = typeof className === 'string' && className.startsWith('language-');
        if (isBlock) return <code className={className} {...props}>{children}</code>;
        return (
          <code
            className="rounded-[5px] border border-[#e6dfd2] bg-[#f4efe6] px-1.5 py-0.5 font-mono text-[0.86em] text-[#7a3f21]"
            {...props}
          >
            {children}
          </code>
        );
      },
    }),
    [messageId, onDownload],
  );

  return (
    <div className={`nexus-markdown ${className || ''}`.trim()}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components as never}>
        {content}
      </ReactMarkdown>
    </div>
  );
};

export { stripNode };
