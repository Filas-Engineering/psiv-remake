// Web Audio side of BrowserAudio (JSImport module "audio"). Two loop channels (music, ambient) and one-shot cues,
// each group behind its own volume. Files are fetched and decoded the first time they play, from game/assets/ under
// the page's base URI, with .wav names served as the .ogg transcodes. The context starts suspended until the first
// gesture; loops scheduled before then start from the top once it runs, and cues asked for before then are dropped.

// A cue whose file arrives later than this after it was asked for is dropped rather than heard out of step.
const CUE_LATE_SECONDS = 0.5;
const GESTURES = ["pointerdown", "mousedown", "touchend", "keydown"];

let ctx = null;
let buses = null;
const volumes = { music: 1, ambient: 1, effects: 1 };
const buffers = new Map();
const loops = { music: [], ambient: [] };
const voices = new Map();

for (const type of GESTURES) {
	globalThis.addEventListener?.(type, unlock, { capture: true, passive: true });
}

function unlock() {
	const c = context();
	if (c && c.state !== "running") {
		c.resume().catch(() => {});
	}
}

function context() {
	if (!ctx) {
		const Context = globalThis.AudioContext ?? globalThis.webkitAudioContext;
		if (!Context) {
			return null;
		}
		ctx = new Context();
		buses = {};
		for (const name of Object.keys(volumes)) {
			buses[name] = ctx.createGain();
			buses[name].connect(ctx.destination);
		}
		applyVolumes();
	}
	return ctx;
}

function applyVolumes() {
	for (const name of Object.keys(volumes)) {
		buses[name].gain.value = Math.max(0, Math.min(1, volumes[name]));
	}
}

function url(path) {
	if (path.startsWith("audio/cue/")) return new URL("game/assets/" + path, document.baseURI).href;
	return new URL("game/assets/" + path.replace(/\.wav$/i, ".ogg"), document.baseURI).href;
}

// Resolves to null when the file cannot be fetched or decoded, once per URL; the id then plays nothing.
function load(path) {
	const href = url(path);
	let buffer = buffers.get(href);
	if (buffer) {
		buffers.delete(href);
		buffers.set(href, buffer);
	}
	if (!buffer) {
		buffer = fetch(href)
			.then((response) => {
				if (!response.ok) {
					throw new Error(`HTTP ${response.status}`);
				}
				return response.arrayBuffer();
			})
			.then((bytes) => ctx.decodeAudioData(bytes))
			.catch((error) => {
				console.warn(`audio: ${href} does not play (${error?.message ?? error})`);
				return null;
			});
		buffers.set(href, buffer);
		// Playing sources retain their buffers independently of this replay cache.
		if (buffers.size > 12) buffers.delete(buffers.keys().next().value);
	}
	return buffer;
}

// A voice's gain follows one linear ramp at a time; tracking it here gives the value mid-ramp without
// cancelAndHoldAtTime, which not every browser has.
function fadeValue(voice, now) {
	const { from, to, start, end } = voice.fade;
	if (now >= end) {
		return to;
	}
	return from + ((to - from) * (now - start)) / (end - start);
}

function fadeTo(voice, to, seconds) {
	const now = ctx.currentTime;
	const from = fadeValue(voice, now);
	const param = voice.gain.gain;
	param.cancelScheduledValues(now);
	param.setValueAtTime(from, now);
	if (seconds > 0) {
		param.linearRampToValueAtTime(to, now + seconds);
	} else {
		param.setValueAtTime(to, now);
	}
	voice.fade = { from, to, start: now, end: now + seconds };
}

function position(voice) {
	let at = voice.offset + (ctx.currentTime - voice.startedAt);
	if (at >= voice.loopEnd && voice.loopEnd > voice.loopStart) {
		at = voice.loopStart + ((at - voice.loopStart) % (voice.loopEnd - voice.loopStart));
	}
	return at;
}

function startSource(voice, offset) {
	const source = ctx.createBufferSource();
	source.buffer = voice.buffer;
	source.loop = true;
	source.loopStart = voice.loopStart;
	source.loopEnd = voice.loopEnd;
	source.connect(voice.gain);
	source.start(0, offset);
	voice.source = source;
	voice.offset = offset;
	voice.startedAt = ctx.currentTime;
}

function drop(voice) {
	voice.dropped = true;
	if (voice.source) {
		voice.source.onended = null;
		voice.source.stop();
		voice.source.disconnect();
		voice.source = null;
	}
	voice.gain.disconnect();
	const list = loops[voice.channel];
	const i = list.indexOf(voice);
	if (i >= 0) {
		list.splice(i, 1);
	}
}

