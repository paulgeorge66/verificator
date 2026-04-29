export function applyUnifiedDiff(original: string, diffText: string): string {
  const lines = diffText.split("\n");
  const hunkStart = lines.findIndex((line) => line.startsWith("@@"));
  if (hunkStart < 0) {
    throw new Error("No hunk found in unified diff.");
  }

  const originalLines = original.split("\n");
  const result: string[] = [];
  let sourceIndex = 0;

  for (let i = hunkStart; i < lines.length; i += 1) {
    const line = lines[i];
    if (line.startsWith("@@")) {
      const match = line.match(/^@@ -(\d+),?(\d+)? \+(\d+),?(\d+)? @@/);
      if (!match) throw new Error("Invalid hunk header.");
      const oldStart = Math.max(0, Number(match[1]) - 1);
      while (sourceIndex < oldStart && sourceIndex < originalLines.length) {
        result.push(originalLines[sourceIndex]);
        sourceIndex += 1;
      }
      continue;
    }

    if (line.startsWith("\\ No newline")) {
      continue;
    }

    const marker = line[0];
    const content = line.slice(1);
    if (marker === " ") {
      if (originalLines[sourceIndex] !== content) {
        throw new Error("Context mismatch while applying patch.");
      }
      result.push(content);
      sourceIndex += 1;
    } else if (marker === "-") {
      if (originalLines[sourceIndex] !== content) {
        throw new Error("Delete mismatch while applying patch.");
      }
      sourceIndex += 1;
    } else if (marker === "+") {
      result.push(content);
    }
  }

  while (sourceIndex < originalLines.length) {
    result.push(originalLines[sourceIndex]);
    sourceIndex += 1;
  }

  return result.join("\n");
}
