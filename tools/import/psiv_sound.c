/*
 * Renders Phantasy Star IV's music and sound effects by running the game's
 * own sound driver: the 68000 driver (UpdateSound at ROM $D0000, called once
 * a frame) and the Z80 DAC driver it loads, on emulated YM2612 and SN76489
 * chips. Built and run by convert_audio.py; see AUDIO.md.
 *
 *     psiv_sound ROM music|sfx|spcsfx ID OUT.wav [--rate HZ] [--mono] [--max-seconds S]
 *
 * Prints one JSON line: the frames rendered, loop points in output frames
 * (when the driver state repeats), whether the sound ended, and the peak.
 *
 * Time base: master clock cycles (NTSC 53,693,175 Hz). Z80 = /15, YM2612
 * sample = 1008 (53,267 Hz), PSG tone tick = 240, frame = 896,040 (262 lines
 * of 3420). The 68000 runs instantly at the start of each frame, as the
 * game's vertical blank handler calls the driver; the Z80 runs the rest of
 * the frame and a little whenever the 68000 releases its bus.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MCLK            53693175.0
#define FRAME_MCLK      896040
#define Z80_MCLK        15
#define YM_SAMPLE_MCLK  1008
#define PSG_TICK_MCLK   240
#define YM_RATE         (MCLK / YM_SAMPLE_MCLK)
#define RELEASE_Z80     32               /* Z80 cycles run per 68000 bus release */
#define DRIVER_ENTRY    0xD0000
#define DRIVER_RAM      0x5000           /* $FF5000 */
#define DRIVER_RAM_LEN  0x3A0            /* through the special SFX tracks */

static uint8_t *rom;
static uint32_t rom_size;
static uint8_t ram[0x10000];
static uint8_t zram[0x2000];
static int64_t now;                      /* master clocks */
static int errors;

static void fail(const char *what, uint32_t at) {
	if (errors++ < 8) fprintf(stderr, "psiv_sound: %s at $%06X\n", what, at);
}

/* ================================================================= YM2612 */

enum { EG_ATTACK, EG_DECAY, EG_SUSTAIN, EG_RELEASE };

typedef struct {
	uint32_t phase;
	uint32_t att;                        /* envelope attenuation, 10 bits */
	int state, key, key_live;
	uint8_t dt, mul, tl, ks, ar, am, dr, sr, sl, rr, ssg;
} Op;

typedef struct {
	Op op[4];                            /* register order: +0, +4, +8, +12 */
	uint16_t fnum, block, latch;
	uint8_t fb, alg, ams, pms, left, right;
	int32_t fbk[2];
} Chan;

static struct {
	Chan ch[6];
	uint8_t addr[2];
	uint16_t f3num[3], f3block[3];       /* channel 3 special mode: A8-AA / AC-AE */
	uint8_t f3latch;
	uint8_t mode27, lfo_en, lfo_rate, dac_en;
	int16_t dac;                         /* 9-bit signed */
	uint32_t lfo_counter, env_counter;
	int32_t lfo_am;
	int32_t lfo_pm;
} ym;

static uint16_t sin_tab[1024];           /* 4.8 attenuation, bit 15 = negative half */
static uint16_t pow_tab[256];

static const uint8_t detune_tab[32][4] = {
	{0,0,1,2},{0,0,1,2},{0,0,1,2},{0,0,1,2},{0,1,2,2},{0,1,2,3},{0,1,2,3},{0,1,2,3},
	{0,1,2,4},{0,1,3,4},{0,1,3,4},{0,1,3,5},{0,2,4,5},{0,2,4,6},{0,2,4,6},{0,2,5,7},
	{0,2,5,8},{0,3,6,8},{0,3,6,9},{0,3,7,10},{0,4,8,11},{0,4,8,12},{0,4,9,13},{0,5,10,14},
	{0,5,11,16},{0,6,12,17},{0,6,13,19},{0,7,14,20},{0,8,16,22},{0,8,16,22},{0,8,16,22},{0,8,16,22},
};
static const uint32_t eg_inc_tab[64] = {
	0x00000000,0x00000000,0x10101010,0x10101010,0x10101010,0x10101010,0x11101110,0x11101110,
	0x10101010,0x10111010,0x11101110,0x11111110,0x10101010,0x10111010,0x11101110,0x11111110,
	0x10101010,0x10111010,0x11101110,0x11111110,0x10101010,0x10111010,0x11101110,0x11111110,
	0x10101010,0x10111010,0x11101110,0x11111110,0x10101010,0x10111010,0x11101110,0x11111110,
	0x10101010,0x10111010,0x11101110,0x11111110,0x10101010,0x10111010,0x11101110,0x11111110,
	0x10101010,0x10111010,0x11101110,0x11111110,0x10101010,0x10111010,0x11101110,0x11111110,
	0x11111111,0x21112111,0x21212121,0x22212221,0x22222222,0x42224222,0x42424242,0x44424442,
	0x44444444,0x84448444,0x84848484,0x88848884,0x88888888,0x88888888,0x88888888,0x88888888,
};
static const uint8_t lfo_max[8] = {109, 78, 72, 68, 63, 45, 9, 6};
static const uint8_t pm_shifts[8][8] = {
	{0x77,0x77,0x77,0x77,0x77,0x77,0x77,0x77},{0x77,0x77,0x77,0x77,0x72,0x72,0x72,0x72},
	{0x77,0x77,0x77,0x72,0x72,0x72,0x17,0x17},{0x77,0x77,0x72,0x72,0x17,0x17,0x12,0x12},
	{0x77,0x77,0x72,0x17,0x17,0x17,0x12,0x07},{0x77,0x77,0x17,0x12,0x07,0x07,0x02,0x01},
	{0x77,0x77,0x17,0x12,0x07,0x07,0x02,0x01},{0x77,0x77,0x17,0x12,0x07,0x07,0x02,0x01},
};
static const uint8_t fn_note[16] = {0,0,0,0,0,0,0,1,2,3,3,3,3,3,3,3};
/* per algorithm: the opout index feeding logical operators 2, 3, 4, and the carriers */
static const uint8_t alg_in[8][3] = {
	{1,2,3},{0,5,3},{0,2,6},{1,0,7},{1,0,3},{1,1,1},{1,0,0},{0,0,0},
};
static const uint8_t alg_out[8] = {8,8,8,8,10,14,14,15};  /* bit0 op1 .. bit3 op4 */
/* logical operator n -> register-order index */
static const int logical[4] = {0, 2, 1, 3};

static void ym_tables(void) {
	for (int i = 0; i < 256; i++) {
		int v = (int)lround(-log2(sin((2 * i + 1) * M_PI / 1024.0)) * 256.0);
		for (int q = 0; q < 4; q++) {
			int idx = q * 256 + ((q & 1) ? 255 - i : i);
			sin_tab[idx] = (uint16_t)(v | ((q & 2) ? 0x8000 : 0));
		}
		int e = (int)lround((pow(2.0, i / 256.0) - 1.0) * 1024.0);
		pow_tab[255 - i] = (uint16_t)((e | 0x400) << 2);
	}
}

static void ym_reset(void) {
	memset(&ym, 0, sizeof ym);
	for (int c = 0; c < 6; c++) {
		ym.ch[c].left = ym.ch[c].right = 1;
		for (int o = 0; o < 4; o++) { ym.ch[c].op[o].att = 0x3FF; ym.ch[c].op[o].state = EG_RELEASE; }
	}
}

static uint32_t op_keycode(int c, int o, uint32_t *fnum, uint32_t *block) {
	Chan *ch = &ym.ch[c];
	if (c == 2 && (ym.mode27 & 0xC0) && o != 3) {
		static const int slot3[3] = {1, 0, 2};  /* register order 0,1,2 -> A9, A8, AA */
		*fnum = ym.f3num[slot3[o]];
		*block = ym.f3block[slot3[o]];
	} else {
		*fnum = ch->fnum;
		*block = ch->block;
	}
	return (*block << 2) | fn_note[*fnum >> 7];
}

static uint32_t eg_rate(Op *op, int state, uint32_t kc) {
	uint32_t raw = state == EG_ATTACK ? op->ar * 2u : state == EG_DECAY ? op->dr * 2u
		: state == EG_SUSTAIN ? op->sr * 2u : op->rr * 4u + 2u;
	if (raw == 0) return 0;
	raw += kc >> (op->ks ^ 3);
	return raw > 63 ? 63 : raw;
}

static void op_keyon(int c, int o) {
	Op *op = &ym.ch[c].op[o];
	if (op->state == EG_ATTACK) return;
	uint32_t f, b, kc = op_keycode(c, o, &f, &b);
	op->state = EG_ATTACK;
	op->phase = 0;
	if (eg_rate(op, EG_ATTACK, kc) >= 62) op->att = 0;
}

static void op_keyoff(Op *op) {
	if (op->state >= EG_RELEASE) return;
	op->state = EG_RELEASE;
}

static void ym_write(int part, uint8_t reg, uint8_t v) {
	if (part == 0 && reg < 0x30) {
		switch (reg) {
		case 0x22: ym.lfo_en = v >> 3 & 1; ym.lfo_rate = v & 7; break;
		case 0x27: ym.mode27 = v; break;
		case 0x28: {
			int c = v & 3;
			if (c == 3) break;
			c += (v & 4) ? 3 : 0;
			for (int n = 0; n < 4; n++) ym.ch[c].op[logical[n]].key_live = v >> (4 + n) & 1;
			break;
		}
		case 0x2A: ym.dac = (int16_t)((int8_t)(v ^ 0x80)) * 2; break;
		case 0x2B: ym.dac_en = v >> 7; break;
		}
		return;
	}
	if (reg < 0x30) return;
	int c = reg & 3;
	if (c == 3) return;
	c += part * 3;
	Chan *ch = &ym.ch[c];
	if (reg < 0xA0) {
		Op *op = &ch->op[(reg >> 2) & 3];
		switch (reg & 0xF0) {
		case 0x30: op->dt = v >> 4 & 7; op->mul = v & 15; break;
		case 0x40: op->tl = v & 0x7F; break;
		case 0x50: op->ks = v >> 6; op->ar = v & 31; break;
		case 0x60: op->am = v >> 7; op->dr = v & 31; break;
		case 0x70: op->sr = v & 31; break;
		case 0x80: op->sl = v >> 4; op->rr = v & 15; break;
		case 0x90: op->ssg = v & 15; if (v & 8) fail("SSG-EG (not emulated)", reg); break;
		}
		return;
	}
	switch (reg & 0xFC) {
	case 0xA0: ch->fnum = (uint16_t)((ch->latch & 7) << 8 | v); ch->block = ch->latch >> 3 & 7; break;
	case 0xA4: ch->latch = v & 0x3F; break;
	case 0xA8:
		if (part == 0) { ym.f3num[c] = (uint16_t)((ym.f3latch & 7) << 8 | v); ym.f3block[c] = ym.f3latch >> 3 & 7; }
		break;
	case 0xAC: if (part == 0) ym.f3latch = v & 0x3F; break;
	case 0xB0: ch->fb = v >> 3 & 7; ch->alg = v & 7; break;
	case 0xB4: ch->left = v >> 7; ch->right = v >> 6 & 1; ch->ams = v >> 4 & 3; ch->pms = v & 7; break;
	}
}

static int32_t op_volume(Op *op, uint32_t phase, uint32_t am) {
	if (op->att > 0x380) return 0;
	uint32_t s = sin_tab[phase & 0x3FF];
	uint32_t env = op->att + (op->am ? am : 0) + ((uint32_t)op->tl << 3);
	if (env > 0x3FF) env = 0x3FF;
	uint32_t a = (s & 0x7FFF) + (env << 2);
	int32_t v = a >= 0x1A00 ? 0 : pow_tab[a & 0xFF] >> (a >> 8);
	return (s & 0x8000) ? -v : v;
}

