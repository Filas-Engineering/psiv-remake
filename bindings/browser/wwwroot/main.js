import { installFiles, mountSaves } from './game-files.js';
import * as surface from './surface.js';
import * as audio from './audio.js';
import * as net from './net.js';

const canvas = document.querySelector('#game');
const panel = document.querySelector('#panel');
const play = document.querySelector('#play');
const status = document.querySelector('#status');
const relayInput = document.querySelector('#relay'), codeInput = document.querySelector('#code'), linkStatus = document.querySelector('#link-status');
let player = null, pendingLink = null;
try { relayInput.value = new URLSearchParams(location.search).get('relay') ?? localStorage.getItem('psiv/relay') ?? ''; } catch { }
function beginLink(host) {
	const url = relayInput.value.trim(), code = codeInput.value.trim().toUpperCase();
	if (!url || (!host && !code)) { linkStatus.textContent = host ? 'Enter the relay address first.' : 'Enter the relay address and the room code.'; return; }
	try { localStorage.setItem('psiv/relay', url); } catch { }
	const request = { host, code, url };
	if (player) startLink(request); else { pendingLink = request; play.click(); }
}
function startLink({ host, code, url }) {
	player.LinkStart(host, code);
	net.open(url, player);
}
document.querySelector('#host').onclick = () => beginLink(true);
document.querySelector('#join').onclick = () => beginLink(false);
const keys = new Map(), tapped = new Set();
const special = { ShiftLeft:160, ShiftRight:161, ControlLeft:162, ControlRight:163, AltLeft:164, AltRight:165 };
let click = null;
let lastRumble = 0;
canvas.addEventListener('keydown', e => {
	if (e.metaKey || e.ctrlKey || e.code === 'F11') return;
	e.preventDefault();
	const key = special[e.code] ?? e.keyCode;
	if (!keys.has(e.code)) tapped.add(key);
	keys.set(e.code, key);
});
canvas.addEventListener('keyup', e => { keys.delete(e.code); });
const controls = document.querySelector('#touch-controls');
const touches = new Map();
function pressTouch(id, button) {
	const previous = touches.get(id);
	if (previous === button) return;
	touches.set(id, button);
	if (previous && !Array.from(touches.values()).includes(previous)) previous.removeAttribute('data-held');
	if (button) {
		button.setAttribute('data-held', '');
		tapped.add(Number(button.dataset.key));
	}
}
controls.addEventListener('pointerdown', e => {
	const button = e.target.closest('button');
	if (!button || e.button !== 0) return;
	e.preventDefault();
	canvas.focus({ preventScroll: true });
	controls.setPointerCapture(e.pointerId);
	pressTouch(e.pointerId, button);
});
controls.addEventListener('pointermove', e => {
	if (!touches.has(e.pointerId)) return;
	const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('#touch-controls button');
	pressTouch(e.pointerId, target ?? null);
});
for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) {
	controls.addEventListener(event, e => {
		pressTouch(e.pointerId, null);
		touches.delete(e.pointerId);
	});
}
controls.addEventListener('click', e => {
	const button = e.target.closest('button');
	if (button && e.detail === 0) tapped.add(Number(button.dataset.key));
});
function resetInput() {
	keys.clear(); tapped.clear(); touches.clear(); click = null;
	for (const button of controls.querySelectorAll('[data-held]')) button.removeAttribute('data-held');
}
canvas.addEventListener('blur', resetInput);
window.addEventListener('blur', resetInput);
document.addEventListener('visibilitychange', () => { if (document.hidden) resetInput(); });
canvas.addEventListener('pointerdown', e => {
	canvas.focus();
	const r = canvas.getBoundingClientRect();
	const scale = Math.min(r.width/canvas.width, r.height/canvas.height);
	const x = Math.floor((e.clientX-r.left-(r.width-canvas.width*scale)/2)/scale);
	const y = Math.floor((e.clientY-r.top-(r.height-canvas.height*scale)/2)/scale);
	if (x>=0 && y>=0 && x<canvas.width && y<canvas.height) click=[x,y];
});
function applyLook(look, strength, fade) {
	const amount = Math.max(0, Math.min(1, strength / 100));
	const parts = [];
	if (look === 'crt') parts.push('contrast(' + (1 + 0.08 * amount) + ') saturate(' + (1 + 0.22 * amount) + ')');
	else if (look === 'soft') parts.push('contrast(' + (1 + 0.04 * amount) + ') saturate(' + (1 + 0.08 * amount) + ')');
	else if (look === 'lcd') parts.push('contrast(' + (1 + 0.06 * amount) + ')');
	if (fade > 0) parts.push('brightness(' + (1 - fade) + ')');
	canvas.style.filter = parts.join(' ');
	canvas.style.imageRendering = look === 'soft' || look === 'smooth' ? 'auto' : 'pixelated';
	const overlay = document.querySelector('#look');
	overlay.dataset.look = look;
	overlay.style.opacity = look === 'crt' || look === 'lcd' ? String(amount) : '0';
}
function fail(error) {
	console.error(error);
	panel.hidden = false;
	status.textContent = error.message || String(error);
	play.hidden = false;
	play.textContent = 'Reload';
	play.onclick = () => location.reload();
}
play.onclick = async () => {
	play.hidden = true;
	try {
		status.textContent = 'Loading game…';
		const runtimePromise = import('./_framework/dotnet.js').then(({dotnet}) => dotnet.create());
		const [runtime, response] = await Promise.all([runtimePromise, fetch('./game.pack.gz')]);
		const fs = runtime.Module.FS;
		await installFiles(fs, response);
		const save = mountSaves(fs, message => document.querySelector('#save-status').textContent = message);
		window.addEventListener('pagehide', save);
		document.addEventListener('visibilitychange', () => { if (document.hidden) save(); });
		runtime.setModuleImports('audio', audio);
		runtime.setModuleImports('surface', surface);
		runtime.setModuleImports('net', net);
		status.textContent = 'Starting game…';
		await new Promise(resolve => setTimeout(resolve, 20));
		await runtime.runMain();
		const assembly = await runtime.getAssemblyExports(runtime.getConfig().mainAssemblyName);
		player = assembly.Psiv.Browser.Player;
		if (pendingLink) { startLink(pendingLink); pendingLink = null; }
		let shownLink = '';
		let last, savedAt = 0, carry = 0;
		const frame = async now => {
			try {
				const pad = Array.from(navigator.getGamepads?.() ?? []).find(p => p?.mapping === 'standard');
				let buttons = pad?.buttons.reduce((mask,b,i) => mask | (b.pressed ? 1<<i : 0), 0) ?? 0;
				if (pad?.axes[0] < -0.5) buttons |= 1<<14;
				if (pad?.axes[0] > 0.5) buttons |= 1<<15;
				if (pad?.axes[1] < -0.5) buttons |= 1<<12;
				if (pad?.axes[1] > 0.5) buttons |= 1<<13;
				carry += Math.min(64, Math.max(0, now - (last ?? now)));
				const dt = Math.floor(carry);
				last = now;
				carry -= dt;
				const held = new Set([...keys.values(), ...tapped]);
				for (const button of touches.values()) if (button) held.add(Number(button.dataset.key));
				const point = click ?? [-1,-1];
				tapped.clear(); click = null;
				surface.beginFrame();
				if (!player.Update(dt, Array.from(held), buttons, Boolean(pad), ...point)) { save(); location.reload(); return; }
				const rumble = player.Rumble();
				if (rumble > lastRumble + 0.05 && rumble > 0.2 && navigator.vibrate) navigator.vibrate(Math.round(30 + rumble * 70));
				lastRumble = rumble;
				const fade = player.Draw();
				const linked = player.LinkStatus();
				if (linked !== shownLink) { shownLink = linked; linkStatus.textContent = linked; }
				applyLook(player.Look(), player.LookStrength(), fade);
				if (surface.hasPendingImages()) {
					await surface.imagesReady();
					player.Draw();
					last = undefined;
				}
				if (!panel.hidden) { panel.hidden = true; canvas.focus(); }
				if (now-savedAt > 1000) { save(); savedAt = now; }
				requestAnimationFrame(frame);
			} catch (error) { fail(error); }
		};
		requestAnimationFrame(frame);
	} catch (error) { fail(error); }
};
