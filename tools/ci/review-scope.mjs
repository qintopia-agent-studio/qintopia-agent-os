import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const git = (...args) => execFileSync("git", args, { encoding: "utf8" });
const commit = (ref) =>
  git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").trim();
const names = (base, head) =>
  git("diff", "--no-renames", "--name-only", "-z", base, head, "--")
    .split("\0")
    .slice(0, -1);

// A previous head only sets reading order. Always enumerate the whole PR.
export function scope(baseRef, headRef, previousRef) {
  const base = commit(baseRef),
    head = commit(headRef);
  const fork = git("merge-base", base, head).trim();
  const all = names(fork, head);
  if (!all.length) throw Error("Empty PR diff");
  const previous = previousRef && commit(previousRef);
  const related =
    previous &&
    git("merge-base", previous, head).trim() === previous &&
    git("merge-base", base, previous).trim() === fork;
  return {
    base,
    head,
    all,
    priority: related ? names(previous, head) : all,
    preview:
      "node tools/deploy/resolve-restart-targets.mjs --mode preview --base-ref " +
      base +
      " --head-ref " +
      head,
  };
}

// Read the visible footer only. Never infer complete coverage from its absence.
export function coverage(guide, head) {
  const visible = guide.split("<!-- pr-agent-review-state:")[0];
  const header = visible.split(/\n<table>|\n\*\*自上次/)[0];
  const identified =
    header.includes("<!-- pr-agent:review:full -->") &&
    header.includes("/commit/" + head);
  const gaps = visible
    .split("**Review coverage:**")
    .slice(1)
    .map((section) => {
      const [reason, ...lines] = section.trim().split("\n");
      const paths = [];
      for (const line of lines) {
        if (!line.startsWith("- ")) break;
        paths.push(line.slice(2));
      }
      return { reason, paths };
    });
  return {
    identified,
    gaps,
    action:
      !identified || /chunk\(s\) failed|\.\.\. and \d+ more/.test(visible)
        ? "Inspect all files: unbound or incomplete report"
        : gaps.length
          ? "Review omitted and clipped paths and their callers"
          : "No listed gaps; verify the full checklist",
  };
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const guide = args.at(-1) === "--guide";
  if (guide) args.pop();
  if (args.length < 2 || args.length > 3)
    throw Error("Usage: review-scope.mjs <base> <head> [previous] [--guide]");
  const plan = scope(...args);
  console.log(
    JSON.stringify(
      {
        ...plan,
        count: plan.all.length,
        report: guide ? coverage(readFileSync(0, "utf8"), plan.head) : undefined,
      },
      null,
      2
    )
  );
}