static void op_clock_env(Op *op, uint32_t kc, uint32_t counter) {
	if (op->state == EG_ATTACK && op->att == 0) op->state = EG_DECAY;
	uint32_t sus = op->sl | ((op->sl + 1) & 0x10);
	if (op->state == EG_DECAY && op->att >= (sus << 5)) op->state = EG_SUSTAIN;
	uint32_t rate = eg_rate(op, op->state, kc);
	uint32_t shift = rate >> 2;
	uint32_t cnt = counter << shift;
	if (cnt & 0x7FF) return;
	uint32_t bits = (cnt >> (shift <= 11 ? 11 : shift)) & 7;
	uint32_t inc = eg_inc_tab[rate] >> (4 * bits) & 15;
	if (op->state == EG_ATTACK) {
		if (rate < 62) {
			int32_t a = (int32_t)op->att + ((-(int32_t)op->att - 1) * (int32_t)inc >> 4);
			op->att = a < 0 ? 0 : (uint32_t)a;
		}
	} else {
		op->att += inc;
		if (op->att >= 0x400) op->att = 0x3FF;
	}
}

static int ladder = 1;
static int32_t disc(int32_t v) { return !ladder ? v : v < 0 ? v - 3 : v + 4; }

/* one YM2612 sample: the stereo sum of six 9-bit channel outputs */
static void ym_sample(int32_t *l, int32_t *r) {
	/* LFO */
	if (!ym.lfo_en) { ym.lfo_counter = 0; ym.lfo_am = 0; ym.lfo_pm = 0; }
	else {
		uint32_t sub = ym.lfo_counter++ & 0xFF;
		if (sub >= lfo_max[ym.lfo_rate]) ym.lfo_counter += 0x101 - sub;
		ym.lfo_am = ym.lfo_counter >> 8 & 0x3F;
		if (!(ym.lfo_counter >> 14 & 1)) ym.lfo_am ^= 0x3F;
		int32_t pm = ym.lfo_counter >> 10 & 7;
		if (ym.lfo_counter >> 13 & 1) pm ^= 7;
		ym.lfo_pm = (ym.lfo_counter >> 14 & 1) ? -pm : pm;
	}
	/* envelope clock every third sample */
	ym.env_counter++;
	if ((ym.env_counter & 3) == 3) ym.env_counter++;
	int clock_env = (ym.env_counter & 3) == 0;

	*l = *r = 0;
	for (int c = 0; c < 6; c++) {
		Chan *ch = &ym.ch[c];
		uint32_t am = ((uint32_t)ym.lfo_am << 1) >> ((1u << (ch->ams ^ 3)) - 1);
		/* key on/off edges, then phase and envelope */
		uint32_t kcs[4];
		for (int o = 0; o < 4; o++) {
			Op *op = &ch->op[o];
			if (op->key_live != op->key) {
				op->key = op->key_live;
				if (op->key) op_keyon(c, o); else op_keyoff(op);
			}
			uint32_t fnum, block, kc = op_keycode(c, o, &fnum, &block);
			kcs[o] = kc;
		}
		/* operator outputs from the current phases */
		int32_t opout[8];
		int32_t mod = ch->fb ? (ch->fbk[0] + ch->fbk[1]) >> (10 - ch->fb) : 0;
		Op *o1 = &ch->op[0], *o2 = &ch->op[2], *o3 = &ch->op[1], *o4 = &ch->op[3];
		opout[0] = 0;
		opout[1] = op_volume(o1, (o1->phase >> 10) + mod, am);
		int32_t fb_in = opout[1];
		const uint8_t *in = alg_in[ch->alg];
		opout[2] = op_volume(o2, (o2->phase >> 10) + (opout[in[0]] >> 1), am);
		opout[5] = opout[1] + opout[2];
		opout[3] = op_volume(o3, (o3->phase >> 10) + (opout[in[1]] >> 1), am);
		opout[6] = opout[1] + opout[3];
		opout[7] = opout[2] + opout[3];
		int32_t out = op_volume(o4, (o4->phase >> 10) + (opout[in[2]] >> 1), am);
		uint8_t carriers = alg_out[ch->alg];
		if (carriers & 1) out += opout[1];
		if (carriers & 2) out += opout[2];
		if (carriers & 4) out += opout[3];
		if (out > 8191) out = 8191;
		if (out < -8192) out = -8192;
		out >>= 5;
		if (c == 5 && ym.dac_en) out = ym.dac;
		*l += disc(ch->left ? out : 0);
		*r += disc(ch->right ? out : 0);

		/* advance: feedback history, phases, envelopes */
		ch->fbk[0] = ch->fbk[1];
		ch->fbk[1] = fb_in;
		for (int o = 0; o < 4; o++) {
			Op *op = &ch->op[o];
			uint32_t fnum, block;
			op_keycode(c, o, &fnum, &block);
			uint32_t f = fnum << 1;
			if (ch->pms && ym.lfo_en) {
				int32_t pm = ym.lfo_pm, apm = pm < 0 ? -pm : pm;
				uint32_t top = fnum >> 4 & 0x7F;
				uint8_t sh = pm_shifts[ch->pms][apm];
				int32_t adj = (int32_t)((top >> (sh & 15)) + (top >> (sh >> 4)));
				if (ch->pms > 5) adj <<= ch->pms - 5;
				adj >>= 2;
				f = (uint32_t)((int32_t)f + (pm < 0 ? -adj : adj)) & 0xFFF;
			}
			uint32_t step = (f << block) >> 2;
			int32_t dt = detune_tab[kcs[o]][op->dt & 3];
			step = (uint32_t)((int32_t)step + ((op->dt & 4) ? -dt : dt)) & 0x1FFFF;
			op->phase += (step * (op->mul ? op->mul * 2u : 1u)) >> 1;
			if (clock_env) op_clock_env(op, kcs[o], ym.env_counter >> 2);
		}
	}
}

/* ================================================================= PSG */

static struct {
	uint16_t period[4];
	int16_t count[4];
	uint8_t out[4], vol[4], latch, noise;
	uint16_t lfsr;
} psg;
static float psg_amp[16];
static int psg_phase;                    /* master clocks toward the next tick */

static void psg_reset(void) {
	memset(&psg, 0, sizeof psg);
	for (int i = 0; i < 4; i++) { psg.vol[i] = 15; psg.count[i] = 1; psg.out[i] = 1; }
	psg.lfsr = 0x8000;
	/* 2 dB steps; full volume about half a YM2612 channel (124 of 255) */
	for (int i = 0; i < 15; i++) psg_amp[i] = (float)(2600.0 / 21.0 * pow(10.0, -0.1 * i));
	psg_amp[15] = 0;
}

static void psg_write(uint8_t v) {
	if (v & 0x80) {
		psg.latch = v >> 4 & 7;
		int ch = psg.latch >> 1;
		if (psg.latch & 1) psg.vol[ch] = v & 15;
		else if (ch < 3) psg.period[ch] = (uint16_t)((psg.period[ch] & 0x3F0) | (v & 15));
		else { psg.noise = v & 7; psg.lfsr = 0x8000; }
	} else {
		int ch = psg.latch >> 1;
		if (psg.latch & 1) psg.vol[ch] = v & 15;
		else if (ch < 3) psg.period[ch] = (uint16_t)((psg.period[ch] & 15) | (v & 0x3F) << 4);
		else { psg.noise = v & 7; psg.lfsr = 0x8000; }
	}
}

static void psg_tick(void) {
	for (int ch = 0; ch < 3; ch++) {
		if (--psg.count[ch] <= 0) {
			psg.count[ch] = (int16_t)psg.period[ch];
			if (psg.period[ch] <= 1) psg.out[ch] = 1;   /* period 0/1: held high */
			else psg.out[ch] ^= 1;
			if (psg.count[ch] <= 0) psg.count[ch] = 1;
		}
	}
	if (--psg.count[3] <= 0) {
		int rate = psg.noise & 3;
		psg.count[3] = (int16_t)(rate == 3 ? (psg.period[2] ? psg.period[2] : 1) : 0x10 << rate);
		psg.out[3] ^= 1;
		if (psg.out[3]) {
			unsigned fb = (psg.noise & 4) ? ((psg.lfsr ^ (psg.lfsr >> 3)) & 1) : (psg.lfsr & 1);
			psg.lfsr = (uint16_t)((psg.lfsr >> 1) | (fb << 15));
		}
	}
}

static float psg_level(void) {
	float s = 0;
	for (int ch = 0; ch < 3; ch++) s += psg.out[ch] ? psg_amp[psg.vol[ch]] : -psg_amp[psg.vol[ch]];
	s += (psg.lfsr & 1) ? psg_amp[psg.vol[3]] : -psg_amp[psg.vol[3]];
	return s;
}

/* ================================================================= output at the chips' rate */

static float *outbuf;                    /* stereo, YM rate */
static size_t out_n, out_cap;
static int64_t next_sample = YM_SAMPLE_MCLK;
static int psg_on = 1, fm_on = 1;

static void sync_chips(void) {
	while (next_sample <= now) {
		int32_t l, r;
		ym_sample(&l, &r);
		if (!fm_on) l = r = 0;
		/* PSG ticks inside this sample, averaged (a box filter against aliasing) */
		float p = 0;
		int ticks = 0;
		psg_phase += YM_SAMPLE_MCLK;
		while (psg_phase >= PSG_TICK_MCLK) { psg_phase -= PSG_TICK_MCLK; psg_tick(); p += psg_level(); ticks++; }
		if (ticks) p /= (float)ticks;
		if (!psg_on) p = 0;
		if (out_n + 2 > out_cap) {
			out_cap = out_cap ? out_cap * 2 : 1 << 20;
			outbuf = realloc(outbuf, out_cap * sizeof *outbuf);
		}
		outbuf[out_n++] = (float)l + p;
		outbuf[out_n++] = (float)r + p;
		next_sample += YM_SAMPLE_MCLK;
	}
}

static long stat_ym68, stat_ymz, stat_dac, stat_psg, stat_keyon;
static int in_z80;
static FILE *write_log;
static long driver_ticks;
/* the 68000's chip and Z80 writes this frame, hashed: equal frames sound the same */
static uint64_t frame_hash;
static void hash_write(uint32_t what) { frame_hash = (frame_hash ^ what) * 1099511628211ull; }
static void ym_port(int port, uint8_t v) {
	sync_chips();
	if (!in_z80) hash_write(0x1000000u | (uint32_t)port << 16 | (uint32_t)((port & 1) ? ym.addr[port >> 1] : 0) << 8 | v);
	if (write_log && !in_z80 && (port & 1)) fprintf(write_log, "%ld ym%d %02X %02X\n", driver_ticks, port >> 1, ym.addr[port >> 1], v);
	if (port & 1) { if (in_z80) stat_ymz++; else stat_ym68++; if (ym.addr[port >> 1] == 0x2A && !(port >> 1)) stat_dac++; if (ym.addr[0] == 0x28 && port == 1 && (v & 0xF0)) stat_keyon++; }
	if (port & 1) ym_write(port >> 1, ym.addr[port >> 1], v);
	else ym.addr[port >> 1] = v;
}

static void psg_port(uint8_t v) {
	sync_chips();
	stat_psg++;
	if (!in_z80) hash_write(0x2000000u | v);
	if (write_log && !in_z80) fprintf(write_log, "%ld psg %02X\n", driver_ticks, v);
	psg_write(v);
}

