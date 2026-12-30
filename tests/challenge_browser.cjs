// Build the site first. Run with node tests/challenge_browser.cjs and Playwright Core.
const { chromium } = require("playwright-core");
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
const readline = require("node:readline");
const path = require("node:path");

// Only this process knows the fixture's answers. The browser uses the real API.
const fixture = ["-u", "tests/challenge_preview.py", "--port", "0", "--test"];
if (process.argv[2]) fixture.push("--drafts", process.argv[2]);

async function run() {
  const child = spawn("python", fixture, {
    cwd: path.join(__dirname, ".."), windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
  });
  let browser;
  try {
    const lines = readline.createInterface({ input: child.stdout });
    const { port, items } = JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
    assert.equal(items.filter(q => q.category === "football").length, 2);
    if (process.argv[2]) assert.equal(items.filter(q => q.id.startsWith("ai-")).length, items.length);
    console.log(items.map(q => [q.id, q.required]));
    const base = "http://127.0.0.1:" + port;
    browser = await chromium.launch({ executablePath: process.env.CHALLENGE_CHROMIUM });
    for (const [width, height, user] of [[375, 812, 1], [1280, 900, 2]]) {
      const page = await browser.newPage({ viewport: { width, height } });
      page.setDefaultTimeout(6000);
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      const button = name => page.getByRole("button", { name, exact: true });
      const input = page.locator("#challenge-answer");
      const guess = async value => {
        await input.fill(value);
        const response = page.waitForResponse(r => r.url().endsWith("/api/daily-challenge") && r.request().method() === "POST");
        await input.press("Enter");
        const state = await (await response).json();
        await page.waitForFunction(() => !document.querySelector("#challenge-answer")?.value);
        return state;
      };
      try {
        await page.goto(base + "/challenge");
        await page.getByLabel("Username").fill("user" + user);
        await page.getByLabel("Password").fill("user" + user + "user1234");
        await page.locator("form[data-fultons-login] button[type=submit]").click();
        await input.waitFor();
        if (process.env.CHALLENGE_SCREENSHOTS) await page.screenshot({path: "data/challenge-" + width + ".png", fullPage:true});
        assert.equal((await guess("definitely incorrect")).feedback, "incorrect");
        const nav = page.getByRole("navigation", {name:"Game navigation"});
        assert.equal(await nav.getByText("Numbers").count(), 0);
        await nav.getByText("Daily Quiz").click();
        await page.locator(".quiz-choice").first().waitFor();
        assert.equal(await page.locator(".quiz-choice").count(), 6);
        for (let pick = 0; pick < 4; pick++) {
          await page.locator(".quiz-choice:enabled").first().click();
          await page.locator(".quiz-answer").first().click();
          await button("Lock in answer").click();
        }
        await page.getByText("Round complete", {exact:true}).waitFor();
        await nav.getByText("Name as Many").click();
        await input.waitFor();
        const choose = title => page.getByRole("button", {name:new RegExp("^"+title)}).click();
        const last = items.length - 1;
        await choose("Hard");
        await page.getByText(items[last].prompt, {exact:true}).waitFor();
        const opened = await guess(items[last].answers[0].name);
        assert.equal(opened.score, last + 1);
        if (items[last].required === 1) {
          assert.equal(opened.solutions.find(s => s.level === last).status, "completed");
        } else {
          assert.equal(opened.solutions, undefined);
        }
        await choose("Easy");
        let raw = 0;
        const maximum = items.reduce((sum, q, i) => sum + (i+1)*q.answers.length, 0);
        for (const [i, item] of items.entries()) {
          await page.getByText(item.prompt, {exact:true}).waitFor();
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
          if (item.scopeNote) await page.getByText(item.scopeNote, {exact:true}).waitFor();
          const count = user === 1 ? Math.max(i === last ? 1 : 0, Math.floor(item.answers.length / 2)) : item.answers.length;
          if (i === last && item.required > 1) await page.getByText(item.answers[0].name, {exact:true}).waitFor();
          for (let j = i === last ? 1 : 0; j < count; j++) {
            const a = item.answers[j];
            const state = await guess(a.aliases[0] || a.name);
            assert.equal(state.feedback, "correct");
            if (j === 0 && i === 0) {
              assert.deepEqual(state.solutions?.map(s => s.level) ?? [], items[last].required === 1 ? [last] : []);
              assert.equal((await guess(a.name)).feedback, "duplicate");
              await page.reload();
              await page.getByText(a.name, {exact:true}).waitFor();
            }
          }
          raw += (i + 1) * count;
          if (user === 1 && count < item.required) {
            await button("Finish & Reveal").click();
            await button("Confirm finish").click();
            if (item.scopeNote) await page.getByText(item.scopeNote, {exact:true}).waitFor();
            await page.getByText("Missed", {exact:true}).first().waitFor();
            if (i === 0) {
              await page.getByText(item.answers[count].name, {exact:false}).first().waitFor();
              if (items[last].required > 1) {
                await choose("Hard");
                assert.equal(await page.getByText("Missed", {exact:true}).count(), 0);
                await choose("Easy");
                await page.getByText("Missed", {exact:true}).waitFor();
              }
            }
          }
          if (i < last && items[last].required > 1) await page.getByRole("button", {name:/^Continue to /}).click();
        }
        await page.getByText("Challenge finished", {exact:true}).waitFor();
        const score = (Math.round(1000 * raw / maximum) / 100).toFixed(2);
        await page.getByText(raw + " / " + maximum + " points", {exact:true}).waitFor();
        await page.reload();
        await page.getByText("Challenge finished", {exact:true}).waitFor();
        await page.goto(base + "/scores");
        await button("Name as Many").click();
        await page.getByRole("row").filter({hasText:"user" + user}).getByText(score, {exact:true}).waitFor();
        assert.deepEqual(errors, []);
        console.log(width, "completed with", score, "points confirmed in league");
      } catch (error) {
        console.error((await page.locator("body").innerText()).slice(0, 900), errors);
        throw error;
      }
    }
  } finally {
    child.stdin.end();
    await browser?.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
