import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";

const branch = "release-please--branches--master--components--qintopia-agent-os";
const metadata = new Set(["CHANGELOG.md", ".release-please-manifest.json"]);

export function dispatchChecks(api, repo, base, number) {
  if (!/^[1-9]\d*$/.test(number) || !/^[a-f0-9]{40}$/.test(base))
    throw Error("Invalid release input");
  function head() {
    const pr = api("pulls/" + number);
    if (
      pr.state !== "open" ||
      pr.base.ref !== "master" ||
      pr.base.sha !== base ||
      pr.head.repo?.full_name !== repo ||
      pr.head.ref !== branch ||
      pr.user.login !== "github-actions[bot]" ||
      !pr.body?.includes("This PR was generated with [Release Please]") ||
      !/^[a-f0-9]{40}$/.test(pr.head.sha)
    )
      throw Error("Untrusted or outdated release PR");
    return pr.head.sha;
  }
  const sha = head();
  function tree(ref) {
    const result = api("git/trees/" + ref);
    if (result.truncated || !result.tree.length) throw Error("Incomplete tree");
    return new Map(result.tree.map(({ path, mode, sha }) => [path, mode + ":" + sha]));
  }
  const before = tree(base),
    after = tree(sha);
  for (const file of new Set([...before.keys(), ...after.keys()])) {
    if (before.get(file) === after.get(file)) continue;
    if (
      !metadata.has(file) ||
      ![before, after].every((t) => t.get(file)?.startsWith("100644:"))
    )
      throw Error("Unexpected release diff");
  }
  if (
    before.get(".release-please-manifest.json") ===
    after.get(".release-please-manifest.json")
  )
    throw Error("Missing version change");
  for (const workflow of ["ci.yml", "pr-agent.yml"]) {
    const route = "actions/workflows/" + workflow;
    const runs = api(
      route + "/runs?event=workflow_dispatch&head_sha=" + sha + "&branch=" + branch
    );
    if (runs.total_count > 0) continue;
    if (runs.total_count !== 0 || head() !== sha)
      throw Error("Cannot verify release head");
    api(route + "/dispatches", {
      ref: branch,
      inputs: { release_please_pr_number: String(number) },
    });
    console.log("Requested", workflow, sha);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { GITHUB_REPOSITORY: repo, GITHUB_SHA, PR_NUMBER } = process.env;
  dispatchChecks(
    (route, body) => {
      const output = execFileSync(
        "gh",
        [
          "api",
          "repos/" + repo + "/" + route,
          ...(body ? ["--method", "POST", "--input", "-"] : []),
        ],
        { encoding: "utf8", input: JSON.stringify(body), maxBuffer: 8 * 1024 * 1024 }
      );
      if (!body) return JSON.parse(output);
    },
    repo,
    GITHUB_SHA,
    PR_NUMBER
  );
}