/* ================================================================= Z80 (runs the DAC driver) */

enum { FS = 0x80, FZ = 0x40, FY = 0x20, FH = 0x10, FX = 0x08, FP = 0x04, FN = 0x02, FC = 0x01 };

static struct {
	uint8_t a, f, b, c, d, e, h, l;
	uint8_t a2, f2, b2, c2, d2, e2, h2, l2;
	uint16_t ix, iy, sp, pc;
	uint8_t i, r, iff1, iff2, im, halt;
} z;
static int z_reset_held = 1, z_busreq, z_cyc;
static uint32_t z_bank, banks_seen;
static uint8_t m68_rd8(uint32_t a);

static uint8_t zrd(uint16_t a) {
	if (a < 0x4000) return zram[a & 0x1FFF];
	if (a < 0x6000) return 0;                        /* YM2612 status: never busy */
	if (a < 0x8000) return 0xFF;
	z_cyc += 3;                                      /* the 68000 bus: about 3 cycles of wait */
	banks_seen |= 1u << (z_bank & 31);
	return m68_rd8(z_bank << 15 | (a & 0x7FFF));
}

static void zwr(uint16_t a, uint8_t v) {
	if (a < 0x4000) { zram[a & 0x1FFF] = v; return; }
	if (a < 0x6000) { ym_port(a & 3, v); return; }
	if (a < 0x6100) { z_bank = ((z_bank >> 1) | ((uint32_t)(v & 1) << 8)) & 0x1FF; return; }
	if (a == 0x7F11) { psg_port(v); return; }
	fail("Z80 write to an unmapped address", a);
}

static uint8_t zfetch(void) { return zrd(z.pc++); }
static uint16_t zfetch16(void) { uint8_t lo = zfetch(); return (uint16_t)(lo | zfetch() << 8); }
static uint16_t zrd16(uint16_t a) { return (uint16_t)(zrd(a) | zrd((uint16_t)(a + 1)) << 8); }
static void zwr16(uint16_t a, uint16_t v) { zwr(a, (uint8_t)v); zwr((uint16_t)(a + 1), (uint8_t)(v >> 8)); }
static void zpush(uint16_t v) { z.sp -= 2; zwr16(z.sp, v); }
static uint16_t zpop(void) { uint16_t v = zrd16(z.sp); z.sp += 2; return v; }

#define BC ((uint16_t)(z.b << 8 | z.c))
#define DE ((uint16_t)(z.d << 8 | z.e))
#define HL ((uint16_t)(z.h << 8 | z.l))
static void set_bc(uint16_t v) { z.b = (uint8_t)(v >> 8); z.c = (uint8_t)v; }
static void set_de(uint16_t v) { z.d = (uint8_t)(v >> 8); z.e = (uint8_t)v; }
static void set_hl(uint16_t v) { z.h = (uint8_t)(v >> 8); z.l = (uint8_t)v; }

static int parity(uint8_t v) { v ^= v >> 4; v ^= v >> 2; v ^= v >> 1; return !(v & 1); }
static uint8_t szp(uint8_t v) { return (uint8_t)((v & (FS | FY | FX)) | (v ? 0 : FZ) | (parity(v) ? FP : 0)); }

static void alu(int op, uint8_t v) {
	uint8_t a = z.a;
	int r;
	switch (op) {
	case 0: case 1: {                                /* ADD, ADC */
		int c = op == 1 && (z.f & FC);
		r = a + v + c;
		z.f = (uint8_t)((r & (FS | FY | FX)) | ((r & 0xFF) ? 0 : FZ) | ((a ^ v ^ r) & FH)
			| (((a ^ ~v) & (a ^ r) & 0x80) ? FP : 0) | (r > 0xFF ? FC : 0));
		z.a = (uint8_t)r;
		break;
	}
	case 2: case 3: case 7: {                        /* SUB, SBC, CP */
		int c = op == 3 && (z.f & FC);
		r = a - v - c;
		z.f = (uint8_t)((r & FS) | ((r & 0xFF) ? 0 : FZ) | ((a ^ v ^ r) & FH)
			| (((a ^ v) & (a ^ r) & 0x80) ? FP : 0) | FN | (r < 0 ? FC : 0));
		if (op == 7) z.f = (uint8_t)((z.f & ~(FY | FX)) | (v & (FY | FX)));
		else { z.a = (uint8_t)r; z.f = (uint8_t)((z.f & ~(FY | FX)) | (r & (FY | FX))); }
		break;
	}
	case 4: z.a &= v; z.f = (uint8_t)(szp(z.a) | FH); break;
	case 5: z.a ^= v; z.f = szp(z.a); break;
	case 6: z.a |= v; z.f = szp(z.a); break;
	}
}

static uint8_t inc8(uint8_t v) {
	uint8_t r = (uint8_t)(v + 1);
	z.f = (uint8_t)((z.f & FC) | (r & (FS | FY | FX)) | (r ? 0 : FZ) | ((r & 15) == 0 ? FH : 0) | (r == 0x80 ? FP : 0));
	return r;
}
static uint8_t dec8(uint8_t v) {
	uint8_t r = (uint8_t)(v - 1);
	z.f = (uint8_t)((z.f & FC) | (r & (FS | FY | FX)) | (r ? 0 : FZ) | ((v & 15) == 0 ? FH : 0) | (v == 0x80 ? FP : 0) | FN);
	return r;
}
static uint16_t add16(uint16_t a, uint16_t b) {
	uint32_t r = (uint32_t)a + b;
	z.f = (uint8_t)((z.f & (FS | FZ | FP)) | ((r >> 8) & (FY | FX)) | (((a ^ b ^ r) >> 8) & FH) | (r > 0xFFFF ? FC : 0));
	return (uint16_t)r;
}

static int zcond(int cc) {
	switch (cc) {
	case 0: return !(z.f & FZ); case 1: return z.f & FZ;
	case 2: return !(z.f & FC); case 3: return z.f & FC;
	case 4: return !(z.f & FP); case 5: return z.f & FP;
	case 6: return !(z.f & FS); default: return z.f & FS;
	}
}

static int zidx;                                     /* 0 HL, 1 IX, 2 IY (prefix) */
static uint16_t zaddr_hl(void) {
	if (!zidx) return HL;
	int8_t d = (int8_t)zfetch();
	return (uint16_t)((zidx == 1 ? z.ix : z.iy) + d);
}
static uint8_t *zreg8(int r) {
	static uint8_t dummy;
	switch (r) {
	case 0: return &z.b; case 1: return &z.c; case 2: return &z.d; case 3: return &z.e;
	case 4: return zidx == 1 ? (uint8_t *)&z.ix + 1 : zidx == 2 ? (uint8_t *)&z.iy + 1 : &z.h;
	case 5: return zidx == 1 ? (uint8_t *)&z.ix : zidx == 2 ? (uint8_t *)&z.iy : &z.l;
	case 7: return &z.a;
	}
	return &dummy;
}
static uint16_t zget_rp(int p) {
	switch (p) {
	case 0: return BC; case 1: return DE;
	case 2: return zidx == 1 ? z.ix : zidx == 2 ? z.iy : HL;
	default: return z.sp;
	}
}
static void zset_rp(int p, uint16_t v) {
	switch (p) {
	case 0: set_bc(v); break; case 1: set_de(v); break;
	case 2: if (zidx == 1) z.ix = v; else if (zidx == 2) z.iy = v; else set_hl(v); break;
	default: z.sp = v;
	}
}

static const uint8_t zcyc_main[256] = {
	4,10,7,6,4,4,7,4,4,11,7,6,4,4,7,4, 8,10,7,6,4,4,7,4,12,11,7,6,4,4,7,4,
	7,10,16,6,4,4,7,4,7,11,16,6,4,4,7,4, 7,10,13,6,11,11,10,4,7,11,13,6,4,4,7,4,
	4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4, 4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4,
	4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4, 7,7,7,7,7,7,4,7,4,4,4,4,4,4,7,4,
	4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4, 4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4,
	4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4, 4,4,4,4,4,4,7,4,4,4,4,4,4,4,7,4,
	5,10,10,10,10,11,7,11,5,10,10,0,10,17,7,11, 5,10,10,11,10,11,7,11,5,4,10,11,10,0,7,11,
	5,10,10,19,10,11,7,11,5,4,10,4,10,0,7,11, 5,10,10,4,10,11,7,11,5,6,10,4,10,0,7,11,
};

static uint8_t zcb_op(int op, uint8_t v) {
	int x = op >> 6, y = op >> 3 & 7;
	if (x == 1) {                                    /* BIT */
		z.f = (uint8_t)((z.f & FC) | FH | ((v & (1 << y)) ? 0 : (FZ | FP)) | ((y == 7 && (v & 0x80)) ? FS : 0) | (v & (FY | FX)));
		return v;
	}
	if (x == 2) return (uint8_t)(v & ~(1 << y));
	if (x == 3) return (uint8_t)(v | (1 << y));
	uint8_t c = z.f & FC, r;
	int out;
	switch (y) {
	case 0: out = v >> 7; r = (uint8_t)(v << 1 | out); break;          /* RLC */
	case 1: out = v & 1; r = (uint8_t)(v >> 1 | out << 7); break;      /* RRC */
	case 2: out = v >> 7; r = (uint8_t)(v << 1 | c); break;            /* RL */
	case 3: out = v & 1; r = (uint8_t)(v >> 1 | c << 7); break;        /* RR */
	case 4: out = v >> 7; r = (uint8_t)(v << 1); break;                /* SLA */
	case 5: out = v & 1; r = (uint8_t)((v >> 1) | (v & 0x80)); break;  /* SRA */
	case 6: out = v >> 7; r = (uint8_t)(v << 1 | 1); break;            /* SLL */
	default: out = v & 1; r = v >> 1; break;                           /* SRL */
	}
	z.f = (uint8_t)(szp(r) | (out ? FC : 0));
	return r;
}

