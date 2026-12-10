// The Canvas2D side of BrowserSurface.cs. Register this module with setModuleImports('surface', module).
//
// Drawing arrives as one Int32Array per frame (see the op codes below) and is replayed here, so a frame costs one call
// across the boundary. Pixels are premultiplied on the C# side, as SpriteBatch blends them; canvas wants straight alpha.

const OP_FILL = 1;
const OP_TEXT = 2;
const OP_IMAGE = 3;
const OP_CLIP = 4;
const OP_UNCLIP = 5;
const OP_CLEAR = 6;

const SYSTEM_STACK = 'Arial, "Segoe UI", "DejaVu Sans", "Noto Sans", "Hiragino Sans", "Noto Sans CJK JP", sans-serif';
const MAX_CACHE = 512;

let canvas = null;
let ctx = null;
let ratio = 1;
const measureContext = makeCanvas(1, 1).getContext('2d');

let images = [];
let tints = new Map();
let styles = new Map();
let ascents = new Map();
const fonts = [{ stack: SYSTEM_STACK }];
const pending = [];
let epoch = 0;

let clipped = false;
let composite = '';
let fontSpec = '';

function makeCanvas(w, h) {
	if (typeof OffscreenCanvas !== 'undefined') {
		return new OffscreenCanvas(w, h);
	}
	const element = document.createElement('canvas');
	element.width = w;
	element.height = h;
	return element;
}

// A typed array of the bytes behind a Span argument; the span is only valid during the call, so this copies.
function copyOf(view) {
	return view.slice();
}

function resetState() {
	ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
	ctx.imageSmoothingEnabled = false;
	ctx.textBaseline = 'alphabetic';
	clipped = false;
	composite = '';
	fontSpec = '';
}

export function init(canvasId, width, height, pixelRatio) {
	canvas = document.getElementById(canvasId);
	if (!canvas) {
		throw new Error(`surface: no canvas with id "${canvasId}"`);
	}
	ctx = canvas.getContext('2d', { alpha: false });
	resize(width, height, pixelRatio);
}

// Setting the canvas size resets its context, so the state is rebuilt.
export function resize(width, height, pixelRatio) {
	ratio = pixelRatio;
	canvas.width = Math.max(1, Math.round(width * ratio));
	canvas.height = Math.max(1, Math.round(height * ratio));
	resetState();
}

export function dispose() {
	clearImages();
	canvas = null;
	ctx = null;
}

export function clearImages() {
	regions.clear(); crops.clear(); cropBytes = 0;
	images = [];
	tints = new Map();
}

// The bytes are width * height premultiplied RGBA. The canvas holds the same pixels as straight alpha.
export function addImage(handle, width, height, bytes) {
	const data = copyOf(bytes);
	for (let i = 0; i < data.length; i += 4) {
		const a = data[i + 3];
		if (a !== 0 && a !== 255) {
			data[i] = Math.min(255, Math.round((data[i] * 255) / a));
			data[i + 1] = Math.min(255, Math.round((data[i + 1] * 255) / a));
			data[i + 2] = Math.min(255, Math.round((data[i + 2] * 255) / a));
		}
	}
	const picture = makeCanvas(width, height);
	picture.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(data.buffer), width, height), 0, 0);
	images[handle] = picture;
}

const regions = new Map();
const requests = new Map();
const sheets = new Map();
const crops = new Map();
const frameSheets = new Set();

export function beginFrame() { frameSheets.clear(); }
let sheetBytes = 0, cropBytes = 0;

export function addRegion(id, path, x, y, w, h, mirror) {
	regions.set(id, { path, x, y, w, h, mirror });
}

function keep(cache, key, value, bytes, pinned) {
	cache.set(key, value);
	bytes += value.width * value.height * 4;
	for (const oldest of cache.keys()) {
		if (bytes <= 96 * 1024 * 1024 || cache.size === 1) break;
		// Both 4096px overworld layers must survive until the frame is redrawn.
		if (pinned?.has(oldest)) continue;
		const image = cache.get(oldest);
		bytes -= image.width * image.height * 4;
		cache.delete(oldest);
	}
	return bytes;
}

function touch(cache, key) {
	const image = cache.get(key);
	if (image) { cache.delete(key); cache.set(key, image); }
	return image;
}

