import type { ReactNode } from 'react';
import Markdown, { RuleType, slugify, type MarkdownToJSX } from 'markdown-to-jsx/react';

/**
 * The URL if it is relative or uses a protocol a README has a use for, else
 * null, which drops the attribute. An allowlist, because the library's own
 * check only blocks the known-bad protocols and lets `file:` through.
 */
function safeUrl(value: string): string | null {
  const protocol = /^([^:/?#]*):/.exec(value)?.[1];
  return protocol === undefined || /^(https?|ircs?|mailto|xmpp)$/i.test(protocol) ? value : null;
}

const footnoteId = (label: string) => `user-content-fn-${slugify(label)}`;

/** A tag with only its content: the library gives headings an id made from
 *  their text, which could repeat an id the app itself uses. */
const plain = (Tag: 'h4' | 'h5' | 'h6') =>
  function Plain({ children }: { children?: ReactNode }) {
    return <Tag>{children}</Tag>;
  };

const options: MarkdownToJSX.Options = {
  disableParsingRawHTML: true,
  disableAutoLink: true,
  disableFrontmatter: true,
  forceBlock: true,
  wrapper: null,
  sanitizer: safeUrl,
  // Footnotes get a prefixed id for the same reason; the reference has to match.
  slugify: footnoteId,
  renderRule: (next, node, _renderChildren, state) =>
    node.type === RuleType.footnoteReference ? (
      <a key={state.key} href={`#${footnoteId(node.text)}`} className="text-bambu-green hover:underline">
        <sup>{node.text}</sup>
      </a>
    ) : (
      next()
    ),
  overrides: {
    h1: ({ children }) => <h1 className="text-lg font-semibold text-white mt-2 mb-1">{children}</h1>,
    h2: ({ children }) => <h2 className="text-base font-semibold text-white mt-2 mb-1">{children}</h2>,
    h3: ({ children }) => <h3 className="text-sm font-semibold text-white mt-2 mb-1">{children}</h3>,
    p: ({ children }) => <p className="my-1">{children}</p>,
    ul: ({ children }) => <ul className="list-disc list-inside space-y-0.5 ml-2">{children}</ul>,
    ol: ({ children }) => <ol className="list-decimal list-inside space-y-0.5 ml-2">{children}</ol>,
    li: ({ children }) => <li>{children}</li>,
    code: ({ children, className }) => {
      const inline = !className;
      return inline ? (
        <code className="px-1 py-0.5 bg-bambu-dark rounded text-xs font-mono text-bambu-green">{children}</code>
      ) : (
        <code className="block p-2 bg-bambu-dark rounded text-xs font-mono text-bambu-gray-light overflow-x-auto">{children}</code>
      );
    },
    pre: ({ children }) => <pre className="my-2">{children}</pre>,
    blockquote: ({ children }) => (
      <blockquote className="border-l-2 border-bambu-dark-tertiary pl-3 text-bambu-gray italic">{children}</blockquote>
    ),
    a: ({ children, href }) => (
      <a href={href} target="_blank" rel="noopener noreferrer" className="text-bambu-green hover:underline">
        {children}
      </a>
    ),
    table: ({ children }) => (
      <div className="overflow-x-auto">
        <table className="min-w-full text-xs border-collapse">{children}</table>
      </div>
    ),
    th: ({ children }) => <th className="border border-bambu-dark-tertiary px-2 py-1 text-left font-semibold text-white">{children}</th>,
    td: ({ children }) => <td className="border border-bambu-dark-tertiary px-2 py-1">{children}</td>,
    hr: () => <hr className="border-bambu-dark-tertiary my-2" />,
    h4: plain('h4'),
    h5: plain('h5'),
    h6: plain('h6'),
    input: ({ checked }) => <input type="checkbox" checked={checked} disabled readOnly />,
  },
};

/**
 * Markdown written by a user, styled for the app: a folder README (#1268) and
 * the Connect slicer page's instructions (#3602).
 *
 * Raw HTML is shown as text, not rendered, and links open in a new tab without
 * the opener. GFM tables, task lists, footnotes and strikethrough work.
 *
 * Bare URLs don't turn into links. That began as a way to keep a regex
 * lookbehind, which iOS 16.0-16.3 cannot parse, out of the bundle (#2971).
 * markdown-to-jsx has none, and check-browser-baseline.mjs fails the build if
 * one ever comes back.
 */
export function MarkdownContent({ children }: { children: string }) {
  return <Markdown options={options}>{children}</Markdown>;
}
