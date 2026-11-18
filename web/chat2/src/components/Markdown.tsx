import { Children, isValidElement, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy, WrapText } from "lucide-react";
import { cn } from '../utils/cn';
import { HighlightedCode } from '../lib/highlight';

const HIGHLIGHT_PHRASES = [
  "the short answer",
  "bottom line",
  "nexus take",
  "the honest answer",
  "non-negotiable",
  "non-negotiables",
  "recommendation",
  "recommended next move",
  "what i'd ship",
  "what i'd ship next",
  "the winning deployments",
  "the interesting frontier",
  "the shape that holds up",
  "three findings",
  "where the sources disagree",
  "the trade-off",
  "the trick",
  "remember",
  "important",
  "constraint",
  "key takeaway",
  "what changes my mind",
  "next step",
  "why this shape",
  "the shape that holds up",
  "three findings worth acting on",
  "the pattern is consistent",
  "distillation beats parameter chasing",
  "the practical guidance",
  "the non-negotiables",
  "eval the retriever",
  "make the index a projection",
  "the subtle part",
  "where people get stuck",
  "start with the query mix",
  "the decision is about",
  "the consensus is narrower",
  "the strongest signal",
  "a useful analogy",
  "what i'd test next",
  "the measured split",
];

const HIGHLIGHT_TONES = ["coral", "violet", "mint", "amber"] as const;

function toneFor(text: string) {
  const hash = Array.from(text.toLowerCase()).reduce(
    (total, character) => total + character.charCodeAt(0),
    0,
  );
  return HIGHLIGHT_TONES[hash % HIGHLIGHT_TONES.length];
}

const HIGHLIGHT_PATTERN = new RegExp(
  `\\b(${HIGHLIGHT_PHRASES.join("|").replace(/'/g, "['’]")})\\b`,
  "gi",
);

function decorateText(text: string, keyPrefix: string): ReactNode[] {
  const parts = text.split(new RegExp(HIGHLIGHT_PATTERN.source, "gi"));
  return parts.map((part, index) => {
    if (index % 2 === 1) {
      return (
        <mark
          key={`${keyPrefix}-${index}`}
          className={cn("key-mark", `key-mark-${toneFor(part)}`)}
        >
          {part}
        </mark>
      );
    }
    return part;
  });
}

function decorate(children: ReactNode, keyPrefix = "d"): ReactNode {
  return Children.map(children, (child, index) => {
    if (typeof child === "string") {
      return decorateText(child, `${keyPrefix}-${index}`);
    }
    if (isValidElement<{ children?: ReactNode }>(child) && child.props.children) {
      const type = child.type;
      // Recurse into inline formatting so key phrases inside bold/italic copy
      // still receive a highlight, while links and code stay untouched.
      if (type === "strong" || type === "em") {
        return (
          <child.type key={`${keyPrefix}-${index}`}>
            {decorate(child.props.children, `${keyPrefix}-${index}`)}
          </child.type>
        );
      }
    }
    return child;
  });
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const [wrapped, setWrapped] = useState(false);
  const child = Children.toArray(children)[0];
  let code = "";
  let language = "code";

  if (isValidElement(child)) {
    const props = child.props as { className?: string; children?: ReactNode };
    code = String(props.children ?? "").replace(/\n$/, "");
    const match = /language-([\w-]+)/.exec(props.className ?? "");
    language = match?.[1] ?? "code";
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="my-4 overflow-hidden rounded-xl border border-[#33302a] bg-[#211f1b] shadow-[0_10px_26px_-18px_rgba(20,18,14,0.9)]">
      <div className="flex items-center justify-between border-b border-white/[0.07] px-3.5 py-2">
        <div className="flex items-center gap-2">
          <span className="flex gap-1" aria-hidden="true">
            <span className="h-1.5 w-1.5 rounded-full bg-[#f07049]/70" />
            <span className="h-1.5 w-1.5 rounded-full bg-[#e4b25b]/60" />
            <span className="h-1.5 w-1.5 rounded-full bg-[#69a98d]/60" />
          </span>
          <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-[#a8a194]">
            {language}
          </span>
        </div>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => setWrapped((value) => !value)}
            aria-pressed={wrapped}
            title={wrapped ? "Disable line wrapping" : "Wrap long lines"}
            aria-label="Toggle line wrapping"
            className={cn(
              "focus-ring flex h-6 w-6 items-center justify-center rounded-md transition hover:bg-white/5",
              wrapped ? "text-[#f0a173]" : "text-[#a8a194] hover:text-white",
            )}
          >
            <WrapText size={11} />
          </button>
          <button
            type="button"
            onClick={copy}
            className="focus-ring flex items-center gap-1.5 rounded-md px-1.5 py-1 font-mono text-[10px] text-[#b8b0a2] transition hover:bg-white/5 hover:text-white"
          >
            {copied ? <Check size={11} /> : <Copy size={11} />}
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
      </div>
      <pre
        className={cn(
          "code-block thin-scroll px-4 py-3.5",
          wrapped ? "overflow-x-hidden whitespace-pre-wrap break-words" : "overflow-x-auto",
        )}
      >
        <code className="font-mono text-[12.5px] leading-[1.7] text-[#e9e2d5]">
          <HighlightedCode code={code} language={language} />
        </code>
      </pre>
    </div>
  );
}

const components: Components = {
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {children}
    </a>
  ),
  p: ({ children }) => <p>{decorate(children, "p")}</p>,
  li: ({ children }) => <li>{decorate(children, "li")}</li>,
  td: ({ children }) => <td>{decorate(children, "td")}</td>,
  blockquote: ({ children }) => (
    <blockquote className="quote-rail">{children}</blockquote>
  ),
  h2: ({ children }) => (
    <h2 className="heading-rail heading-rail-coral">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="heading-rail heading-rail-violet">{children}</h3>
  ),
};

export function Markdown({ children }: { children: string }) {
  return (
    <div className="md-body">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
