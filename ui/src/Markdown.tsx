import type { ReactNode } from "react";

function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith("**") && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.length > 2) return <code key={i}>{part.slice(1, -1)}</code>;
    return part;
  });
}

/** Just what the planner's answers use: headings, lists, bold and code. Text only, never HTML or links. */
export function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let items: string[] = [];
  let start = 0; // the first number of an ordered list, 0 for bullets
  const flush = () => {
    if (!items.length) return;
    const rows = items.map((t, i) => <li key={i}>{inline(t)}</li>);
    out.push(
      start ? (
        <ol key={out.length} start={start}>
          {rows}
        </ol>
      ) : (
        <ul key={out.length}>{rows}</ul>
      ),
    );
    items = [];
  };
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*(?:(\d+)[.)]|[-*])\s+(.*)/);
    if (item) {
      if (items.length && !!start !== !!item[1]) flush();
      if (!items.length) start = Number(item[1] ?? 0);
      items.push(item[2]);
      continue;
    }
    flush();
    const head = line.match(/^#{1,4}\s+(.*)/);
    if (head) out.push(<h3 key={out.length}>{inline(head[1])}</h3>);
    else if (line.trim()) out.push(<p key={out.length}>{inline(line)}</p>);
  }
  flush();
  return <div className="prose">{out}</div>;
}
