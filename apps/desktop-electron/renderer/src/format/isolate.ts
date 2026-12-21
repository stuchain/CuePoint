/**
 * Wraps a name taken from the user's music in Unicode isolation marks (first-strong isolate), so
 * an Arabic or Hebrew title inside a line like "Selected: name · 8A" keeps its own direction and
 * does not reorder the key or count next to it (A7).
 */
export function isolate(name: string): string {
  return `\u2068${name}\u2069`;
}
