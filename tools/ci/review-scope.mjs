import { git, changedPaths } from "./changed-paths.mjs";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const utf8 = new TextDecoder("utf-8", { fatal: true });
const commit = (ref) =>
  git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").trim();

// A previous head only sets reading order. Always enumerate the whole PR.
export function scope(baseRef, headRef, previousRef) {
  const base = commit(baseRef),
    head = commit(headRef);
  const fork = git("merge-base", base, head).trim();
  const all = changedPaths(fork, head);
  if (!all.length) throw Error("Empty PR diff");
  let priority = all;
  const previous = /^([a-f0-9]{40})\.\.([a-f0-9]{40})$/.exec(previousRef ?? "");
  if (previous?.[1] === base && previous[2] !== head) {
    try {
      const old = commit(previous[2]);
      if (
        git("merge-base", old, head).trim() === old &&
        git("merge-base", base, old).trim() === fork
      ) {
        const changes = changedPaths(old, head);
        if (changes.length) priority = changes;
      }
    } catch {
      console.warn("Previous revision unavailable; reviewing the full diff.");
    }
  }
  return {
    base,
    head,
    revision: base + ".." + head,
    all,
    priority,
    preview:
      "node tools/deploy/resolve-restart-targets.mjs --mode preview --base-ref " +
      base +
      " --head-ref " +
      head,
  };
}

// PR-Agent v1 binds a head only, not the base. Extract hints to investigate,
// never a list of files to trust or exclude.
export function coverage(guide, head) {
  const [visible, state, ...other] = guide
    .replaceAll("\r\n", "\n")
    .split(/^<!-- pr-agent-review-state:/m);
  let last;
  if (!other.length && state?.startsWith("v1\n") && state.trimEnd().endsWith("\n-->")) {
    try {
      last = JSON.parse(state.trimEnd().slice(3, -4)).last_run;
    } catch {
      // A damaged footer cannot establish which revision was reviewed.
    }
  }
  const header = visible.split(/\n<table>|\n\*\*自上次|\*\*Review coverage:\*\*/)[0];
  const link = header.match(/\/commit\/([a-f0-9]{40})\b/)?.[1];
  // A readable current link stands alone if the footer was truncated.
  // A contradictory revision invalidates both sources.
  const revisions = [link, last?.head_sha].filter((s) => s != null);
  const identified =
    header.includes("<!-- pr-agent:review:full -->") &&
    revisions.length > 0 &&
    revisions.every((s) => s === head);
  if (!identified || last?.head_sha !== head) last = undefined;
  // The rendered list may be truncated. The current run's footer can name
  // additional files. Keep the first reason and count each path only once.
  const gaps = [];
  const listed = new Set();
  const add = (reason, entries) => {
    const paths = [];
    for (const entry of entries) {
      const name = entry.name;
      if (typeof name !== "string" || !name || listed.has(name)) continue;
      listed.add(name);
      paths.push(entry.display ?? name);
    }
    if (paths.length || !entries.length) gaps.push({ reason, paths });
  };
  const current = identified ? visible : "";
  for (const section of current
    .split(/^[ \t]*(?:⚠️?\s*)?\*\*Review coverage:\*\*/m)
    .slice(1)) {
    const [reason, ...lines] = section.trim().split("\n");
    const entries = [];
    for (const line of lines) {
      if (!line.trim()) continue;
      if (!line.trim().startsWith("- ")) break;
      const item = line.trim().slice(2);
      // An attached tag may be part of an unquoted Git path. Only a
      // completed code span or a whitespace boundary separates it.
      const tag = /<hr[ \t]*\/?>$/i.exec(item);
      const path = tag ? item.slice(0, tag.index).trimEnd() : item;
      const span = /^(`+)([^`].*?)\1$/.exec(path);
      const separated = tag && (span !== null || path.length < tag.index);
      const display = separated ? path : item;
      let name = span?.[2] ?? display;
      if (span && name.startsWith(" ") && name.endsWith(" ")) name = name.slice(1, -1);
      entries.push({ name, display });
      if (separated) break;
    }
    add(reason, entries);
  }
  if (identified && Array.isArray(last?.excluded_files) && last.excluded_files.length)
    add(
      "Excluded files from the current review state",
      last.excluded_files.map((name) => ({ name }))
    );
  return {
    headMatches: identified,
    baseVerified: false,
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
        : "Inspect all files: no base recorded by PR-Agent",
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const guide = args.at(-1) === "--guide";
  if (guide) args.pop();
  if (args.length < 2 || args.length > 3)
    throw Error(
      "Usage: review-scope.mjs <base> <head> [previous-base..previous-head] [--guide]"
    );
  const plan = scope(...args);
  console.log(
    JSON.stringify(
      {
        ...plan,
        count: plan.all.length,
        report: guide ? coverage(utf8.decode(readFileSync(0)), plan.head) : undefined,
      },
      null,
      2
    )
  );
}
