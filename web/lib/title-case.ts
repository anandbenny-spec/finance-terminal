// Capitals for headings, page and tab titles, menu items and tabs: every main word (Anand, 29 Dec 2026). The shared
// parts that draw those (Section, Panel, PageHeader, Tabs, Nav, pageTitle) pass their text through here, so a new
// heading written in any case comes out right. It only ever raises a first letter and never lowers one, so names,
// tickers and "FOMC" pass through untouched.

/** Small words that stay lowercase inside a title (never first, last or after a colon). */
const SMALL = new Set(["a", "an", "and", "as", "at", "but", "by", "for", "from", "if", "in", "into", "nor", "of", "on", "or", "per", "than", "the", "to", "via", "vs", "with"]);
/** Units and abbreviations that are written small wherever they are. */
const UNITS = new Set(["bps", "pp", "p.a.", "p.", "e.g.", "i.e."]);

/** The first letter raised, if the word's letters are all lowercase ("iShares" and "eClerx" stay as they are). */
function raise(word: string): string {
  if (/\p{Lu}/u.test(word)) return word;
  return word.replace(/^([^\p{L}\p{N}]*)(\p{Ll})/u, (_, before: string, letter: string) => before + letter.toUpperCase());
}

export function titleCase(text: string): string {
  const parts = text.split(/(\s+)/);
  const words = parts.map((p, i) => (/\S/.test(p) && /[\p{L}\p{N}]/u.test(p) ? i : -1)).filter((i) => i >= 0);
  return parts
    .map((part, i) => {
      const n = words.indexOf(i);
      if (n < 0) return part;
      const bare = part.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}.]+$/gu, "");
      if (UNITS.has(bare)) return part;
      const opens = n === 0 || n === words.length - 1 || /[:?]$/.test(parts.slice(0, i).join("").trimEnd());
      return part
        .split("-")
        .map((piece, k) => (SMALL.has(piece.replace(/[^\p{L}]/gu, "")) && !(opens && k === 0) ? piece : raise(piece)))
        .join("-");
    })
    .join("");
}
