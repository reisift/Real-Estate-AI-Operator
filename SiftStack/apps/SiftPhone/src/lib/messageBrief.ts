export type BoardMessage = {
  uuid: string;
  created: string;
  message: string;
  authorName: string;
  board: "property" | "owner";
  pinned: boolean;
};

const WHO =
  /\b(brother|sister|daughter|son|wife|husband|spouse|mom|mother|dad|father|niece|nephew|cousin|granddaughter|grandson|uncle|aunt|owner|deceased|estate|relative|ex-wife|ex-husband|personal representative)\b/i;

export function briefMessages(messages: BoardMessage[]) {
  const ordered = [...messages].sort((a, b) => {
    if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
    return Date.parse(b.created || "") - Date.parse(a.created || "");
  });

  const whoLines: string[] = [];
  for (const note of ordered) {
    const sentences = note.message
      .split(/(?<=[.!?])\s+|\n+/)
      .map((s) => s.trim())
      .filter(Boolean);
    for (const sentence of sentences) {
      if (!WHO.test(sentence)) continue;
      const line = sentence.length > 180 ? `${sentence.slice(0, 177)}…` : sentence;
      if (whoLines.some((existing) => existing.toLowerCase() === line.toLowerCase())) {
        continue;
      }
      whoLines.push(line);
      if (whoLines.length >= 3) break;
    }
    if (whoLines.length >= 3) break;
  }

  const newest = ordered[0] ?? null;
  const excerpt = newest
    ? newest.message.replace(/\s+/g, " ").trim().slice(0, 180)
    : "";

  return { ordered, newest, whoLines, excerpt };
}

export function formatNoteWhen(iso: string): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "";
  const delta = Date.now() - ms;
  const mins = Math.round(delta / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 14) return `${days}d ago`;
  return new Date(ms).toLocaleDateString();
}
