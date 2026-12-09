export async function installFiles(FS, response) {
	if (!response.ok) throw new Error('Game download failed (' + response.status + ')');
	const buffer = await new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
	const view = new DataView(buffer);
	const text = new TextDecoder();
	let offset = 0;
	while (offset < buffer.byteLength) {
		const pathLength = view.getUint32(offset, true), size = view.getUint32(offset + 4, true);
		const virtualSize = view.getUint32(offset + 8, true);
		offset += 12;
		const path = '/' + text.decode(new Uint8Array(buffer, offset, pathLength));
		offset += pathLength;
		FS.mkdirTree(path.substring(0, path.lastIndexOf('/')));
		FS.writeFile(path, new Uint8Array(buffer, offset, size));
		// Track validation reads the WAV header and length. Web Audio fetches the actual track separately.
		if (virtualSize !== size) FS.lookupPath(path).node.usedBytes = virtualSize;
		offset += size;
	}
}

// A single snapshot keeps a rotated autosave and the corresponding profile consistent across reloads.
export function mountSaves(FS, warn) {
	const key = 'psiv/browser/saves-v1';
	FS.mkdirTree('/saves');
	let last = '';
	try {
		const saved = JSON.parse(localStorage.getItem(key) || '{}');
		for (const [name, value] of Object.entries(saved)) {
			if (!name.includes('/') && name !== '.' && name !== '..') FS.writeFile('/saves/' + name, Uint8Array.from(atob(value), c => c.charCodeAt(0)));
		}
	} catch { warn('Browser saves could not be loaded.'); return () => {}; }
	function flush() {
		try {
			const files = FS.readdir('/saves').filter(name => name !== '.' && name !== '..').sort();
			const signature = JSON.stringify(files.map(name => { const s = FS.stat('/saves/' + name); return [name,s.size,s.mtime.getTime(),s.ino]; }));
			if (last === signature) return;
			const snapshot = {};
			for (const name of files) {
				const bytes = FS.readFile('/saves/' + name);
				let binary = '';
				for (let i=0; i<bytes.length; i+=8192) binary += String.fromCharCode(...bytes.subarray(i,i+8192));
				snapshot[name] = btoa(binary);
			}
			localStorage.setItem(key, JSON.stringify(snapshot));
			last = signature;
		} catch { warn('Browser storage is unavailable or full. This session’s saves may be lost when you leave.'); }
	}
	return flush;
}