static int z_step(void) {
	z_cyc = 0;
	zidx = 0;
	uint8_t op = zfetch();
	int extra = 0;
	if (op == 0xDD || op == 0xFD) {
		zidx = op == 0xDD ? 1 : 2;
		op = zfetch();
		extra = 4;
		if (op == 0xDD || op == 0xFD || op == 0xED) { z.pc--; return 4 + z_cyc; }
	}
	z.r = (uint8_t)((z.r & 0x80) | ((z.r + 1) & 0x7F));
	int cyc = zcyc_main[op] + extra;
	if (op == 0xCB) {
		uint16_t addr = 0;
		int use_mem;
		if (zidx) { addr = zaddr_hl(); }
		uint8_t cb = zfetch();
		int r = cb & 7;
		use_mem = zidx || r == 6;
		if (!zidx && r == 6) addr = HL;
		uint8_t v = use_mem ? zrd(addr) : *zreg8(r);
		uint8_t res = zcb_op(cb, v);
		if ((cb >> 6) != 1) {
			if (use_mem) zwr(addr, res);
			if (!use_mem || (zidx && r != 6)) *zreg8(r) = res;
		}
		cyc = use_mem ? ((cb >> 6) == 1 ? 12 : 15) + (zidx ? 8 : 0) : 8;
		return cyc + z_cyc;
	}
	if (op == 0xED) {
		uint8_t e = zfetch();
		switch (e) {
		case 0xB0: case 0xB8: {                      /* LDIR, LDDR */
			uint8_t v = zrd(HL);
			zwr(DE, v);
			int d = e == 0xB0 ? 1 : -1;
			set_hl((uint16_t)(HL + d)); set_de((uint16_t)(DE + d)); set_bc((uint16_t)(BC - 1));
			z.f = (uint8_t)((z.f & (FS | FZ | FC)) | (BC ? FP : 0));
			if (BC) { z.pc -= 2; return 21 + z_cyc; }
			return 16 + z_cyc;
		}
		case 0xA0: case 0xA8: {                      /* LDI, LDD */
			zwr(DE, zrd(HL));
			int d = e == 0xA0 ? 1 : -1;
			set_hl((uint16_t)(HL + d)); set_de((uint16_t)(DE + d)); set_bc((uint16_t)(BC - 1));
			z.f = (uint8_t)((z.f & (FS | FZ | FC)) | (BC ? FP : 0));
			return 16 + z_cyc;
		}
		case 0x44: case 0x4C: case 0x54: case 0x5C: case 0x64: case 0x6C: case 0x74: case 0x7C: {
			uint8_t v = z.a; z.a = 0; alu(2, v); return 8 + z_cyc;
		}
		case 0x46: case 0x66: z.im = 0; return 8;
		case 0x56: case 0x76: z.im = 1; return 8;
		case 0x5E: case 0x7E: z.im = 2; return 8;
		case 0x47: z.i = z.a; return 9;
		case 0x4F: z.r = z.a; return 9;
		case 0x57: z.a = z.i; z.f = (uint8_t)((z.f & FC) | (szp(z.a) & ~FP) | (z.iff2 ? FP : 0)); return 9;
		case 0x5F: z.a = z.r; z.f = (uint8_t)((z.f & FC) | (szp(z.a) & ~FP) | (z.iff2 ? FP : 0)); return 9;
		case 0x45: case 0x4D: z.pc = zpop(); z.iff1 = z.iff2; return 14 + z_cyc;
		default:
			if ((e & 0xCF) == 0x43) {                /* LD (nn),rr */
				uint16_t a = zfetch16(); zwr16(a, zget_rp(e >> 4 & 3)); return 20 + z_cyc;
			}
			if ((e & 0xCF) == 0x4B) {                /* LD rr,(nn) */
				uint16_t a = zfetch16(); zset_rp(e >> 4 & 3, zrd16(a)); return 20 + z_cyc;
			}
			if ((e & 0xC7) == 0x42) {                /* SBC/ADC HL,rr */
				uint16_t hl = HL, v = zget_rp(e >> 4 & 3);
				int c = z.f & FC;
				int32_t r;
				if (e & 8) {
					r = hl + v + c;
					z.f = (uint8_t)(((r >> 8) & (FS | FY | FX)) | ((r & 0xFFFF) ? 0 : FZ) | (((hl ^ v ^ r) >> 8) & FH)
						| (((hl ^ ~v) & (hl ^ r) & 0x8000) ? FP : 0) | (r > 0xFFFF ? FC : 0));
				} else {
					r = hl - v - c;
					z.f = (uint8_t)(((r >> 8) & (FS | FY | FX)) | ((r & 0xFFFF) ? 0 : FZ) | (((hl ^ v ^ r) >> 8) & FH)
						| (((hl ^ v) & (hl ^ r) & 0x8000) ? FP : 0) | FN | (r < 0 ? FC : 0));
				}
				set_hl((uint16_t)r);
				return 15 + z_cyc;
			}
			fail("unimplemented Z80 ED opcode", e);
			return 8;
		}
	}
	if (op >= 0x40 && op < 0x80) {
		if (op == 0x76) { z.halt = 1; z.pc--; return 4; }
		int dst = op >> 3 & 7, src = op & 7;
		if (src == 6) { uint16_t a = zaddr_hl(); int save = zidx; zidx = 0; *zreg8(dst) = zrd(a); zidx = save; }
		else if (dst == 6) { uint16_t a = zaddr_hl(); int save = zidx; zidx = 0; zwr(a, *zreg8(src)); zidx = save; }
		else *zreg8(dst) = *zreg8(src);
		return cyc + (zidx && (src == 6 || dst == 6) ? 8 : 0) + z_cyc;
	}
	if (op >= 0x80 && op < 0xC0) {
		int src = op & 7;
		uint8_t v;
		if (src == 6) { v = zrd(zaddr_hl()); if (zidx) cyc += 8; } else v = *zreg8(src);
		alu(op >> 3 & 7, v);
		return cyc + z_cyc;
	}
	switch (op) {
	case 0x00: break;
	case 0x01: case 0x11: case 0x21: case 0x31: zset_rp(op >> 4, zfetch16()); break;
	case 0x02: zwr(BC, z.a); break;
	case 0x12: zwr(DE, z.a); break;
	case 0x0A: z.a = zrd(BC); break;
	case 0x1A: z.a = zrd(DE); break;
	case 0x22: { uint16_t a = zfetch16(); zwr16(a, zget_rp(2)); break; }
	case 0x2A: { uint16_t a = zfetch16(); zset_rp(2, zrd16(a)); break; }
	case 0x32: zwr(zfetch16(), z.a); break;
	case 0x3A: z.a = zrd(zfetch16()); break;
	case 0x03: case 0x13: case 0x23: case 0x33: zset_rp(op >> 4, (uint16_t)(zget_rp(op >> 4) + 1)); break;
	case 0x0B: case 0x1B: case 0x2B: case 0x3B: zset_rp(op >> 4, (uint16_t)(zget_rp(op >> 4) - 1)); break;
	case 0x09: case 0x19: case 0x29: case 0x39: zset_rp(2, add16(zget_rp(2), zget_rp(op >> 4))); break;
	case 0x04: case 0x0C: case 0x14: case 0x1C: case 0x24: case 0x2C: case 0x3C:
		*zreg8(op >> 3) = inc8(*zreg8(op >> 3)); break;
	case 0x05: case 0x0D: case 0x15: case 0x1D: case 0x25: case 0x2D: case 0x3D:
		*zreg8(op >> 3) = dec8(*zreg8(op >> 3)); break;
	case 0x34: { uint16_t a = zaddr_hl(); zwr(a, inc8(zrd(a))); if (zidx) cyc += 8; break; }
	case 0x35: { uint16_t a = zaddr_hl(); zwr(a, dec8(zrd(a))); if (zidx) cyc += 8; break; }
	case 0x06: case 0x0E: case 0x16: case 0x1E: case 0x26: case 0x2E: case 0x3E:
		*zreg8(op >> 3) = zfetch(); break;
	case 0x36: { uint16_t a = zaddr_hl(); zwr(a, zfetch()); if (zidx) cyc += 4; break; }
	case 0x07: { int c = z.a >> 7; z.a = (uint8_t)(z.a << 1 | c); z.f = (uint8_t)((z.f & (FS | FZ | FP)) | (z.a & (FY | FX)) | c); break; }
	case 0x0F: { int c = z.a & 1; z.a = (uint8_t)(z.a >> 1 | c << 7); z.f = (uint8_t)((z.f & (FS | FZ | FP)) | (z.a & (FY | FX)) | c); break; }
	case 0x17: { int c = z.a >> 7; z.a = (uint8_t)(z.a << 1 | (z.f & FC)); z.f = (uint8_t)((z.f & (FS | FZ | FP)) | (z.a & (FY | FX)) | c); break; }
	case 0x1F: { int c = z.a & 1; z.a = (uint8_t)(z.a >> 1 | (z.f & FC) << 7); z.f = (uint8_t)((z.f & (FS | FZ | FP)) | (z.a & (FY | FX)) | c); break; }
	case 0x08: { uint8_t t = z.a; z.a = z.a2; z.a2 = t; t = z.f; z.f = z.f2; z.f2 = t; break; }
	case 0x10: z.b--; { int8_t d = (int8_t)zfetch(); if (z.b) { z.pc = (uint16_t)(z.pc + d); cyc = 13; } } break;
	case 0x18: { int8_t d = (int8_t)zfetch(); z.pc = (uint16_t)(z.pc + d); break; }
	case 0x20: case 0x28: case 0x30: case 0x38: {
		int8_t d = (int8_t)zfetch();
		if (zcond(op >> 3 & 3)) { z.pc = (uint16_t)(z.pc + d); cyc = 12; }
		break;
	}
	case 0x27: {                                     /* DAA */
		uint8_t a = z.a, corr = 0;
		int c = z.f & FC;
		if ((z.f & FH) || (a & 15) > 9) corr |= 6;
		if (c || a > 0x99) { corr |= 0x60; c = 1; }
		if (z.f & FN) { z.f = (uint8_t)((z.f & FN) | ((a ^ (a - corr)) & FH)); z.a = (uint8_t)(a - corr); }
		else { z.f = (uint8_t)((a ^ (a + corr)) & FH); z.a = (uint8_t)(a + corr); }
		z.f = (uint8_t)(z.f | szp(z.a) | (c ? FC : 0));
		break;
	}
	case 0x2F: z.a = (uint8_t)~z.a; z.f = (uint8_t)((z.f & (FS | FZ | FP | FC)) | FH | FN | (z.a & (FY | FX))); break;
	case 0x37: z.f = (uint8_t)((z.f & (FS | FZ | FP)) | FC | (z.a & (FY | FX))); break;
	case 0x3F: z.f = (uint8_t)(((z.f & (FS | FZ | FP | FC)) | ((z.f & FC) ? FH : 0) | (z.a & (FY | FX))) ^ FC); break;
	case 0xC9: z.pc = zpop(); break;
	case 0xC0: case 0xC8: case 0xD0: case 0xD8: case 0xE0: case 0xE8: case 0xF0: case 0xF8:
		if (zcond(op >> 3 & 7)) { z.pc = zpop(); cyc = 11; }
		break;
	case 0xC1: case 0xD1: case 0xE1: zset_rp(op >> 4 & 3, zpop()); break;
	case 0xF1: { uint16_t v = zpop(); z.a = (uint8_t)(v >> 8); z.f = (uint8_t)v; break; }
	case 0xC5: case 0xD5: case 0xE5: zpush(zget_rp(op >> 4 & 3)); break;
	case 0xF5: zpush((uint16_t)(z.a << 8 | z.f)); break;
	case 0xC3: z.pc = zfetch16(); break;
	case 0xC2: case 0xCA: case 0xD2: case 0xDA: case 0xE2: case 0xEA: case 0xF2: case 0xFA: {
		uint16_t a = zfetch16();
		if (zcond(op >> 3 & 7)) z.pc = a;
		break;
	}
	case 0xCD: { uint16_t a = zfetch16(); zpush(z.pc); z.pc = a; break; }
	case 0xC4: case 0xCC: case 0xD4: case 0xDC: case 0xE4: case 0xEC: case 0xF4: case 0xFC: {
		uint16_t a = zfetch16();
		if (zcond(op >> 3 & 7)) { zpush(z.pc); z.pc = a; cyc = 17; }
		break;
	}
	case 0xC7: case 0xCF: case 0xD7: case 0xDF: case 0xE7: case 0xEF: case 0xF7: case 0xFF:
		zpush(z.pc); z.pc = op & 0x38; break;
	case 0xC6: case 0xCE: case 0xD6: case 0xDE: case 0xE6: case 0xEE: case 0xF6: case 0xFE:
		alu(op >> 3 & 7, zfetch()); break;
	case 0xD3: zfetch(); break;                      /* OUT (n),A: no I/O devices */
	case 0xDB: zfetch(); z.a = 0xFF; break;
	case 0xD9: {
		uint8_t t;
		t = z.b; z.b = z.b2; z.b2 = t; t = z.c; z.c = z.c2; z.c2 = t;
		t = z.d; z.d = z.d2; z.d2 = t; t = z.e; z.e = z.e2; z.e2 = t;
		t = z.h; z.h = z.h2; z.h2 = t; t = z.l; z.l = z.l2; z.l2 = t;
		break;
	}
	case 0xE3: { uint16_t v = zrd16(z.sp); zwr16(z.sp, zget_rp(2)); zset_rp(2, v); break; }
	case 0xE9: z.pc = zget_rp(2); break;
	case 0xEB: { uint8_t t = z.d; z.d = z.h; z.h = t; t = z.e; z.e = z.l; z.l = t; break; }
	case 0xF3: z.iff1 = z.iff2 = 0; break;
	case 0xFB: z.iff1 = z.iff2 = 1; break;
	case 0xF9: z.sp = zget_rp(2); break;
	default: fail("unimplemented Z80 opcode", op); break;
	}
	return cyc + z_cyc;
}

