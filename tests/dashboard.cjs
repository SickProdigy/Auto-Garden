// Requires a disposable, empty test server. Never point this at a working installation.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME });
  try {
    for (const width of [1320, 375]) {
      const page = await browser.newPage({
        viewport: { width, height: 950 },
        httpCredentials: { username: "admin", password: "test-only-password" },
      });
      page.setDefaultTimeout(4000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      const check = async () =>
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      await page.goto("http://127.0.0.1:18924/");
      await page.click("#storage");
      await page.waitForSelector("dialog:has-text('SQLite')");
      if (await page.locator('#database-settings option[value="mariadb"]').count()) {
        await page.selectOption('[name="engine"]', "mariadb");
        await page.waitForSelector("fieldset input[name=password]");
        await check();
        await page.selectOption('[name="engine"]', "sqlite");
        await page.selectOption('[name="unit"]', "months");
        await page.fill('[name="duration"]', "12");
        if (width === 375) await page.selectOption('[name="unit"]', "all");
        page.once("dialog", prompt => prompt.accept());
        await page.click('#database-settings button[value="save"]');
        await page.waitForSelector("dialog:has-text('Restart the dashboard')");
      }
      await page.keyboard.press("Escape");
      await page.click("[data-action=register]");
      for (const [k, v] of Object.entries({
        area: "Test",
        name: "<b>Climate</b>",
        host: "192.168.1.2",
        secret: "ab".repeat(32),
      }))
        await page.fill("[name=" + k + "]", v);
      await page.click("#edit button");
      await page.waitForSelector(".reading");
      await check();
      await page.click("#units");
      assert.match(await page.innerText(".value"), /23.3 °C/);
      await page.click('a[href="#history"]');
      await page.selectOption("#range", "6");
      await page.waitForSelector("#plot button");
      const download = page.waitForEvent("download");
      await page.click("#plot button");
      assert.match(
        require("node:fs").readFileSync(await (await download).path(), "utf8"),
        /,74/,
      );
      await check();
      await page.click('a[href="#controllers"]');
      await page.click("[data-action=draft]");
      for (const [name, value] of Object.entries({
        inside: "10",
        heat: "16",
        cool: "16",
        light_a: "2",
        ch_light_a: "3",
        label_light_a: "Lighting A",
        periods_light_a: "0123456 21:00 04:00",
        intake: "3",
        start_intake: "78",
        time0: "06:00",
        heat0: "68",
        cool0: "74",
      }))
        await page.fill("#plan [name=" + name + "]", value);
      await page.click("#plan button");
      await page.waitForSelector("text=Pin conflict");
      await page.fill("#plan [name=cool]", "15");
      await page.click("#plan button");
      await page.waitForSelector("#plan button", { state: "hidden" });
      await page.click("[data-action=draft]");
      assert.equal(await page.inputValue("[name=periods_light_a]"), "0123456 21:00 04:00");
      await check();
      await page.keyboard.press("Escape");
      await page.click("[data-action=rule]");
      await page.fill("[name=threshold]", "72");
      await page.click("#automation [value=preview]");
      await page.waitForSelector(
        '#automation [role=status]:has-text("Trigger")',
      );
      await page.click("#automation [value=rule]");
      await page.waitForSelector("text=Rules (1)");
      await page.click("[data-action=limits]");
      await page.fill("[name=maximum]", "78");
      await page.click("#edit button");
      await page.waitForSelector("#edit button", { state: "hidden" });
      await check();
      await page.click("[data-action=remove]");
      await page.click("#edit button");
      await page.waitForSelector("text=Pair your first controller");
      assert.deepEqual(errors, []);
      console.log(width, "passed");
      await page.close();
    }
  } finally {
    await browser.close();
  }
})();
