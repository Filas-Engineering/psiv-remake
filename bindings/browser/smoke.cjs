const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');

async function check(url) {
	const browser = await chromium.launch({ executablePath: process.env.BROWSER_BIN || 'google-chrome', headless: true });
	try {
		const page = await browser.newPage();
		let screen = '';
		const failures = [];
		const resources = new Set();
		page.on('pageerror', error => failures.push(error.message));
		page.on('response', response => {
			resources.add(new URL(response.url()).pathname);
			if (response.status() >= 400) failures.push(response.status() + ' ' + response.url());
		});
		page.on('console', message => {
			const line = message.text();
			if (line.startsWith('screen: ')) {
				screen = line.slice(8);
				console.log(line);
			}
			if (line.startsWith('action: warp ') || line.startsWith('line: ')) console.log(line);
			if (message.type() === 'error' || /^audio: .*does not play/.test(line)) failures.push(line);
		});
		async function start() {
			screen = '';
			await page.goto(url);
			await page.getByRole('button', { name: 'Play' }).click();
			await page.locator('#panel').waitFor({ state: 'hidden', timeout: 120000 });
			await page.waitForFunction(() => {
				const canvas = document.querySelector('#game');
				const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
				return new Set(new Uint32Array(pixels.data.buffer)).size > 8;
			}, null, { timeout: 30000 });
			assert.equal(screen, 'Title');
		}
		async function tap(key) {
			await page.keyboard.press(key);
			await page.waitForTimeout(300);
			assert.deepEqual(failures, []);
		}
		async function confirmUntil(target, timeout) {
			const until = Date.now() + timeout;
			while (screen !== target && Date.now() < until) await tap('Enter');
			assert.equal(screen, target);
		}
		await start();
		await confirmUntil('Dialogue', 30000);
		await confirmUntil('Field', 720000);
		await page.waitForTimeout(600);
		await page.keyboard.down('ArrowDown');
		await page.waitForTimeout(350);
		await page.keyboard.up('ArrowDown');
		await tap('m');
		assert.equal(screen, 'Menu');
		await tap('x');
		assert.equal(screen, 'Field');
		await tap('s');
		assert.equal(screen, 'Menu');
		await tap('Enter');
		await tap('Enter');
		await page.waitForFunction(() => Object.keys(JSON.parse(localStorage.getItem('psiv/browser/saves-v1') || '{}'))
			.some(name => name.includes('manual')), null, { timeout: 10000 });
		assert.ok([...resources].some(path => path.includes('/maps/') && path.endsWith('.png')));
		assert.ok([...resources].some(path => path.includes('/music/') && path.endsWith('.ogg')));
		await start();
		await confirmUntil('LoadGame', 30000);
		await confirmUntil('Field', 30000);
		assert.deepEqual(failures, []);
		console.log('Passed opening dialogue, field, menu and manual save loaded after reload.');
	} finally {
		await browser.close();
	}
}

check(process.argv[2]).catch(error => { console.error(error); process.exitCode = 1; });
