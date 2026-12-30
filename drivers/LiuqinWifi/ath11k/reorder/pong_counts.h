/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Where frames sent to everybody go missing (0.1.13 to 0.1.18, 2026-12-29: on a 2.4 GHz network not one arrived at the network interface,
 * and the chip's error rings stayed empty). Two counts tell: the frames to a group as ath11k takes them from the chip, before mac80211
 * looks at key and packet number, and the firmware's own ("fw_ring": frames it kept to itself instead of giving them to the host).
 * The answer to the firmware's receive statistics is a list of blocks, u32 {tag 0-11, length in bytes 12-23} and that many bytes;
 * scripts/check-wifi-reorder.py tries the reading of it. */
#ifndef PONG_COUNTS_H
#define PONG_COUNTS_H

#define PONG_COUNTS_BLOCK 28		/* HTT_STATS_RX_PDEV_FW_STATS_TAG */
#define PONG_COUNTS_ASK 2		/* ATH11K_DBG_HTT_EXT_STATS_PDEV_RX */
#define PONG_COUNTS_EVERY_MS 60000

struct pong_firmware_counts {unsigned int whole, broken, group, all, single, dropped, kept;};

static inline unsigned int pong_counts_word(const unsigned char *p)
{
	return p[0] | p[1] << 8 | p[2] << 16 | (unsigned int)p[3] << 24;
}

/* True: the block was in it. The words are those of struct htt_rx_pdev_fw_stats_tlv. */
static inline int pong_counts_read(const unsigned char *p, unsigned int n, struct pong_firmware_counts *out)
{
	while (n >= 4) {
		const unsigned int head = pong_counts_word(p), tag = head & 0xfff, bytes = head >> 12 & 0xfff;

		p += 4;
		n -= 4;
		if (bytes > n)
			return 0;
		if (tag == PONG_COUNTS_BLOCK && bytes >= 47 * 4) {
			out->whole = pong_counts_word(p + 2 * 4);
			out->broken = pong_counts_word(p + 3 * 4);
			out->group = pong_counts_word(p + 41 * 4);
			out->all = pong_counts_word(p + 42 * 4);
			out->single = pong_counts_word(p + 43 * 4);
			out->dropped = pong_counts_word(p + 45 * 4);
			out->kept = pong_counts_word(p + 46 * 4);
			return 1;
		}
		p += bytes;
		n -= bytes;
	}
	return 0;
}

struct ath11k;
struct ath11k_base;
struct sk_buff;
/* dp_rx.c: an answer of the firmware; one frame to a group, and what the chip said of it; both counts as text. */
void pong_counts_answer(struct ath11k_base *ab, struct sk_buff *skb);
void pong_counts_group(const unsigned char *to, int decrypted, unsigned int faults);
void pong_counts_text(char *out, int n);
#endif
