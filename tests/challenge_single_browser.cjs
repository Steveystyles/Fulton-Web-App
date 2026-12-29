// Exercise a single-answer question through the real preview API.
const { chromium } = require("playwright-core");
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
const readline = require("node:readline");
const path = require("node:path");

async function run() {
  const child = spawn("python", ["-u", "tests/challenge_preview.py", "--port", "0", "--test", "--single-demo"], {
    cwd: path.join(__dirname, ".."), windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
  });
  let browser;
  try {
    const lines = readline.createInterface({input: child.stdout});
    const {port, items} = JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
    assert.equal(items[2].answers.length, 1);
    browser = await chromium.launch({executablePath: process.env.CHALLENGE_CHROMIUM});
    const page = await browser.newPage({viewport: {width: 375, height: 812}});
    page.setDefaultTimeout(6000);
    await page.goto(`http://127.0.0.1:${port}/challenge`);
    await page.getByLabel("Username").fill("user1");
    await page.getByLabel("Password").fill("user1user1234");
    await page.locator("form[data-fultons-login] button[type=submit]").click();
    await page.getByRole("button", {name: /^Expert/}).click();
    await page.getByRole("heading", {name: "The only player to play in all of these", exact: true}).waitFor();
    await page.getByText(/^As of 2018 · World Cup, Champions League/).waitFor();
    const input = page.locator("#challenge-answer");
    await input.fill("Steve Finnan");
    const response = page.waitForResponse(r => r.url().endsWith("/api/daily-challenge") && r.request().method() === "POST");
    await input.press("Enter");
    const state = await (await response).json();
    assert.equal(state.feedback, "correct");
    assert.equal(state.levels[2].status, "completed");
    assert.equal(state.levels[2].earned, 3);
    await page.getByText("Found · Steve Finnan", {exact: true}).waitFor();
    await page.getByRole("button", {name: /^Easy/}).click();
    await page.locator("#challenge-answer").waitFor();
    console.log("Single-answer completion and switching levels passed");
  } finally {
    child.stdin.end();
    await browser?.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
