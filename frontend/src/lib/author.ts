const KEY = "blogAgent.author";

/** The author name last used on this browser, or "" (also when storage is blocked). */
export function getAuthor(): string {
  try {
    return localStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

export function setAuthor(name: string): void {
  try {
    localStorage.setItem(KEY, name);
  } catch {
    // storage blocked: the author just isn't remembered
  }
}
