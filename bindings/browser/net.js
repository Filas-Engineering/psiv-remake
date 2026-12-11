// The two-player link's socket: a WebSocket to a relay (psiv-sample --serve PORT --serve-ws PORT). The game reads what
// arrives through Player.LinkPush and sends through `send`.
let socket = null;

export function open(url, player) {
	close();
	const mine = new WebSocket(url);
	socket = mine;
	mine.binaryType = 'arraybuffer';
	mine.onopen = () => { if (socket === mine) player.LinkOpened(); };
	mine.onmessage = event => { if (socket === mine) player.LinkPush(new Uint8Array(event.data)); };
	mine.onclose = () => { if (socket === mine) { socket = null; player.LinkClosed(); } };
}

export function send(bytes) {
	if (socket?.readyState === WebSocket.OPEN) socket.send(bytes);
}

export function close() {
	const old = socket;
	socket = null;
	if (old && old.readyState < WebSocket.CLOSING) old.close();
}