static void z_reset(void) {
	memset(&z, 0, sizeof z);
	z.sp = 0xFFFF;
	z.a = z.f = 0xFF;
}

/* runs the Z80 (when it holds its bus) and the chips until master clock `t` */
static void z_run_until(int64_t t) {
	while (now < t) {
		if (z_reset_held || z_busreq || z.halt) { now = t; break; }
		in_z80 = 1;
		now += (int64_t)z_step() * Z80_MCLK;
		in_z80 = 0;
	}
	sync_chips();
}

/* ================================================================= 68000 (runs the sound driver) */

static uint32_t D[8], A[8], PC;
static int fX, fN, fZ, fV, fC;
static uint32_t cur_op_pc;

static uint8_t m68_rd8(uint32_t a) {
	a &= 0xFFFFFF;
	if (a < rom_size) return rom[a];
	if (a >= 0xFF0000) return ram[a & 0xFFFF];
	if (a >= 0xA00000 && a < 0xA10000) {
		uint32_t z = a & 0xFFFF;
		if (z < 0x4000) return zram[z & 0x1FFF];
		if (z < 0x6000) return 0;                /* YM2612 status: never busy */
		return 0xFF;
	}
	if (a == 0xA11100 || a == 0xA11101) return 0;  /* bus granted */
	if (a >= 0xA11200 && a < 0xA11202) return 0;
	if (a < 0x400000) return 0xFF;
	fail("68000 read from an unmapped address", a);
	return 0;
}

static void m68_wr8(uint32_t a, uint8_t v) {
	a &= 0xFFFFFF;
	if (a >= 0xFF0000) { ram[a & 0xFFFF] = v; return; }
	if (a >= 0xA00000 && a < 0xA10000) {
		uint32_t z = a & 0xFFFF;
		if (z < 0x4000) { zram[z & 0x1FFF] = v; hash_write(0x3000000u | (z & 0x1FFF) << 8 | v); if (write_log) fprintf(write_log, "%ld z80ram %04X %02X\n", driver_ticks, z & 0x1FFF, v); return; }
		if (z < 0x6000) { ym_port(z & 3, v); return; }
		fail("68000 write to Z80 space", a);
		return;
	}
	if (a == 0xA11100) {
		int req = v & 1;
		if (z_busreq && !req) { z_busreq = 0; z_run_until(now + RELEASE_Z80 * Z80_MCLK); }
		z_busreq = req;
		return;
	}
	if (a == 0xA11101 || a == 0xA11201) return;
	if (a == 0xA11200) {
		int run = v & 1;
		if (z_reset_held && run) z_reset();
		z_reset_held = !run;
		return;
	}
	if (a == 0xC00011 || a == 0xC00013 || a == 0xC00015 || a == 0xC00017) { psg_port(v); return; }
	fail("68000 write to an unmapped address", a);
}

static uint16_t m68_rd16(uint32_t a) { return (uint16_t)(m68_rd8(a) << 8 | m68_rd8(a + 1)); }
static uint32_t m68_rd32(uint32_t a) { return (uint32_t)m68_rd16(a) << 16 | m68_rd16(a + 2); }
static void m68_wr16(uint32_t a, uint16_t v) { m68_wr8(a, (uint8_t)(v >> 8)); m68_wr8(a + 1, (uint8_t)v); }
static void m68_wr32(uint32_t a, uint32_t v) { m68_wr16(a, (uint16_t)(v >> 16)); m68_wr16(a + 2, (uint16_t)v); }

static uint16_t fetch16(void) { uint16_t v = m68_rd16(PC); PC += 2; return v; }
static uint32_t fetch32(void) { uint32_t v = m68_rd32(PC); PC += 4; return v; }

static uint32_t szmask(int sz) { return sz == 1 ? 0xFF : sz == 2 ? 0xFFFF : 0xFFFFFFFF; }
static uint32_t szmsb(int sz) { return sz == 1 ? 0x80 : sz == 2 ? 0x8000 : 0x80000000; }
static uint32_t sext(uint32_t v, int sz) { return sz == 1 ? (uint32_t)(int8_t)v : sz == 2 ? (uint32_t)(int16_t)v : v; }

enum { EA_D, EA_A, EA_MEM, EA_IMM };
typedef struct { int kind; uint32_t v; } EA;

static uint32_t ea_index(uint32_t base) {
	uint16_t w = fetch16();
	uint32_t x = (w & 0x8000) ? A[w >> 12 & 7] : D[w >> 12 & 7];
	if (!(w & 0x800)) x = (uint32_t)(int16_t)x;
	return base + (uint32_t)(int8_t)w + x;
}

static EA ea_get(int mode, int reg, int sz) {
	EA e = {EA_MEM, 0};
	switch (mode) {
	case 0: e.kind = EA_D; e.v = (uint32_t)reg; break;
	case 1: e.kind = EA_A; e.v = (uint32_t)reg; break;
	case 2: e.v = A[reg]; break;
	case 3: e.v = A[reg]; A[reg] += (reg == 7 && sz == 1) ? 2 : (uint32_t)sz; break;
	case 4: A[reg] -= (reg == 7 && sz == 1) ? 2 : (uint32_t)sz; e.v = A[reg]; break;
	case 5: e.v = A[reg] + (uint32_t)(int16_t)fetch16(); break;
	case 6: e.v = ea_index(A[reg]); break;
	case 7:
		switch (reg) {
		case 0: e.v = (uint32_t)(int16_t)fetch16(); break;
		case 1: e.v = fetch32(); break;
		case 2: { uint32_t base = PC; e.v = base + (uint32_t)(int16_t)fetch16(); break; }
		case 3: { uint32_t base = PC; e.v = ea_index(base); break; }
		case 4:
			e.kind = EA_IMM;
			e.v = sz == 4 ? fetch32() : sz == 2 ? fetch16() : (fetch16() & 0xFF);
			break;
		default: fail("bad addressing mode", cur_op_pc);
		}
		break;
	}
	return e;
}

static uint32_t ea_read(EA e, int sz) {
	switch (e.kind) {
	case EA_D: return D[e.v] & szmask(sz);
	case EA_A: return A[e.v] & szmask(sz);
	case EA_IMM: return e.v & szmask(sz);
	}
	return sz == 1 ? m68_rd8(e.v) : sz == 2 ? m68_rd16(e.v) : m68_rd32(e.v);
}

static void ea_write(EA e, int sz, uint32_t v) {
	switch (e.kind) {
	case EA_D: D[e.v] = (D[e.v] & ~szmask(sz)) | (v & szmask(sz)); return;
	case EA_A: A[e.v] = sext(v, sz); return;
	case EA_IMM: fail("write to an immediate", cur_op_pc); return;
	}
	if (sz == 1) m68_wr8(e.v, (uint8_t)v); else if (sz == 2) m68_wr16(e.v, (uint16_t)v); else m68_wr32(e.v, v);
}

static void flags_nz(uint32_t v, int sz) { fN = (v & szmsb(sz)) != 0; fZ = (v & szmask(sz)) == 0; }
static void flags_logic(uint32_t v, int sz) { flags_nz(v, sz); fV = fC = 0; }

static uint32_t do_add(uint32_t d, uint32_t s, int sz, int x) {
	uint32_t m = szmask(sz), msb = szmsb(sz);
	uint64_t r = (uint64_t)(d & m) + (s & m) + (uint64_t)x;
	uint32_t res = (uint32_t)r & m;
	fC = fX = (r >> (sz * 8)) & 1;
	fV = ((~(d ^ s) & (d ^ res)) & msb) != 0;
	fN = (res & msb) != 0;
	return res;
}
static uint32_t do_sub(uint32_t d, uint32_t s, int sz, int x, int setx) {
	uint32_t m = szmask(sz), msb = szmsb(sz);
	uint64_t r = (uint64_t)(d & m) - (s & m) - (uint64_t)x;
	uint32_t res = (uint32_t)r & m;
	fC = (r >> (sz * 8)) & 1;
	if (setx) fX = fC;
	fV = (((d ^ s) & (d ^ res)) & msb) != 0;
	fN = (res & msb) != 0;
	return res;
}

static int cond(int cc) {
	switch (cc) {
	case 0: return 1; case 1: return 0;
	case 2: return !fC && !fZ; case 3: return fC || fZ;
	case 4: return !fC; case 5: return fC;
	case 6: return !fZ; case 7: return fZ;
	case 8: return !fV; case 9: return fV;
	case 10: return !fN; case 11: return fN;
	case 12: return fN == fV; case 13: return fN != fV;
	case 14: return !fZ && fN == fV; default: return fZ || fN != fV;
	}
}

static uint16_t get_ccr(void) { return (uint16_t)(fX << 4 | fN << 3 | fZ << 2 | fV << 1 | fC); }
static void set_ccr(uint16_t v) { fX = v >> 4 & 1; fN = v >> 3 & 1; fZ = v >> 2 & 1; fV = v >> 1 & 1; fC = v & 1; }

static void push32(uint32_t v) { A[7] -= 4; m68_wr32(A[7], v); }
static uint32_t pop32(void) { uint32_t v = m68_rd32(A[7]); A[7] += 4; return v; }

static void op_shift(uint16_t op) {
	int sz, count, type, left = op >> 8 & 1;
	EA e;
	uint32_t v;
	if ((op & 0xC0) == 0xC0) {                       /* memory, by one */
		sz = 2; count = 1; type = op >> 9 & 3;
		e = ea_get(op >> 3 & 7, op & 7, 2);
	} else {
		sz = 1 << (op >> 6 & 3);
		type = op >> 3 & 3;
		count = (op & 0x20) ? (int)(D[op >> 9 & 7] & 63) : ((op >> 9 & 7) ? (op >> 9 & 7) : 8);
		e.kind = EA_D; e.v = op & 7;
	}
	v = ea_read(e, sz);
	uint32_t m = szmask(sz), msb = szmsb(sz);
	fV = 0;
	if (count == 0) {
		fC = type == 2 ? fX : 0;
		flags_nz(v, sz);
		return;
	}
	for (int i = 0; i < count; i++) {
		int out;
		if (left) {
			out = (v & msb) != 0;
			uint32_t nv;
			switch (type) {
			case 0: nv = (v << 1) & m; if ((nv & msb) != (v & msb)) fV = 1; break;
			case 1: nv = (v << 1) & m; break;
			case 2: nv = ((v << 1) | (uint32_t)fX) & m; break;
			default: nv = ((v << 1) | (uint32_t)out) & m; break;
			}
			v = nv;
		} else {
			out = v & 1;
			switch (type) {
			case 0: v = (v >> 1) | (v & msb); break;
			case 1: v = v >> 1; break;
			case 2: v = (v >> 1) | (fX ? msb : 0); break;
			default: v = (v >> 1) | (out ? msb : 0); break;
			}
		}
		fC = out;
		if (type != 3) fX = out;
	}
	flags_nz(v, sz);
	ea_write(e, sz, v);
}

