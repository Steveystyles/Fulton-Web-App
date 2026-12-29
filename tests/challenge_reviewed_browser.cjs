// Exercise reviewed difficulty decisions using an isolated preview database.
const { chromium } = require("playwright-core");
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
const readline = require("node:readline");
const path = require("node:path");

async function run() {
  const child = spawn("python", ["-u", "tests/challenge_preview.py", "--port", "0", "--test", "--reviewed-demo"], {
    cwd: path.join(__dirname, ".."), windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
  });
  let browser;
  try {
    const lines = readline.createInterface({input: child.stdout});
    const {port, items} = JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
    assert.deepEqual(items.map(q => q.level), [0, 1, 2]);
    for (const [i, q] of items.entries()) assert.equal(Math.max(0, 2 - Number(q.id.split("-")[1])), i);
    browser = await chromium.launch({executablePath: process.env.CHALLENGE_CHROMIUM});
    const page = await browser.newPage({viewport: {width: 375, height: 812}});
    page.setDefaultTimeout(6000);
    await page.goto(`http://127.0.0.1:${port}/challenge`);
    await page.getByLabel("Username").fill("user1");
    await page.getByLabel("Password").fill("user1user1234");
    await page.locator("form[data-fultons-login] button[type=submit]").click();
    await page.getByRole("button", {name: /^Expert/}).click();
    await page.getByText(items[2].prompt, {exact: true}).waitFor();
    const input = page.locator("#challenge-answer");
    await input.fill(items[2].answers[0].name);
    const response = page.waitForResponse(r => r.url().endsWith("/api/daily-challenge") && r.request().method() === "POST");
    await input.press("Enter");
    const state = await (await response).json();
    assert.equal(state.feedback, "correct");
    assert.equal(state.levels[2].earned, 3);
    await page.getByRole("button", {name: /^Easy/}).click();
    await page.getByText(items[0].prompt, {exact: true}).waitFor();
    await page.reload();
    await page.getByRole("button", {name: /^Expert/}).click();
    await page.getByText(items[2].prompt, {exact: true}).waitFor();
    console.log("Reviewed levels, answer persistence and switching passed");
  } finally {
    child.stdin.end();
    await browser?.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