function pictureFor(handle) {
	if (images[handle]) return images[handle];
	const cached = touch(crops, handle);
	if (cached) return cached;
	const region = regions.get(handle);
	if (!region) throw new Error('Unknown image ' + handle);
	const {path, x, y, w, h, mirror} = region;
	frameSheets.add(path);
	const sheet = touch(sheets, path);
	if (!sheet) {
		if (!requests.has(path)) {
			const image = new Image();
			image.src = new URL('game/assets/' + path.split('/').map(encodeURIComponent).join('/'), document.baseURI);
			requests.set(path, image.decode().then(() => { sheetBytes = keep(sheets, path, image, sheetBytes, frameSheets); }));
		}
		return null;
	}
	if (!mirror && !x && !y && sheet.width === w && sheet.height === h) return sheet;
	const crop = makeCanvas(w, h);
	const context = crop.getContext('2d');
	if (mirror) context.setTransform(-1, 0, 0, 1, w, 0);
	context.drawImage(sheet, x, y, w, h, 0, 0, w, h);
	cropBytes = keep(crops, handle, crop, cropBytes);
	return crop;
}

export function hasPendingImages() { return requests.size > 0; }
export async function imagesReady() {
	await Promise.all(requests.values());
	requests.clear();
}
export function regionReady(handle) { return Boolean(pictureFor(handle)); }
export function readRegion(handle, destination) {
	const image = pictureFor(handle);
	const canvas = makeCanvas(image.width, image.height);
	const context = canvas.getContext('2d');
	context.drawImage(image, 0, 0);
	const pixels = context.getImageData(0, 0, image.width, image.height).data;
	for (let i=0; i<pixels.length; i+=4) {
		for (let c=0;c<3;c++) pixels[i+c] = Math.round(pixels[i+c]*pixels[i+3]/255);
	}
	destination.set(new Uint8Array(pixels.buffer, pixels.byteOffset, pixels.byteLength));
}

// The picture with every channel multiplied by (r, g, b) / 255, as SpriteBatch tints it, made once per tint.
function tinted(handle, r, g, b) {
	const key = `${handle}:${r}:${g}:${b}`;
	let made = tints.get(key);
	if (made) {
		return made;
	}
	const source = pictureFor(handle);
	const w = source.width;
	const h = source.height;
	const picture = makeCanvas(w, h);
	const context = picture.getContext('2d');
	context.drawImage(source, 0, 0);
	const data = context.getImageData(0, 0, w, h);
	const bytes = data.data;
	for (let i = 0; i < bytes.length; i += 4) {
		bytes[i] = (bytes[i] * r) / 255;
		bytes[i + 1] = (bytes[i + 1] * g) / 255;
		bytes[i + 2] = (bytes[i + 2] * b) / 255;
	}
	context.putImageData(data, 0, 0);
	if (tints.size >= MAX_CACHE) {
		tints = new Map();
	}
	tints.set(key, picture);
	made = picture;
	return made;
}

// The font file's bytes become the family "psiv-font-<id>", the system faces behind it for the glyphs it lacks.
export function addFont(id, bytes) {
	const family = `psiv-font-${id}`;
	const face = new FontFace(family, copyOf(bytes).buffer);
	fonts[id] = { stack: `"${family}", ${SYSTEM_STACK}` };
	pending.push(
		face.load().then(() => {
			document.fonts.add(face);
			ascents = new Map();
			epoch++;
		}),
	);
}

// Resolves once every font added so far can draw; rejects if one could not be loaded.
export async function fontsReady() {
	await Promise.all(pending.splice(0));
}

export function measure(text, px, fontId) {
	measureContext.font = `${px}px ${fonts[fontId].stack}`;
	return Math.trunc(measureContext.measureText(text).width);
}

// Where FontStashSharp puts the baseline: the font's own ascent below the top of the line.
function ascent(px, fontId) {
	const key = `${fontId}:${px}`;
	let value = ascents.get(key);
	if (value === undefined) {
		measureContext.font = `${px}px ${fonts[fontId].stack}`;
		value = measureContext.measureText('M').fontBoundingBoxAscent ?? px * 0.9;
		ascents.set(key, value);
	}
	return value;
}

function setComposite(mode) {
	if (composite !== mode) {
		ctx.globalCompositeOperation = mode;
		composite = mode;
	}
}

// Sets the fill for a premultiplied color; false when it would draw nothing. Alpha 0 draws additively, as SpriteBatch does.
function paint(packed) {
	const a = packed >>> 24;
	const r = packed & 255;
	const g = (packed >> 8) & 255;
	const b = (packed >> 16) & 255;
	if (a === 0) {
		if ((r | g | b) === 0) {
			return false;
		}
		setComposite('lighter');
	} else {
		setComposite('source-over');
	}
	let style = styles.get(packed);
	if (style === undefined) {
		style =
			a === 0
				? `rgb(${r},${g},${b})`
				: `rgba(${Math.min(255, Math.round((r * 255) / a))},${Math.min(255, Math.round((g * 255) / a))},${Math.min(255, Math.round((b * 255) / a))},${a / 255})`;
		if (styles.size >= MAX_CACHE) {
			styles = new Map();
		}
		styles.set(packed, style);
	}
	ctx.fillStyle = style;
	ctx.globalAlpha = 1;
	return true;
}

