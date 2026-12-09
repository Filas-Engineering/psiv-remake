// Runs audio.js against a recording stand-in for Web Audio: node --test bindings/browser
import assert from "node:assert/strict";
import { test } from "node:test";

class Param {
	constructor(value) {
		this.value = value;
		this.events = [];
	}
	cancelScheduledValues(t) {
		this.events.push(["cancel", t]);
	}
	setValueAtTime(v, t) {
		this.value = v;
		this.events.push(["set", v, t]);
	}
	linearRampToValueAtTime(v, t) {
		this.value = v;
		this.events.push(["ramp", v, t]);
	}
}

class Node {
	constructor(ctx) {
		this.ctx = ctx;
		this.outputs = [];
	}
	connect(node) {
		this.outputs.push(node);
	}
	disconnect() {
		this.outputs = [];
		this.disconnected = true;
	}
}

class Source extends Node {
	constructor(ctx) {
		super(ctx);
		this.listeners = [];
		ctx.sources.push(this);
	}
	start(when, offset) {
		this.started = { when, offset, at: this.ctx.currentTime };
	}
	stop(when) {
		this.stopped = when ?? this.ctx.currentTime;
	}
	addEventListener(type, f) {
		this.listeners.push(f);
	}
	end() {
		this.onended?.();
		this.listeners.forEach((f) => f());
	}
}

class FakeContext {
	constructor() {
		this.currentTime = 0;
		this.state = "suspended";
		this.destination = new Node(this);
		this.sources = [];
		this.gains = [];
		contexts.push(this);
	}
	resume() {
		this.state = "running";
		return Promise.resolve();
	}
	createGain() {
		const g = new Node(this);
		g.gain = new Param(1);
		this.gains.push(g);
		return g;
	}
	createBufferSource() {
		return new Source(this);
	}
	async decodeAudioData(bytes) {
		const text = new TextDecoder().decode(bytes);
		if (text === "bad") throw new Error("decode");
		return { duration: Number(text), name: text };
	}
}

const contexts = [];
const fetched = [];
const listeners = {};
let files = {};

globalThis.AudioContext = FakeContext;
globalThis.document = { baseURI: "https://example.test/play/index.html" };
globalThis.addEventListener = (type, f) => (listeners[type] = f);
globalThis.fetch = async (href) => {
	fetched.push(href);
	const body = files[href];
	return body === undefined ? { ok: false, status: 404 } : { ok: true, arrayBuffer: async () => new TextEncoder().encode(body).buffer };
};
const realFetch = globalThis.fetch;
const warned = [];
console.warn = (m) => warned.push(m);

const settle = () => new Promise((r) => setTimeout(r, 0));
let fresh = 0;
async function load() {
	contexts.length = 0;
	fetched.length = 0;
	warned.length = 0;
	files = {};
	globalThis.fetch = realFetch;
	return import(`./audio.js?${fresh++}`);
}
const base = "https://example.test/play/game/assets/";
const voiceGains = (ctx) => ctx.gains.slice(3);

test("loops fetch the .ogg under the base URI and loop on the given seconds", async () => {
	const audio = await load();
	files[base + "music/town.ogg"] = "40";
	audio.playLoop("music", "music/town.wav", 2.5, 30, 0.8, 0);
	await settle();
	assert.deepEqual(fetched, [base + "music/town.ogg"]);
	const [ctx] = contexts;
	const [source] = ctx.sources;
	assert.equal(source.loop, true);
	assert.equal(source.loopStart, 2.5);
	assert.equal(source.loopEnd, 30);
	assert.deepEqual(source.started, { when: 0, offset: 0, at: 0 });
	assert.equal(voiceGains(ctx)[0].gain.value, 0.8);
	assert.equal(source.outputs[0].outputs[0], ctx.gains[0], "music bus");
});

