const { chromium } = require("playwright-core");
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
const readline = require("node:readline");
const path = require("node:path");

async function run() {
  const child = spawn("python", ["-u", "tests/challenge_preview.py", "--port", "0", "--test", "--wording-demo"], {
    cwd: path.join(__dirname, ".."), windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
  });
  let browser;
  try {
    const lines = readline.createInterface({input: child.stdout});
    const {port, items} = JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
    browser = await chromium.launch({executablePath: process.env.CHALLENGE_CHROMIUM});
    for (const width of [375, 1280]) {
      const page = await browser.newPage({viewport: {width, height: 812}});
      page.setDefaultTimeout(6000);
      await page.goto(`http://127.0.0.1:${port}/challenge`);
      await page.getByLabel("Username").fill(width === 375 ? "user1" : "user2");
      await page.getByLabel("Password").fill(width === 375 ? "user1user1234" : "user2user1234");
      await page.locator("form[data-fultons-login] button[type=submit]").click();
      await page.getByRole("heading", {name: "Name as Many", exact:true}).waitFor();
      await page.getByRole("heading", {name: "5 youngest players to reach 300 Premier League appearances", exact:true}).waitFor();
      await page.getByText(items[0].scopeNote, {exact:true}).waitFor();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.locator('#challenge-answer').fill('Wayne Rooney');
      await page.locator('#challenge-answer').press('Enter');
      await page.getByText('Correct. Keep going.', {exact:true}).waitFor();
      await page.getByRole('button', {name:'Finish & Reveal'}).click();
      await page.getByRole('button', {name:'Confirm finish'}).click();
      await page.getByText(items[0].scopeNote, {exact:true}).waitFor();
      await page.getByText(/Declan Rice/).waitFor();
      await page.close();
    }
    console.log('Natural question and visible scope note passed on mobile and desktop');
  } finally { child.stdin.end(); await browser?.close(); }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