function fadeOutAll(channel, fadeMs) {
	for (const voice of [...loops[channel]]) {
		// Not yet loaded or paused: nothing is sounding to fade.
		if (!voice.source || fadeMs <= 0) {
			drop(voice);
			continue;
		}
		const seconds = fadeMs / 1000;
		fadeTo(voice, 0, seconds);
		voice.fadingOut = true;
		voice.source.stop(ctx.currentTime + seconds);
		voice.source.onended = () => drop(voice);
	}
}

// loopStart and loopEnd are seconds into the file: it plays from the top to loopEnd once, then from loopStart.
export function playLoop(channel, path, loopStart, loopEnd, gain, fadeMs) {
	if (!context()) {
		return;
	}
	fadeOutAll(channel, fadeMs);
	const voice = {
		channel,
		loopStart,
		loopEnd,
		target: gain,
		gain: ctx.createGain(),
		buffer: null,
		source: null,
		offset: 0,
		startedAt: 0,
		paused: false,
		fadingOut: false,
		dropped: false,
		fadeSeconds: fadeMs > 0 ? fadeMs / 1000 : 0,
		fade: { from: 0, to: 0, start: 0, end: 0 },
	};
	voice.gain.gain.value = 0;
	voice.gain.connect(buses[channel]);
	loops[channel].push(voice);
	load(path).then((buffer) => {
		if (voice.dropped) {
			return;
		}
		if (!buffer) {
			drop(voice);
			return;
		}
		voice.buffer = buffer;
		voice.loopEnd = Math.min(voice.loopEnd, buffer.duration);
		if (!voice.paused) {
			startSource(voice, 0);
			fadeTo(voice, voice.target, voice.fadeSeconds);
		}
	});
}

export function stopLoop(channel, fadeMs) {
	if (ctx) {
		fadeOutAll(channel, fadeMs);
	}
}

// A voice fading out when paused is dropped; one fading in picks the fade up again on resume.
export function pauseLoop(channel) {
	if (!ctx) {
		return;
	}
	const now = ctx.currentTime;
	for (const voice of [...loops[channel]]) {
		if (voice.paused) {
			continue;
		}
		if (voice.fadingOut) {
			drop(voice);
			continue;
		}
		voice.paused = true;
		if (voice.source) {
			const at = position(voice);
			voice.source.onended = null;
			voice.source.stop();
			voice.source.disconnect();
			voice.source = null;
			voice.offset = at;
			voice.fadeSeconds = Math.max(0, voice.fade.end - now);
			fadeTo(voice, fadeValue(voice, now), 0);
		}
	}
}

export function resumeLoop(channel) {
	if (!ctx) {
		return;
	}
	for (const voice of loops[channel]) {
		if (!voice.paused) {
			continue;
		}
		voice.paused = false;
		if (voice.buffer) {
			startSource(voice, voice.offset);
			fadeTo(voice, voice.target, voice.fadeSeconds);
		}
	}
}

function startCue(path, gain, onStart) {
	if (!context() || ctx.state !== "running") {
		return;
	}
	const asked = ctx.currentTime;
	load(path).then((buffer) => {
		if (!buffer || ctx.currentTime - asked > CUE_LATE_SECONDS) {
			return;
		}
		const level = ctx.createGain();
		level.gain.value = gain;
		level.connect(buses.effects);
		const source = ctx.createBufferSource();
		source.buffer = buffer;
		source.connect(level);
		source.onended = () => level.disconnect();
		if (onStart(source) !== false) {
			source.start();
		}
	});
}

export function playCue(path, gain) {
	startCue(path, gain, () => {});
}

// Playing the cue again or stopping it before its file arrives cancels the start.
export function restartCue(cue, path, gain) {
	stopCue(cue);
	const token = {};
	voices.set(cue, token);
	startCue(path, gain, (source) => {
		if (voices.get(cue) !== token) {
			return false;
		}
		voices.set(cue, source);
		source.addEventListener("ended", () => {
			if (voices.get(cue) === source) {
				voices.delete(cue);
			}
		});
	});
}

export function stopCue(cue) {
	const voice = voices.get(cue);
	voices.delete(cue);
	if (voice?.stop) {
		voice.stop();
	}
}

export function setVolumes(music, ambient, effects) {
	Object.assign(volumes, { music, ambient, effects });
	if (buses) {
		applyVolumes();
	}
}