test("loop end past the decoded length is held to the buffer", async () => {
	const audio = await load();
	files[base + "a.ogg"] = "10";
	audio.playLoop("ambient", "a.ogg", 0, 10.0001, 1, 0);
	await settle();
	assert.equal(contexts[0].sources[0].loopEnd, 10);
	assert.equal(contexts[0].sources[0].outputs[0].outputs[0], contexts[0].gains[1], "ambient bus");
});

test("a new track fades in while the old one fades out and is dropped when it ends", async () => {
	const audio = await load();
	files[base + "one.ogg"] = "20";
	files[base + "two.ogg"] = "20";
	audio.playLoop("music", "one.wav", 0, 20, 1, 0);
	await settle();
	const [ctx] = contexts;
	ctx.currentTime = 5;
	audio.playLoop("music", "two.wav", 0, 20, 0.5, 1000);
	const [one] = ctx.sources;
	assert.equal(one.stopped, 6);
	assert.deepEqual(voiceGains(ctx)[0].gain.events.slice(-1), [["ramp", 0, 6]]);
	await settle();
	const two = ctx.sources[1];
	assert.equal(two.started.offset, 0);
	assert.deepEqual(voiceGains(ctx)[1].gain.events.slice(-2), [["set", 0, 5], ["ramp", 0.5, 6]]);
	one.end();
	assert.equal(voiceGains(ctx)[0].disconnected, true);
});

test("a track replaced before its file arrives never starts", async () => {
	const audio = await load();
	files[base + "slow.ogg"] = "20";
	files[base + "next.ogg"] = "20";
	audio.playLoop("music", "slow.ogg", 0, 20, 1, 500);
	audio.playLoop("music", "next.ogg", 0, 20, 1, 500);
	await settle();
	assert.equal(contexts[0].sources.length, 1);
	assert.equal(contexts[0].sources[0].loopEnd, 20);
	assert.equal(fetched.at(-1), base + "next.ogg");
});

test("stop fades the playing track out", async () => {
	const audio = await load();
	files[base + "m.ogg"] = "20";
	audio.playLoop("music", "m.ogg", 0, 20, 1, 0);
	await settle();
	const [ctx] = contexts;
	ctx.currentTime = 1;
	audio.stopLoop("music", 2000);
	assert.equal(ctx.sources[0].stopped, 3);
	audio.stopLoop("music", 0);
	assert.equal(voiceGains(ctx)[0].disconnected, true);
});

test("pause holds the position across the loop point and resume goes on from it", async () => {
	const audio = await load();
	files[base + "m.ogg"] = "12";
	audio.playLoop("music", "m.ogg", 4, 10, 1, 0);
	await settle();
	const [ctx] = contexts;
	ctx.currentTime = 13; // 10 to the loop end, then 3 more from 4
	audio.pauseLoop("music");
	assert.equal(ctx.sources[0].stopped, 13);
	ctx.currentTime = 20;
	audio.resumeLoop("music");
	const resumed = ctx.sources[1];
	assert.equal(resumed.started.offset, 7);
	ctx.currentTime = 22;
	audio.pauseLoop("music");
	audio.resumeLoop("music");
	assert.equal(ctx.sources[2].started.offset, 9);
});

test("a fade in interrupted by pause carries on over its remaining time", async () => {
	const audio = await load();
	files[base + "m.ogg"] = "20";
	audio.playLoop("music", "m.ogg", 0, 20, 1, 2000);
	await settle();
	const [ctx] = contexts;
	ctx.currentTime = 0.5;
	audio.pauseLoop("music");
	const gain = voiceGains(ctx)[0].gain;
	assert.equal(gain.value, 0.25);
	ctx.currentTime = 10;
	audio.resumeLoop("music");
	assert.deepEqual(gain.events.slice(-2), [["set", 0.25, 10], ["ramp", 1, 11.5]]);
});

test("pause while a track loads keeps it from starting until resume", async () => {
	const audio = await load();
	files[base + "m.ogg"] = "20";
	audio.playLoop("music", "m.ogg", 0, 20, 1, 0);
	audio.pauseLoop("music");
	await settle();
	assert.equal(contexts[0].sources.length, 0);
	audio.resumeLoop("music");
	assert.equal(contexts[0].sources[0].started.offset, 0);
});

