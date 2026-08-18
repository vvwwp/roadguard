#!/usr/bin/env bash
set -euo pipefail

export TMPDIR="${TMPDIR:-/tmp}"
BASE_URL="${ROADGUARD_BROWSER_URL:-http://127.0.0.1:8080}"
SESSION="roadguard-m8-${RANDOM}-${RANDOM}"
PWCLI=(npm exec --prefix web -- playwright-cli "-s=${SESSION}")

run_checked() {
  local output
  if ! output=$("${PWCLI[@]}" "$@" 2>&1); then
    printf '%s\n' "$output" >&2
    return 1
  fi
  if [[ "$output" == *"### Error"* ]]; then
    printf '%s\n' "$output" >&2
    return 1
  fi
  printf '%s\n' "$output"
}

cleanup() {
  "${PWCLI[@]}" close >/dev/null 2>&1 || true
}
trap cleanup EXIT

run_checked open "$BASE_URL"
run_checked resize 1440 1000
run_checked snapshot >/dev/null
run_checked run-code "async (page) => {
await page.waitForSelector('.run-item');
const runCount = await page.locator('.run-item').count();
if (runCount < 3) throw new Error('expected at least three seeded runs');
const validationFault = page.locator('.run-item').filter({ hasText: '8 evidence items' }).first();
const failRun = (await validationFault.count() === 1)
  ? validationFault
  : page.locator('.run-item').filter({ hasText: 'FAIL' }).first();
if (await failRun.count() !== 1) throw new Error('FAIL run is missing');
await failRun.click();
await page.locator('[data-view=\"issues\"]').click();
await page.locator('#issue-stage-filter').selectOption('validation');
await page.locator('#issue-severity-filter').selectOption('error');
await page.waitForSelector('.evidence-row');
await page.waitForTimeout(500);
let evidenceOpened = false;
for (let attempt = 0; attempt < 5; attempt += 1) {
  try {
    await page.locator('.evidence-row').first().click({ timeout: 5000 });
    evidenceOpened = true;
    break;
  } catch {
    await page.waitForTimeout(250);
  }
}
if (!evidenceOpened) throw new Error('evidence row could not be clicked');
if ((await page.locator('#inspector').innerText()).includes('Select an evidence line on the map')) {
  throw new Error('evidence detail did not open');
}
const currentUrl = page.url();
for (const value of ['view=issues', 'stage=validation', 'severity=error']) {
  if (!currentUrl.includes(value)) throw new Error('URL state missing ' + value);
}
await page.reload();
await page.waitForSelector('.evidence-row');
if (await page.locator('#issue-stage-filter').inputValue() !== 'validation') {
  throw new Error('stage filter was not restored');
}
if (await page.locator('#issue-severity-filter').inputValue() !== 'error') {
  throw new Error('severity filter was not restored');
}
}"
run_checked snapshot >/dev/null
run_checked screenshot

run_checked resize 390 844
run_checked snapshot >/dev/null
run_checked run-code "async (page) => {
await page.waitForSelector('.run-item');
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
if (overflow > 1) throw new Error('mobile viewport has horizontal overflow: ' + overflow);
const tabs = await page.locator('.view-tabs').boundingBox();
if (!tabs || tabs.x < 0 || tabs.x + tabs.width > 391) throw new Error('mobile tabs are clipped');
const filter = await page.locator('#issue-stage-filter').boundingBox();
if (!filter || filter.x < 0 || filter.x + filter.width > 391) {
  throw new Error('mobile filter is clipped');
}
}"
run_checked screenshot

echo "browser smoke passed at ${BASE_URL} (desktop and mobile)"