static void op_movem(uint16_t op) {
	uint16_t mask = fetch16();
	int sz = (op & 0x40) ? 4 : 2, mode = op >> 3 & 7, reg = op & 7;
	if (!(op & 0x400)) {                             /* registers to memory */
		if (mode == 4) {
			uint32_t a = A[reg];
			for (int i = 15; i >= 0; i--) {
				if (!(mask >> (15 - i) & 1)) continue;
				a -= (uint32_t)sz;
				uint32_t v = i < 8 ? D[i] : A[i - 8];
				if (sz == 4) m68_wr32(a, v); else m68_wr16(a, (uint16_t)v);
			}
			A[reg] = a;
		} else {
			EA e = ea_get(mode, reg, sz);
			uint32_t a = e.v;
			for (int i = 0; i < 16; i++) {
				if (!(mask >> i & 1)) continue;
				uint32_t v = i < 8 ? D[i] : A[i - 8];
				if (sz == 4) m68_wr32(a, v); else m68_wr16(a, (uint16_t)v);
				a += (uint32_t)sz;
			}
		}
	} else {                                         /* memory to registers */
		uint32_t a;
		if (mode == 3) a = A[reg];
		else { EA e = ea_get(mode, reg, sz); a = e.v; }
		for (int i = 0; i < 16; i++) {
			if (!(mask >> i & 1)) continue;
			uint32_t v = sz == 4 ? m68_rd32(a) : (uint32_t)(int16_t)m68_rd16(a);
			if (i < 8) D[i] = v; else A[i - 8] = v;
			a += (uint32_t)sz;
		}
		if (mode == 3) A[reg] = a;
	}
}

static void m68_step(void) {
	cur_op_pc = PC;
	uint16_t op = fetch16();
	int mode = op >> 3 & 7, reg = op & 7;
	switch (op >> 12) {
	case 0x0: {
		if ((op & 0x0100) || (op & 0x0F00) == 0x0800) {   /* bit operations */
			if ((op & 0x0138) == 0x0108) { fail("MOVEP", cur_op_pc); return; }
			uint32_t bit = (op & 0x0100) ? D[op >> 9 & 7] : (fetch16() & 0xFF);
			int sz = mode == 0 ? 4 : 1;
			EA e = ea_get(mode, reg, sz);
			bit &= (uint32_t)(sz * 8 - 1);
			uint32_t v = ea_read(e, sz);
			fZ = !(v >> bit & 1);
			switch (op >> 6 & 3) {
			case 0: return;
			case 1: v ^= 1u << bit; break;
			case 2: v &= ~(1u << bit); break;
			case 3: v |= 1u << bit; break;
			}
			ea_write(e, sz, v);
			return;
		}
		int kind = op >> 9 & 7, szc = op >> 6 & 3;
		if ((op & 0xFF) == 0x3C || (op & 0xFF) == 0x7C) {    /* to CCR / SR */
			uint16_t imm = fetch16();
			uint16_t ccr = get_ccr();
			if (kind == 0) ccr |= imm; else if (kind == 1) ccr &= imm; else if (kind == 5) ccr ^= imm;
			set_ccr(ccr & 0x1F);
			return;
		}
		int sz = 1 << szc;
		uint32_t imm = szc == 2 ? fetch32() : szc == 1 ? fetch16() : (fetch16() & 0xFF);
		EA e = ea_get(mode, reg, sz);
		uint32_t d = ea_read(e, sz), r;
		switch (kind) {
		case 0: r = d | imm; flags_logic(r, sz); ea_write(e, sz, r); break;
		case 1: r = d & imm; flags_logic(r, sz); ea_write(e, sz, r); break;
		case 2: r = do_sub(d, imm, sz, 0, 1); fZ = r == 0; ea_write(e, sz, r); break;
		case 3: r = do_add(d, imm, sz, 0); fZ = r == 0; ea_write(e, sz, r); break;
		case 5: r = d ^ imm; flags_logic(r, sz); ea_write(e, sz, r); break;
		case 6: r = do_sub(d, imm, sz, 0, 0); fZ = r == 0; break;
		default: fail("unimplemented 68000 opcode", cur_op_pc);
		}
		return;
	}
	case 0x1: case 0x2: case 0x3: {
		int sz = (op >> 12) == 1 ? 1 : (op >> 12) == 3 ? 2 : 4;
		EA s = ea_get(mode, reg, sz);
		uint32_t v = ea_read(s, sz);
		int dmode = op >> 6 & 7, dreg = op >> 9 & 7;
		if (dmode == 1) { A[dreg] = sext(v, sz); return; }
		EA d = ea_get(dmode, dreg, sz);
		flags_logic(v, sz);
		ea_write(d, sz, v);
		return;
	}
	case 0x4: {
		if (op == 0x4E71) return;                        /* NOP */
		if (op == 0x4E75) { PC = pop32(); return; }      /* RTS */
		if (op == 0x4E77) { set_ccr(m68_rd16(A[7]) & 0x1F); A[7] += 2; PC = pop32(); return; }
		if ((op & 0xFFC0) == 0x4E80) { EA e = ea_get(mode, reg, 4); push32(PC); PC = e.v; return; }
		if ((op & 0xFFC0) == 0x4EC0) { EA e = ea_get(mode, reg, 4); PC = e.v; return; }
		if ((op & 0xF1C0) == 0x41C0) { EA e = ea_get(mode, reg, 4); A[op >> 9 & 7] = e.v; return; }
		if ((op & 0xFFF8) == 0x4E50) { push32(A[reg]); A[reg] = A[7]; A[7] += (uint32_t)(int16_t)fetch16(); return; }
		if ((op & 0xFFF8) == 0x4E58) { A[7] = A[reg]; A[reg] = pop32(); return; }
		if ((op & 0xFFC0) == 0x4840) {
			if (mode == 0) { D[reg] = D[reg] >> 16 | D[reg] << 16; flags_logic(D[reg], 4); }
			else { EA e = ea_get(mode, reg, 4); push32(e.v); }
			return;
		}
		if ((op & 0xFFB8) == 0x4880) {      /* EXT */
			if (op & 0x40) D[reg] = (uint32_t)(int16_t)D[reg];
			else D[reg] = (D[reg] & 0xFFFF0000) | ((uint32_t)(int8_t)D[reg] & 0xFFFF);
			flags_logic(D[reg], (op & 0x40) ? 4 : 2);
			return;
		}
		if ((op & 0xFB80) == 0x4880) { op_movem(op); return; }
		int szc = op >> 6 & 3, sz = 1 << szc;
		if (szc != 3) {
			switch (op & 0xFF00) {
			case 0x4200: { EA e = ea_get(mode, reg, sz); ea_write(e, sz, 0); fN = fV = fC = 0; fZ = 1; return; }
			case 0x4400: { EA e = ea_get(mode, reg, sz); uint32_t r = do_sub(0, ea_read(e, sz), sz, 0, 1); fZ = r == 0; ea_write(e, sz, r); return; }
			case 0x4000: { EA e = ea_get(mode, reg, sz); int z0 = fZ; uint32_t r = do_sub(0, ea_read(e, sz), sz, fX, 1); fZ = r ? 0 : z0; ea_write(e, sz, r); return; }
			case 0x4600: { EA e = ea_get(mode, reg, sz); uint32_t r = ~ea_read(e, sz) & szmask(sz); flags_logic(r, sz); ea_write(e, sz, r); return; }
			case 0x4A00: { EA e = ea_get(mode, reg, sz); flags_logic(ea_read(e, sz), sz); return; }
			}
		} else {
			if ((op & 0xFFC0) == 0x44C0) { EA e = ea_get(mode, reg, 2); set_ccr(ea_read(e, 2) & 0x1F); return; }
			if ((op & 0xFFC0) == 0x46C0) { EA e = ea_get(mode, reg, 2); set_ccr(ea_read(e, 2) & 0x1F); return; }
			if ((op & 0xFFC0) == 0x40C0) { EA e = ea_get(mode, reg, 2); ea_write(e, 2, 0x2700 | get_ccr()); return; }
			if ((op & 0xFFC0) == 0x4AC0) { EA e = ea_get(mode, reg, 1); uint32_t v = ea_read(e, 1); flags_logic(v, 1); ea_write(e, 1, v | 0x80); return; }
		}
		fail("unimplemented 68000 opcode", cur_op_pc);
		return;
	}
	case 0x5: {
		int szc = op >> 6 & 3;
		if (szc == 3) {
			int cc = op >> 8 & 15;
			if (mode == 1) {                             /* DBcc */
				uint32_t base = PC;
				int16_t disp = (int16_t)fetch16();
				if (!cond(cc)) {
					uint16_t c = (uint16_t)(D[reg] - 1);
					D[reg] = (D[reg] & 0xFFFF0000) | c;
					if (c != 0xFFFF) PC = base + (uint32_t)disp;
				}
			} else {                                     /* Scc */
				EA e = ea_get(mode, reg, 1);
				ea_write(e, 1, cond(cc) ? 0xFF : 0);
			}
			return;
		}
		int sz = 1 << szc;
		uint32_t q = (op >> 9 & 7) ? (op >> 9 & 7) : 8;
		if (mode == 1) { A[reg] += (op & 0x100) ? (uint32_t)-(int32_t)q : q; return; }
		EA e = ea_get(mode, reg, sz);
		uint32_t d = ea_read(e, sz), r;
		if (op & 0x100) r = do_sub(d, q, sz, 0, 1); else r = do_add(d, q, sz, 0);
		fZ = r == 0;
		ea_write(e, sz, r);
		return;
	}
	case 0x6: {
		int cc = op >> 8 & 15;
		uint32_t base = PC;
		int32_t disp = (int8_t)(op & 0xFF);
		if (disp == 0) disp = (int16_t)fetch16();
		if (cc == 1) { push32(PC); PC = base + (uint32_t)disp; return; }
		if (cond(cc)) PC = base + (uint32_t)disp;
		return;
	}
	case 0x7:
		D[op >> 9 & 7] = (uint32_t)(int8_t)(op & 0xFF);
		flags_logic(D[op >> 9 & 7], 4);
		return;
	case 0x8: case 0xC: {
		int dn = op >> 9 & 7, opm = op >> 6 & 7;
		if (opm == 3 || opm == 7) {
			EA e = ea_get(mode, reg, 2);
			uint32_t s = ea_read(e, 2);
			if ((op >> 12) == 0xC) {                     /* MULU / MULS */
				D[dn] = opm == 3 ? (D[dn] & 0xFFFF) * s : (uint32_t)((int32_t)(int16_t)D[dn] * (int32_t)(int16_t)s);
				flags_logic(D[dn], 4);
			} else {                                     /* DIVU / DIVS */
				if (s == 0) { fail("division by zero", cur_op_pc); return; }
				if (opm == 3) {
					uint32_t q = D[dn] / s, r = D[dn] % s;
					fC = 0;
					if (q > 0xFFFF) { fV = 1; return; }
					D[dn] = r << 16 | q;
					fV = 0; fN = (q & 0x8000) != 0; fZ = q == 0;
				} else {
					int32_t dv = (int32_t)D[dn], sv = (int16_t)s, q = dv / sv, r = dv % sv;
					fC = 0;
					if (q > 32767 || q < -32768) { fV = 1; return; }
					D[dn] = (uint32_t)(uint16_t)r << 16 | (uint16_t)q;
					fV = 0; fN = q < 0; fZ = q == 0;
				}
			}
			return;
		}
		if ((op >> 12) == 0xC && (op & 0x130) == 0x100 && opm >= 5) {   /* EXG */
			int rx = op >> 9 & 7, ry = op & 7;
			uint32_t t;
			switch (op & 0xF8) {
			case 0x40: t = D[rx]; D[rx] = D[ry]; D[ry] = t; return;
			case 0x48: t = A[rx]; A[rx] = A[ry]; A[ry] = t; return;
			case 0x88: t = D[rx]; D[rx] = A[ry]; A[ry] = t; return;
			}
		}
		if ((op & 0x1F0) == 0x100) { fail("ABCD/SBCD", cur_op_pc); return; }
		int sz = 1 << (opm & 3);
		EA e = ea_get(mode, reg, sz);
		uint32_t v = ea_read(e, sz), r = (op >> 12) == 8 ? (v | D[dn]) : (v & D[dn]);
		r &= szmask(sz);
		flags_logic(r, sz);
		if (opm < 4) D[dn] = (D[dn] & ~szmask(sz)) | r; else ea_write(e, sz, r);
		return;
	}
	case 0x9: case 0xD: {
		int dn = op >> 9 & 7, opm = op >> 6 & 7, sub = (op >> 12) == 9;
		if (opm == 3 || opm == 7) {                      /* ADDA / SUBA */
			int sz = opm == 3 ? 2 : 4;
			EA e = ea_get(mode, reg, sz);
			uint32_t s = sext(ea_read(e, sz), sz);
			A[dn] = sub ? A[dn] - s : A[dn] + s;
			return;
		}
		int sz = 1 << (opm & 3);
		if (opm >= 4 && mode <= 1) {                     /* ADDX / SUBX */
			uint32_t s, d;
			if (mode == 0) { s = D[reg]; d = D[dn]; }
			else { fail("ADDX/SUBX memory", cur_op_pc); return; }
			int z0 = fZ;
			uint32_t r = sub ? do_sub(d, s, sz, fX, 1) : do_add(d, s, sz, fX);
			fZ = r ? 0 : z0;
			D[dn] = (D[dn] & ~szmask(sz)) | r;
			return;
		}
		EA e = ea_get(mode, reg, sz);
		uint32_t v = ea_read(e, sz), r;
		if (opm < 4) {
			r = sub ? do_sub(D[dn], v, sz, 0, 1) : do_add(D[dn], v, sz, 0);
			fZ = r == 0;
			D[dn] = (D[dn] & ~szmask(sz)) | r;
		} else {
			r = sub ? do_sub(v, D[dn], sz, 0, 1) : do_add(v, D[dn], sz, 0);
			fZ = r == 0;
			ea_write(e, sz, r);
		}
		return;
	}
	case 0xB: {
		int dn = op >> 9 & 7, opm = op >> 6 & 7;
		if (opm == 3 || opm == 7) {                      /* CMPA */
			int sz = opm == 3 ? 2 : 4;
			EA e = ea_get(mode, reg, sz);
			uint32_t r = do_sub(A[dn], sext(ea_read(e, sz), sz), 4, 0, 0);
			fZ = r == 0;
			return;
		}
		int sz = 1 << (opm & 3);
		if (opm >= 4 && mode == 1) {                     /* CMPM */
			EA s = ea_get(3, reg, sz);
			uint32_t sv = ea_read(s, sz);
			EA d = ea_get(3, dn, sz);
			uint32_t r = do_sub(ea_read(d, sz), sv, sz, 0, 0);
			fZ = r == 0;
			return;
		}
		EA e = ea_get(mode, reg, sz);
		uint32_t v = ea_read(e, sz);
		if (opm < 4) { uint32_t r = do_sub(D[dn], v, sz, 0, 0); fZ = r == 0; }
		else { uint32_t r = (v ^ D[dn]) & szmask(sz); flags_logic(r, sz); ea_write(e, sz, r); }
		return;
	}
	case 0xE:
		op_shift(op);
		return;
	}
	fail("unimplemented 68000 opcode", cur_op_pc);
}

