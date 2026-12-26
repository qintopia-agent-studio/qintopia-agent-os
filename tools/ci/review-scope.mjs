import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const git = (...args) =>
  execFileSync("git", args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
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
  let priority = all;
  if (previousRef) {
    try {
      const previous = commit(previousRef);
      if (
        git("merge-base", previous, head).trim() === previous &&
        git("merge-base", base, previous).trim() === fork
      )
        priority = names(previous, head);
    } catch {
      console.warn("Previous revision unavailable; reviewing the full diff.");
    }
  }
  return {
    base,
    head,
    all,
    priority,
    preview:
      "node tools/deploy/resolve-restart-targets.mjs --mode preview --base-ref " +
      base +
      " --head-ref " +
      head,
  };
}

// Use the last run for revision identity, never past findings for coverage.
export function coverage(guide, head) {
  const [visible, state, ...other] = guide
    .replaceAll("\r\n", "\n")
    .split("<!-- pr-agent-review-state:");
  let last;
  if (!other.length && state?.startsWith("v1\n") && state.trimEnd().endsWith("\n-->")) {
    try {
      last = JSON.parse(state.trimEnd().slice(3, -4)).last_run;
    } catch {
      // A damaged footer cannot establish which revision was reviewed.
    }
  }
  const header = visible.split(/\n<table>|\n\*\*自上次/)[0];
  const link = header.match(/\/commit\/([a-f0-9]{40})\b/)?.[1];
  const identified =
    header.includes("<!-- pr-agent:review:full -->") &&
    (link ?? last?.head_sha) === head &&
    (state === undefined || last?.head_sha === head);
  const gaps = visible
    .split("**Review coverage:**")
    .slice(1)
    .map((section) => {
      const [reason, ...lines] = section.trim().split("\n");
      const paths = [];
      for (const line of lines) {
        if (!line.trim()) continue;
        if (!line.trim().startsWith("- ")) break;
        paths.push(line.trim().slice(2));
      }
      return { reason, paths };
    });
  const listed = new Set(gaps.flatMap((gap) => gap.paths));
  return {
    identified,
    listed: listed.size,
    gaps,
    action:
      !identified ||
      last?.complete !== true ||
      last.kind !== "full" ||
      !Array.isArray(last.excluded_files) ||
      last.excluded_files.length ||
      gaps.length ||
      /chunk\(s\) failed|\.\.\. and \d+ more/.test(visible)
        ? "Inspect all files: unbound or incomplete report"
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