test("a track fading out when paused is dropped", async () => {
	const audio = await load();
	files[base + "m.ogg"] = "20";
	audio.playLoop("music", "m.ogg", 0, 20, 1, 0);
	await settle();
	audio.stopLoop("music", 1000);
	audio.pauseLoop("music");
	audio.resumeLoop("music");
	assert.equal(contexts[0].sources.length, 1);
	assert.equal(voiceGains(contexts[0])[0].disconnected, true);
});

test("cues wait for the gesture unlock, then play once per call", async () => {
	const audio = await load();
	files[base + "cue/ok.ogg"] = "1";
	audio.playCue("cue/ok.wav", 1);
	await settle();
	assert.equal(contexts[0].sources.length, 0, "dropped while suspended");
	listeners.pointerdown();
	await settle();
	assert.equal(contexts[0].state, "running");
	audio.playCue("cue/ok.wav", 2);
	audio.playCue("cue/ok.wav", 2);
	await settle();
	assert.equal(contexts[0].sources.length, 2);
	assert.equal(fetched.filter((f) => f.endsWith("cue/ok.ogg")).length, 1, "fetched once");
	const level = contexts[0].sources[0].outputs[0];
	assert.equal(level.gain.value, 2);
	assert.equal(level.outputs[0], contexts[0].gains[2], "effects bus");
});

test("a cue whose file arrives late is dropped", async () => {
	const audio = await load();
	files[base + "late.ogg"] = "1";
	listeners.keydown();
	await settle();
	const [ctx] = contexts;
	globalThis.fetch = ((inner) => async (href) => {
		ctx.currentTime += 1;
		return inner(href);
	})(globalThis.fetch);
	audio.playCue("late.ogg", 1);
	await settle();
	assert.equal(ctx.sources.length, 0);
});

test("restartCue cuts the copy still sounding and stopCue silences it", async () => {
	const audio = await load();
	globalThis.fetch = async (href) => ({ ok: true, arrayBuffer: async () => new TextEncoder().encode("2").buffer });
	listeners.keydown();
	await settle();
	const [ctx] = contexts;
	audio.restartCue("step", "step.wav", 1);
	await settle();
	const first = ctx.sources[0];
	audio.restartCue("step", "step.wav", 1);
	assert.equal(first.stopped, 0);
	await settle();
	const second = ctx.sources[1];
	assert.ok(second.started);
	audio.stopCue("step");
	assert.equal(second.stopped, 0);
	audio.restartCue("step", "step.wav", 1);
	audio.stopCue("step");
	await settle();
	assert.equal(ctx.sources[2].started, undefined, "stopped before its file arrived");
});

test("volumes clamp onto the group buses, before and after the context exists", async () => {
	const audio = await load();
	audio.setVolumes(0.5, 2, -1);
	files[base + "m.ogg"] = "20";
	audio.playLoop("music", "m.ogg", 0, 20, 1, 0);
	const [ctx] = contexts;
	assert.deepEqual(ctx.gains.slice(0, 3).map((g) => g.gain.value), [0.5, 1, 0]);
	audio.setVolumes(0.25, 0.75, 1);
	assert.deepEqual(ctx.gains.slice(0, 3).map((g) => g.gain.value), [0.25, 0.75, 1]);
});

test("a missing or undecodable file warns once and plays nothing", async () => {
	const audio = await load();
	files[base + "bad.ogg"] = "bad";
	audio.playLoop("music", "missing.wav", 0, 1, 1, 0);
	audio.playLoop("ambient", "bad.wav", 0, 1, 1, 0);
	await settle();
	audio.playLoop("ambient", "nope.ogg", 0, 1, 1, 0);
	audio.playLoop("ambient", "bad.wav", 0, 1, 1, 0);
	await settle();
	assert.equal(contexts[0].sources.length, 0);
	assert.equal(warned.length, 3);
	assert.match(warned[0], /missing\.ogg does not play \(HTTP 404\)/);
});