#define RETURN_MAGIC 0x00FFFFF0u

/* calls the driver once, as the game's vertical blank handler does */
static void call_driver(void) {
	A[7] = 0xFFFF00;
	push32(RETURN_MAGIC);
	PC = DRIVER_ENTRY;
	long steps = 0;
	while (PC != RETURN_MAGIC) {
		m68_step();
		if (++steps > 2000000) { fail("driver did not return", PC); break; }
		if (errors > 50) break;
	}
}

/* ================================================================= rendering */

static int64_t frame_end;

static void run_frame(void) {
	driver_ticks++;
	frame_hash = 1469598103934665603ull;
	call_driver();
	frame_end += FRAME_MCLK;
	z_run_until(frame_end);
}

static int tracks_active(void) {
	for (int k = 0; k < 10; k++) if (ram[DRIVER_RAM + 0x40 + 0x30 * k] & 0x80) return 1;
	for (int k = 0; k < 6; k++) if (ram[DRIVER_RAM + 0x220 + 0x30 * k] & 0x80) return 1;
	if (ram[DRIVER_RAM + 0x340] & 0x80) return 1;
	if (ram[DRIVER_RAM + 0x370] & 0x80) return 1;
	return 0;
}

/* The driver state after a frame. Two equal states play the same from then
 * on, so the first repeat is the loop. A song whose loop is not a multiple
 * of its tempo divider never repeats exactly (the divider's phase and the
 * vibrato counters drift), so a second, loose key leaves those out. */
static int loose_mask[DRIVER_RAM_LEN];

static void make_loose_mask(void) {
	loose_mask[0x01] = 1;                            /* tempo divider countdown */
	for (int base = 0x40; base + 0x30 <= DRIVER_RAM_LEN; base += 0x30) {
		static const int offs[] = {0x03, 0x0C, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x26};
		for (size_t i = 0; i < sizeof offs / sizeof *offs; i++) loose_mask[base + offs[i]] = 1;
	}
}

static uint64_t hash_state(const uint8_t *p, int loose) {
	uint64_t h = 1469598103934665603ull;
	for (int i = 0; i < DRIVER_RAM_LEN; i++) {
		h ^= (loose && loose_mask[i]) ? 0 : p[i];
		h *= 1099511628211ull;
	}
	return h;
}

static int same_state(const uint8_t *a, const uint8_t *b, int loose) {
	for (int i = 0; i < DRIVER_RAM_LEN; i++)
		if (a[i] != b[i] && !(loose && loose_mask[i])) return 0;
	return 1;
}

static void put16(FILE *f, unsigned v) { fputc(v & 255, f); fputc(v >> 8 & 255, f); }
static void put32(FILE *f, unsigned v) { put16(f, v & 0xFFFF); put16(f, v >> 16); }

static double sinc_kernel(double x, double half) {
	if (fabs(x) >= half) return 0;
	double w = 0.42 + 0.5 * cos(M_PI * x / half) + 0.08 * cos(2 * M_PI * x / half);   /* Blackman */
	return x == 0 ? w : w * sin(M_PI * x) / (M_PI * x);
}

