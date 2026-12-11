const { chromium } = require('playwright-core');
(async () => {
	const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true });
	const url = 'http://127.0.0.1:8890/';
	const relay = 'ws://127.0.0.1:47961';
	async function open(name) {
		const page = await browser.newPage({ viewport: { width: 900, height: 700 } });
		page.on('pageerror', e => console.log(name, 'pageerror', e.message));
		page.on('console', m => { const t = m.text(); if (/drift|left|link|Room|could not/i.test(t)) console.log(name, 'console:', t); });
		await page.goto(url);
		await page.locator('#two summary').click();
		await page.fill('#relay', relay);
		return page;
	}
	const host = await open('host');
	await host.click('#host');
	await host.waitForFunction(() => /Room [A-Z0-9]+/.test(document.querySelector('#link-status').textContent), null, { timeout: 180000 });
	const text = await host.locator('#link-status').textContent();
	const code = text.match(/Room ([A-Z0-9]+)/)[1];
	console.log('host status:', text);
	const guest = await open('guest');
	await guest.fill('#code', code);
	await guest.click('#join');
	await guest.waitForFunction(() => /you joined/.test(document.querySelector('#link-status').textContent), null, { timeout: 180000 });
	await host.waitForFunction(() => /you are the host/.test(document.querySelector('#link-status').textContent), null, { timeout: 30000 });
	console.log('guest:', await guest.locator('#link-status').textContent());
	console.log('host:', await host.locator('#link-status').textContent());
	// Let the lockstep run, with some keys on both sides.
	for (let i = 0; i < 12; i++) { await host.keyboard.press('Enter'); await guest.keyboard.press('ArrowDown'); await host.waitForTimeout(500); }
	console.log('after 6 s: guest:', await guest.locator('#link-status').textContent());
	console.log('after 6 s: host:', await host.locator('#link-status').textContent());
	await host.screenshot({ path: '/tmp/psiv_t/mp_host.png' }); await guest.screenshot({ path: '/tmp/psiv_t/mp_guest.png' });
	await browser.close();
})().catch(e => { console.error('FAILED', e.message); process.exit(1); });
