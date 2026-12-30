/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* What ath11k-reorder.patch adds to ath11k for frames the chip's reorder unit (REO) refuses by their sequence number (reorder_rx.inc). */
#ifndef PONG_REORDER_H
#define PONG_REORDER_H

/* Where a refused queue stands: PongReorder.h decides from numbers alone, so that scripts/check-wifi-reorder.py can try it on the host. */
#define PONG_REORDER_QUEUES 17		/* the 16 traffic identifiers and the frames without one */
#define PONG_REORDER_STEP 64		/* the farthest one refused frame may be ahead of the one before */
#define PONG_REORDER_ENOUGH 3		/* this many in a row ... */
#define PONG_REORDER_SPAN_MS 100	/* ... over at least this long ... */
#define PONG_REORDER_GAP_MS 10000	/* ... none of them later than this after the one before */

struct pong_reorder_queue {
	unsigned long long first_ms, last_ms;
	unsigned short peer, seq, count;
};

/* One more frame the chip refused as outside its window. True: the sender keeps counting on from where the chip does not look, and the
 * queue must take its next frame as a new start. Late repetitions in a running stream do not come to this: they arrive within a few
 * milliseconds of each other, or with the stream's hundreds of frames between them. */
static inline int pong_reorder_refused(struct pong_reorder_queue *q, unsigned short peer, unsigned short seq, unsigned long long now_ms)
{
	const unsigned short ahead = (unsigned short)(seq - q->seq) & 0xfff;

	if (!q->count || q->peer != peer || !ahead || ahead > PONG_REORDER_STEP || now_ms - q->last_ms > PONG_REORDER_GAP_MS) {
		if (q->count && q->peer == peer && !ahead)
			return 0;	/* the same frame, repeated */
		q->count = 0;
		q->first_ms = now_ms;
	}
	q->peer = peer;
	q->seq = seq;
	q->last_ms = now_ms;
	if (q->count < PONG_REORDER_ENOUGH)
		q->count++;
	if (q->count < PONG_REORDER_ENOUGH || now_ms - q->first_ms < PONG_REORDER_SPAN_MS)
		return 0;
	q->count = 0;
	return 1;
}

/* The frames a network cannot be used without, in an Ethernet frame: ARP, DHCP of both kinds, IPv6 neighbour discovery and the key
 * handshake. */
static inline int pong_reorder_vital(const unsigned char *e, unsigned int n)
{
	unsigned int type, at, from, to;

	if (n < 14)
		return 0;
	type = e[12] << 8 | e[13];
	if (type == 0x0806 || type == 0x888e)
		return 1;
	if (type == 0x0800) {
		at = 14 + (e[14] & 15) * 4;
		if (n < 34 || e[23] != 17 || (e[20] & 0x1f) || e[21] || n < at + 4)
			return 0;
		from = e[at] << 8 | e[at + 1];
		to = e[at + 2] << 8 | e[at + 3];
		return (from == 67 || from == 68) && (to == 67 || to == 68);
	}
	if (type != 0x86dd || n < 58)
		return 0;
	if (e[20] == 58)
		return e[54] >= 133 && e[54] <= 137;
	from = e[54] << 8 | e[55];
	to = e[56] << 8 | e[57];
	return e[20] == 17 && (from == 546 || from == 547) && (to == 546 || to == 547);
}

/* The counters as text (dp_rx.c). */
struct ath11k_base;
void pong_reorder_state(struct ath11k_base *ab, char *out, int n);
#endif