function drawImage(ops, i) {
	const handle = ops[i];
	const packed = ops[i + 9];
	const picture = pictureFor(handle);
	if (!picture) {
		return;
	}
	const sw = ops[i + 3];
	const sh = ops[i + 4];
	const w = ops[i + 7];
	const h = ops[i + 8];
	if (sw <= 0 || sh <= 0 || w === 0 || h === 0) {
		return;
	}
	const a = packed >>> 24;
	const r = packed & 255;
	const g = (packed >> 8) & 255;
	const b = (packed >> 16) & 255;
	let source = picture;
	if (a === 0) {
		if ((r | g | b) === 0) {
			return;
		}
		setComposite('lighter');
		ctx.globalAlpha = 1;
		source = tinted(handle, r, g, b);
	} else {
		setComposite('source-over');
		ctx.globalAlpha = a / 255;
		// A tint's color is premultiplied by its alpha, so the picture takes the share the alpha does not explain.
		const tr = Math.min(255, Math.round((r * 255) / a));
		const tg = Math.min(255, Math.round((g * 255) / a));
		const tb = Math.min(255, Math.round((b * 255) / a));
		if (tr !== 255 || tg !== 255 || tb !== 255) {
			source = tinted(handle, tr, tg, tb);
		}
	}
	const x = ops[i + 5];
	const y = ops[i + 6];
	if (ops[i + 10] !== 0) {
		ctx.setTransform(-ratio, 0, 0, ratio, (x + w) * ratio, y * ratio);
		ctx.drawImage(source, ops[i + 1], ops[i + 2], sw, sh, 0, 0, w, h);
		ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
	} else {
		ctx.drawImage(source, ops[i + 1], ops[i + 2], sw, sh, x, y, w, h);
	}
}

// Replays one frame's ops (layouts in BrowserSurface.cs) and returns the font epoch, which changes when a font finishes loading.
export function flush(view) {
	const ops = copyOf(view);
	for (let i = 0; i < ops.length; ) {
		switch (ops[i++]) {
			case OP_FILL:
				if (paint(ops[i + 4])) {
					ctx.fillRect(ops[i], ops[i + 1], ops[i + 2], ops[i + 3]);
				}
				i += 5;
				break;
			case OP_TEXT: {
				const x = ops[i];
				const y = ops[i + 1];
				const px = ops[i + 3];
				const fontId = ops[i + 4];
				const length = ops[i + 5];
				if (paint(ops[i + 2])) {
					const spec = `${px}px ${fonts[fontId].stack}`;
					if (spec !== fontSpec) {
						ctx.font = spec;
						fontSpec = spec;
					}
					let text = '';
					for (let c = 0; c < length; c += 4096) {
						text += String.fromCharCode.apply(null, ops.subarray(i + 6 + c, i + 6 + Math.min(length, c + 4096)));
					}
					ctx.fillText(text, x, y + ascent(px, fontId));
				}
				i += 6 + length;
				break;
			}
			case OP_IMAGE:
				drawImage(ops, i);
				i += 11;
				break;
			case OP_CLIP:
				if (clipped) {
					ctx.restore();
					composite = '';
					fontSpec = '';
				}
				ctx.save();
				ctx.beginPath();
				ctx.rect(ops[i], ops[i + 1], ops[i + 2], ops[i + 3]);
				ctx.clip();
				clipped = true;
				i += 4;
				break;
			case OP_UNCLIP:
				if (clipped) {
					ctx.restore();
					clipped = false;
					composite = '';
					fontSpec = '';
				}
				break;
			case OP_CLEAR:
				setComposite('source-over');
				ctx.globalAlpha = 1;
				ctx.fillStyle = '#000';
				ctx.fillRect(0, 0, canvas.width / ratio, canvas.height / ratio);
				break;
			default:
				throw new Error(`surface: unknown op ${ops[i - 1]} at ${i - 1}`);
		}
	}
	return epoch;
}

// What kind of screen the page is on, so Auto can pick a picture look.
export function deviceClass() {
	const ua = navigator.userAgent || '';
	if (/Steam Deck|SteamDeck/i.test(ua)) return 'handheld';
	const coarse = window.matchMedia('(pointer: coarse)').matches;
	const shortSide = Math.min(screen.width, screen.height);
	if (coarse && shortSide <= 900) return 'phone';
	if (coarse) return 'handheld';
	return 'desktop';
}
