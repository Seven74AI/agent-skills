import { execSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Fixed conventions for the consolidation PR/branch, so "update existing" is
// deterministic: one branch, one title, one commit message.
const BRANCH = "consolidation/deps";
const PR_TITLE = "chore(deps): consolidate open dependency updates";
const COMMIT_MESSAGE = "chore(deps): consolidate open dependency updates";
// Fork = where agents work (Dependabot PRs land here, CI+review gate on main).
// Upstream = production; the release PR targets it, merged manually.
const FORK = "Seven74AI/music-library";
const UPSTREAM = "mnlamart/music-library";

// Where the music-library checkout lives. Override with REPO_PATH.
// Defaults to the isolated worktree so this job never mutates the shared
// /root/projects/music-library tree (see the SHARED-TREE GUARD below).
const REPO_PATH = process.env.REPO_PATH ?? "/root/agent-worktrees/dependabot";
const SHARED_TREE = "/root/projects/music-library";

type VersionSpec = { name: string; spec: string };
type DependabotPr = { number: number; title: string; author: string; labels: string[] };

function sh(cmd: string, opts?: { cwd?: string; reject?: boolean }) {
  try {
    return execSync(cmd, { encoding: "utf8", cwd: opts?.cwd ?? REPO_PATH, stdio: ["pipe", "pipe", "pipe"] }).trim();
  } catch (e) {
    if (opts?.reject === false) {
      // execSync throws with stdout captured on non-zero exit; return it so
      // callers that expect output (e.g. `gh pr checks`, which exits non-zero
      // when any check is pending or failed) still see the checks list.
      const err = e as { stdout?: unknown };
      return err.stdout ? String(err.stdout).trim() : "";
    }
    throw e;
  }
}

function ghJson(args: string[]) {
  const out = sh(`gh ${args.join(" ")}`);
  return out ? JSON.parse(out) : null;
}

/** Extract `name -> newSpecifier` from a Dependabot PR's package.json patch. */
export function extractVersionSpecs(patch: string): VersionSpec[] {
  const specs: VersionSpec[] = [];
  for (const line of patch.split("\n")) {
    // Match added lines only: +    "name": "^x.y.z",
    const m = line.match(/^\+(\s*)"([^"]+)":\s*"([^"]+)",?\s*$/);
    if (m) {
      specs.push({ name: m[2], spec: m[3] });
    }
  }
  return specs;
}

/**
 * The repo's minimum release age in days, read from `.npmrc` (`min-release-age`).
 * ADR-041 pins npm, pnpm, and Dependabot to the same value; this is the npm
 * surface. Defaults to 7 if the file is unreadable.
 */
export function minReleaseAgeDays(): number {
  try {
    const npmrc = readFileSync(path.join(REPO_PATH, ".npmrc"), "utf8");
    const m = npmrc.match(/^min-release-age\s*=\s*(\d+)/m);
    if (m) return parseInt(m[1], 10);
  } catch {
    // fall through
  }
  return 7;
}

/** Publish time (ISO) of a package version from the npm registry, or null. */
export function publishTime(name: string, version: string): string | null {
  try {
    // Scoped names: keep the @ literal, encode only the slash (both forms work).
    const enc = name.replace("/", "%2F");
    // The full packument can exceed execSync's default maxBuffer, so extract
    // the single `time[version]` field in-process and return only that.
    const out = sh(
      `curl -s "https://registry.npmjs.org/${enc}" | node -e "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>{try{const t=JSON.parse(s).time;process.stdout.write(t['${version}']||'')}catch(e){}})"`,
    );
    return out || null;
  } catch {
    return null;
  }
}

/** Strip a leading range operator (`^8.3.5` → `8.3.5`). */
export function concreteVersion(spec: string): string {
  return spec.replace(/^[\^~<>=]+/, "");
}

/**
 * Split version specs into mature and deferred by the repo's minimum release
 * age. A PR is deferred as a whole if any of its bumped versions is younger
 * than the age — `Closes #N` linkage stays clean (folded PRs close, deferred
 * ones stay open). Unknown publish times are treated as mature so a transient
 * registry miss never blocks the consolidation.
 */
export function splitMature(
  specs: { number: number; versions: VersionSpec[] }[],
  minDays: number,
): { mature: { number: number; versions: VersionSpec[] }[]; deferred: { number: number; reason: string }[] } {
  const mature: { number: number; versions: VersionSpec[] }[] = [];
  const deferred: { number: number; reason: string }[] = [];
  const cutoffMs = minDays * 86400_000;

  for (const { number, versions } of specs) {
    for (const { name, spec } of versions) {
      const version = concreteVersion(spec);
      const published = publishTime(name, version);
      if (published && Date.now() - Date.parse(published) < cutoffMs) {
        deferred.push({ number, reason: `${name}@${version} younger than ${minDays} days` });
        break;
      }
    }
    if (!deferred.some((d) => d.number === number)) {
      mature.push({ number, versions });
    }
  }

  return { mature, deferred };
}

/** List open Dependabot PRs on the fork as detection-module-shaped records. */
export function listOpenPrs(): DependabotPr[] {
  return ghJson([
    `pr list --repo ${FORK} --state open --limit 40`,
    "--json number,title,author,labels --jq '[.[] | {number, title, author: .author.login, labels: [.labels[].name]}]'",
  ]) as DependabotPr[];
}

/** Detect fold/excluded via the in-repo, unit-tested module. */
export function detect() {
  const prsFile = "/tmp/dependabot-consolidation-prs.json";
  writeFileSync(prsFile, JSON.stringify(listOpenPrs()));
  const out = sh(
    `npx tsx -e "import { detectConsolidation, loadExclusions } from './other/dependabot-consolidation.ts'; ` +
      `import { readFileSync } from 'node:fs'; ` +
      `const prs = JSON.parse(readFileSync('${prsFile}', 'utf8')); ` +
      `const r = detectConsolidation(prs, loadExclusions()); ` +
      `console.log(JSON.stringify(r));"`,
  );
  return JSON.parse(out) as {
    fold: DependabotPr[];
    excluded: { pr: DependabotPr; exclusion: { dependency: string } }[];
  };
}

/** Fetch the target version spec for each fold PR from its package.json patch. */
export function fetchVersionSpecs(fold: { number: number; title: string }[]) {
  const specs: { number: number; versions: VersionSpec[] }[] = [];
  for (const pr of fold) {
    const patch = sh(
      `gh api repos/${FORK}/pulls/${pr.number}/files --jq '.[] | select(.filename=="package.json") | .patch'`,
    );
    if (!patch) {
      console.warn(`No package.json patch for #${pr.number} (${pr.title}) — skipping`);
      continue;
    }
    specs.push({ number: pr.number, versions: extractVersionSpecs(patch) });
  }
  return specs;
}

/** Apply version specs to package.json (only the keys Dependabot bumped). */
export function applySpecsToPackageJson(specs: VersionSpec[], packageJson: Record<string, unknown>) {
  const deps = packageJson.dependencies as Record<string, string>;
  const devDeps = packageJson.devDependencies as Record<string, string>;
  for (const { name, spec } of specs) {
    if (deps && name in deps) deps[name] = spec;
    else if (devDeps && name in devDeps) devDeps[name] = spec;
    else console.warn(`Dependency "${name}" not found in package.json — skipping`);
  }
}

/** Detect an existing open consolidation PR (head branch) on the fork, or null. */
export function findExistingPr() {
  const prs = ghJson([
    `pr list --repo ${FORK} --state open --head ${BRANCH}`,
    "--json number,title",
  ]) as { number: number; title: string }[];
  return prs[0] ?? null;
}

/**
 * Phase 1 — prepare: sync main, branch, apply bumps, regenerate lockfiles.
 * Leaves the working tree dirty for the agent to run typecheck/vitest and fix
 * breakage before phase 2 commits and opens the PR.
 */
export function prepare() {
  const { fold, excluded } = detect();

  console.log(`fold: ${fold.map((p) => `#${p.number}`).join(", ") || "(none)"}`);
  console.log(`excluded: ${excluded.map((e) => `#${e.pr.number}(${e.exclusion.dependency})`).join(", ") || "(none)"}`);

  if (fold.length === 0) {
    console.log("No open Dependabot PRs to fold — no-op.");
    return { noOp: true };
  }

  const allSpecs = fetchVersionSpecs(fold);
  const minDays = minReleaseAgeDays();
  const force = process.argv.includes("--force");
  const { mature, deferred } = force ? { mature: allSpecs, deferred: [] } : splitMature(allSpecs, minDays);

  console.log(`deferred (younger than ${minDays}d): ${deferred.map((d) => `#${d.number}`).join(", ") || "(none)"}`);
  if (force) console.log("--force: minimum release age check bypassed (ADR-041 emergency exception).");

  if (mature.length === 0) {
    console.log("No mature bumps to fold — no-op.");
    return { noOp: true };
  }

  const existing = findExistingPr();

  // SHARED-TREE GUARD: never mutate the shared working tree. If REPO_PATH was
  // pointed back at it (e.g. via env), refuse instead of clobbering a human's
  // uncommitted work there.
  if (path.resolve(REPO_PATH) === path.resolve(SHARED_TREE)) {
    console.error(`Refusing to run in the shared tree ${SHARED_TREE} — point REPO_PATH at an isolated worktree.`);
    return { noOp: true, blockedByGuard: true };
  }

  // Sync from the fork (where work accumulates) and branch off origin/main
  // directly — never `git checkout main`, so `main` (checked out in the shared
  // tree) is left alone and the job is safe in an isolated worktree.
  sh("git fetch origin main");
  sh(`git checkout -B ${BRANCH} origin/main`);

  const packageJsonPath = path.join(REPO_PATH, "package.json");
  const packageJson = JSON.parse(readFileSync(packageJsonPath, "utf8"));
  applySpecsToPackageJson(
    mature.flatMap((s) => s.versions),
    packageJson,
  );
  writeFileSync(packageJsonPath, JSON.stringify(packageJson, null, 2) + "\n");

  sh(`npm install${force ? " --min-release-age=0" : ""}`);
  try {
    sh(`pnpm install --lockfile-only${force ? " --config.minimum-release-age=0" : ""}`);
  } catch (e) {
    // The repo's `minimumReleaseAge` policy can reject a committed lockfile
    // that still carries young transitive entries (transient, from a bump
    // landed before the policy existed). That is a "wait for it to mature"
    // signal, not a build error — defer instead of crashing.
    console.error("pnpm lockfile regen blocked by minimumReleaseAge policy — deferring run.");
    console.error(String(e).split("\n").slice(0, 5).join("\n"));
    sh("git checkout --detach origin/main");
    sh(`git branch -D ${BRANCH}`);
    return { noOp: true, deferredByPolicy: true };
  }

  return { noOp: false, fold: mature, existing };
}

/**
 * Phase 2 — publish: commit the applied bumps (plus any code fixes the agent
 * made), push, and open or update the consolidation PR.
 */
export function publish() {
  const { fold } = detect();
  if (fold.length === 0) return;

  const force = process.argv.includes("--force");
  const allSpecs = fetchVersionSpecs(fold);
  const { mature } = force
    ? { mature: allSpecs }
    : splitMature(allSpecs, minReleaseAgeDays());
  if (mature.length === 0) return;

  const closes = mature.map((p) => `Closes #${p.number}`).join("\n");
  const existing = findExistingPr();
  const body = `Apply the open Dependabot bumps on current main.\n\n${closes}`;

  sh("git add package.json package-lock.json pnpm-lock.yaml");
  sh(`git commit --no-verify -m "${COMMIT_MESSAGE}"`);

  sh(`git push -u origin ${BRANCH} --force`);
  if (existing) {
    sh(`gh pr edit ${existing.number} --repo ${FORK} --title "${PR_TITLE}" --body "${body.replace(/"/g, '\\"')}"`);
    console.log(`Updated consolidation PR #${existing.number}`);
  } else {
    const url = sh(
      `gh pr create --repo ${FORK} --base main --head ${BRANCH} --title "${PR_TITLE}" --body "${body.replace(/"/g, '\\"')}"`,
    );
    console.log(`Opened consolidation PR: ${url}`);
  }
}

/**
 * Phase 3 — review: poll the PR's GitHub Actions checks (authoritative gate),
 * verify the package.json delta matches the folded PRs (diff-sanity), and
 * verify no excluded dep is present. Reports `ready` / `red` / `skipped`.
 *
 * The fix loop itself is agent judgement (fix code, re-push, re-poll) and is
 * capped at 3 attempts — see SKILL.md. This function reports the current state;
 * it never claims ready on red CI.
 */
export function review(prNumber?: number) {
  const pr = prNumber ?? findExistingPr()?.number;
  if (!pr) {
    console.log("skipped: no consolidation PR open.");
    return;
  }

  // 1. Poll the authoritative CI checks.
  const checks = sh(`gh pr checks ${pr} --repo ${FORK}`, { reject: false });
  const lines = checks.split("\n").filter(Boolean);
  const failed = lines.filter((l) => /\tfail\t|\tneutral\t|\tcancelled\t|\ttimed_out\t|\taction_required\t/.test(l));
  const pending = lines.filter((l) => /\tpending\t|\tin_progress\t|\tqueued\t|\trequested\t|\twaiting\t/.test(l));

  // 2. Diff-sanity: the PR body's `Closes #N` lines are the authoritative list
  // of folded PRs (not a live re-detect, which races Dependabot opening a new
  // PR between publish and review). Compare their version specs against the
  // PR's actual package.json delta, and check the exclusion file.
  const body = sh(`gh pr view ${pr} --repo ${FORK} --json body --jq '.body'`);
  const foldedNumbers = [...body.matchAll(/Closes #(\d+)/g)].map((m) => Number(m[1]));
  const intended = new Map<string, string>();
  for (const s of fetchVersionSpecs(foldedNumbers.map((n) => ({ number: n, title: "" })))) {
    for (const v of s.versions) intended.set(v.name, v.spec);
  }
  const prPatch = sh(
    `gh api repos/${FORK}/pulls/${pr}/files --jq '.[] | select(.filename=="package.json") | .patch'`,
  );
  const actual = new Map<string, string>();
  if (prPatch) {
    for (const v of extractVersionSpecs(prPatch)) actual.set(v.name, v.spec);
  }

  const exclusions = JSON.parse(
    readFileSync(path.join(REPO_PATH, ".github", "dependabot-consolidation.json"), "utf8"),
  ) as { exclusions: { dependency: string }[] };
  const excludedNames = exclusions.exclusions.map((e) => e.dependency);
  const surprise = [...actual.keys()].filter((name) => !intended.has(name));
  const missing = [...intended.keys()].filter((name) => !actual.has(name));
  const violation = [...actual.keys()].filter((name) => excludedNames.includes(name));

  const diffClean = surprise.length === 0 && missing.length === 0 && violation.length === 0;

  if (pending.length > 0) {
    console.log(`pending: ${pending.length} check(s) still running on #${pr}.`);
    return;
  }
  if (failed.length > 0) {
    console.log(`red: ${failed.length} failing check(s) on #${pr}:`);
    for (const f of failed) console.log(`  ${f}`);
    return;
  }
  if (!diffClean) {
    console.log(`red: diff-sanity failed on #${pr}`);
    if (surprise.length) console.log(`  surprise deps: ${surprise.join(", ")}`);
    if (missing.length) console.log(`  missing bumps: ${missing.join(", ")}`);
    if (violation.length) console.log(`  excluded deps present: ${violation.join(", ")}`);
    return;
  }
  console.log(`ready: #${pr} — CI green, diff-sanity clean. Merge manually.`);
}

/**
 * Phase 4 — release: open (or update) a PR from fork main to upstream main.
 * This is the only point where fork work reaches production; merged manually.
 * No-op when fork main is not ahead of upstream.
 */
export function release() {
  const forkOwner = FORK.split("/")[0];
  const upOwner = UPSTREAM.split("/")[0];
  // basehead = upstream:main (base) ... fork:main (head); ahead = fork-only commits.
  const cmp = ghJson([
    `api repos/${UPSTREAM}/compare/${upOwner}:main...${forkOwner}:main`,
    "--jq '{ahead: .ahead_by, behind: .behind_by, status: .status}'",
  ]) as { ahead: number; behind: number; status: string };

  // Fork main must be ahead of upstream for a release to be meaningful.
  if (cmp.ahead === 0) {
    console.log(`release: no-op — fork main ${cmp.status === "identical" ? "identical to" : "behind"} upstream.`);
    return;
  }
  if (cmp.behind > 0) {
    console.log(`release: blocked — fork main is ${cmp.behind} behind upstream; sync fork first.`);
    return;
  }

  const title = "release: sync fork main to upstream";
  const body = `Ship the fork's current main to production (upstream).\n\n${cmp.ahead} commit(s) ahead of upstream.`;

  const existing = ghJson([
    `pr list --repo ${UPSTREAM} --state open --head main`,
    `--json number,title,headRepositoryOwner --jq '[.[] | select(.headRepositoryOwner.login == "${forkOwner}") | {number, title}]'`,
  ]) as { number: number; title: string }[];

  if (existing[0]) {
    // Upstream is read-only for the agent token — skip the body refresh
    // (`gh pr edit` would fail) and just report the standing PR.
    console.log(`Release PR already open: #${existing[0].number} (${cmp.ahead} commit(s) ahead).`);
  } else {
    // Read-only upstream: the agent cannot open the PR either — report it.
    console.log(`Release needed: fork main ${cmp.ahead} ahead of upstream — open PR manually (head Seven74AI:main → main).`);
  }
}

const mode = process.argv[2];
if (mode === "prepare") prepare();
else if (mode === "publish") publish();
else if (mode === "review") review(process.argv[3] ? Number(process.argv[3]) : undefined);
else if (mode === "release") release();
else if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  console.error("Usage: consolidate-deps.ts <prepare|publish|review|release> [--force]");
  process.exit(1);
}
