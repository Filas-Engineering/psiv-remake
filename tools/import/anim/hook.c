/* 68K work RAM write hooks for the Genesis Plus GX core (see rec.py).
 *
 * The core calls a bank's write8/write16 handlers when they are set, else it
 * writes straight to the bank's base. rec.py points the handlers of the work
 * RAM banks here.
 *
 * - A forced address keeps the value the recorder gave it whatever the game
 *   writes (how the recorder picks a formation while the game copies it).
 * - A watched address logs every write (sound requests go through
 *   Sound_Index, which the driver clears in the same vertical blank).
 * - The game ends each pass of its main loop by setting VInt_Flag ($FFEF12)
 *   and waiting; the vertical interrupt sends that pass's sprite table,
 *   palette and scroll to the VDP and clears the flag. RAM read after a frame
 *   is somewhere inside the next pass. So when the flag is set the whole of
 *   work RAM is copied (the pass's state), and when it is cleared that copy
 *   becomes `shown`: the state on the screen. The core's frame starts at
 *   the vertical blank, so `shown` read after a frame is what that frame's
 *   picture displays. Watched writes follow the same two steps, so a sound
 *   is reported with the pass that asked for it.
 */
#include <stdint.h>
#include <string.h>

#define MAXLOG 8192

static uint8_t *ram;                 /* work_ram, host word order */
static uint8_t flags[0x10000];       /* 1 log, 2 force */
static uint8_t forced[0x10000];
static uint32_t log_addr[MAXLOG], log_val[MAXLOG];
static int nlog;

#define VINT_FLAG 0xEF12
static uint8_t pass_ram[0x10000], shown_ram[0x10000];
static uint32_t pass_addr[MAXLOG], pass_val[MAXLOG], shown_addr[MAXLOG], shown_val[MAXLOG];
static int npass, nshown, passes, vints;

static void pass_end(void) {
	memcpy(pass_ram, ram, sizeof pass_ram);
	int room = MAXLOG - npass, n = nlog < room ? nlog : room;
	memcpy(pass_addr + npass, log_addr, n * sizeof(uint32_t));
	memcpy(pass_val + npass, log_val, n * sizeof(uint32_t));
	npass += n;
	nlog = 0;
	passes++;
}

static void vint(void) {
	memcpy(shown_ram, pass_ram, sizeof shown_ram);
	int room = MAXLOG - nshown, n = npass < room ? npass : room;
	memcpy(shown_addr + nshown, pass_addr, n * sizeof(uint32_t));
	memcpy(shown_val + nshown, pass_val, n * sizeof(uint32_t));
	nshown += n;
	npass = 0;
	vints++;
}

uint8_t *hook_shown(void) { return shown_ram; }
int hook_passes(void) { return passes; }
int hook_vints(void) { return vints; }
/* the watched writes of the passes shown since the last call */
int hook_drain_shown(uint32_t *addr, uint32_t *val, int max) {
	int n = nshown < max ? nshown : max;
	memcpy(addr, shown_addr, n * sizeof(uint32_t));
	memcpy(val, shown_val, n * sizeof(uint32_t));
	nshown = 0;
	return n;
}
void hook_resync(void) {
	memcpy(pass_ram, ram, sizeof pass_ram);
	memcpy(shown_ram, ram, sizeof shown_ram);
	nlog = npass = nshown = 0;
}

void hook_init(uint8_t *work_ram) { ram = work_ram; memset(flags, 0, sizeof flags); nlog = 0; }
void hook_watch(unsigned a, int on) { if (on) flags[a & 0xFFFF] |= 1; else flags[a & 0xFFFF] &= ~1; }
void hook_force(unsigned a, int on, unsigned v) {
	a &= 0xFFFF;
	if (on) { flags[a] |= 2; forced[a] = (uint8_t)v; } else flags[a] &= ~2;
}
void hook_clear(void) { memset(flags, 0, sizeof flags); nlog = 0; }
int hook_drain(uint32_t *addr, uint32_t *val, int max) {
	int n = nlog < max ? nlog : max;
	memcpy(addr, log_addr, n * sizeof(uint32_t));
	memcpy(val, log_val, n * sizeof(uint32_t));
	nlog = 0;
	return n;
}

static inline unsigned byte(unsigned a, unsigned v) {
	uint8_t f = flags[a];
	if (f & 2) v = forced[a];
	if ((f & 1) && nlog < MAXLOG) { log_addr[nlog] = a; log_val[nlog] = v & 0xFF; nlog++; }
	return v & 0xFF;
}

void hook_w8(unsigned address, unsigned data) {
	unsigned a = address & 0xFFFF;
	if (flags[a]) data = byte(a, data);
	if (a == VINT_FLAG) {
		uint8_t was = ram[a ^ 1];
		ram[a ^ 1] = (uint8_t)data;
		if ((data & 0xFF) && !was) pass_end();
		else if (!(data & 0xFF) && was) vint();
		return;
	}
	ram[a ^ 1] = (uint8_t)data;
}

void hook_w16(unsigned address, unsigned data) {
	unsigned a = address & 0xFFFE;
	if (flags[a] | flags[a + 1]) {
		unsigned hi = byte(a, data >> 8), lo = byte(a + 1, data);
		data = hi << 8 | lo;
	}
	if (a == (VINT_FLAG & 0xFFFE)) {
		uint8_t was = ram[VINT_FLAG ^ 1];
		*(uint16_t *)(ram + a) = (uint16_t)data;
		uint8_t now = ram[VINT_FLAG ^ 1];
		if (now && !was) pass_end();
		else if (!now && was) vint();
		return;
	}
	*(uint16_t *)(ram + a) = (uint16_t)data;
}
