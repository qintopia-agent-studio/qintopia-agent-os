import { execFileSync } from "node:child_process";

// A path containing invalid bytes must not alias another path in the inventory.
const utf8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
export const git = (...args) =>
  utf8.decode(
    execFileSync("git", args, {
      stdio: ["ignore", "pipe", "pipe"],
      maxBuffer: 32 * 1024 * 1024,
    })
  );

// Enumerate the exact two trees selected by each caller. Local Git preferences
// may not filter paths out of CI or the PR review inventory.
export function changedPaths(base, head) {
  if (![base, head].every((x) => /^[a-f0-9]{40}$/.test(x)))
    throw Error("Missing diff identity");
  return git(
    "diff",
    "--no-relative",
    "--no-renames",
    "--ignore-submodules=none",
    "--name-only",
    "-z",
    base,
    head,
    "--"
  )
    .split("\0")
    .slice(0, -1);
}
