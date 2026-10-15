/** D8.6: the public status page answers /status (and /status/), nothing else. */
export function isStatusPath(pathname: string): boolean {
  return /^\/status\/?$/.test(pathname);
}
