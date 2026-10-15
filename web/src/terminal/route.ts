/** D1: the terminal answers /terminal and paths below it, nothing else. */
export function isTerminalPath(pathname: string): boolean {
  return /^\/terminal(\/|$)/.test(pathname);
}
