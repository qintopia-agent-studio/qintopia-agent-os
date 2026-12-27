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
export function changedFiles(base, head) {
  if (![base, head].every((x) => /^[a-f0-9]{40}$/.test(x)))
    throw Error("Missing diff identity");
  const fields = git(
    "diff",
    "--no-ext-diff",
    "--no-color",
    "--no-relative",
    "--no-renames",
    "--ignore-submodules=none",
    "--raw",
    "-z",
    base,
    head,
    "--"
  ).split("\0");
  // With renames disabled each raw record is a header and one literal path.
  if (fields.pop() !== "" || fields.length % 2) throw Error("Incomplete git diff");
  const files = [];
  for (let i = 0; i < fields.length; i += 2) {
    const modes = /^:([0-7]{6}) ([0-7]{6}) [0-9a-f]+ [0-9a-f]+ [ADMT]$/.exec(fields[i]);
    const path = fields[i + 1];
    if (!modes || !path) throw Error("Unexpected git diff record");
    // An absent side is normal for an addition or deletion.
    const regular = modes
      .slice(1)
      .every((mode) => ["000000", "100644", "100755"].includes(mode));
    files.push({ path, regular });
  }
  return files;
}

export function changedPaths(base, head) {
  return changedFiles(base, head).map((file) => file.path);
}
