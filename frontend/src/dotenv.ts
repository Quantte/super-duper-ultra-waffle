export type DotenvEntry = {
  key: string;
  value: string;
};

export type DotenvParseResult = {
  entries: DotenvEntry[];
  errors: string[];
};

const keyPattern = /^[A-Za-z_][A-Za-z0-9_]*$/;

function unquote(value: string) {
  const trimmed = value.trim();
  if (trimmed.length >= 2 && trimmed.startsWith('"') && trimmed.endsWith('"')) {
    return trimmed
      .slice(1, -1)
      .replace(/\\n/g, "\n")
      .replace(/\\"/g, '"')
      .replace(/\\\\/g, "\\");
  }
  if (trimmed.length >= 2 && trimmed.startsWith("'") && trimmed.endsWith("'")) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

export function parseDotenv(input: string): DotenvParseResult {
  const entries = new Map<string, string>();
  const errors: string[] = [];

  input.split(/\r?\n/).forEach((rawLine, index) => {
    const lineNumber = index + 1;
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) {
      return;
    }

    const normalized = line.startsWith("export ") ? line.slice(7).trim() : line;
    const equalsIndex = normalized.indexOf("=");
    if (equalsIndex < 1) {
      errors.push(`Line ${lineNumber}: expected KEY=value`);
      return;
    }

    const key = normalized.slice(0, equalsIndex).trim();
    if (!keyPattern.test(key)) {
      errors.push(`Line ${lineNumber}: invalid key ${key || "(empty)"}`);
      return;
    }

    entries.set(key, unquote(normalized.slice(equalsIndex + 1)));
  });

  return {
    entries: Array.from(entries.entries()).map(([key, value]) => ({ key, value })),
    errors,
  };
}