int main(int argc, char **argv) {
	if (argc < 5) {
		fprintf(stderr, "usage: psiv_sound ROM music|sfx|spcsfx ID OUT.wav [--rate HZ] [--mono] [--max-seconds S] [--tail-seconds S]\n"
			"       [--loop-tail S] [--gain G] [--lowpass HZ] [--no-ladder] [--no-psg] [--no-fm] [--dump-states FILE] [--juke FRAMES --write-log FILE]\n");
		return 2;
	}
	const char *rom_path = argv[1], *kind = argv[2], *out_path = argv[4];
	int id = (int)strtol(argv[3], NULL, 0);
	int out_rate = 44100, mono = 0;
	FILE *dump = NULL;
	int juke = 0;
	double max_seconds = 600, tail_seconds = 3, lowpass = 0, loop_tail = 0;
	/* psivrecomp's mix: the YM2612's 9-bit channel sum x21 plus the PSG, then
	 * x2.25 there; x1.8 here keeps the loudest song (Behind the Circuit) under
	 * full scale after resampling */
	double gain = 21.0 * 1.8 / 32768.0;
	for (int i = 5; i < argc; i++) {
		if (!strcmp(argv[i], "--rate") && i + 1 < argc) out_rate = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--mono")) mono = 1;
		else if (!strcmp(argv[i], "--write-log") && i + 1 < argc) write_log = fopen(argv[++i], "w");
		else if (!strcmp(argv[i], "--juke") && i + 1 < argc) juke = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--dump-states") && i + 1 < argc) dump = fopen(argv[++i], "wb");
		else if (!strcmp(argv[i], "--max-seconds") && i + 1 < argc) max_seconds = atof(argv[++i]);
		else if (!strcmp(argv[i], "--tail-seconds") && i + 1 < argc) tail_seconds = atof(argv[++i]);
		else if (!strcmp(argv[i], "--no-ladder")) ladder = 0;
		else if (!strcmp(argv[i], "--no-psg")) psg_on = 0;
		else if (!strcmp(argv[i], "--no-fm")) fm_on = 0;
		else if (!strcmp(argv[i], "--gain") && i + 1 < argc) gain *= atof(argv[++i]);
		else if (!strcmp(argv[i], "--lowpass") && i + 1 < argc) lowpass = atof(argv[++i]);
		else if (!strcmp(argv[i], "--loop-tail") && i + 1 < argc) loop_tail = atof(argv[++i]);
		else { fprintf(stderr, "psiv_sound: unknown option %s\n", argv[i]); return 2; }
	}
	if (!strcmp(kind, "music")) { if (id < 0x81 || id > 0xB4) { fprintf(stderr, "music ids are $81-$B4\n"); return 2; } }
	else if (!strcmp(kind, "sfx")) { if (id < 0xB5 || id > 0xF7) { fprintf(stderr, "sfx ids are $B5-$F7\n"); return 2; } }
	else if (!strcmp(kind, "spcsfx")) { if (id < 0xF8 || id > 0xFA) { fprintf(stderr, "special sfx ids are $F8-$FA\n"); return 2; } }
	else { fprintf(stderr, "kind is music, sfx or spcsfx\n"); return 2; }

	FILE *f = fopen(rom_path, "rb");
	if (!f) { perror(rom_path); return 1; }
	fseek(f, 0, SEEK_END);
	rom_size = (uint32_t)ftell(f);
	fseek(f, 0, SEEK_SET);
	rom = malloc(rom_size);
	if (fread(rom, 1, rom_size, f) != rom_size) { perror(rom_path); return 1; }
	fclose(f);

	ym_tables();
	ym_reset();
	psg_reset();

	/* the first call initializes the driver (it loads and starts the Z80
	 * driver); then half a second of silence settles the output filter */
	for (int i = 0; i < 30; i++) run_frame();
	if (juke) {
		/* tools/bizhawk/jukebox.lua's sequence in psivrecomp: stop all, the
		 * ID two frames later, then N frames; prints only the write log */
		driver_ticks = 0;
		ram[DRIVER_RAM + 0x0A] = 0xFE;
		run_frame(); run_frame();
		ram[DRIVER_RAM + 0x0A] = (uint8_t)id;
		for (int i = 0; i < juke; i++) run_frame();
		if (write_log) fclose(write_log);
		return errors ? 3 : 0;
	}
	size_t start = out_n / 2;

	int max_frames = (int)(max_seconds * 59.922751);
	uint8_t *states = malloc((size_t)(max_frames + 1) * DRIVER_RAM_LEN);
	uint64_t *hashes = malloc((size_t)(max_frames + 1) * sizeof *hashes);
	uint64_t *writes = malloc((size_t)(max_frames + 1) * sizeof *writes);
	uint64_t *loose_hashes = malloc((size_t)(max_frames + 1) * sizeof *loose_hashes);
	size_t *frame_sample = malloc((size_t)(max_frames + 602) * sizeof *frame_sample);
	int loop_from = -1, loop_to = -1, ended = 0, frames = 0, exact = 0, search_until = max_frames;
	make_loose_mask();

	ram[DRIVER_RAM + 0x0A] = (uint8_t)id;
	for (int fr = 0; fr < max_frames && fr < search_until; fr++) {
		frame_sample[fr] = out_n / 2 - start;
		run_frame();
		frames = fr + 1;
		writes[fr] = frame_hash;
		if (errors > 50) break;
		if (!tracks_active()) { ended = 1; loop_from = loop_to = -1; break; }
		uint8_t *st = states + (size_t)fr * DRIVER_RAM_LEN;
		memcpy(st, ram + DRIVER_RAM, DRIVER_RAM_LEN);
		if (dump) fwrite(st, 1, DRIVER_RAM_LEN, dump);
		hashes[fr] = hash_state(st, 0);
		loose_hashes[fr] = hash_state(st, 1);
		int found = 0;
		for (int g = 0; g < fr && !found; g++) {
			if (hashes[g] == hashes[fr] && same_state(states + (size_t)g * DRIVER_RAM_LEN, st, 0)) {
				loop_from = g + 1; loop_to = fr + 1; exact = 1; found = 1;
			}
		}
		if (found) break;
		/* a loose repeat a frame apart is the tempo divider's wait: the tracks
		 * stand still on the frame it reloads */
		if (loop_to < 0) {
			for (int g = 0; g + 60 < fr; g++) {
				if (loose_hashes[g] == loose_hashes[fr] && same_state(states + (size_t)g * DRIVER_RAM_LEN, st, 1)) {
					/* keep it, and look a while longer for an exact repeat */
					loop_from = g + 1; loop_to = fr + 1;
					search_until = fr + 3 * (fr - g);
					break;
				}
			}
		}
	}
	if (loop_to > frames) loop_to = -1;
	/* Still no repeat: a track drifts against the others (a loop of another
	 * length, or a volume that steps down every pass). Loop the rest, leaving
	 * out the fewest tracks: one, else two. */
	unsigned left_out_mask = 0;
	if (loop_to < 0 && !ended && frames > 120) {
		enum { NT = 16 };
		uint64_t *th = malloc((size_t)frames * (NT + 1) * sizeof *th);
		for (int fr = 0; fr < frames; fr++) {
			const uint8_t *st = states + (size_t)fr * DRIVER_RAM_LEN;
			for (int t = 0; t <= NT; t++) {
				int base = t == NT ? 0 : 0x40 + 0x30 * t, len = t == NT ? 0x40 : 0x30;
				uint64_t h = 1469598103934665603ull ^ (uint64_t)t;
				for (int i = base; i < base + len; i++) { h ^= loose_mask[i] ? 0 : st[i]; h *= 1099511628211ull; }
				th[(size_t)fr * (NT + 1) + (size_t)t] = h * (2 * (uint64_t)t + 1);
			}
		}
		size_t cap = 1;
		while (cap < (size_t)frames * 2) cap <<= 1;
		uint64_t *keys = malloc(cap * sizeof *keys);
		int *vals = malloc(cap * sizeof *vals);
		/* candidates: each track, each pair, then the three PSG tracks together */
		unsigned masks[NT + NT * (NT - 1) / 2 + 1];
		int nmask = 0;
		for (int x = 0; x < NT; x++) masks[nmask++] = 1u << x;
		for (int x = 0; x < NT; x++) for (int y = x + 1; y < NT; y++) masks[nmask++] = 1u << x | 1u << y;
		masks[nmask++] = 7u << 7;
		int best_f = -1, best_g = -1, best_bits = 99;
		for (int m = 0; m < nmask; m++) {
			int bits = __builtin_popcount(masks[m]), skip = 0;
			if (bits > best_bits) break;
			for (int t = 0; t < NT; t++) if ((masks[m] >> t & 1) && !(states[0x40 + 0x30 * t] & 0x80)) skip = 1;
			if (skip) continue;
			memset(vals, -1, cap * sizeof *vals);
			for (int fr = 0; fr < frames && (best_f < 0 || fr < best_f); fr++) {
				uint64_t k = 0;
				for (int t = 0; t <= NT; t++) if (t == NT || !(masks[m] >> t & 1)) k += th[(size_t)fr * (NT + 1) + (size_t)t];
				size_t slot = (size_t)(k ^ (k >> 29)) & (cap - 1);
				while (vals[slot] >= 0 && keys[slot] != k) slot = (slot + 1) & (cap - 1);
				if (vals[slot] < 0) { keys[slot] = k; vals[slot] = fr; }
				else if (fr - vals[slot] > 60) { best_f = fr; best_g = vals[slot]; left_out_mask = masks[m]; best_bits = bits; break; }
			}
		}
		if (best_f >= 0) { loop_from = best_g + 1; loop_to = best_f + 1; }
		free(th); free(keys); free(vals);
	}
	/* Start the loop as early as the writes allow: while the frame before the
	 * loop makes the same writes as the frame before its end, it belongs to
	 * the loop (a first pass can differ from the next only in bytes the driver
	 * no longer reads, such as old return addresses) */
	if (loop_to >= 0) {
		while (loop_from > 1 && writes[loop_from - 1] == writes[loop_to - 1]) { loop_from--; loop_to--; }
		/* --loop-tail: what plays after the loop's end too, for a crossfade */
		int need = loop_to + (int)ceil(loop_tail * 59.922751) + 1;
		if (need > max_frames + 600) need = max_frames + 600;
		while (frames < need) { frame_sample[frames] = out_n / 2 - start; run_frame(); frames++; }
	}
	frame_sample[frames] = out_n / 2 - start;
	if (ended) {
		int tail = (int)(tail_seconds * 59.922751);
		for (int i = 0; i < tail; i++) run_frame();
	}

	/* DC block (the YM2612's crossover offsets), over the whole render */
	size_t n_in = out_n / 2;
	double rc = 1.0 - 2.0 * M_PI * 5.0 / YM_RATE;
	double xl = outbuf[0], xr = outbuf[1], yl = 0, yr = 0;
	for (size_t i = 0; i < n_in; i++) {
		double l = outbuf[2 * i], r = outbuf[2 * i + 1];
		yl = l - xl + rc * yl; xl = l;
		yr = r - xr + rc * yr; xr = r;
		outbuf[2 * i] = (float)yl;
		outbuf[2 * i + 1] = (float)yr;
	}
	/* optional first-order low-pass, for a console's output stage */
	if (lowpass > 0) {
		double k = 1.0 - exp(-2.0 * M_PI * lowpass / YM_RATE), ql = 0, qr = 0;
		for (size_t i = 0; i < n_in; i++) {
			ql += k * (outbuf[2 * i] - ql);
			qr += k * (outbuf[2 * i + 1] - qr);
			outbuf[2 * i] = (float)ql;
			outbuf[2 * i + 1] = (float)qr;
		}
	}

	/* resample to the output rate (windowed sinc), from the song's start */
	double ratio = YM_RATE / out_rate;
	size_t end_in = ended ? n_in - start : frame_sample[frames];
	size_t n_out = (size_t)((double)end_in / ratio);
	double cutoff = out_rate < YM_RATE ? 0.92 / ratio : 0.92;
	double half = 24.0;
	int channels = mono ? 1 : 2;
	int16_t *pcm = malloc(n_out * (size_t)channels * sizeof *pcm);
	double peak = 0;
	long clipped = 0;
	for (size_t i = 0; i < n_out; i++) {
		double t = (double)start + (double)i * ratio;
		long c0 = (long)floor(t);
		double sl = 0, sr = 0, wsum = 0;
		long reach = (long)ceil(half / cutoff);
		for (long k = c0 - reach + 1; k <= c0 + reach; k++) {
			if (k < 0 || (size_t)k >= n_in) continue;
			double w = sinc_kernel((t - (double)k) * cutoff, half);
			sl += w * outbuf[2 * k];
			sr += w * outbuf[2 * k + 1];
			wsum += w;
		}
		if (wsum != 0) { sl /= wsum; sr /= wsum; }
		double v[2] = {sl * gain, sr * gain};
		if (mono) v[0] = (v[0] + v[1]) * 0.5;
		for (int c = 0; c < channels; c++) {
			double a = fabs(v[c]);
			if (a > peak) peak = a;
			if (a > 1.0) { clipped++; v[c] = v[c] > 0 ? 1.0 : -1.0; }
			pcm[i * (size_t)channels + (size_t)c] = (int16_t)lrint(v[c] * 32767.0);
		}
	}
	/* a sound that ended: drop the silent tail */
	if (ended) {
		while (n_out > 0) {
			int quiet = 1;
			for (int c = 0; c < channels; c++) if (abs(pcm[(n_out - 1) * (size_t)channels + (size_t)c]) > 8) quiet = 0;
			if (!quiet) break;
			n_out--;
		}
	}

	long ls = -1, le = -1;
	if (loop_to >= 0) {
		ls = lround((double)frame_sample[loop_from] / ratio);
		le = lround((double)frame_sample[loop_to] / ratio);
		if ((size_t)le > n_out) le = (long)n_out;
		size_t keep = (size_t)le + (size_t)lround(loop_tail * out_rate);
		if (keep < n_out) n_out = keep;
	}

	FILE *o = fopen(out_path, "wb");
	if (!o) { perror(out_path); return 1; }
	unsigned data = (unsigned)(n_out * (size_t)channels * 2);
	fwrite("RIFF", 1, 4, o); put32(o, 36 + data); fwrite("WAVEfmt ", 1, 8, o);
	put32(o, 16); put16(o, 1); put16(o, (unsigned)channels); put32(o, (unsigned)out_rate);
	put32(o, (unsigned)(out_rate * channels * 2)); put16(o, (unsigned)(channels * 2)); put16(o, 16);
	fwrite("data", 1, 4, o); put32(o, data);
	fwrite(pcm, 2, n_out * (size_t)channels, o);
	fclose(o);

	printf("{\"frames\": %d, \"samples\": %zu, \"rate\": %d, \"channels\": %d, ", frames, n_out, out_rate, channels);
	if (loop_to >= 0) printf("\"loop_start\": %ld, \"loop_end\": %ld, \"loop_frames\": [%d, %d], \"loop_exact\": %s, ", ls, le, loop_from, loop_to, exact ? "true" : "false");
	else printf("\"loop_start\": null, \"loop_end\": null, ");
	if (left_out_mask) {
		printf("\"loop_left_out\": [");
		for (int t = 0, first = 1; t < 16; t++) if (left_out_mask >> t & 1) { printf("%s\"$%X\"", first ? "" : ", ", 0x40 + 0x30 * t); first = 0; }
		printf("], ");
	}
	printf("\"ended\": %s, \"peak\": %.4f, \"clipped\": %ld, \"errors\": %d}\n", ended ? "true" : "false", peak, clipped, errors);
	if (getenv("PSIV_SOUND_DEBUG"))
		fprintf(stderr, "writes: ym68 %ld, ymz80 %ld (dac %ld), keyons %ld, psg %ld; Z80 banks (low 5 bits) %08X\n", stat_ym68, stat_ymz, stat_dac, stat_keyon, stat_psg, banks_seen);
	return errors ? 3 : 0;
}
